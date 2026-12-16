"""Run python3 -B tests/physics_checks.py. No native catalog or network required."""

from dataclasses import replace
import json
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import optical_graph as og
from optical_graph.laser import build_graph
from optical_graph_fixtures import q6_balanced_heterodyne


def point(target, distance=0, **options):
    g = og.OpticalGraph("point")
    g.add("S", og.LaserSource(532, 1, **options))
    g.add("T", target)
    g.link("S.front", "T.front", exact_mm=distance)
    return g


def codes(trace):
    return {d["code"] for d in trace["diagnostics"] if d["level"] == "ERROR"}


class Targets(unittest.TestCase):
    def test_waist_radius_and_location(self):
        t = og.trace_graph(point(og.TargetPlane(target_waist_um=10), 100))
        self.assertFalse(t["valid"])
        self.assertEqual(codes(t), {"target_waist_mismatch", "target_defocus"})
        self.assertAlmostEqual(t["terminals"]["T"]["waist_radius_um"], 500)
        spec = og.TargetPlane(target_waist_um=500, waist_tolerance_um=0, max_abs_defocus_mm=0.1)
        self.assertTrue(og.trace_graph(point(spec, 0.1))["valid"])
        self.assertEqual(codes(og.trace_graph(point(spec, 0.11))), {"target_defocus"})
        self.assertEqual(
            codes(og.trace_graph(point(replace(spec, target_waist_um=490)))), {"target_waist_mismatch"}
        )

    def test_detector_bandwidth(self):
        g = q6_balanced_heterodyne()
        for bw in (1, 5, 50):
            g.nodes["N9"] = og.Photodiode(bandwidth_mhz=bw)
            t = og.trace_graph(g)
            self.assertAlmostEqual(t["terminals"]["N9"]["beat_freq_mhz"], 5)
            self.assertEqual(codes(t), {"pd_bandwidth_exceeded"} if bw < 5 else set())

    def test_mode_overlap(self):
        spec = og.FiberCoupler(mode_waist_um=500, min_overlap=0.9, allow_uncompensated_pm=True)
        zr = math.pi * 500**2 / 532
        for options, length, expected in [
            ({}, 0, 1.0),
            ({"mode_waist_um": 250}, 0, 0.64),
            ({"mode_defocus_mm": zr}, zr, 1.0),
            ({}, 2 * zr, 0.5),
            ({"mode_offset_um": 500}, 0, math.exp(-1)),
            ({"mode_tilt_mrad": 532 / (math.pi * 500)}, 0, math.exp(-1)),
        ]:
            t = og.trace_graph(point(replace(spec, **options), length))
            result = t["terminals"]["T"]
            self.assertAlmostEqual(result["mode_overlap"], expected)
            self.assertAlmostEqual(result["coupled_power_mw"], 10 * expected)
            self.assertEqual(codes(t), set() if expected > 0.9 else {"fiber_mode_mismatch"})
        t = og.trace_graph(point(spec, m2=1.2))
        self.assertIn("non_gaussian_overlap", codes(t))
        self.assertNotIn("mode_overlap", t["terminals"]["T"])

    def test_per(self):
        spec = og.FiberCoupler(min_per_db=19, allow_uncompensated_pm=True)
        for threshold in (19, 21):
            t = og.trace_graph(
                point(
                    replace(spec, min_per_db=threshold),
                    pol="linear",
                    pol_angle_deg=math.degrees(math.atan(0.1)),
                )
            )
            self.assertAlmostEqual(t["terminals"]["T"]["per_db"], 20)
            self.assertEqual(codes(t), set() if threshold < 20 else {"pm_per_mismatch"})

    def test_bad_parameters(self):
        for kind, kwargs in [
            (og.TargetPlane, dict(waist_tolerance_um=10)),
            (og.FiberCoupler, dict(min_overlap=0.99)),
            (og.FiberCoupler, dict(mode_waist_um=0)),
            (og.PBS, dict(thickness_mm=1)),
            (og.PBS, dict(extinction_db=-10)),
            (og.AOM, dict(rf_mhz=80, efficiency=1.01)),
            (og.AOM, dict(rf_mhz=80, acoustic_velocity_m_s=0)),
            (og.AOM, dict(rf_mhz=80, order=0, efficiency=0.7)),
            (og.HalfWaveplate, dict(fast_axis_deg=0, transmission=-1)),
        ]:
            with self.subTest(kind=kind.__name__, kwargs=kwargs), self.assertRaises(og.GraphError):
                kind(**kwargs)


class Propagation(unittest.TestCase):
    def test_pbs_plate_q_power_and_geometric_length(self):
        g = og.OpticalGraph("plate and cube")
        g.add("L", og.LaserSource(532, 1, power_mw=10))
        g.add(
            "H",
            og.HalfWaveplate(fast_axis_deg=0, transmission=0.8, thickness_mm=3, refractive_index=1.5),
        )
        g.add("P", og.PBS(extinction_db=20, transmission=0.9, thickness_mm=10, refractive_index=2))
        g.add("T", og.Camera())
        g.add("R", og.Camera())
        g.link("L.front", "H.a", exact_mm=20)
        g.link("H.b", "P.p1", exact_mm=10)
        g.link("P.p3", "T.front", exact_mm=30)
        g.link("P.p2", "R.front", exact_mm=30)
        g.span("L.front", "T.front", exact_mm=73)
        t = og.trace_graph(g)
        self.assertTrue(t["valid"], t["diagnostics"])
        self.assertEqual(t["spans"][0]["resolved_mm"], 73)
        a, b = (t["terminals"][key] for key in ("T", "R"))
        self.assertAlmostEqual(a["defocus_mm"], 67)
        self.assertAlmostEqual(b["defocus_mm"], 67)
        self.assertAlmostEqual(a["power_mw"] + b["power_mw"], 7.2)
        self.assertAlmostEqual(a["power_mw"] / b["power_mw"], 100)
        g.nodes["H"] = replace(g.nodes["H"], fast_axis_deg=45, retardance_error_deg=180)
        self.assertAlmostEqual(og.trace_graph(g)["terminals"]["T"]["power_mw"], 7.2 * 100 / 101)

    def test_aom_double_pass(self):
        g = build_graph()
        node = "DP1_AOM"
        ideal = og.trace_graph(g)
        records = ideal["nodes"][node]["passes"]
        self.assertIsNone(records[0]["zero_order_power_mw"])
        self.assertIsNone(records[0]["deflection_mrad"])
        self.assertIsNone(records[1]["zero_order_k"])
        self.assertIn(
            "unity_diffraction_efficiency",
            next(a for a in ideal["model_assumptions"] if a["node"] == node)["assumptions"],
        )
        g.nodes[node] = replace(
            g.nodes[node],
            efficiency=0.8,
            transmission=0.9,
            thickness_mm=6,
            refractive_index=2,
            acoustic_velocity_m_s=4200,
        )
        payload = json.loads(json.dumps(g.to_dict(True), allow_nan=False))
        t = og.trace_graph(payload)
        self.assertEqual(t, payload["trace"])
        self.assertTrue(t["valid"], t["diagnostics"])
        first, back = t["nodes"][node]["passes"]
        self.assertEqual((first["input_port"], back["input_port"]), ("a", "b"))
        self.assertAlmostEqual(first["q_exit_mm"][0] - records[0]["q_exit_mm"][0], 3)
        for p in (first, back):
            self.assertAlmostEqual(
                p["input_power_mw"],
                p["insertion_loss_mw"] + p["selected_power_mw"] + p["zero_order_power_mw"],
            )
            self.assertFalse(p["zero_order_path_verified"])
        self.assertAlmostEqual(first["zero_order_power_mw"], 22.5 * 0.9 * 0.2)
        self.assertAlmostEqual(back["zero_order_power_mw"], 22.5 * 0.9 * 0.8 * 0.9 * 0.2)
        self.assertAlmostEqual(back["zero_order_shift_mhz"], 80)
        self.assertAlmostEqual(t["terminals"]["DP1_FC"]["power_mw"], 22.5 * (0.9 * 0.8) ** 2)
        self.assertAlmostEqual(first["deflection_mrad"], 2e3 * math.asin(556e-9 * 80e6 / 8400))
        self.assertAlmostEqual(back["deflection_mrad"], -first["deflection_mrad"])
        for a, b in zip(first["selected_order_k"], back["zero_order_k"]):
            self.assertAlmostEqual(a, -b)
        for a, b in zip(first["zero_order_k"], back["selected_order_k"]):
            self.assertAlmostEqual(a, -b)

    def test_discrete_scan(self):
        g = build_graph()
        node = "SP1_AOM"
        g.nodes[node] = replace(g.nodes[node], acoustic_velocity_m_s=4200)
        before = g.to_dict()
        scan = og.scan_aom(g, node, [70, 90], efficiencies=[0.6, 0.9])
        self.assertEqual(before, g.to_dict())
        for step, eta in zip(scan, (0.6, 0.9)):
            self.assertEqual(step["terminals"]["SP1_FC"]["freq_shift_mhz"], -step["rf_mhz"])
            self.assertLess(step["nodes"][node]["passes"][0]["deflection_mrad"], 0)
            self.assertAlmostEqual(step["terminals"]["SP1_FC"]["power_mw"], 22.5 * eta)
        with self.assertRaises(og.GraphError):
            og.scan_aom(g, node, [75, 80], efficiencies=[0.8])
        g.nodes[node] = replace(g.nodes[node], acoustic_velocity_m_s=1)
        self.assertIn("aom_angle_unsupported", codes(og.trace_graph(g)))

    def test_isolator_band(self):
        g = build_graph()
        g.nodes["ISO"] = replace(g.nodes["ISO"], wavelength_nm=399)
        self.assertIn("isolator_wavelength_mismatch", codes(og.trace_graph(g)))


class Resonator(unittest.TestCase):
    def test_symmetric(self):
        kwargs = dict(
            length_mm=100,
            radius1_mm=200,
            radius2_mm=200,
            wavelength_nm=780,
            reflectivity1=0.99,
            reflectivity2=0.99,
        )
        r = og.two_mirror_cavity(**kwargs)
        self.assertAlmostEqual(r["waist_from_mirror1_mm"], 50)
        self.assertAlmostEqual(r["rayleigh_range_mm"], math.sqrt(50 * 150))
        self.assertAlmostEqual(r["fsr_mhz"], 1498.96229)
        self.assertAlmostEqual(r["buildup"], 100)
        self.assertAlmostEqual(r["transmission"], 1)
        half = og.two_mirror_cavity(**kwargs, detuning_mhz=r["linewidth_mhz"] / 2)
        self.assertAlmostEqual(half["transmission"], 0.5)
        self.assertAlmostEqual(half["reflection"] + half["transmission"], 1)
        with self.assertRaises(og.GraphError):
            og.two_mirror_cavity(**dict(kwargs, radius1_mm=50))
        plano = og.two_mirror_cavity(**dict(kwargs, radius1_mm=None))
        self.assertAlmostEqual(plano["waist_from_mirror1_mm"], 0)
        self.assertAlmostEqual(plano["rayleigh_range_mm"], 100)


if __name__ == "__main__":
    unittest.main()
