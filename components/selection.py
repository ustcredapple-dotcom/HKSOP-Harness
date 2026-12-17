"""Screen routed Harness parts against the offline catalogue. No design mutations."""
from collections import defaultdict
from fractions import Fraction
from math import cos, radians, isclose, log10

from . import catalog, select

KINDS = {
    "AOM": "aom", "PBS": "pbs", "NPBS": "sampler", "HalfWaveplate": "hwp", "QuarterWaveplate": "qwp",
    "Lens": "lens", "SpatialFold": "mirror", "Steer": "mirror", "RetroMirror": "mirror", "Mirror": "mirror",
    "FiberCoupler": "coupler", "FiberSource": "coupler", "BeamDump": "dump",
    "Isolator": "isolator", "DualWaveplate": "pair",
}


def _plain(value):
    if isinstance(value, Fraction):
        return value.numerator if value.denominator == 1 else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    return value


def _exposure(data, project):
    """Follow both passes and retain routing-only components between endpoints."""
    paths = {p["id"]: p for p in project.get("paths", [])}
    wavelengths = defaultdict(set)
    readings = defaultdict(list)
    for path in paths.values():
        if path.get("wavelength_nm"):
            for part in path.get("nodes", []):
                wavelengths[part].add(path["wavelength_nm"])
    for ray in data.get("trace", {}).get("beams", []):
        readings[ray["to"].split(".")[0]].append(ray["end"])
        path = paths.get(ray["link_id"], {})
        for pid in path.get("nodes", [])[1:-1]:
            # The optical trace omits the fold itself. Bound spot diameter using
            # the endpoints of the homogeneous propagation segment.
            readings[pid].append(max((ray["start"], ray["end"]), key=lambda b: b["diameter_mm"]))
    return readings, wavelengths


def _conditions(part, params, hits, path_waves, source_waves):
    """Preserve the distinction between a nominal inch size and a clear aperture."""
    typ = part["type"]
    waves = {h["wavelength_nm"] for h in hits} or path_waves or source_waves
    if (not waves or typ == "FiberSource") and params.get("wavelength_nm"):
        waves = {params["wavelength_nm"]}
    diam = max((h["diameter_mm"] for h in hits), default=None)
    if typ == "FiberSource":
        diam = params.get("diameter_mm")
    nominal = round(25.4 * params["aperture_inch"], 9) if params.get("aperture_inch") else None
    # Legacy selection copies aperture_inch * 25.4 to apertureMm even for
    # cubes and lenses. Only a distinct override implies an extra CA constraint.
    aperture = part.get("apertureMm")
    hard = max(params.get("active_aperture_mm") or 0, params.get("clear_aperture_mm") or 0)
    if aperture and (not nominal or not isclose(nominal, aperture, abs_tol=1e-9)):
        hard = max(hard, aperture)
    if typ in ("HalfWaveplate", "QuarterWaveplate", "DualWaveplate") and nominal not in (12.7, 25.4):
        hard = max(hard, nominal or 0)
    power = sum(h["power_mw"] for h in hits) if hits else params.get("power_mw")
    aoi = params.get("aoi_deg", 45 if typ in ("Steer", "SpatialFold") else 0)
    needed = 1.5 * diam + 0.2 if diam else 0
    if KINDS.get(typ) == "mirror" and 0 <= aoi < 90:
        needed /= cos(radians(aoi))
    return {
        "wavelengths_nm": sorted(waves), "beam_diameter_mm": diam, "incident_power_mw": power,
        "nominal_size_mm": nominal, "specified_clear_mm": hard or None,
        "required_clear_mm": max(needed, hard) or None,
        "aoi_deg": aoi if KINDS.get(typ) == "mirror" else None,
        "focal_mm": params.get("f_mm"), "rf_mhz": params.get("rf_mhz"),
        "connector": params.get("connector"), "rating_mw": part.get("ratingMw"),
        "declared_band_nm": part.get("bandNm"), "actuation": params.get("actuation"),
    }


def _screen(kind, params, req, part, parts):
    waves = req["wavelengths_nm"]
    if not waves:
        return [], ["missing_wavelength"]
    limit = req["declared_band_nm"]
    if limit and any(not limit[0] <= wave <= limit[1] for wave in waves):
        return [], ["outside_declared_hardware_band"]
    pool = set(select(kind, waves[0]))
    for wave in waves[1:]:
        pool.intersection_update(select(kind, wave))
    if not pool:
        return [], ["no_catalogue_band_match"]
    failures = set()
    ok = []
    size = req["nominal_size_mm"]
    for sku in sorted(pool):
        c = parts[sku]
        reasons = set()
        # Explicit hardware choices cannot silently become different models.
        model = part.get("kitId", "")
        if model and not model.startswith("ref-") and model != sku:
            reasons.add("hardware_id_unmatched")
        if kind in {"lens", "mirror", "pbs", "sampler"}:
            outer = c.get("edge_mm", c.get("diameter_mm"))
            if size and not isclose(outer, size, abs_tol=1e-9):
                reasons.add("optic_size_mm")
            if req["required_clear_mm"] and outer < req["required_clear_mm"]:
                reasons.add("beam_exceeds_outer_size_mm")
        if kind == "sampler" and not isclose(c["reflect_ratio"], params.get("reflect_ratio", .5)):
            reasons.add("nominal_reflect_ratio")
        if kind == "mirror":
            if part.get("size") and part["size"][2] < c["diameter_mm"]:
                reasons.add("mirror_exceeds_reference_height")
            lo, hi = c["aoi_deg"]
            if not lo <= req["aoi_deg"] <= hi:
                reasons.add("aoi_deg")
        if kind in ("hwp", "qwp"):
            tube = {12.7: "SM05", 25.4: "SM1"}.get(size)
            if tube and tube != c["sleeve"]:
                reasons.add("sleeve_size")
        if kind == "aom" and req["rf_mhz"] != c["rf_mhz"]:
            reasons.add("rf_mhz")
        if kind == "lens":
            if req["focal_mm"] is None or not isclose(req["focal_mm"], c["focal_mm"], rel_tol=1e-12):
                reasons.add("focal_mm")
            if params.get("kind", "singlet") != "singlet" or params.get("convex_toward") == "both":
                reasons.add("lens_profile")
        if kind == "coupler" and req["connector"] and req["connector"] != c["connector"]:
            reasons.add("fiber_connector")
        if kind == "pbs":
            if params.get("extinction_db") and 10 * log10(c["extinction_gt"]) < params["extinction_db"]:
                reasons.add("extinction_db_unverified")
            if params.get("thickness_mm") and params["thickness_mm"] != c["edge_mm"]:
                reasons.add("cube_thickness_mm")
        if c.get("clear_mm") is not None:
            if (req["required_clear_mm"] or 0) > c["clear_mm"] + 1e-9:
                reasons.add("clear_aperture_mm")
        elif req["specified_clear_mm"]:
            reasons.add("specified_clear_unverified")
        required_mw = max(req["rating_mw"] or 0, req["incident_power_mw"] or 0)
        if "max_power_w" in c:
            if required_mw > 1000 * c["max_power_w"]:
                reasons.add("power_mw")
        elif req["rating_mw"]:
            reasons.add("specified_rating_unverified")
        if req["rating_mw"] and required_mw > req["rating_mw"]:
            reasons.add("declared_rating_exceeded")
        if kind == "dump" and params.get("monitor_pd"):
            reasons.add("monitor_not_in_dump")
        if reasons:
            failures.update(reasons)
        else:
            ok.append(sku)
    return ok, [] if ok else sorted(failures)


def suggest(data, project):
    """Return review candidates by routed ID. Missing entries remain unresolved."""
    parts = _plain(catalog())
    nodes = {node["id"]: node for node in data["nodes"]}
    sources = {n["params"]["wavelength_nm"] for n in nodes.values()
               if n["type"] in ("LaserSource", "FiberSource") and n["params"].get("wavelength_nm")}
    readings, waves = _exposure(data, project)
    items = {}
    for part in project["parts"]:
        pid, typ = part["id"], part["type"]
        kind = KINDS.get(typ)
        item = items[pid] = {"type": typ, "state": "unresolved", "skus": [], "reasons": []}
        if not kind:
            if typ in {"LaserSource", "TargetPlane", "Shutter"}:
                item.update(state="not_applicable", reasons=["source_target_or_reserved_space"])
            else:
                item["reasons"] = ["unsupported_optical_part"]
            continue
        params = {**nodes.get(pid, {}).get("params", {}), **part.get("params", {})}
        req = _conditions(part, params, readings[pid], waves[pid], sources)
        item["requirements"] = req
        groups = (["hwp", "qwp"] if params.get("order") == "HWP_QWP" else ["qwp", "hwp"]) if kind == "pair" else [kind]
        matches = {}
        for sub in groups:
            matches[sub], reasons = _screen(sub, params, req, part, parts)
            item["reasons"].extend(reasons)
        item["reasons"] = sorted(set(item["reasons"]))
        if all(matches.values()):
            item["state"] = "candidate"
            item["skus"] = [name for group in matches.values() for name in group]
            if kind == "pair":
                item["required_groups"] = matches
        review = ["mechanical_fit", "throughput"]
        if typ == "SpatialFold" and "aoi_deg" not in params:
            review.append("assumed_45_degree_incidence_check_3d_ray")
        if kind == "pbs" and not item["skus"] and len(req["wavelengths_nm"]) == 1:
            # Single-line coatings carry no implicit wavelength tolerance.
            wave = req["wavelengths_nm"][0]
            leads = [(abs(p["band_nm"][0]-wave), sku, p) for sku, p in parts.items()
                     if p["kind"] == "pbs" and p["band_nm"][0] == p["band_nm"][1]
                     and (not req["nominal_size_mm"] or req["nominal_size_mm"] == p["edge_mm"])]
            if leads:
                delta, sku, p = min(leads)
                if 0 < delta <= 1:
                    item["inquiry_only"] = dict(sku=sku, delta_nm=wave-p["band_nm"][0],
                        reason="confirm_actual_coating_band_with_manufacturer", source=p["source"])
        if any("clear_mm" not in parts[sku] for sku in item["skus"]):
            review.append("clear_aperture")
        if req["beam_diameter_mm"] is None:
            review.append("illumination")
        if req["actuation"] in ("motorized", "piezo"):
            review.append("actuator_travel_and_calibration")
        if kind == "lens":
            review.append("focal_dispersion_and_principal_planes")
        if kind == "coupler":
            review.append("fiber_mode_overlap_and_polarization")
        if kind == "aom":
            review.append("rf_bandwidth_and_order_efficiency")
        if kind == "dump":
            review.append("cw_only_and_power_density")
        item["verify"] = review
    selected = sorted({s for row in items.values() for s in row["skus"]})
    return _plain({
        "vendor": "LBTEK", "items": items, "unresolved": sorted(k for k, row in items.items()
                                                                if row["state"] == "unresolved"),
        "candidates": {s: parts[s] for s in selected},
        "scope": "Screening only. Check clear apertures, mounting, wavelength-specific performance and power limits.",
        "manufacturing_released": False,
    })
