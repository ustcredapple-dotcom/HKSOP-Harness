"""Supplement native validation with leaf-level B-rep checks and bounded continuous sweeps."""
from itertools import combinations, product
import math

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopLoc import TopLoc_Location

from solid_scene import bbox

EPS = 1e-5


def vector(v):
    if len(v) != 3 or not all(math.isfinite(x) for x in v):
        raise ValueError("需要三维有限坐标")
    return v


def bounds_gap(a, b):
    return math.hypot(*(max(0, a[i] - b[i+3], b[i] - a[i+3]) for i in range(3)))


def distance(a, b):
    test = BRepExtrema_DistShapeShape(a, b)
    test.Perform()
    if not test.IsDone() or not math.isfinite(test.Value()):
        raise ValueError("实体距离计算失败")
    return test.Value()


def volume(shape):
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props, True)
    value = abs(props.Mass())
    if not math.isfinite(value):
        raise ValueError("实体体积无效")
    return value


def common_volume(a, b):
    op = BRepAlgoAPI_Common(a, b)
    if not op.IsDone() or op.Shape().IsNull():
        raise ValueError("无法核实配合接触")
    return volume(op.Shape())


def reserve_bodies(spec):
    """Virtual occupied boxes participate in mechanical and optical checks, never the STEP."""
    rows = []
    for r in spec:
        size = vector(r["sizeMm"])
        if min(size) <= 0:
            raise ValueError("预留体尺寸必须为正")
        solid = BRepPrimAPI_MakeBox(gp_Pnt(*vector(r["minMm"])), *size).Shape()
        rows.append(("reserve:" + r["id"], (solid, bbox(solid)), None))
    return rows


def sweep(motion, moving, fixed, clearance):
    """Certify each full interval by a bound on every point's travel about its midpoint."""
    shape, bounds = moving
    target, target_box = fixed
    tr = gp_Trsf()
    if motion["kind"] == "rotation":
        pivot = vector(motion["pivotMm"])
        direction = vector(motion["axis"])
        if math.hypot(*direction) < 1e-9:
            raise ValueError("旋转轴无效")
        axis = gp_Ax1(gp_Pnt(*pivot), gp_Dir(*direction))
        radius = max(math.dist(pivot, p) for p in product(*zip(bounds[:3], bounds[3:])))
        angle = math.radians(motion["angleDeg"])
        speed = abs(angle)*radius
        def locate(t):
            tr.SetRotation(axis, angle*t)
    elif motion["kind"] in ("translation", "insertion"):
        delta = vector(motion["deltaMm"])
        speed = math.hypot(*delta)
        def locate(t):
            tr.SetTranslation(gp_Vec(*(d*t for d in delta)))
    else:
        raise ValueError("未知运动类型")
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError("行程或角度无效")
    if not math.isfinite(clearance) or clearance < 0:
        raise ValueError("运动净空要求无效")
    threshold = clearance + EPS
    stack = [(0., 1.)]
    smallest = math.inf
    evaluated = 0
    while stack:
        lo, hi = stack.pop()
        mid = (lo+hi)/2
        travel = (hi-lo)*speed/2
        locate(mid)
        current = shape.Moved(TopLoc_Location(tr))
        d = bounds_gap(bbox(current), target_box)
        if d <= threshold + travel:
            d = distance(current, target)
        evaluated += 1
        if d > threshold + travel:
            smallest = min(smallest, d-travel)
        elif d <= threshold or travel <= EPS or evaluated >= 65536:
            # Includes contact, insufficient gap and unresolved tangent cases. Fail closed.
            return dict(valid=False, interval=[lo, hi], gapAtMidpointMm=d, intervals=evaluated)
        else:
            stack.extend([(lo, mid), (mid, hi)])
    return dict(valid=True, lowerBoundMm=smallest, intervals=evaluated)


def mechanical_audit(rows, scope):
    """Check every leaf pair. A mate is only a named contact, never an overlap allowance."""
    parts = {key: body for key, body, _ in rows}
    if len(parts) != len(rows) or len(parts) < 2:
        raise ValueError("实体身份重复或数量不足")
    for key, (shape, _) in parts.items():
        if not BRepCheck_Analyzer(shape).IsValid() or volume(shape) <= 1.e-10:
            raise ValueError("实模须为有效的闭合实体 " + key)
    mates = set()
    for record in scope.get("mates", []):
        pair = frozenset(record["pair"])
        if len(pair) != 2 or not pair <= parts.keys() or not record.get("reason") or pair in mates:
            raise ValueError("配合须精确指定两个不同叶件和依据")
        mates.add(pair)
    clearance = scope.get("clearanceMm", 0.)
    if not math.isfinite(clearance) or clearance < 0:
        raise ValueError("实体净空要求无效")
    failures = []
    nearest = None
    contacts = []
    count = 0
    for left, right in combinations(parts, 2):
        count += 1
        (a, ab), (b, bb) = parts[left], parts[right]
        d = bounds_gap(ab, bb)
        pair = frozenset((left, right))
        if d <= clearance+EPS or pair in mates:
            d = distance(a, b)
        if d <= clearance+EPS:
            v = common_volume(a, b) if d <= EPS else 0.
            if pair in mates and d <= EPS and v <= 1e-8:
                contacts.append([left, right])
                mates.remove(pair)
                continue
            failures.append(dict(pair=[left, right], gapMm=d, overlapMm3=v))
        if nearest is None or nearest["lowerBoundMm"] > d:
            nearest = dict(pair=[left, right], lowerBoundMm=d)
    if mates and not failures:
        raise ValueError("登记的配合面没有接触")
    sweeps = []
    for motion in scope["sweeps"]:
        keys = set(motion["moving"])
        if not keys or not keys < parts.keys() or "main-board" in keys or any(k.startswith("reserve:") for k in keys):
            raise ValueError("运动部件清单无效")
        checks = 0
        least = None
        for a, b in product(sorted(keys), sorted(parts.keys() - keys)):
            result = sweep(motion, parts[a], parts[b], clearance)
            checks += 1
            if not result["valid"]:
                failures.append(dict(sweepId=motion["id"], pair=[a, b], **result))
            elif least is None or result["lowerBoundMm"] < least["lowerBoundMm"]:
                least = dict(pair=[a, b], **result)
        sweeps.append(dict(id=motion["id"], pairs=checks, closest=least))
    return dict(valid=not failures, bodyCount=len(parts), pairs=count, nearest=nearest,
                contacts=contacts, sweeps=sweeps, obstructions=failures)


def check_ports(rows, rays):
    """A side port must reach both a physical leaf and its registered interaction volume."""
    for ray in rays:
        if ray.get("kind") not in ("zeroOrder", "secondary"):
            continue
        for key, endpoint in (("source", "a"), ("hit", "b")):
            p = vector(ray[endpoint])
            vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex()
            for leaf, (shape, box), aperture in rows:
                if leaf.split("/", 1)[0] != ray[key]:
                    continue
                if bounds_gap(box, tuple(p)+tuple(p)) > EPS or distance(vertex, shape) > EPS:
                    continue
                if aperture:
                    offset = [x-y for x, y in zip(p, aperture["center"])]
                    for normal in aperture.get("portAxes", [aperture["normal"]]):
                        axial = sum(x*y for x, y in zip(offset, normal))
                        radial = math.hypot(*(x-axial*y for x, y in zip(offset, normal)))
                        if abs(axial) <= aperture["depth"]+EPS and radial <= aperture["radius"]+EPS:
                            break
                    else:
                        continue
                    break
            else:
                raise ValueError("副光端点未命中登记通光区域 " + ray["id"])
