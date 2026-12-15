"""Offline optical and standalone-plugin checks for the laser splitter example."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins/hksop-step1-optics/skills/optics-graph-design/scripts"
sys.path[:0] = [str(ROOT / "src"), str(SCRIPTS / "examples")]
from laser_aom import build_graph, laser_split
from optical_graph import AOM, DualWaveplate, PBS, trace_graph


class LaserSplitter(unittest.TestCase):
    def test_standalone_example(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)
            subprocess.run([sys.executable, "-B", str(SCRIPTS / "run_design.py"),
                            "--example", "laser-aom", "-o", temp], cwd=temp, check=True)
            self.assertEqual((dest / "graph.py").read_bytes(), (SCRIPTS / "examples/laser_aom.py").read_bytes())
            self.assertTrue((dest / "gallery.html").stat().st_size)
            ElementTree.parse(dest / "schematic.svg")
            data = json.loads((dest / "trace.json").read_bytes())
            self.assertEqual(data["trace"], trace_graph(data))

    def test_outputs(self):
        g = build_graph()
        t = trace_graph(g)
        self.assertTrue(t["valid"], t["diagnostics"])
        self.assertIn("pbs_reflection_per", {row["code"] for row in t["diagnostics"]})
        terminals = t["terminals"]
        self.assertAlmostEqual(sum(r["power_mw"] for r in terminals.values()), 100)
        self.assertAlmostEqual(terminals["POWER_DUMP"]["power_mw"], 10)
        self.assertAlmostEqual(terminals["TRUNK_DUMP"]["power_mw"], 22.5)
        self.assertEqual(terminals["DP1_DUMP"]["power_mw"], 0)
        for i, (arm, shift) in enumerate((("SP1", -80), ("DIR1", 0), ("DP1", 160)), 1):
            fc = g.nodes[arm + "_FC"]
            self.assertEqual((fc.mode, fc.connector, fc.steering_mirrors), ("SM_PM", "FC/APC", 2))
            self.assertIsInstance(g.nodes[arm + "_OUT_QH"], DualWaveplate)
            reading = terminals[arm + "_FC"]
            self.assertEqual((reading["freq_shift_mhz"], reading["pol"]), (shift, "P"))
            self.assertAlmostEqual(reading["power_mw"], 22.5)
            ratio = g.nodes[f"PBS{i}A_HWP"]
            self.assertAlmostEqual(ratio.aperture_inch * 25.4, 8)
            self.assertEqual(ratio.actuation, "motorized")
        self.assertEqual({key for key, c in g.nodes.items() if isinstance(c, AOM)}, {"DP1_AOM", "SP1_AOM"})
        self.assertTrue(g.nodes["DP1_AOM"].zero_order_blocked and g.nodes["SP1_AOM"].zero_order_blocked)
        self.assertNotIn("DIR1_COMP", g.nodes)

    def test_return_path(self):
        g = build_graph()
        for key in ("PBS3A", "PBS3B"):
            self.assertIsInstance(g.nodes[key], PBS)
        links = {(e.u, e.v): e for e in g.links}
        for pair in (("PBS3A.p2", "DP1_COMP.a"), ("DP1_COMP.b", "PBS3B.p1"),
                     ("PBS3B.p2", "DP1_DUMP.front"), ("PBS3B.p4", "DP1_OUT_QH.a")):
            self.assertIn(pair, links)
        front = links["DP1_AOM.b", "DP1_LENS.a"]
        back, = g.spans
        self.assertEqual((back.start, back.end), ("DP1_LENS.b", "DP1_RETRO.front"))
        for lock in (front, back):
            self.assertEqual((lock.exact_mm, lock.tol_mm), (g.nodes["DP1_LENS"].f_mm, 0.5))
        t = trace_graph(g)
        self.assertAlmostEqual(t["spans"][0]["resolved_mm"], 100)
        double = {e.u for e in g.links if t["links"][e.id]["bidirectional"]}
        self.assertEqual(double, {"PBS3B.p3", "DP1_AOM.b", "DP1_LENS.b", "DP1_QWP.b"})

    def test_reordered_unequal_arms(self):
        g = laser_split(wavelength_nm=780, source_height_mm=62.5, f_mm=75,
                        branches=(("SP", 105, 1), ("DP", -100, 3), ("DP", 50, 1)))
        self.assertNotIn("HEIGHT", g.nodes)
        t = trace_graph(g)
        self.assertTrue(t["valid"], t["diagnostics"])
        self.assertEqual([s["resolved_mm"] for s in t["spans"]], [75, 75])
        for name, shift, power in (("SP1", 105, 15), ("DP1", -200, 45), ("DP2", 100, 15)):
            out = t["terminals"][name + "_FC"]
            self.assertEqual(out["freq_shift_mhz"], shift)
            self.assertAlmostEqual(out["power_mw"], power)

    def test_bad_arm_or_distance(self):
        for branches in ((), (("DIR", 80, 1),), (("SP", 0, 1),), (("DP", 100, -1),)):
            with self.assertRaises(ValueError):
                laser_split(branches=branches)
        g = build_graph()
        g.spans[0] = replace(g.spans[0], exact_mm=130)
        self.assertIn("span_distance_error", {r["code"] for r in trace_graph(g)["diagnostics"]})


if __name__ == "__main__":
    unittest.main()
