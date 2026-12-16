"""Scalar optical models. All lengths in mm unless a different unit is named."""

from __future__ import annotations

import math
from dataclasses import replace

from . import schema as s


def assumptions(graph):
    """Explicit missing inputs, distinct from topology errors and measured acceptance."""
    rows = []
    for node, c in graph.nodes.items():
        missing = []
        if hasattr(c, "transmission") and c.transmission is None:
            missing.append("unity_transmission")
        if isinstance(c, (s.AOM, s.PBS, s._Waveplate)) and c.thickness_mm == 0:
            missing.append("zero_thickness")
        if isinstance(c, s.PBS) and c.extinction_db is None:
            missing.append("ideal_extinction")
        if isinstance(c, s.AOM) and c.order:
            if c.efficiency is None:
                missing.append("unity_diffraction_efficiency")
            if c.acoustic_velocity_m_s is None:
                missing.append("unknown_deflection")
            missing.append("zero_order_path_unverified")
        if isinstance(c, s.FiberCoupler):
            missing.append(
                "mode_unspecified" if c.mode_waist_um is None else "gaussian_spatial_overlap_only"
            )
        if isinstance(c, s.Photodiode) and c.bandwidth_mhz is None:
            missing.append("bandwidth_unspecified")
        if missing:
            rows.append(dict(node=node, assumptions=missing))
    return rows


def target_check(comp, reading, error):
    """Compare *waist radius* and longitudinal position independently."""
    radius = reading["waist_diameter_mm"] * 500
    reading["waist_radius_um"] = radius
    limit = comp.max_abs_defocus_mm
    if comp.target_waist_um is not None:
        tolerance = comp.waist_tolerance_um
        if tolerance is None:
            tolerance = 0.05 * comp.target_waist_um
        if limit is None:
            # Use the requested radius, never a large erroneous propagated radius.
            zr = math.pi * comp.target_waist_um**2 / (reading["wavelength_nm"] * reading["m2"])
            limit = 0.1 * zr
        reading.update(waist_error_um=radius - comp.target_waist_um, waist_tolerance_um=tolerance)
        if abs(reading["waist_error_um"]) > tolerance + 1e-9:
            error(
                "target_waist_mismatch",
                f"Waist radius {radius:g} µm outside {comp.target_waist_um:g} ± {tolerance:g} µm.",
            )
    if limit is not None:
        reading["max_abs_defocus_mm"] = limit
        if abs(reading["defocus_mm"]) > limit + 1e-9:
            error("target_defocus", f"Axial defocus {reading['defocus_mm']:g} mm exceeds {limit:g} mm.")


def fiber_check(comp, reading, error):
    """Overlap of two normalized TEM00 fields at a common input plane."""
    if comp.min_per_db is not None:
        p, s_axis = (math.hypot(*v) ** 2 for v in reading["jones"])
        desired, stray = (p, s_axis) if comp.required_pol == "P" else (s_axis, p)
        passed = desired > 0 and stray <= desired * 10 ** (-comp.min_per_db / 10) * (1 + 1e-12)
        reading.update(
            per_passed=passed,
            per_db=(10 * (math.log10(desired) - math.log10(stray)) if desired and stray else None),
        )
        if not passed:
            error(
                "pm_per_mismatch",
                f"Polarization extinction below {comp.min_per_db:g} dB on {comp.required_pol}.",
            )
    elif comp.required_pol and reading["pol"] != comp.required_pol:
        error("pm_pol_mismatch", f"Expected {comp.required_pol}, received {reading['pol']}.")
    if comp.mode_waist_um is None:
        return
    if reading["m2"] != 1:
        error(
            "non_gaussian_overlap",
            "M² alone cannot determine the fiber mode overlap for a non-TEM00 beam.",
        )
        return
    z, zr = reading["q_mm"]
    mode_zr = math.pi * comp.mode_waist_um**2 / reading["wavelength_nm"]
    overlap = 4 * zr * mode_zr / ((z - comp.mode_defocus_mm) ** 2 + (zr + mode_zr) ** 2)
    if comp.mode_offset_um or comp.mode_tilt_mrad:
        # Gaussian integral along the misalignment axis. Offset and tilt describe
        # the receiver relative to the incident field in this plane.
        k = math.tau / (reading["wavelength_nm"] * 1e-6)
        a = 0.5j * k / complex(z, zr)
        b = (0.5j * k / complex(comp.mode_defocus_mm, mode_zr)).conjugate()
        d = comp.mode_offset_um * 1e-3
        phase_slope = k * comp.mode_tilt_mrad * 1e-3
        exponent = -b * d * d + (2 * b * d + 1j * phase_slope) ** 2 / (4 * (a + b))
        overlap *= math.exp(min(0.0, 2 * exponent.real))
    overlap = min(overlap, 1.0)
    reading.update(mode_overlap=overlap, coupled_power_mw=overlap * reading["power_mw"])
    if comp.min_overlap is not None and overlap + 1e-12 < comp.min_overlap:
        error("fiber_mode_mismatch", f"Spatial power overlap {overlap:g} below {comp.min_overlap:g}.")


def scan_aom(graph, node, frequencies_mhz, *, efficiencies=None):
    """Re-trace discrete RF settings. No interpolation of diffraction measurements."""
    from .simulator import trace_graph

    data = graph.to_dict() if isinstance(graph, s.OpticalGraph) else graph
    copy = s.OpticalGraph.from_dict(data)
    comp = copy.nodes.get(node)
    if not isinstance(comp, s.AOM):
        raise s.GraphError(f"{node} is not an AOM")
    frequencies = list(frequencies_mhz)
    values = list(efficiencies) if efficiencies is not None else [comp.efficiency] * len(frequencies)
    if not frequencies or len(frequencies) != len(values):
        raise s.GraphError("Need one efficiency per RF sample and at least one sample")
    results = []
    for rf, eta in zip(frequencies, values):
        s.number(rf, "rf_mhz", positive=True)
        if efficiencies is not None:
            s.number(eta, "efficiency")
        copy.nodes[node] = replace(comp, rf_mhz=rf, efficiency=eta)
        results.append(dict(rf_mhz=rf, **trace_graph(copy)))
    return results


def two_mirror_cavity(
    *, length_mm, radius1_mm, radius2_mm, wavelength_nm, reflectivity1, reflectivity2, detuning_mhz=0
):
    """Air-spaced, lossless, mode-matched two-mirror cavity. None denotes a plane mirror."""
    length = s.number(length_mm, "length_mm", positive=True)
    s.number(wavelength_nm, "wavelength_nm", positive=True)
    s.number(detuning_mhz, "detuning_mhz")
    for r in (reflectivity1, reflectivity2):
        if not 0 < s.number(r, "power reflectivity") < 1:
            raise s.GraphError("Mirror power reflectivity must be in (0, 1)")

    def g(radius):
        if radius is None:
            return 1.0
        if s.number(radius, "radius_mm") == 0:
            raise s.GraphError("Use None for a plane mirror")
        return 1 - length / radius

    g1, g2 = g(radius1_mm), g(radius2_mm)
    product = g1 * g2
    if g1 == g2 == 0:
        # Canonical symmetric mode in the degenerate confocal cavity.
        waist_z = zr = length / 2
    elif 0 < product < 1:
        denominator = g1 + g2 - 2 * product
        waist_z = length * g2 * (1 - g1) / denominator
        zr = length * math.sqrt(product * (1 - product)) / abs(denominator)
    else:
        raise s.GraphError("No unique stable Gaussian eigenmode for these radii", "unstable_cavity")

    fsr = 299792.458 / (2 * length)  # speed of light in mm/µs
    a = math.sqrt(reflectivity1 * reflectivity2)
    phase = math.tau * math.remainder(detuning_mhz, fsr) / fsr
    denominator = (1 - a) ** 2 + 4 * a * math.sin(phase / 2) ** 2
    buildup = (1 - reflectivity1) / denominator
    transmission = buildup * (1 - reflectivity2)
    halfmax = (1 - a) / (2 * math.sqrt(a))
    linewidth = 2 * fsr * math.asin(halfmax) / math.pi if halfmax <= 1 else None
    return dict(
        g1=g1,
        g2=g2,
        confocal=(g1 == g2 == 0),
        waist_from_mirror1_mm=waist_z,
        rayleigh_range_mm=zr,
        waist_radius_um=math.sqrt(wavelength_nm * zr / math.pi),
        fsr_mhz=fsr,
        linewidth_mhz=linewidth,
        finesse=fsr / linewidth if linewidth else None,
        buildup=buildup,
        transmission=transmission,
        reflection=(
            (math.sqrt(reflectivity1) - math.sqrt(reflectivity2)) ** 2 + 4 * a * math.sin(phase / 2) ** 2
        )
        / denominator,
    )
