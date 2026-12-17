"""Conservative bridge to the executable OpticalGraph v1 simulator."""
from fractions import Fraction
import json

from language.hksop07 import period_core as core
from .migrate import GRAPH, migrate, restore

try:
    from src import optical_graph as og
except ModuleNotFoundError:  # installed package
    import optical_graph as og


def _number_tree(data):
    if isinstance(data, Fraction):
        return int(data) if data.denominator == 1 else float(data)
    if isinstance(data, dict):
        return {k: _number_tree(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_number_tree(v) for v in data]
    return data


def _canonical(obj):
    # Preserve exact decimals, ignore key order, keep ordered ports and all metadata.
    return json.dumps(json.loads(core.dumps(core.loads(core.dumps(obj)))), sort_keys=True)


def _replay(doc):
    raw = restore(doc)
    core.check(raw["format"] == GRAPH, "board layouts cannot supply an optical trace")
    core.check(_canonical(doc) == _canonical(migrate(raw)),
               "edited import: the archived source no longer represents this design")
    core.keys(raw, "format name nodes links default_plane_height_mm", "trace spans")
    for node in raw["nodes"]:
        core.keys(node, "id type params ports", "category computed")
    for link in raw["links"]:
        core.keys(link, "id u v", "exact_mm min_mm max_mm tol_mm note can_fold resolved_air_mm bidirectional")
        core.check(link.get("exact_mm") is not None or
                   (link.get("min_mm") is not None and link.get("max_mm") is not None),
                   "undeclared legacy distance on " + link["id"])
    for span in raw.get("spans", []):
        core.keys(span, "start end exact_mm", "note tol_mm link_ids internal_mm resolved_mm")
    return og.OpticalGraph.from_dict(_number_tree(raw))


_UNITS = {"lambda": "nm", "power": "mW", "s1": "mW", "s2": "mW", "s3": "mW",
          "height": "mm", "diameter": "mm", "m2": "1"}
_REQUIRED = {
    "LaserSource": "wavelength_nm diameter_mm height_mm power_mw pol m2",
    "Lens": "f_mm aperture_inch kind convex_toward transmission",
    "HalfWaveplate": "fast_axis_deg aperture_inch transmission thickness_mm retardance_error_deg",
    "QuarterWaveplate": "fast_axis_deg aperture_inch transmission thickness_mm retardance_error_deg",
    "PBS": "aperture_inch transmission thickness_mm extinction_db",
    "TargetPlane": "",
    "BeamDump": "monitor_pd",
}


def _input(values, units):
    core.check(units == _UNITS and values.keys() == units.keys(),
               "input requires explicit lambda, power, s1/s2/s3, height, diameter and m2 with units")
    for x in values.values():
        core.number(x)
    p = values["power"]
    core.check(p > 0 and values["s2"] == values["s3"] == 0 and abs(values["s1"]) == p,
               "input needs nonzero power and pure P or S polarization")
    return dict(wavelength_nm=values["lambda"], diameter_mm=values["diameter"],
                power_mw=p, height_mm=values["height"], m2=values["m2"],
                pol="P" if values["s1"] > 0 else "S")


def _fresh(doc, order):
    for field in ("constraints", "contract", "factors"):
        core.check(not doc.get(field), "untranslated " + field)
    root = doc["maps"][doc["root"]]
    core.check(len(root["in"]) <= 1, "multiple source boundaries are unsupported")
    for key, v in doc["vectors"].items():
        core.check(not any(k in v for k in ("frame", "anchor")) and not v.get("shared"),
                   "untranslated geometry or shared channel " + key)
        core.check(key in root["in"] or not v.get("v"), "output assertion " + key)
    # Each optical component consumes or produces half-edges. Every physical
    # link must have an explicit propagation map, including the last one.
    nodes, edges, producer, consumer = {}, [], {}, {}
    if root["in"]:
        key = root["in"][0]
        params = _input(doc["vectors"][key]["v"], doc.get("units", {}))
        nodes[key] = og.LaserSource(**_number_tree(params))
        producer[key] = key + ".front"
    else:
        core.check(not doc.get("units"), "untranslated field definitions")
    for key, m in doc["maps"].items():
        core.check("hardware" not in m, "untranslated hardware binding " + key)
    for key in order:
        m = doc["maps"][key]
        op, ins, outs = m["op"], m["in"], m["out"]
        params = _number_tree(m.get("params", {}))
        if op in ("Propagation", "bench_space"):
            core.check(len(ins) == len(outs) == 1, "space needs 1 input and 1 output")
            if op == "Propagation":
                core.keys(params, "length_mm")
                length = params["length_mm"]
            else:
                core.keys(params, "fields length")
                core.check(params["fields"] == ["lambda", "power", "s1", "s2", "s3"],
                           "unsupported bench_space components")
                length = params["length"]
            core.check(type(length) in (int, float) and length >= 0, "missing or invalid air length")
            edges.append((ins[0], outs[0], length))
            continue
        core.check(op in _REQUIRED, "unsupported operation " + op)
        for k in _REQUIRED[op].split():
            core.check(params.get(k) is not None, key + " needs explicit " + k)
        if op == "LaserSource":
            core.check(params["power_mw"] > 0 and params["pol"] in ("P", "S", "linear"),
                       "source needs nonzero power and defined linear polarization")
            pins, exits = [], ["front"]
        elif op in ("TargetPlane", "BeamDump"):
            core.check(not outs or len(outs) == 1 and outs[0] in root["out"],
                       "terminal output must be a boundary readout")
            pins, exits = ["front"], []
            outs = []
        elif op == "PBS":
            pins, exits = ["p1"], ["p3", "p2"]  # transmission, reflection
        else:
            pins, exits = ["a"], ["b"]
        core.check(len(pins) == len(ins) and len(exits) == len(outs), "wrong ports on " + key)
        nodes[key] = og.COMPONENTS[op](**params)
        producer.update((v, key + "." + p) for v, p in zip(outs, exits))
        consumer.update((v, key + "." + p) for v, p in zip(ins, pins))
    for v in root["out"]:
        if any(v == dst for _, dst, _ in edges):
            nodes[v] = og.TargetPlane(label=v)
            consumer[v] = v + ".front"
    core.check(edges and set(producer) == {a for a, _, _ in edges}
               and set(consumer) == {b for _, b, _ in edges},
               "every physical gap must be explicit; no implicit length or device order")
    sources = [n for n in nodes.values() if isinstance(n, og.LaserSource)]
    core.check(len(sources) == 1, "expected one explicit laser source")
    graph = og.OpticalGraph(doc["id"], sources[0].height_mm)
    for key, node in nodes.items():
        graph.add(key, node)
    for a, b, length in edges:
        graph.link(producer[a], consumer[b], exact_mm=length, tol_mm=0,
                   min_mm=length, max_mm=length, can_fold=False)
    return graph


def to_optical(doc):
    """Pass verifies translation and legacy trace only, never a hardware release."""
    try:
        d = core.loads(core.dumps(doc))
        order = core.validate(d)
        graph = _replay(d) if "migration" in d.get("meta", {}) else _fresh(d, order)
        output = graph.to_dict(include_trace=True)
        trace = output["trace"]
        issues = [v for v in trace["diagnostics"] if v["level"] != "INFO"]
        issues.extend(trace.get("model_assumptions", []))
        if not trace["valid"] or not trace["beams"]:
            return dict(state="unknown", graph=None, issues=issues + ["no valid propagated trace"])
        return dict(state="pass", graph=output, issues=issues)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError,
            RuntimeError) as exc:
        return dict(state="unknown", graph=None, issues=[str(exc)])
