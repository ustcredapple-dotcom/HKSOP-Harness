"""Exercise the actual legacy trace engine with generated and imported designs."""
import unittest
from architecture.backend import to_optical, og
from architecture.migrate import migrate
from language.hksop07 import period_core as core


def straight():
    return dict(format=core.FORMAT, mode="candidate", id="beam", root="Air",
                units={"lambda": "nm", "power": "mW", "s1": "mW", "s2": "mW", "s3": "mW",
                       "m2": "1", "diameter": "mm", "height": "mm"},
                vectors={"I": {"v": {"lambda": 532, "power": 10, "s1": 10, "s2": 0,
                                     "s3": 0, "m2": 1, "diameter": 1, "height": 62.5}}, "O": {}},
                maps={"Air": {"op": "Propagation", "in": ["I"], "out": ["O"],
                              "params": {"length_mm": 150}}})


def split():
    source = dict(wavelength_nm=532, diameter_mm=1, power_mw=2, height_mm=75, pol="P", m2=1)
    wave = dict(fast_axis_deg=22.5, aperture_inch=1, transmission=1,
                thickness_mm=0, retardance_error_deg=0)
    cube = dict(aperture_inch=1, transmission=1, extinction_db=40, thickness_mm=0)
    leaves = [
        ("S", "LaserSource", [], ["X"], source),
        ("A", "Propagation", ["X"], ["Y"], {"length_mm": 75}),
        ("H", "HalfWaveplate", ["Y"], ["Z"], wave),
        ("B", "bench_space", ["Z"], ["W"], {"length": 100, "fields": ["lambda","power","s1","s2","s3"]}),
        ("P", "PBS", ["W"], ["J", "K"], cube),
        ("C", "Propagation", ["J"], ["T"], {"length_mm": 120}),
        ("D", "Propagation", ["K"], ["R"], {"length_mm": 80}),
    ]
    maps = {k: {"op": op, "in": ins, "out": outs, "params": params} for k, op, ins, outs, params in leaves}
    maps["G"] = {"op": "group", "in": [], "out": ["T", "R"], "children": list(maps)}
    return dict(format=core.FORMAT, mode="candidate", id="split", root="G", maps=maps,
                vectors={v: {} for v in "XYZWJKTR"})


class OpticalBridge(unittest.TestCase):
    def test_new_single_gap_retraced(self):
        result = to_optical(straight())
        self.assertEqual(result["state"], "pass", result["issues"])
        graph = og.OpticalGraph.from_dict(result["graph"])
        self.assertEqual(graph.links[0].exact_mm, 150)
        self.assertEqual(graph.default_plane_height_mm, 62.5)
        self.assertAlmostEqual(og.trace_graph(graph)["terminals"]["O"]["power_mw"], 10)

    def test_split_and_return(self):
        result = to_optical(split())
        self.assertEqual(result["state"], "pass", result["issues"])
        graph = result["graph"]
        self.assertEqual(graph["links"][2]["u"], "P.p3")
        self.assertEqual(graph["links"][3]["u"], "P.p2")
        for k in "TR":
            self.assertAlmostEqual(graph["trace"]["terminals"][k]["power_mw"], 1)
        for original in (graph, core.loads(core.dumps(graph))):
            doc = migrate(original)
            again = to_optical(core.loads(core.dumps(doc)))
            self.assertEqual(again["state"], "pass", again["issues"])
            self.assertEqual(again["graph"]["links"], graph["links"])

    def test_stale_import_is_not_exported(self):
        graph = to_optical(straight())["graph"]
        graph["trace"]["terminals"]["O"]["power_mw"] = -5
        doc = migrate(graph)
        self.assertAlmostEqual(to_optical(doc)["graph"]["trace"]["terminals"]["O"]["power_mw"], 10)
        doc["maps"]["P0"]["params"]["length_mm"] = 250
        report = to_optical(doc)
        self.assertEqual(report["state"], "unknown")
        self.assertIsNone(report["graph"])
        self.assertIn("edited", report["issues"][0])

    def test_fail_closed(self):
        for change in (lambda d: d["vectors"]["I"]["v"].pop("diameter"),
                       lambda d: d["vectors"]["O"].update(frame="screen"),
                       lambda d: d["vectors"]["I"]["v"].update(s2=1),
                       lambda d: d["maps"]["Air"]["params"].update(length_mm=None),
                       lambda d: d["maps"]["Air"].update(hardware="unknown"),
                       lambda d: d.update(constraints=[dict(use="target", lhs="O.power", cmp=">=", rhs=1)]),
                       lambda d: d["maps"]["Air"].update(op="unknown")):
            doc = straight()
            change(doc)
            result = to_optical(doc)
            self.assertEqual(result["state"], "unknown")
            self.assertTrue(result["issues"])
            self.assertIsNone(result["graph"])
