"""One dimensioned bill of materials for planning, display, CAD and checks."""

from math import isfinite

from optical_layout.laser_plan import fiber_port_alternatives, laser_plan

from .brief import fields

# Synthetic, deliberately simple mechanical envelopes, in mm. No vendor geometry.
SIZES = {
    "LaserSource": (40, 38, 36),
    "Isolator": (35, 35, 35),
    "AOM": (36, 36, 32),
    "FiberCoupler": (32, 32, 28),
    "FiberSource": (32, 32, 28),
    "Shutter": (50, 55, 95),
    "TargetPlane": (10, 10, 10),
    "PBS": (38, 38, 38),
    "Steer": (36, 36, 36),
}


def select(graph, data, hardware, pitch, inventory=None):
    """Keep reference footprints distinct from a compatible commercial kit."""
    rows = {n["id"]: n for n in data["nodes"]}
    plan = dict(
        review=[],
        mechanicalCandidates={},
        catalogVersion="reference-1",
        layoutTargets=dict(shutterLinks=[], coverMarginMm=25),
    )
    if sum(n["type"] in ("FiberSource", "LaserSource") for n in rows.values()) == 1 and {
        "LaserSource",
        "PBS",
    } <= {n["type"] for n in rows.values()}:
        plan = laser_plan(graph, inventory or ({}, {}, {"version": "reference-1"}), pitch=pitch)
    shutters = {}
    for item in plan["layoutTargets"]["shutterLinks"]:
        shutters[item["link"]] = "Reserve_" + item["link"]
    components = {key: row["type"] for key, row in rows.items()}
    for key, node in rows.items():
        if node["type"] == "FiberCoupler":
            for i in range(node["params"]["steering_mirrors"]):
                components[f"M_steer_{key}_{i + 1}"] = "Steer"
    components.update({name: "Shutter" for name in shutters.values()})
    if len(components) != len(rows) + len(shutters) + sum(
        n["params"].get("steering_mirrors", 0) for n in rows.values()
    ):
        raise ValueError("A generated steering or shutter ID was already in use")
    fields(hardware, components, "hardware IDs")
    planned = plan["mechanicalCandidates"]
    selected = {}
    for key, kind in components.items():
        override = hardware.get(key, {})
        fields(override, {"model", "size_mm", "aperture_mm", "band_nm", "rating_mw"}, key)
        lookup = key
        if kind == "Steer":
            lookup = key[len("M_steer_") :].rsplit("_", 1)[0] + ".steering"
        candidate = planned.get(lookup, {})
        params = rows.get(key, {}).get("params", {})
        thickness = params.get("thickness_mm", params.get("length_mm", 0))
        standard = SIZES.get(kind, (32, 32, 32))
        dimensions = override.get("size_mm", [max(thickness, a) for a in standard[:2]] + [standard[2]])
        if len(dimensions) != 3 or not all(positive(v) for v in dimensions):
            raise ValueError(key + " requires three positive dimensions")
        if thickness > min(dimensions[:2]):
            raise ValueError(key + " specified envelope is smaller than its optical thickness")
        model = override.get("model", "ref-" + kind)
        if (
            not isinstance(model, str)
            or not model.strip()
            or model.strip()[0] in "=+-@"
            or any(ord(c) < 32 for c in model)
        ):
            raise ValueError("Invalid model identifier for " + key)
        computed = rows.get(key, {}).get("computed", {})
        clear = override.get("aperture_mm", computed.get("clear_aperture_mm"))
        if clear is not None and not positive(clear):
            raise ValueError("Invalid aperture for " + key)
        band = override.get("band_nm")
        if band is not None and (len(band) != 2 or not all(map(positive, band)) or band[0] > band[1]):
            raise ValueError("Invalid wavelength band for " + key)
        rating = override.get("rating_mw")
        if rating is not None and not positive(rating):
            raise ValueError("Invalid power rating for " + key)
        selected[key] = dict(
            kitId=model,
            type=kind,
            count=1,
            size=list(dimensions),
            candidateKitId=candidate.get("candidateKitId"),
            catalogKitId=candidate.get("kitId"),
            thicknessMm=thickness,
            apertureMm=clear,
            bandNm=band,
            ratingMw=rating,
            params=params,
        )
    # Warnings from selection are retained, even if a user supplied a trial size.
    return dict(
        format="hksop-selection-v3",
        mechanicalCandidates=selected,
        catalogVersion=plan["catalogVersion"],
        review=plan["review"],
        layoutTargets=plan["layoutTargets"],
        shutters=shutters,
        manufacturing_released=False,
    )


def fiber_options(actual, inventory):
    """Use the routed trace and keep secondary choices separate from the selected BOM."""
    return {
        row["id"]: options
        for row in actual["nodes"]
        if (options := fiber_port_alternatives(row, actual, inventory))
    }


def positive(v):
    return type(v) in (int, float) and isfinite(v) and v > 0


def bom(parts):
    groups = {}
    for part in parts:
        key = (part["kitId"], part["type"], tuple(part["size"]), str(part["params"]))
        groups.setdefault(key, []).append(part["id"])
    return [
        dict(
            model=k[0],
            type=k[1],
            size_mm=list(k[2]),
            quantity=len(keys),
            sources=keys,
            parameters=next(r["params"] for r in parts if r["id"] == keys[0]),
        )
        for k, keys in groups.items()
    ]
