"""Opt-in, review-only hardware shortlist for a single laser feeding PBS taps."""
import math

from .lowering import MOTORIZED_WAVEPLATE, UVFC46, kit_for, mirror_kit, pbs_split_waveplate_ids, public_manual


TAP = "mt-cube-pbs-1inch-vertical-r1"
RETURN = "new-pbs-05"
STEER = "motor-1-45-flip-3dp-r1"
BLOCK = "lbtek-lbc1-h62p5-smallpost50-r1"
DUMP = "compact-beam-dump-bd1-r2"


def fiber_alternatives(*, role, wavelength_nm, height_mm, connector, diameter_mm, inventory=None):
    """R1 is a single-line, manually refocused FC/APC candidate, never an automatic substitution."""
    if (role not in ("fiber_source", "fiber_output") or wavelength_nm not in (369, 399)
            or height_mm != 62.5 or connector != "FC/APC" or type(diameter_mm) not in (int, float)
            or not 0 < diameter_mm < 4.8):
        return []
    if inventory is not None:
        kits, slim, _ = inventory
        row = slim.get(UVFC46, {})
        if (UVFC46 not in kits or row.get("placementAllowed") is not True
                or row.get("tier") != 2 or row.get("primitive") != "fiber_port"
                or row.get("parameters", {}).get("kind") != "collimator"
                or row.get("opticalAxisHeightMm") != height_mm or row.get("clearApertureMm") != 4.8):
            return []
    checks = ["refocus_for_each_wavelength", "verify_mode_field_and_beam_diameter",
              "verify_pm_axis_and_extinction", "verify_focus_tool_and_fiber_tail_clearance"]
    if role == "fiber_output":
        checks.append("reverse_coupling_efficiency_unmeasured")
    if inventory is None:
        checks.append("verify_catalog_availability")
    return [dict(kitId=UVFC46, model="ADFCA-4.6-APC", role=role, tier=2, reviewOnly=True,
                 catalogAvailable=True if inventory is not None else None, connector=connector,
                 clearApertureMm=4.8, wavelengthNm=wavelength_nm, opticalAxisHeightMm=height_mm,
                 physicalTrial=False, checks=checks)]


def fiber_port_alternatives(node, data, inventory=None):
    """Use the traced port, including local height changes and the propagated spot diameter."""
    kind = node.get("type")
    if kind not in ("FiberSource", "FiberCoupler"):
        return []
    source = kind == "FiberSource"
    end, state = ("from", "start") if source else ("to", "end")
    ports = [b[state] for b in data.get("trace", {}).get("beams", [])
             if b[end] == node["id"] + ".front"]
    if len(ports) != 1:
        return []
    beam = ports[0]
    params = node["params"]
    diameter = max(params.get("design_diameter_mm") or 0, beam["diameter_mm"])
    return fiber_alternatives(role="fiber_source" if source else "fiber_output",
                              wavelength_nm=beam["wavelength_nm"], height_mm=beam["height_mm"],
                              connector=params.get("connector"), diameter_mm=diameter, inventory=inventory)


def _coupling_folds(nodes, links):
    """Walk each coupler back through compensation plates, stopping at the first other optic."""
    peers = {link[a]: link[b] for link in links for a, b in (("u", "v"), ("v", "u"))}
    folds = {}
    for key, node in nodes.items():
        if node["type"] != "FiberCoupler":
            continue
        port = key + ".front"
        visited = set()
        while port in peers and port not in visited:
            visited.add(port)
            other, pin = peers[port].split(".")
            part = nodes[other]
            if part["type"] == "SpatialFold":
                p = part["params"]
                if p["pitch_deg"] != 0 or abs(p["yaw_deg"]) != 90 or p["aperture_inch"] != 1:
                    break
                folds[other] = key
            elif part["type"] not in ("DualWaveplate", "HalfWaveplate", "QuarterWaveplate"):
                break
            port = other + (".a" if pin == "b" else ".b")
    return folds


def laser_plan(graph, inventory, *, pitch=25, max_cw_mw=None):
    """Recompute the trace. Inventory is the result of lowering.catalog().

    Pitch and the conservative CW ceiling are project inputs. A kit is a
    mechanical candidate, never evidence that an installed optic is suitable.
    """
    data = graph.to_dict(include_trace=True)
    if not data["trace"]["valid"]:
        raise ValueError("Laser selection requires a valid optical trace")
    nodes = {n["id"]: n for n in data["nodes"]}
    sources = [n for n in nodes.values() if n["type"] in ("LaserSource", "FiberSource")]
    if (len(sources) != 1
            or not any(n["type"] == "PBS" for n in nodes.values())):
        raise ValueError("Use the laser plan for one laser or fiber source with PBS taps")
    source = sources[0]["params"]
    fiber = sources[0]["type"] == "FiberSource"
    steer = mirror_kit(True) if public_manual() else STEER
    wavelength = source["wavelength_nm"]
    if pitch not in (12.5, 25):
        raise ValueError("Unsupported M6 pitch")
    if max_cw_mw is not None and (not math.isfinite(max_cw_mw) or max_cw_mw <= 0
                                 or max_cw_mw < source["power_mw"]):
        raise ValueError("CW ceiling must be finite, positive and cover the source power")

    kits, slim, full = inventory
    splitters = pbs_split_waveplate_ids(data)
    folds = _coupling_folds(nodes, data["links"])
    returning = {link[end].split(".")[0] for link in data["links"]
                 if link["bidirectional"] for end in ("u", "v")}
    items, review, shutters = {}, [], []
    for link in data["links"]:
        for port, peer in ((link["u"], link["v"]), (link["v"], link["u"])):
            node, pin = port.split(".")
            if (nodes[node]["type"] == "PBS" and node not in returning and pin == "p2"
                    and nodes[peer.split(".")[0]]["type"] != "BeamDump"):
                shutters.append({"after": port, "before": peer, "link": link["id"]})

    if fiber:
        # Count the transmitted final output too. Earlier transmitted ports continue the bus.
        peers = {link[a]: link[b] for link in data["links"] for a,b in (("u","v"),("v","u"))}
        for link in data["links"]:
            for port, peer in ((link["u"],link["v"]),(link["v"],link["u"])):
                if not port.endswith(".p3") or nodes[port.split(".")[0]]["type"] != "PBS":
                    continue
                downstream = peer
                seen = set()
                while downstream and downstream not in seen:
                    seen.add(downstream)
                    n, pin = downstream.split(".")
                    if nodes[n]["type"] == "FiberCoupler":
                        shutters.append({"after": port,"before": peer,"link": link["id"]})
                        break
                    if not nodes[n]["type"].endswith("Waveplate") or pin != "a":
                        break
                    downstream = peers.get(n+".b")

    def consider(key, role, kit, count=1):
        record = slim.get(kit)
        available = kit in kits and record and record.get("placementAllowed") is True
        items[key] = dict(role=role, count=count, candidateKitId=kit,
                          kitId=kit if available else None, tier=record.get("tier") if record else None)
        if not available:
            review.append(dict(node=key, reason="kit_unavailable" if kit else "model_required"))
        elif record.get("opticalAxisHeightMm") not in (None, data["default_plane_height_mm"]):
            items[key]["kitId"] = None
            review.append(dict(node=key, reason="check_axis_height"))

    for key, node in nodes.items():
        kind, p = node["type"], node["params"]
        size = p.get("aperture_inch")
        if kind == "PBS":
            back = key in returning
            kit = {1: kit_for(node) if fiber else TAP, 0.5: RETURN}.get(size)
            consider(key, "return_pbs" if back else "split_pbs", kit)
            if size != (0.5 if back else 1):
                review.append(dict(node=key, reason="review_nonstandard_pbs_size"))
            if fiber:
                review.append(dict(node=key, reason="verify_pbs_coating_at_design_wavelength"))
            if kit == TAP and not 420 <= wavelength <= 680:
                items[key]["kitId"] = None
                review.append(dict(node=key, reason="replace_PBS641_out_of_band"))
            if kit == RETURN and wavelength != 532:
                items[key]["kitId"] = None
                review.append(dict(node=key, reason="replace_reference_PBS22_532"))
        elif kind == "BeamDump":
            if p["monitor_pd"]:
                consider(key, "monitor", kit_for(node))
            elif max_cw_mw is not None and max_cw_mw <= 500 and 400 <= wavelength <= 2000:
                consider(key, "blade_head", BLOCK)
                if pitch == 25:
                    # The stock pin and bolt are 12.5 mm apart. Only the head can be reused.
                    items[key]["kitId"] = None
                    review.append(dict(node=key, reason="WISH-LBC1-25MM-BASE"))
            else:
                consider(key, "absorber", DUMP)
                if not 400 <= wavelength <= 2000:
                    review.append(dict(node=key, reason="LBC1_out_of_band"))
                if max_cw_mw is None:
                    review.append(dict(node=key, reason="unknown_power_or_pulsed"))
            review.append(dict(node=key, reason="verify_wavelength_and_worst_case_load"))
        elif kind == "RetroMirror":
            kit = {"manual": "adjustable-1-90", "motorized": "motor-1-90-flip-3dp-r1"}.get(p["actuation"])
            consider(key, "cat_eye_mirror", kit if size == 1 else None)
        elif key in folds:
            consider(key, "steering", STEER)
            review.append(dict(node=key, reason="confirm_fold_actuation_and_clearance"))
        elif kind == "FiberCoupler":
            consider(key, "fiber_output", kit_for(node))
            if key in folds.values() and p["steering_mirrors"]:
                review.append(dict(node=key, reason="check_explicit_and_implicit_mirror_count"))
            if p["steering_mirrors"]:
                consider(key + ".steering", "steering", steer, p["steering_mirrors"])
            review.append(dict(node=key, reason="check_pm_axis_focus_travel_and_tail"))
        elif kind == "HalfWaveplate" and key in splitters and (p["actuation"] == "motorized" or (p["actuation"] is None and not public_manual())):
            spot = node["computed"].get("max_spot_diameter_mm")
            plate = slim.get(MOTORIZED_WAVEPLATE, {})
            aperture = min(8, plate.get("planningApertureMm") or 8, plate.get("clearApertureMm") or 8)
            if spot is None or 1.5 * spot > aperture:
                review.append(dict(node=key, reason="check_clear_aperture_and_margin",
                                   apertureMm=aperture, spotMm=spot))
            if spot is None or spot >= aperture:
                consider(key, "ratio", None)
            else:
                consider(key, "ratio", MOTORIZED_WAVEPLATE)
        elif kind == "AOM":
            # RF, coating, aperture, polarization and beam displacement need a specific model.
            consider(key, "double_pass" if key in returning else "single_pass", None)
            review.append(dict(node=key, reason="verify_both_zero_orders" if key in returning
                               else "verify_zero_order", blockedInGraph=p["zero_order_blocked"]))
        elif kind == "HeightShift":
            heights = (p["in_height_mm"], p["out_height_mm"])
            shifts = {}
            for kit, row in slim.items():
                if row["primitive"] != "height_shift" or kit not in kits or not row.get("placementAllowed"):
                    continue
                spec = row["parameters"]
                if spec["mode"] == p["mode"]:
                    shifts.setdefault((spec["inputHeightMm"], spec["outputHeightMm"]), kit)
            consider(key, kind, shifts.get(heights, shifts.get(heights[::-1])))
            if heights not in shifts and heights[::-1] in shifts:
                review.append(dict(node=key, reason="check_reversed_height_shift_ports"))
        elif kind == "Isolator":
            consider(key, kind, {780: "new-isolator", 532: "isolator-i532v3-enclosure-r3"}.get(wavelength))
            review.append(dict(node=key, reason="verify_isolator_model_and_rating"))
        else:
            consider(key, kind, kit_for(node))

        alternatives = fiber_port_alternatives(node, data, inventory)
        if alternatives:
            # Preserve the primary kit and its review list, including any blocking issue.
            items[key]["alternatives"] = alternatives

    return dict(format="hksop-laser-aom-plan-v1", graph=data["name"], catalogVersion=full["version"],
                wavelengthNm=wavelength, maxCwMw=max_cw_mw, manufacturing_released=False,
                mechanicalCandidates=items, review=review, opticalDiagnostics=data["trace"]["diagnostics"],
                layoutTargets=dict(pitchMm=pitch, edgeOffsetMm=12.5, extraHolesAllowed=False,
                                   coverMarginMm=25, shutterMm=[50, 55, 95], freeM6PerShutter=4,
                                   shutterLinks=shutters))
