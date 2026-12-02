"""All-standard, 532 nm motorized splitter with both PBS ports terminated."""
from optical_graph import FiberCoupler, FiberSource, HalfWaveplate, OpticalGraph, PBS


def build_graph():
    graph = OpticalGraph("YXRA40 motorized 50:50 split")
    graph.add("Launch", FiberSource(532, 1.2, power_mw=1))
    graph.add("Ratio", HalfWaveplate(split_reflect_ratio=.5))
    graph.add("Split", PBS(1))
    for name, pol in (("Transmit", "P"), ("Reflect", "S")):
        graph.add(name, FiberCoupler(required_pol=pol, allow_uncompensated_pm=True,
                                     design_diameter_mm=1.2, steering_mirrors=0))
    graph.link("Launch.front", "Ratio.a", min_mm=45, max_mm=130)
    graph.link("Ratio.b", "Split.p1", min_mm=42, max_mm=140)
    graph.link("Split.p3", "Transmit.front", min_mm=80, max_mm=170)
    graph.link("Split.p2", "Reflect.front", min_mm=80, max_mm=170)
    return graph
