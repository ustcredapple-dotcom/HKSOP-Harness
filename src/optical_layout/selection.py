"""Reviewed optical BOM and shutter reservations for the optional native layout path."""
import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from .bridge_refactored import save
from .folding_planner import crosses, linebox
from .hksop_runtime import library_root
from .hole_snapper import FitError, grid, lookup
from .laser_plan import laser_plan
from .lowering import bounds, catalog, mirror_kit, public_manual, xy


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def fingerprints(graph):
    root = library_root() / "library"
    return dict(graph=fingerprint(graph.to_dict()), **{
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in ("catalog.json", "catalog-ai-slim.json", "curation.json")
    })


def selection_plan(graph, *, pitch, max_cw_mw):
    plan = laser_plan(graph, catalog(), pitch=pitch, max_cw_mw=max_cw_mw)
    plan["fingerprints"] = fingerprints(graph)
    plan["profile"] = "public-manual" if public_manual() else "default"
    plan["foldKitId"] = mirror_kit(False)
    plan["proposalSha256"] = fingerprint(plan)
    plan["approval"] = {
        "confirmed": False,
        "review": [dict(node=r["node"], reason=r["reason"], evidence="") for r in plan["review"]]
    }
    return plan


def validate_plan(graph, plan, pitch=None):
    if not isinstance(plan, dict) or not isinstance(plan.get("layoutTargets"), dict):
        raise ValueError("Expected a laser-aom-plan.json with layout targets")
    if plan.get("fingerprints") != fingerprints(graph):
        raise ValueError("Selection graph or catalog fingerprint mismatch; regenerate the plan")
    gap = plan["layoutTargets"].get("pitchMm")
    ceiling = plan.get("maxCwMw")
    if pitch is not None and pitch != gap:
        raise ValueError("Requested pitch differs from the reviewed plan")
    if type(gap) not in (int, float) or (ceiling is not None and type(ceiling) not in (int, float)):
        raise ValueError("Expected a numeric pitch and numeric or null CW ceiling")
    original = selection_plan(graph, pitch=gap, max_cw_mw=ceiling)
    immutable = lambda d: {k:v for k,v in d.items() if k != "approval"}
    if fingerprint(immutable(plan)) != fingerprint(immutable(original)):
        raise ValueError("Selection or profile changed; regenerate the plan before review")
    missing = [k for k,v in plan["mechanicalCandidates"].items() if not v["kitId"]]
    if missing:
        reasons = [r["node"] + "=" + r["reason"] for r in plan["review"] if r["node"] in missing]
        raise ValueError("Unavailable, out-of-band or unregistered hardware: " + ", ".join(reasons))
    approval = plan.get("approval")
    if not isinstance(approval, dict) or set(approval)!={"confirmed","review"} or approval.get("confirmed") is not True:
        raise ValueError("Selection approval.confirmed must be true after review")
    rows = approval.get("review")
    expected = original["approval"]["review"]
    if not isinstance(rows, list) or len(rows) != len(expected):
        raise ValueError("Incomplete selection review")
    for template, row in zip(expected, rows):
        if not isinstance(row,dict) or dict(row,evidence="") != template or not isinstance(row.get("evidence"),str) or not row["evidence"].strip():
            raise ValueError("Missing or mismatched review evidence for " + template["node"] + "/" + template["reason"])
    items = plan["mechanicalCandidates"]
    for key, row in items.items():
        if key.endswith(".steering") and row["kitId"] != mirror_kit(True):
            raise ValueError("Selected steering mount lacks matching actuator geometry in this profile: "+key)
    return {k:dict(kitId=v["kitId"]) for k,v in items.items() if k in graph.nodes}


def inside(box, width, height, margin):
    return min(box[0], box[1], width-box[2], height-box[3]) >= margin - 1e-6


def check_geometry(plan, state, width, height, pitch, ledger=None):
    """Conservative XY keepouts extend through the entire shutter height."""
    targets = plan["layoutTargets"]
    margin = targets["coverMarginMm"]
    occupied = []
    for q in state.poses.values():
        if not inside(q.box,width,height,margin):
            raise FitError("Component inside cover margin")
        occupied.append(q.box)
        occupied.extend(bounds(polygon) for _,polygon in q.keep)
    used = set()
    if ledger is not None:
        used.update(h["id"] for h in ledger["board"]["mountingHoles"])
        for row in ledger["nodes"].values():
            used.update(h["id"] for h in row["screws"])
            occupied.append(row["supportBoundsMm"])
            if "fiberExit" in row:
                tail = row["fiberExit"]["rigidBoundsMm"]
                if not inside(tail,width,height,margin):
                    raise FitError("Fiber tail inside cover margin")
                occupied.append(tail)
    holes = grid(width,height,pitch) if ledger is not None else None
    length, span, z = targets["shutterMm"]
    reservations = []
    for target in targets["shutterLinks"]:
        path = state.paths[target["link"]]
        a,b = path["points"][-2:]
        start,end = path["ids"][-2:]
        if end != target["before"].split(".")[0] or abs(a[0]-b[0]) > 1e-6:
            raise FitError("Shutter reservation requires a vertical final PBS-to-waveplate segment in plan view")
        x = a[0]
        low, high = sorted((a[1],b[1]))
        ys = range(math.ceil((low+length/2-25)/pitch), math.floor((high-length/2-25)/pitch)+1)
        for idx in sorted(ys,key=lambda k:abs(25+k*pitch-(low+high)/2)):
            y = 25+idx*pitch
            box = [x-span/2,y-length/2,x+span/2,y+length/2]
            if not inside(box,width,height,margin) or any(crosses(box,r) for r in occupied):
                continue
            if any(crosses(box,r) for u,v,r in state.lines if (u,v)!=(start,end)):
                continue
            group = []
            if holes is not None:
                group = [lookup(holes,pitch,(x+dx,y+dy)) for dx in (-12.5,12.5) for dy in (-12.5,12.5)]
                if any(not hole or hole["id"] in used for hole in group):
                    continue
                used.update(hole["id"] for hole in group)
            occupied.append(box)
            reservations.append(dict(**target,boxMm=box,zMm=[0,z],freeM6=group))
            break
        else:
            raise FitError("No clear shutter position with four free M6 holes on " + target["link"])
    return reservations


def audit(plan, folder):
    """Independently read back native placements, hole ownership and reserved volumes."""
    def read(name):
        return json.loads((folder / name).read_bytes())
    ledger = read("step5_hole_ledger.json")
    route = read("step4_folding_plan.json")
    actual = read("board-optical-verification.json")
    project = read("project.zzoptics.json")
    report = read("verification.json")
    if not report["valid"] or report["pendingCAD"] or ledger["wishes"] or ledger["boardCutouts"]:
        raise ValueError("Selection requires native verification without pending components or supplemental cuts")
    rows = ledger["nodes"]
    expected = {}
    for key,item in plan["mechanicalCandidates"].items():
        if key.endswith(".steering"):
            for i in range(item["count"]):
                expected[f"M_steer_{key[:-9]}_{i+1}"] = item["kitId"]
        else:
            expected[key] = item["kitId"]
    for k,row in rows.items():
        if row["type"] == "Fold":
            expected[k] = plan["foldKitId"]
    native = {i["id"]:i for i in project["layout"]["instances"]}
    if expected != {k:r["kitId"] for k,r in rows.items()} or expected != {k:i.get("kitId") for k,i in native.items()}:
        raise ValueError("Native kit or steering count disagrees with selection")
    targets = plan["layoutTargets"]
    board = ledger["board"]
    w,h,p = (board[k] for k in ("widthMm","heightMm","pitchMm"))
    if p != targets["pitchMm"] or board["edgeOffsetMm"] != targets["edgeOffsetMm"]:
        raise ValueError("Actual grid differs from the reviewed grid")
    native_board = project["layout"]["board"]
    if any(board[k] != native_board[k] for k in ("widthMm","heightMm","pitchMm","edgeOffsetMm","holeType")):
        raise ValueError("Native board differs from hole ledger")
    def indices(data):
        return sorted((q["columnIndex"],q["rowIndex"]) for q in data["mountingHoles"])
    if indices(board) != indices(native_board):
        raise ValueError("Native mounting holes differ from hole ledger")
    holes = grid(w,h,p)
    taken = {q["id"] for q in board["mountingHoles"]}
    obstacles = []
    for k,row in rows.items():
        n=native[k]
        if row["mode"]!="direct" or row["rotationDeg"]!=n["rotationDeg"] or math.dist(xy(row["baseOrigin"]),xy(n))>.001:
            raise ValueError("Unexpected native transform: "+k)
        taken.update(q["id"] for q in row["screws"])
        bodies=[row["collisionBoundsMm"],row["supportBoundsMm"]]
        if "fiberExit" in row:
            bodies.append(row["fiberExit"]["rigidBoundsMm"])
        if not all(inside(b,w,h,targets["coverMarginMm"]) for b in bodies):
            raise ValueError("Cover margin violated: "+k)
        obstacles.extend(bodies)
        obstacles.extend(bounds([xy(pt) for pt in box["polygon"]]) for box in row["operatorKeepout"])
    slots = ledger["shutterReservations"]
    if [{k:r[k] for k in ("before","after","link")} for r in slots] != targets["shutterLinks"]:
        raise ValueError("Shutter list changed")
    radii={}
    for beam in actual["trace"]["beams"]:
        key=beam["link_id"]
        radii[key]=max(radii.get(key,0),beam["start"]["diameter_mm"]/2,beam["end"]["diameter_mm"]/2)
    for r in slots:
        box = r["boxMm"]
        x0,y0,x1,y1=box
        path=route["paths"][r["link"]]
        if path["ids"][0]!=r["after"].split(".")[0] or path["ids"][-1]!=r["before"].split(".")[0]:
            raise ValueError("Shutter attached to the wrong optical path")
        a,b=path["points"][-2:]
        if ([y1-y0,x1-x0,r["zMm"][1]]!=targets["shutterMm"] or r["zMm"][0]!=0 or
                a[0]!=b[0] or abs(a[0]-(x0+x1)/2)>.001 or min(a[1],b[1])>y0 or max(a[1],b[1])<y1 or
                not inside(box,w,h,targets["coverMarginMm"]) or any(crosses(box,v) for v in obstacles)):
            raise ValueError("Shutter size, placement or clearance invalid")
        for key,row in route["paths"].items():
            for i,(u,v) in enumerate(zip(row["points"],row["points"][1:])):
                if key==r["link"] and i==len(row["points"])-2:
                    continue
                if crosses(box,linebox(u,v,radii.get(key,.25))):
                    raise ValueError("Shutter intersects another beam")
        free = r["freeM6"]
        if len(free)!=targets["freeM6PerShutter"]:
            raise ValueError("Four free M6 holes required")
        pattern = {((x0+x1)/2+dx,(y0+y1)/2+dy) for dx in (-12.5,12.5) for dy in (-12.5,12.5)}
        if {(q["xMm"],q["yMm"]) for q in free} != pattern:
            raise ValueError("Shutter holes must form a centered 25 mm square")
        for q in free:
            x,y=xy(q)
            if q!=lookup(holes,p,(x,y)) or q["id"] in taken or not (x0+3<=x<=x1-3 and y0+3<=y<=y1-3):
                raise ValueError("Invalid or occupied shutter hole")
            taken.add(q["id"])
        obstacles.append(box)
    return dict(valid=True, manufacturing_released=False,scope="Nominal XY clearance with full shutter height reserved",
                selectionSha256=fingerprint(plan),fingerprints=plan["fingerprints"],kits=expected,shutters=slots)


def apply_selection(graph, selection_file, output, board, pitch, height_policy, mounting_holes):
    from . import output_directory, run_layer2_pipeline
    import os
    plan = json.loads(Path(selection_file).read_bytes())
    hardware = validate_plan(graph,plan,pitch)
    dest = Path(output).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise ValueError("Selection output must be an empty directory to avoid mixing verification receipts")
    output_directory(dest)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp)
        result = run_layer2_pipeline(graph,folder,board,plan["layoutTargets"]["pitchMm"],height_policy,
                                    hardware=hardware,counter_count=mounting_holes,selection=plan)
        receipt = audit(plan,folder)
        if fingerprints(graph)!=plan["fingerprints"]:
            raise ValueError("Selection inputs changed while routing")
        save(folder/"reviewed-selection.json",plan)
        save(folder/"selection-verification.json",receipt)
        for item in sorted(folder.iterdir(),key=lambda f:f.name=="selection-verification.json"):
            os.replace(item,dest/item.name)
        return result
