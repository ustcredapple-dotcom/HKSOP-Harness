"""Translate a laser delivery specification into bounded, testable alternatives."""

import re
from collections import Counter
from dataclasses import replace
from itertools import islice, product

from optical_graph import AOM, LaserSource
from optical_graph.laser import laser_split
from optical_graph.schema import number

DEFAULTS = dict(
    diameter_mm=1.2,
    m2=1.0,
    height_mm=62.5,
    pitch_mm=25,
    aperture_mm=4,
    rf_range_mhz=[40, 200],
    focal_lengths_mm=[100],
    input_dump_fraction=0.1,
    trunk_weight=1,
    efficiency=1.0,
    board_mm=None,
    goals={},
    hardware={},
)


def parse_request(text):
    """Deliberately small grammar. Never silently ignore any unmatched instruction."""
    match = re.fullmatch(
        r"\s*([\d.]+)\s*nm[,，\s]+([\d.]+)\s*mW[,，\s]+(.+)", text, re.I
    )
    if not match:
        raise ValueError(
            "Expected e.g. 399 nm 100 mW DP +160 MHz, SP -80 MHz, DIR 0 MHz"
        )
    branches = []
    for arm in re.split("[,，、]", match[3]):
        item = re.fullmatch(
            r"\s*(DP|SP|DIR|AUTO|单程|双程|直通|自动)\s*([+-]?[\d.]+)\s*MHz\s*",
            arm,
            re.I,
        )
        if not item:
            raise ValueError("Unparsed branch (use final output shift in MHz): " + arm)
        mode = item[1].upper()
        branches.append(
            dict(
                mode={"单程": "SP", "双程": "DP", "直通": "DIR", "自动": "AUTO"}.get(
                    mode, mode
                ),
                shift_mhz=float(item[2]),
            )
        )
    return dict(
        wavelength_nm=float(match[1]), power_mw=float(match[2]), branches=branches
    )


def fields(obj, allowed, path):
    if not isinstance(obj, dict):
        raise ValueError(f"{path} must be an object")
    extra = set(obj).difference(allowed)
    if extra:
        raise ValueError(f"Unknown {path} fields: {sorted(extra)}")


def normalize(raw):
    fields(raw, set(DEFAULTS) | {"wavelength_nm", "power_mw", "branches"}, "brief")
    spec = {**DEFAULTS, **raw}
    for k in (
        "wavelength_nm",
        "power_mw",
        "diameter_mm",
        "m2",
        "height_mm",
        "efficiency",
        "aperture_mm",
    ):
        number(spec.get(k), k, positive=True)
    if spec["efficiency"] > 1 or spec["m2"] < 1:
        raise ValueError("Need M² ≥ 1 and 0 < efficiency ≤ 1")
    if spec["pitch_mm"] not in (12.5, 25):
        raise ValueError("Pitch must be 12.5 or 25 mm")
    number(spec["input_dump_fraction"], "input_dump_fraction", minimum=0)
    number(spec["trunk_weight"], "trunk_weight", minimum=0)
    if spec["input_dump_fraction"] >= 1:
        raise ValueError("input_dump_fraction must be below 1")
    for key in ("rf_range_mhz", "board_mm", "focal_lengths_mm"):
        values = spec[key]
        if key == "board_mm" and values is None:
            continue
        if (
            not isinstance(values, list)
            or not 1 <= len(values) <= 8
            or (key != "focal_lengths_mm" and len(values) != 2)
        ):
            raise ValueError("Invalid range " + key)
        for v in values:
            number(v, key, positive=True)
    if spec["rf_range_mhz"][0] > spec["rf_range_mhz"][1]:
        raise ValueError("RF interval reversed")
    if (
        not isinstance(spec.get("branches"), list)
        or not 1 <= len(spec["branches"]) <= 12
    ):
        raise ValueError("Provide 1–12 output branches")
    for arm in spec["branches"]:
        fields(arm, {"mode", "shift_mhz", "weight", "min_power_mw"}, "branch")
        number(arm.get("shift_mhz"), "shift_mhz")
        number(arm.get("weight", 1), "weight", positive=True)
        number(arm.get("min_power_mw", 0), "min_power_mw", minimum=0)
    return spec


def choices(spec):
    low, high = spec["rf_range_mhz"]
    menu = []
    for row in spec["branches"]:
        shift = row["shift_mhz"]
        allowed = (
            ["DIR"]
            if shift == 0
            else [k for k, n in (("SP", 1), ("DP", 2)) if low <= abs(shift / n) <= high]
        )
        mode = row.get("mode", "AUTO")
        if mode != "AUTO":
            allowed = [m for m in allowed if m == mode]
        if not allowed:
            raise ValueError(
                f"No {mode} solution for {shift:g} MHz with {low:g}–{high:g} MHz drives"
            )
        menu.append(allowed)
    for modes, focal in islice(product(product(*menu), spec["focal_lengths_mm"]), 32):
        yield modes, focal


def synthesize(spec, modes, focal):
    counts = Counter()
    branches, targets = [], {}
    for arm, mode in zip(spec["branches"], modes, strict=True):
        counts[mode] += 1
        passes = {"DP": 2, "SP": 1, "DIR": 0}[mode]
        shift = arm["shift_mhz"]
        # Allocate more power before a lossy arm to meet a post-AOM weight.
        weight = arm.get("weight", 1) / spec["efficiency"] ** passes
        branches.append((mode, shift / max(1, passes), weight))
        targets[f"{mode}{counts[mode]}_FC"] = dict(
            freq_shift_mhz=shift,
            min_power_mw=arm.get("min_power_mw", 0),
            pol="P",
            wavelength_nm=spec["wavelength_nm"],
        )
    graph = laser_split(
        wavelength_nm=spec["wavelength_nm"],
        power_mw=spec["power_mw"],
        diameter_mm=spec["diameter_mm"],
        source_height_mm=spec["height_mm"],
        plane_height_mm=spec["height_mm"],
        branches=branches,
        input_dump_fraction=spec["input_dump_fraction"],
        trunk_weight=spec["trunk_weight"],
        f_mm=focal,
        active_aperture_mm=spec["aperture_mm"],
    )
    for key, component in graph.nodes.items():
        if isinstance(component, LaserSource):
            graph.nodes[key] = replace(component, m2=spec["m2"])
        if isinstance(component, AOM) and spec["efficiency"] != 1:
            graph.nodes[key] = replace(component, efficiency=spec["efficiency"])
    for key, extra in spec["goals"].items():
        extra = extra.copy()
        if "min_power_mw" in extra and key in targets:
            number(extra["min_power_mw"], "min_power_mw", minimum=0)
            targets[key]["min_power_mw"] = max(
                targets[key]["min_power_mw"], extra.pop("min_power_mw")
            )
        for name, value in extra.items():
            if name in targets.get(key, {}) and targets[key][name] != value:
                raise ValueError(f"Conflicting {key}.{name} requirement")
        targets.setdefault(key, {}).update(extra)
    return graph, targets
