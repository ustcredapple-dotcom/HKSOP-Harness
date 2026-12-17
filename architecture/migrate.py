"""Lossless imports of old optical graphs and board projects into 0.7 intent."""
from collections import defaultdict
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
import json

from language.hksop07 import period_core as core

GRAPH = "hksop-optical-graph-v1"
BOARD = "zzlab-optics-project"
_HINTS = {
    "SpatialFold": "mirror", "RetroMirror": "mirror", "HalfWaveplate": "hwp",
    "QuarterWaveplate": "qwp", "DualWaveplate": "dual", "PBS": "pbs",
    "AOM": "aom", "Lens": "lens", "SamplerPlate": "sampler",
    "Isolator": "isolator", "FiberCoupler": "coupler",
    "mirror": "mirror", "pbs": "pbs", "lens": "lens", "coupler": "coupler",
}


def _index(items):
    core.check(isinstance(items, list), "expected an array of records")
    table = {}
    for entry in items:
        core.check(isinstance(entry, dict), "invalid record")
        key = core.label(entry.get("id"))
        core.check(key not in table, "duplicate legacy ID " + key)
        table[key] = entry
    return table


def _trace(doc):
    devices = {}
    ports = {}
    for uid, node in _index(doc.get("nodes")).items():
        kind = core.label(node.get("type"))
        labels = node.get("ports", [])
        core.check(isinstance(labels, list), "expected port list")
        for port in labels:
            path = uid + "." + core.label(port)
            core.check(path not in ports, "ambiguous port " + path)
            ports[path] = uid
        devices[uid] = dict(kind=kind, ports=labels, params=node.get("params", {}))
    links = _index(doc.get("links"))
    evidence = defaultdict(list)
    trace = doc.get("trace") or {}
    for i, beam in enumerate(trace.get("beams", [])):
        key = beam["link_id"]
        core.check(key in links and {beam["from"], beam["to"]} ==
                   {links[key]["u"], links[key]["v"]}, "beam/link mismatch")
        evidence[key, beam["from"]].append(i)

    segments = []
    used = set()
    for key, edge in links.items():
        a, b = edge["u"], edge["v"]
        core.check(a in ports and b in ports and a != b, "unknown or repeated port")
        core.check(a not in used and b not in used, "multiple links on one physical port")
        used.update((a, b))
        stats = trace.get("links", {}).get(key, {})
        flag = edge.get("bidirectional", stats.get("bidirectional", False))
        core.check(type(flag) is bool, "invalid bidirectional flag")
        if evidence[key, b] and not evidence[key, a]:
            a, b = b, a
        both = flag or bool(evidence[key, a] and evidence[key, b])
        length = edge.get("resolved_air_mm")
        if length is None:
            length = stats.get("resolved_air_mm")
        if length is None:
            length = edge.get("exact_mm")
        core.check(length is None or (not isinstance(length, (bool, str)) and length >= 0),
                   "invalid air length")
        segments.append(dict(u=ports[a], v=ports[b], a=a, b=b, key=key, length=length,
                             paired=both, forward=evidence[key, a], back=evidence[key, b]))
    return devices, segments


def _board(doc):
    core.check(type(doc.get("version")) is int and doc["version"] == 1, "unknown board version")
    layout = doc["layout"]
    devices = {}
    for uid, item in _index(layout["instances"]).items():
        optics = item.get("optics") or {}
        devices[uid] = dict(kind=optics.get("elementType") or "Unbound", params=optics,
                            placement={k: v for k, v in item.items() if k != "optics"})
    # Explicit reciprocal planning edges can be unfolded as a candidate itinerary.
    # Never create an edge based on coordinates, orientation or a kit name.
    edges = {}
    for i, e in enumerate(layout.get("planningConnections", [])):
        a, b = e["from"], e["to"]
        core.check(a in devices and b in devices and a != b, "invalid planned endpoint")
        core.check((a, b) not in edges, "duplicate planning edge")
        edges[a, b] = i
    segments = []
    for (a, b), i in edges.items():
        j = edges.get((b, a))
        if j is not None and j < i:
            continue
        segments.append(dict(u=a, v=b, a=a, b=b, key=f"plan_{i}", length=None,
                             paired=j is not None, forward=[], back=[], reverse_key=f"plan_{j}"))
    return devices, segments


def _routes(segments):
    """Split each finite out-and-back arm at the actual turnaround device."""
    paired = {s["u"] for s in segments if s["paired"]}
    returns = defaultdict(list)
    for s in segments:
        returns[s["u"]].extend(s["back"])
    for s in segments:
        u, v = s["u"], s["v"]
        phase = "forward"
        if u in paired and not s["paired"]:
            # Trace beam records are ordered. If there is no observation (e.g.
            # a dark port) do not decide which pass feeds the port by its name.
            if s["forward"] and returns[u]:
                if min(s["forward"]) > max(returns[u]):
                    phase = "return"
                elif max(s["forward"]) > min(returns[u]):
                    phase = "unresolved"
            else:
                phase = "unresolved"
        yield (u, phase), (v, "forward"), s, False
        if s["paired"]:
            yield (v, "return" if v in paired else "forward"), (u, "return"), s, True


def _intent(info, segments):
    devices = info["devices"]
    graph = dict(format=core.FORMAT, id="Imported", mode="intent", root="SYS",
                 vectors={}, maps={}, factors={}, constraints=[], meta={"migration": info})
    vectors, maps = graph["vectors"], graph["maps"]
    routes = list(_routes(segments))
    order = TopologicalSorter()
    for src, dst, _, _ in routes:
        order.add(dst, src)
    try:
        visits = list(order.static_order())
    except CycleError:
        visits = []
        info["reason"] = "feedback_or_ambiguous_cycle"
    if not visits:
        info.setdefault("reason", "missing_connections")
        info["connectivity"] = "unknown"
        info["unconnected"] = list(devices)
        vectors["Record"] = {"anchor": "inventory"}
        maps["SYS"] = {"op": "UnresolvedLayout", "in": [], "out": ["Record"]}
        return graph

    root = {"op": "group", "in": [], "out": [], "children": []}
    maps["SYS"] = root
    actions = {}
    for i, (uid, phase) in enumerate(visits):
        device = devices[uid]
        name = "F" + str(i)
        kind = device["kind"]
        core.check(isinstance(device["params"], dict), "expected device parameters")
        # A legacy elementType may match a registered 0.7 solver operation by
        # accident. Planning entries cannot bind physics without an explicit model.
        op = kind if info["source_format"] == GRAPH else "Planned_" + kind
        core.check(op not in ("group", "expr") and "+" not in op, "reserved operation")
        maps[name] = {"op": op, "in": [], "out": [], "hardware": uid,
                      "params": deepcopy(device["params"])}
        actions[uid, phase] = maps[name]
        device["visits"][phase] = name
        root["children"].append(name)
        if phase == "unresolved":
            info["unresolved_routes"].append(name)

    for i, (src, dst, seg, back) in enumerate(routes):
        start, end, name = f"V{i}_out", f"V{i}_in", f"P{i}"
        a, b = (seg["b"], seg["a"]) if back else (seg["a"], seg["b"])
        vectors[start], vectors[end] = {"anchor": a}, {"anchor": b}
        actions[src]["out"].append(start)
        actions[dst]["in"].append(end)
        key = seg.get("reverse_key", seg["key"]) if back else seg["key"]
        params = {"link_id": key, "from": a, "to": b, "length_mm": seg["length"],
                  "direction": "reverse" if back else "forward"}
        maps[name] = {"op": "Propagation", "in": [start], "out": [end], "params": params}
        info["beam_indices"][name] = seg["back" if back else "forward"]
        root["children"].append(name)

    # Boundaries denote unknown initial states and readouts. An unresolved
    # physical port is explicitly left open, never fed from a fabricated source.
    for i, ((uid, phase), m) in enumerate(actions.items()):
        for side in ("in", "out"):
            if not m[side]:
                key = f"B{i}_{side}"
                vectors[key] = {"anchor": uid}
                root[side].append(key)
                m[side].append(key)
    info["unconnected"] = [k for k, v in devices.items() if not v["visits"]]
    return graph


def migrate(doc):
    """Return a validated, non-executable HKSOP/0.7 intent without changing doc."""
    core.check(isinstance(doc, dict), "expected legacy document")
    doc = deepcopy(doc)
    kind = doc.get("format")
    core.check(kind in (GRAPH, BOARD), "unsupported legacy format")
    try:
        devices, segments = _trace(doc) if kind == GRAPH else _board(doc)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("invalid legacy record: " + str(exc)) from exc
    for device in devices.values():
        core.label(device["kind"])
        hint = _HINTS.get(device["kind"])
        device.update(visits={}, bench_op="bench_" + hint if hint else None)
    # Store the original as JSON text so legacy keys are not interpreted as
    # HKSOP numeric literals, and so float inputs survive exact-rational reads.
    try:
        snapshot = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        encoding = "json"
    except TypeError:
        snapshot, encoding = core.dumps(doc), "hksop-rational"
    info = dict(source_format=kind, original_json=snapshot, encoding=encoding,
                devices=devices, beam_indices={}, unresolved_routes=[],
                connectivity="declared" if kind == GRAPH else "planning_only",
                geometry="unknown", physics="unknown", manufacturing_released=False)
    if kind == BOARD:
        info.update(board=doc["layout"].get("board"), subBoards=doc["layout"].get("subBoards", []),
                    catalogVersion=doc.get("catalogVersion"), catalogReferenced=doc.get("catalogReferenced", []))
    result = _intent(info, segments)
    core.validate(result)
    return result


def restore(doc):
    """Return the original legacy data, not an export of edits made after import."""
    core.check(doc.get("format") == core.FORMAT, "expected a 0.7 import")
    info = doc.get("meta", {}).get("migration", {})
    encoding = info.get("encoding")
    core.check(encoding in ("json", "hksop-rational") and isinstance(info.get("original_json"), str),
               "missing source snapshot")
    raw = (json.loads if encoding == "json" else core.loads)(info["original_json"])
    core.check(isinstance(raw, dict) and raw.get("format") in (BOARD, GRAPH) and
               raw["format"] == info.get("source_format"), "source format mismatch")
    return raw
