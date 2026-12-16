"""Ideal laser splitter with independent double-pass, single-pass and direct PM arms."""

from collections import Counter
from math import isfinite

from optical_graph import (
    AOM,
    PBS,
    BeamDump,
    DualWaveplate,
    FiberCoupler,
    HalfWaveplate,
    HeightShift,
    Isolator,
    LaserSource,
    Lens,
    OpticalGraph,
    QuarterWaveplate,
    RetroMirror,
)


def laser_split(
    *,
    wavelength_nm=556,
    power_mw=100,
    diameter_mm=0.8,
    source_height_mm=100,
    plane_height_mm=62.5,
    branches=(("SP", -80, 1), ("DIR", 0, 1), ("DP", 80, 1)),
    input_dump_fraction=0.1,
    trunk_weight=1,
    f_mm=100,
    active_aperture_mm=2,
    dump_min_mm=25,
):
    """Each arm specifies (kind, signed one-pass shift in MHz, relative power).

    The source and mount heights, RF drives and power split are design inputs.
    Power is lossless here. Size dumps against worst-case power separately.
    """
    branches = tuple(branches)
    if not branches or not 0 <= input_dump_fraction < 1:
        raise ValueError("Need at least one arm and 0 <= input_dump_fraction < 1")
    if not isfinite(trunk_weight) or trunk_weight < 0:
        raise ValueError("Invalid trunk dump weight")
    for kind, shift, weight in branches:
        if kind not in ("DP", "SP", "DIR") or not isfinite(shift) or (kind == "DIR") != (shift == 0):
            raise ValueError("DP/SP need nonzero signed shifts and DIR needs zero")
        if not isfinite(weight) or weight <= 0:
            raise ValueError("Each arm needs a positive relative power")
        if kind == "DP" and (not isfinite(f_mm) or f_mm <= 0):
            raise ValueError("Cat-eye focal length must be positive")

    g = OpticalGraph("laser-aom-split", default_plane_height_mm=plane_height_mm)

    def connect(name, component, upstream, pin="a", *, low=35, high=100, fold=False):
        g.add(name, component)
        g.link(upstream, name + "." + pin, min_mm=low, max_mm=high, can_fold=fold)

    g.add(
        "LASER", LaserSource(wavelength_nm, diameter_mm, height_mm=source_height_mm, power_mw=power_mw)
    )
    source = "LASER.front"
    if source_height_mm != plane_height_mm:
        connect("HEIGHT", HeightShift(source_height_mm, plane_height_mm), source)
        source = "HEIGHT.b"
    connect("ISO", Isolator(wavelength_nm), source)
    connect("PBS0_QH", DualWaveplate(split_reflect_ratio=input_dump_fraction), "ISO.b", fold=True)
    # The adjustable QH output can carry both P and S. Keep this link straight.
    connect("PBS0", PBS(1), "PBS0_QH.b", "p1")
    connect("POWER_DUMP", BeamDump(), "PBS0.p2", "front", low=dump_min_mm)

    trunk = "PBS0.p3"
    counts = Counter()
    for i, (kind, shift, weight) in enumerate(branches, 1):
        counts[kind] += 1
        arm, tap = f"{kind}{counts[kind]}", f"PBS{i}A"
        remaining = trunk_weight + sum(row[2] for row in branches[i - 1 :])
        hwp = HalfWaveplate(8 / 25.4, actuation="motorized", split_reflect_ratio=weight / remaining)
        connect(tap + "_HWP", hwp, trunk)
        connect(tap, PBS(1), tap + "_HWP.b", "p1")
        trunk, output = tap + ".p3", tap + ".p2"

        if kind != "DIR":
            connect(arm + "_COMP", DualWaveplate(target_pol="P"), output, low=75, high=150)
            output = arm + "_COMP.b"
            if kind == "DP":
                ret = f"PBS{i}B"
                connect(ret, PBS(0.5), output, "p1")
                connect(arm + "_DUMP", BeamDump(), ret + ".p2", "front")
                output = ret + ".p3"
            modulator = AOM(
                abs(shift),
                order=1 if shift > 0 else -1,
                active_aperture_mm=active_aperture_mm,
                zero_order_blocked=True,
            )
            connect(arm + "_AOM", modulator, output)
            output = arm + "_AOM.b"
            if kind == "DP":
                lens, qwp, end = arm + "_LENS", arm + "_QWP", arm + "_RETRO"
                g.add(lens, Lens(f_mm))
                g.link(output, lens + ".a", exact_mm=f_mm, tol_mm=0.5)
                connect(
                    qwp,
                    QuarterWaveplate(0.5, double_pass_flip=True),
                    lens + ".b",
                    low=0.4 * f_mm,
                    high=0.6 * f_mm,
                )
                connect(
                    end,
                    RetroMirror(1, actuation="manual"),
                    qwp + ".b",
                    "front",
                    low=0.4 * f_mm,
                    high=0.6 * f_mm,
                )
                g.span(lens + ".b", end + ".front", exact_mm=f_mm, tol_mm=0.5)
                output = ret + ".p4"

        connect(
            arm + "_OUT_QH",
            DualWaveplate(target_pol="P"),
            output,
            low=75 if kind == "DIR" else 35,
            high=150,
        )
        connect(
            arm + "_FC",
            FiberCoupler(
                mode="SM_PM",
                connector="FC/APC",
                required_pol="P",
                design_diameter_mm=diameter_mm,
                steering_mirrors=2,
            ),
            arm + "_OUT_QH.b",
            "front",
            low=160,
            high=320,
            fold=True,
        )
    connect("TRUNK_DUMP", BeamDump(), trunk, "front", low=dump_min_mm)
    return g


def build_graph():
    return laser_split()
