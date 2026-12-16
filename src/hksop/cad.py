"""Self-contained, dimensioned reference STEP export. No commercial CAD or native engine."""

import json
import math
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from .layout import validate


def export_cad(project, output: Path) -> dict:
    """Build a schematic mechanical model. Only the optional OCP bindings are needed."""
    if (
        project.get("format") != "hksop-reference-v1"
        or project.get("manufacturing_released") is not False
    ):
        raise ValueError("Only an unreleased reference project is accepted")
    try:
        from OCP.Bnd import Bnd_Box
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepBndLib import BRepBndLib
        from OCP.BRepBuilderAPI import (
            BRepBuilderAPI_MakeEdge,
            BRepBuilderAPI_MakeFace,
            BRepBuilderAPI_MakePolygon,
            BRepBuilderAPI_MakeWire,
        )
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepPrimAPI import (
            BRepPrimAPI_MakeBox,
            BRepPrimAPI_MakeCylinder,
            BRepPrimAPI_MakePrism,
        )
        from OCP.GeomAbs import GeomAbs_Cylinder
        from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Lin, gp_Pnt, gp_Vec
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDocStd import TDocStd_Document
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopLoc import TopLoc_Location
        from OCP.TopoDS import TopoDS
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
    except ImportError as exc:
        raise RuntimeError(
            "STEP export needs the optional cadquery-ocp package (install '.[cad]')."
        ) from exc

    def bounds(shape):
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(shape, box, False, False)
        return (*box.CornerMin().Coord(), *box.CornerMax().Coord())

    def shapes(shape, kind):
        it = TopExp_Explorer(shape, kind)
        while it.More():
            yield it.Current()
            it.Next()

    def cut(shape, cutter):
        op = BRepAlgoAPI_Cut(shape, cutter)
        if not op.IsDone() or op.Shape().IsNull():
            raise ValueError("OpenCascade subtraction failed")
        return op.Shape()

    def grid(x, y):
        return (round(x, 6), round(y, 6))

    def grid_board():
        # Extrude one planar face with circular internal wires. Each hole is an actual through bore.
        outer = BRepBuilderAPI_MakePolygon()
        for x, y in ((0, 0), (width, 0), (width, height), (0, height)):
            outer.Add(gp_Pnt(x, y, -thickness))
        outer.Close()
        face = BRepBuilderAPI_MakeFace(outer.Wire())
        for x, y in sorted(holes):
            circle = gp_Circ(gp_Ax2(gp_Pnt(x, y, -thickness), gp_Dir(0, 0, -1)), 2.5)
            wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge())
            face.Add(wire.Wire())
        return BRepPrimAPI_MakePrism(face.Face(), gp_Vec(0, 0, thickness)).Shape()

    def write_and_verify(path, entries):
        doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
        tree = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        root = tree.NewShape()
        TDataStd_Name.Set_s(
            root, TCollection_ExtendedString("HKSOP REFERENCE ONLY - NOT FOR FABRICATION")
        )
        for label, solid, _ in entries:
            part = tree.AddShape(solid, False)
            TDataStd_Name.Set_s(part, TCollection_ExtendedString("REF " + label))
            tree.AddComponent(root, part, TopLoc_Location())
        tree.UpdateAssemblies()
        writer = STEPCAFControl_Writer()
        writer.SetNameMode(True)
        if not writer.Transfer(doc, STEPControl_AsIs) or writer.Write(str(path)) != IFSelect_RetDone:
            raise ValueError("STEP write failed")
        reader = STEPControl_Reader()
        if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.TransferRoots():
            raise ValueError("STEP readback failed")
        actual = list(shapes(reader.OneShape(), TopAbs_SOLID))
        if len(actual) != len(entries):
            raise ValueError("STEP body count changed")
        by_box = {tuple(round(x, 4) for x in box): label for label, _, box in entries}
        for shape in actual:
            label = by_box.pop(tuple(round(x, 4) for x in bounds(shape)), None)
            if label is None or not BRepCheck_Analyzer(shape).IsValid():
                raise ValueError("STEP pose or solid integrity failed")
            if label == "base":
                read_holes = set()
                for face in shapes(shape, TopAbs_FACE):
                    surf = BRepAdaptor_Surface((getattr(TopoDS, "Face_s", None) or TopoDS.Face)(face))
                    if surf.GetType() != GeomAbs_Cylinder:
                        continue
                    cylinder = surf.Cylinder()
                    if (
                        abs(cylinder.Radius() - 2.5) > 1e-5
                        or abs(cylinder.Axis().Direction().Z()) < 0.999999
                    ):
                        raise ValueError("Unexpected bore geometry")
                    x, y, _ = cylinder.Location().Coord()
                    read_holes.add(grid(x, y))
                if read_holes != holes:
                    raise ValueError("STEP grid changed on readback")
            elif label.endswith(".head"):
                aperture = apertures[label[:-5]]
                actual_axes = set()
                for face in shapes(shape, TopAbs_FACE):
                    surf = BRepAdaptor_Surface((getattr(TopoDS, "Face_s", None) or TopoDS.Face)(face))
                    if surf.GetType() == GeomAbs_Cylinder:
                        cylinder = surf.Cylinder()
                        direction = cylinder.Axis().Direction().Coord()
                        j = max(range(3), key=lambda k: abs(direction[k]))
                        if (
                            abs(direction[j]) < 0.999999
                            or abs(2 * cylinder.Radius() - aperture["diameterMm"]) > 1e-5
                            or gp_Lin(cylinder.Axis()).Distance(gp_Pnt(*aperture["centerMm"])) > 1e-5
                        ):
                            raise ValueError("STEP aperture pose changed " + label)
                        actual_axes.add(j)
                if actual_axes != set(aperture["axes"]):
                    raise ValueError("STEP aperture lost " + label)
        return sha256(path.read_bytes()).hexdigest()

    def gap(first, a, second, b, threshold):
        lower = math.hypot(*(max(0, a[i] - b[i + 3], b[i] - a[i + 3]) for i in range(3)))
        if lower > threshold + 1.0e-5:
            return lower
        test = BRepExtrema_DistShapeShape(first, second)
        test.Perform()
        if not test.IsDone() or not math.isfinite(test.Value()) or test.Value() <= threshold + 1.0e-5:
            raise ValueError("Reference solids or beam tubes intersect")
        return test.Value()

    parts, paths, board = project["parts"], project["paths"], project["board"]
    width, height, thickness, pitch = [
        board[k + "Mm"] for k in ("width", "height", "thickness", "pitch")
    ]
    if not all(math.isfinite(x) and x > 0 for x in (width, height, pitch, thickness)) or pitch <= 5:
        raise ValueError("Invalid board or pitch")
    nx, ny = round(width / pitch), round(height / pitch)
    if abs(nx * pitch - width) > 1.0e-6 or abs(ny * pitch - height) > 1.0e-6 or nx * ny > 20000:
        raise ValueError("Use whole pitch dimensions and at most 20,000 grid holes")
    holes = {grid((i + 0.5) * pitch, (j + 0.5) * pitch) for i in range(nx) for j in range(ny)}
    by_id = {p["id"]: p for p in parts}
    if not paths or not parts or len(by_id) != len(parts):
        raise ValueError("Empty route or duplicate part")
    validate(parts, paths, (width, height), 0)
    axes = {key: set() for key in by_id}
    edges = []
    for path in paths:
        nodes, points, radius = path["nodes"], path["points"], path["radiusMm"]
        if len(points) != len(nodes) or len(nodes) < 2 or not math.isfinite(radius) or radius <= 0:
            raise ValueError("Invalid optical segment")
        if any(math.dist(pos, by_id[k]["center"]) > 1.0e-6 for k, pos in zip(nodes, points)):
            raise ValueError("Optical path missed the mechanical datum")
        for i, (a, b) in enumerate(zip(points, points[1:])):
            axis = [j for j in range(3) if abs(a[j] - b[j]) > 1.0e-6]
            if len(axis) != 1 or axis[0] == 2:
                raise ValueError("Reference ports require orthogonal planar beams")
            direction = [round((q - r) / math.dist(a, b)) for q, r in zip(b, a)]
            if math.dist(direction, by_id[nodes[i + 1]]["axis"]) > 1.0e-6:
                raise ValueError("Inconsistent arrival axis " + nodes[i + 1])
            for k in nodes[i : i + 2]:
                axes[k].add(axis[0])
            edge = BRepBuilderAPI_MakeEdge(gp_Pnt(*a), gp_Pnt(*b)).Edge()
            edges.append((edge, bounds(edge), radius, path.get("reserve")))
    entries, bodies, reserved, apertures = [], [], [], {}
    for part in parts:
        key, center, size = part["id"], part["center"], part["size"]
        x, y, z = center
        if not all(math.isfinite(v) and v > 0 for v in (*center, *size)):
            raise ValueError("Invalid reference dimensions")
        bottom = z - size[2] / 2
        lower = gp_Pnt(x - size[0] / 2, y - size[1] / 2, bottom)
        shape = BRepPrimAPI_MakeBox(lower, *size).Shape()
        if not part["holes"] or any(grid(*pair) not in holes for pair in part["holes"]):
            raise ValueError("Off-grid mounting position " + key)
        if part["type"] == "Shutter":
            reserved.append((key, shape, bounds(shape)))
            continue
        if len(part["holes"]) != 1 or grid(*part["holes"][0]) != grid(x, y):
            raise ValueError("The reference support uses one central hole " + key)
        if not axes[key] or bottom <= 0 or min(size[:2]) <= 6:
            raise ValueError("Unconnected reference head or insufficient support space " + key)
        # Dimensions are already in the board frame. Bore only the axes actually used.
        diameter = min(part.get("apertureMm") or 8.0, 0.9 * min(size))
        if diameter <= 0 or not math.isfinite(diameter):
            raise ValueError("Invalid reference aperture")
        apertures[key] = dict(diameterMm=diameter, axes=sorted(axes[key]), centerMm=center)
        for j in sorted(axes[key]):
            origin = list(center)
            origin[j] -= size[j] / 2 + 1
            direction = gp_Dir(1, 0, 0) if j == 0 else gp_Dir(0, 1, 0)
            shape = cut(
                shape,
                BRepPrimAPI_MakeCylinder(
                    gp_Ax2(gp_Pnt(*origin), direction), diameter / 2, size[j] + 2
                ).Shape(),
            )
        post = BRepPrimAPI_MakeCylinder(
            gp_Ax2(gp_Pnt(x, y, 0), gp_Dir(0, 0, 1)), min(7.0, 0.48 * min(size[:2])), bottom
        ).Shape()
        post = cut(
            post,
            BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, -1), gp_Dir(0, 0, 1)), 2.5, bottom + 2).Shape(),
        )
        for label, solid in (("head", shape), ("support", post)):
            entries.append((key + "." + label, solid, bounds(solid)))
            bodies.append((key, solid, bounds(solid)))

    minimum = math.inf
    checked = 0
    for (a, first, ab), (b, second, bb) in combinations(bodies + reserved, 2):
        if a != b:
            minimum = min(minimum, gap(first, ab, second, bb, 0))
            checked += 1
    beam_gap = math.inf
    for edge, eb, radius, shutter in edges:
        beam_gap = min(beam_gap, eb[2] - radius)
        for key, solid, box in bodies + reserved:
            if key != shutter:
                beam_gap = min(beam_gap, gap(edge, eb, solid, box, radius) - radius)
    if not checked or not math.isfinite(beam_gap) or beam_gap <= 0:
        raise ValueError("Insufficient beam or mechanical clearance")
    base = grid_board()
    entries.insert(0, ("base", base, bounds(base)))
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as tmp:
        staging = Path(tmp)
        digests = {
            name: write_and_verify(staging / name, items)
            for name, items in (
                ("reference-board.step", entries[:1]),
                ("reference-assembly.step", entries),
            )
        }
        report = dict(
            format="hksop-reference-cad-v1",
            valid=True,
            manufacturing_released=False,
            status="Engineering review only. Simplified port envelopes, no vendor CAD or thread geometry.",
            projectSha256=sha256(
                (json.dumps(project, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
            ).hexdigest(),
            bodyCount=len(entries),
            holeCount=len(holes),
            boreDiameterMm=5.0,
            verifiedByReadback=True,
            reservedOnly=[r[0] for r in reserved],
            referencePorts=apertures,
            beamSegments=len(edges),
            pairsChecked=checked,
            minimumClearanceMm=minimum,
            beamClearanceLowerBoundMm=beam_gap,
            sha256=digests,
        )
        (staging / "reference-cad.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        for file in (*digests, "reference-cad.json"):
            (staging / file).replace(output / file)
    return report
