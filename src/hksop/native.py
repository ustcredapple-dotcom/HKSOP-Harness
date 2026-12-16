"""Cross-check the same reference layout with Core's independent planar tracer."""

from collections import defaultdict
from math import atan2, degrees
from pathlib import Path
from types import SimpleNamespace

from optical_graph import OpticalGraph
from optical_layout.bridge_refactored import finish_native, save, verify_project
from optical_layout.hksop_runtime import using_library


def run_native(project, root, dest):
    # Keep original selection and poses. Reference datums have *no* supplier identity.
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    data = OpticalGraph.from_dict(project["graph"]).to_dict(True)
    beams = defaultdict(list)
    for b in data["trace"]["beams"]:
        beams[b["link_id"]].append(b)
    model = dict(
        nodes={n["id"]: {**n, "kit": None} for n in data["nodes"]},
        beams=beams,
        stages=dict(boardAxisHeightMm=data["default_plane_height_mm"], nodes={}),
        edges=[dict(id=l["id"], a=l["u"].split(".")[0]) for l in data["links"]],
    )
    ledger = dict(
        board=dict(project["board"], edgeOffsetMm=project["board"]["pitchMm"] / 2, mountingHoles=[]),
        nodes={},
        spatialAssemblies={},
        wishes=[],
    )
    state = SimpleNamespace(poses={}, paths={})
    mirrored = {}
    for path in project["paths"]:
        state.paths[path["id"]] = {"ids": path["nodes"]}
        for j, key in enumerate(path["nodes"][1:-1], 1):
            a, b, c = path["points"][j - 1 : j + 2]
            mirrored[key] = 1 if (b[0] - a[0]) * (c[1] - b[1]) > (b[1] - a[1]) * (c[0] - b[0]) else -1
    for part in project["parts"]:
        key = part["id"]
        if part["type"] == "Shutter":
            continue
        x, y, z = part["center"]
        w, h, _ = part["size"]
        head = round(degrees(atan2(part["axis"][1], part["axis"][0])) / 90) % 4
        state.poses[key] = SimpleNamespace(
            kit=None,
            kind=part["type"],
            point=(x, y),
            head=head,
            hand=mirrored.get(key, 1),
            rotation=0,
            stage="",
        )
        ledger["nodes"][key] = dict(
            axisHeightMm=z,
            wishIds=["WISH-" + key],
            supportBoundsMm=[x - w / 2, y - h / 2, x + w / 2, y + h / 2],
            screws=[dict(xMm=i, yMm=j) for i, j in part["holes"]],
        )
    with using_library(root):
        result, coverage = verify_project(data, model, state, ledger, dest)
        if not result["valid"]:
            raise ValueError("Native optical/mechanical check failed: " + str(result["issues"][:4]))
        save(dest / "native-coverage.json", coverage)
        finish_native(dest)
    return result
