"""Check declared goals against the *realized* trace and routed board."""

from math import dist, isclose

from optical_graph.schema import number

from .brief import fields

SCALARS = {
    "min_power_mw": "power_mw",
    "max_power_mw": "power_mw",
    "freq_shift_mhz": "freq_shift_mhz",
    "wavelength_nm": "wavelength_nm",
    "min_overlap": "mode_overlap",
    "min_coupled_power_mw": "coupled_power_mw",
    "max_abs_defocus_mm": "defocus_mm",
}
VECTORS = {"position_mm": "center", "direction": "axis"}


def evaluate(project, trace, goals):
    parts = {part["id"]: part for part in project["parts"]}
    checks = []

    def record(name, ok, actual, expected):
        checks.append(dict(name=name, passed=bool(ok), actual=actual, expected=expected))

    record("trace", trace["valid"], trace["valid"], True)
    for name, target in goals.items():
        fields(target, set(SCALARS) | set(VECTORS) | {"pol", "position_tolerance_mm"}, name)
        if not target or ("position_tolerance_mm" in target and "position_mm" not in target):
            raise ValueError("Incomplete goal for " + name)
        if name not in trace["terminals"]:
            raise ValueError("Unknown terminal in goals: " + name)
        result = trace["terminals"][name]
        for key, expected in target.items():
            if key == "position_tolerance_mm":
                continue
            if key == "pol":
                actual = result.get("pol")
                passed = isinstance(expected, str) and actual == expected
            elif key in VECTORS:
                actual = parts[name][VECTORS[key]]
                if not isinstance(expected, list) or len(expected) != 3:
                    raise ValueError("Expected a three-dimensional " + key)
                for v in expected:
                    number(v, key)
                tol = target.get("position_tolerance_mm", 1e-6) if key == "position_mm" else 1e-6
                number(tol, "tolerance", minimum=0)
                passed = dist(expected, actual) <= tol
            else:
                number(expected, key, minimum=None if key == "freq_shift_mhz" else 0)
                actual = result.get(SCALARS[key])
                if key == "max_abs_defocus_mm" and actual is not None:
                    actual = abs(actual)
                passed = actual is not None and (
                    actual + 1e-8 >= expected
                    if key.startswith("min_")
                    else actual - 1e-8 <= expected
                    if key.startswith("max_")
                    else isclose(actual, expected, abs_tol=1e-7)
                )
            record(name + "." + key, passed, actual, expected)
    incoming = {}
    by_link = {path["id"]: path for path in project["paths"]}
    for ray in trace["beams"]:
        incoming.setdefault(ray["to"].split(".")[0], []).append(ray["end"])
        origin = ray["from"].split(".")[0]
        if parts[origin]["type"] in ("LaserSource", "FiberSource"):
            incoming.setdefault(origin, []).append(ray["start"])
        path = by_link[ray["link_id"]]
        for auxiliary in [*path["nodes"][1:-1], path["reserve"]]:
            if auxiliary:
                incoming.setdefault(auxiliary, []).append(
                    max((ray["start"], ray["end"]), key=lambda b: b["diameter_mm"])
                )
    for name, part in parts.items():
        hits = incoming.get(name, [])
        if not hits:
            if (
                part["bandNm"] is not None
                or part["ratingMw"] is not None
                or part["apertureMm"] is not None
            ):
                record(name + ".no_incident_beam", False, None, "check worst-case illumination")
            continue
        if part["apertureMm"] is not None:
            diameter = max(h["diameter_mm"] for h in hits)
            record(
                name + ".aperture_mm",
                part["apertureMm"] >= 1.5 * diameter + 0.2,
                part["apertureMm"],
                1.5 * diameter + 0.2,
            )
        if part["bandNm"] is not None:
            lo, hi = part["bandNm"]
            for hit in hits:
                nm = hit["wavelength_nm"]
                record(name + ".wavelength_nm", lo <= nm <= hi, nm, [lo, hi])
        if part["ratingMw"] is not None:
            power = sum(h["power_mw"] for h in hits)
            record(name + ".nominal_power_mw", power <= part["ratingMw"], power, part["ratingMw"])
    for path in project["paths"]:
        length = sum(map(dist, path["points"], path["points"][1:]))
        length -= path["faceOffsetMm"]
        record(path["id"] + ".air_mm", abs(length - path["airMm"]) < 1e-6, length, path["airMm"])
    return dict(
        valid=all(c["passed"] for c in checks),
        checks=checks,
        manufacturing_released=False,
        assumptions=[
            "Reference envelopes and ideal interaction planes. Mounts and interface datums require verification.",
            "Shutters are reserved volumes. Confirm all secondary beams and fiber tails before release.",
            "Terminal power is incident power unless coupled_power_mw is explicitly supplied.",
        ]
        + sorted({a for r in trace.get("model_assumptions", []) for a in r["assumptions"]}),
    )
