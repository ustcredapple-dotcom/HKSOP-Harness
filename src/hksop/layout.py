"""Constraint-driven placement of planar optical trees. All lengths are in mm."""

from collections import defaultdict
from copy import deepcopy
from math import ceil, dist, isclose

from optical_graph import OpticalGraph


def point(start, axis, amount):
    return tuple(round(x + v * amount, 7) for x, v in zip(start, axis, strict=True))


def segment_hits(a, b, center, size, radius):
    # Clip the finite segment against a box inflated by the beam radius.
    lo, hi = 0.0, 1.0
    for x, y, c, s in zip(a, b, center, size, strict=True):
        half = s / 2 + radius
        if abs(y - x) < 1e-9:
            if abs(x - c) > half:
                return False
            continue
        t0, t1 = sorted(((c - half - x) / (y - x), (c + half - x) / (y - x)))
        lo, hi = max(lo, t0), min(hi, t1)
        if lo > hi:
            return False
    return True


def direction(edge, beams, axes):
    for ray in beams:
        sign = 1 if ray["from"] == edge["u"] else -1
        k = ray["start"]["k"]
        if max(abs(k[0]), abs(k[1])) < 1 - 1e-7:
            raise ValueError("Use native spatial layout for non-planar or oblique rays")
        return tuple(round(sign * x) for x in k)
    # A nominally dark dump still has a physical port.
    key, pin = edge["u"].split(".")
    x, y, z = axes[key]
    if pin == "p2":
        return -y, x, z
    if pin == "p4":
        return y, -x, z
    return x, y, z


def validate(parts, paths, board, margin):
    occupied = set()
    for index, part in enumerate(parts):
        for value, dim, limit in zip(part["center"][:2], part["size"][:2], board, strict=True):
            if min(value, limit - value) < dim / 2 + margin - 1e-6:
                raise ValueError("Board margin: " + part["id"])
        if part["center"][2] < part["size"][2] / 2:
            raise ValueError("Below the board: " + part["id"])
        for pos in part["holes"]:
            if tuple(pos) in occupied:
                raise ValueError("Duplicate mounting hole: " + part["id"])
            occupied.add(tuple(pos))
        for other in parts[:index]:
            if all(
                abs(x - y) < (u + v) / 2 + 1
                for x, y, u, v in zip(
                    part["center"][:2],
                    other["center"][:2],
                    part["size"][:2],
                    other["size"][:2],
                    strict=True,
                )
            ):
                raise ValueError("Footprint clash: " + part["id"] + " / " + other["id"])
        for path in paths:
            if part["id"] == path["reserve"]:
                continue
            for i, (a, b) in enumerate(zip(path["points"], path["points"][1:])):
                if part["id"] in path["nodes"][i : i + 2]:
                    continue
                if segment_hits(a, b, part["center"], part["size"], path["radiusMm"]):
                    raise ValueError("Beam obstruction: " + part["id"] + " / " + path["id"])


def solve(graph, data, selection, pitch, board, spacing, hand):
    # The solver never reads fixture names, pre-solved coordinates or global catalogs.
    table = selection["mechanicalCandidates"]
    layers = selection["shutters"]
    fixed = {key for span in data["spans"] for key in span["link_ids"]}
    rays = defaultdict(list)
    for ray in data["trace"]["beams"]:
        rays[ray["link_id"]].append(ray)
    roots = [n for n, r in table.items() if r["type"] in {"LaserSource", "FiberSource"}]
    if len(roots) != 1:
        raise ValueError("Use trace or native routing for multiple sources")
    root = roots[0]
    z = graph.default_plane_height_mm
    if table[root]["params"].get("height_mm", z) != z:
        raise ValueError("The reference assembly requires a single optical height")
    positions = {root: (0, 0, z)}
    axes = {root: (1, 0, 0)}
    paths = []
    placed = deepcopy(graph.to_dict())
    clean = {e["id"]: e for e in placed["links"]}
    pending = list(data["links"])
    while pending:
        edge = next((e for e in pending if e["u"].split(".")[0] in positions), None)
        if edge is None:
            raise ValueError("Expect a connected tree directed from one source")
        pending.remove(edge)
        u, v = [edge[k].split(".")[0] for k in ("u", "v")]
        if v in positions:
            raise ValueError("Use the native solver for merging paths")
        if table[v]["type"] in {"HeightShift", "VerticalFold", "SpatialFold"}:
            raise ValueError("Spatial folds require the native solver")
        key = edge["id"]
        step = direction(edge, rays[key], axes)
        axes[v] = step
        start = positions[u]
        reserve = layers.get(key)
        steering = table[v]["params"].get("steering_mirrors", 0)
        faces = (table[u]["thicknessMm"] + table[v]["thicknessMm"]) / 2
        length = edge["resolved_air_mm"]
        if edge["exact_mm"] is None and key not in fixed:
            desired = (
                spacing
                if step[0]
                and edge["u"].endswith(("p3", ".b"))
                and table[v]["type"] in ("PBS", "HalfWaveplate")
                else 50
            )
            if reserve:
                desired = 125
            if steering:
                desired = 200
            length = (
                max(
                    ceil((edge["min_mm"] + faces) / pitch) * pitch,
                    min(desired, int((edge["max_mm"] + faces) / pitch) * pitch),
                )
                - faces
            )
            if length > edge["max_mm"] + 1e-6:
                raise ValueError("No grid length within bounds: " + key)
            clean[key].update(min_mm=length, max_mm=length)
        air = length
        length += faces
        if abs(round(length / pitch) * pitch - length) > 1e-6:
            raise ValueError("Off-grid span requires an adapter: " + key)
        nodes = [u]
        if steering:
            if steering != 2 or not edge["can_fold"] or length < 150:
                raise ValueError("Two steering mirrors need a foldable run ≥150 mm")
            normal = (-step[1] * hand, step[0] * hand, 0)
            first = point(start, step, 50)
            second = point(first, normal, length - 100)
            for i, (pos, axis) in enumerate(((first, step), (second, normal)), 1):
                name = f"M_steer_{v}_{i}"
                positions[name] = pos
                axes[name] = axis
                nodes.append(name)
            start = second
        positions[v] = point(start, step, 50 if steering else length)
        nodes.append(v)
        if reserve:
            if length < 100:
                raise ValueError("Shutter space missing at " + key)
            positions[reserve] = point(positions[u], step, length / 2)
            axes[reserve] = step
        spans = [positions[n] for n in nodes]
        if not isclose(sum(map(dist, spans, spans[1:])), length, abs_tol=1e-6):
            raise ValueError("Routed distance mismatch: " + key)
        paths.append(
            dict(
                id=key,
                nodes=nodes,
                reserve=reserve,
                airMm=air,
                faceOffsetMm=faces,
                bidirectional=edge["bidirectional"],
            )
        )
    rebuilt = OpticalGraph.from_dict(placed)
    actual = rebuilt.to_dict(True)
    if not actual["trace"]["valid"]:
        raise ValueError(
            str([r["code"] for r in actual["trace"]["diagnostics"] if r["level"] == "ERROR"])
        )
    pitch2 = pitch / 2
    margin = selection["layoutTargets"]["coverMarginMm"]

    def grid(x):
        return ceil(x / pitch) * pitch

    # Nominal mechanical datums lie on a half-pitch offset lattice.
    origin = [
        grid(max(margin + table[k]["size"][i] / 2 - pos[i] for k, pos in positions.items()) - pitch2)
        + pitch2
        for i in (0, 1)
    ] + [0]
    positions = {k: point(p, origin, 1) for k, p in positions.items()}
    needed = [
        grid(max(pos[i] + table[k]["size"][i] / 2 + margin for k, pos in positions.items()))
        for i in (0, 1)
    ]
    if board and any(a > b for a, b in zip(needed, board)):
        raise ValueError(f"Needs at least {needed[0]:g} × {needed[1]:g} mm for this route")
    width, height = board or needed
    if any(abs(x / pitch - round(x / pitch)) > 1e-8 for x in (width, height)):
        raise ValueError("Board dimensions must be a multiple of the pitch")
    parts = []
    for key, row in table.items():
        x, y, _ = positions[key]
        if row["type"] == "Shutter":
            ix, iy = [round((v - pitch2) / pitch - 0.5) for v in (x, y)]
            holes = [
                (pitch2 + (ix + i) * pitch, pitch2 + (iy + j) * pitch)
                for i in range(2)
                for j in range(2)
            ]
        else:
            holes = [(x, y)]
        if any(
            abs((v - pitch2) / pitch - round((v - pitch2) / pitch)) > 1e-6 for xy in holes for v in xy
        ):
            raise ValueError("Unregistered off-grid foot: " + key)
        parts.append(dict(id=key, center=positions[key], axis=axes[key], holes=holes, **row))
    actual_beams = defaultdict(list)
    for ray in actual["trace"]["beams"]:
        actual_beams[ray["link_id"]].append(ray)
    for path in paths:
        group = actual_beams[path["id"]]
        if abs(actual["trace"]["links"][path["id"]]["resolved_air_mm"] - path["airMm"]) > 1e-5:
            raise ValueError("Optical replay moved a locked span")
        path.update(
            points=[positions[n] for n in path["nodes"]],
            radiusMm=max(
                (r[t]["diameter_mm"] * 0.75 + 0.1 for r in group for t in ("start", "end")), default=0.5
            ),
            power_mw=max((r["start"]["power_mw"] for r in group), default=0),
            wavelength_nm=table[root]["params"]["wavelength_nm"],
        )
    validate(parts, paths, (width, height), margin)
    return dict(
        format="hksop-reference-v1",
        name=graph.name,
        parts=parts,
        paths=paths,
        board=dict(widthMm=width, heightMm=height, pitchMm=pitch, thicknessMm=12.5),
        manufacturing_released=False,
    ), actual
