"""Run the passive rule from intent through a freshly compiled point."""
from copy import deepcopy
import json
from math import dist
from pathlib import Path
import unittest

from architecture.api import perform
from architecture.database import Design
from architecture.pipeline import core, compile_case, evaluate
from architecture.synthesis import propose


def example(**overrides):
    path = Path(__file__).resolve().parents[1] / "examples" / "requirements-399.json"
    spec = core.loads(path.read_text(encoding="utf-8"))
    spec["requirements"].update(overrides)
    return spec


def rule(port, cmp, value, **kwargs):
    return dict(use="target", lhs=port+".power", cmp=cmp, rhs=value, **kwargs)


class SynthesisTests(unittest.TestCase):
    def test_example_geometry_rank_polarization_and_balance(self):
        spec = example()
        before = deepcopy(spec)
        r = perform("propose", spec)
        self.assertEqual(spec, before)
        self.assertEqual((r["state"], r["nominal"], r["rank"]), ("unknown", "pass", 3))
        self.assertFalse(r["manufacturing_released"])
        self.assertFalse(r["unresolved"])
        self.assertEqual([t["rank"] for t in r["trials"]], [2, 2, 3, 3])
        self.assertEqual([t["state"] for t in r["trials"]], ["fail", "fail", "pass", "pass"])
        self.assertAlmostEqual(dist(*(p["center_mm"] for p in r["outputs"][-2:])), 100)
        self.assertTrue(all(p["direction"] == [1, 0] for p in r["outputs"]))
        for k, deg in {"H1":17.6321948414, "H2":22.5, "G1H":31.7174744115,
                       "G2H":31.7174744115, "G3H":13.2825255885}.items():
            self.assertAlmostEqual(r["angles_deg"][k], deg)
        b = r["power_balance"]
        self.assertAlmostEqual(b["output_total_mw"], 80)
        self.assertAlmostEqual(sum(b["dump_mw"].values()), 20)
        self.assertAlmostEqual(b["minimum_common_eta"], 0.6)
        self.assertAlmostEqual(b["residual_mw"], 0)
        # Replay the actual saved graph, including the branch polarization signs.
        db = Design.from_dict(json.loads(json.dumps(r["design"], allow_nan=False)))
        point = evaluate(compile_case(db.document, ["bench@1"]))
        self.assertTrue(all(c["satisfied"] for c in point["comparisons"]))
        for port in "ABC":
            self.assertAlmostEqual(point["outputs"][port]["power"], 80/3)
            self.assertAlmostEqual(r["output_mw"][port], 80/3)
            self.assertAlmostEqual(r["min_required_eta"][port], .75)
        for field, sign in (("P1R",-1), ("P2R",-1), ("TURNOut",1)):
            self.assertAlmostEqual(point["vectors"]["F__"+field]["s1"], sign*100/3)
        parts = db.view("parts")
        self.assertTrue(all(p["brand"] == "LBTEK" and p["source"] for p in parts))
        self.assertEqual({p["sku"] for p in parts if p["kind"] == "pbs"}, {"PBS24-399"})
        self.assertEqual({p["sku"] for p in parts if p["kind"] == "dump"}, {"LBT1"})

    def test_launch_and_delivery_efficiency(self):
        r = propose(example(input_efficiency=.9, coupling_efficiency=.8, steering=False))
        b = r["power_balance"]
        self.assertAlmostEqual(b["launched_mw"], 90)
        self.assertAlmostEqual(b["input_loss_mw"], 10)
        self.assertAlmostEqual(b["output_total_mw"], 66)
        self.assertAlmostEqual(sum(b["dump_mw"].values()), 7.5)
        self.assertAlmostEqual(sum(b["coupling_loss_mw"].values()), 16.5)
        self.assertAlmostEqual(b["residual_mw"], 0)
        self.assertAlmostEqual(r["min_required_eta"]["B"], 20/27.5)

    def test_power_shortage_and_saturation(self):
        r = propose(example(input_efficiency=.7, coupling_efficiency=.8))
        self.assertEqual((r["state"], r["reason"]), ("fail", "passive_power_bound"))
        self.assertEqual((r["required_mw"], r["available_mw"]), (60, 56))
        # Full transfer saturates the output gates, so local independent control is lost.
        r = propose(example(coupling_efficiency=.6, steering=False))
        self.assertEqual(r["state"], "unknown")
        self.assertNotIn("design", r)

    def test_reversed_bounds_tolerance_and_assertions(self):
        spec = example(steering=False)
        doc = spec["document"]
        doc["constraints"] = [dict(use="accept", lhs=34, cmp="<=", rhs="A.power", tol=2),
                              rule("B", ">=", 34, tol=2), rule("C", ">=", 34, tol=2)]
        r = propose(spec)
        self.assertEqual(r["nominal"], "pass")
        self.assertAlmostEqual(r["power_balance"]["minimum_common_eta"], .96)
        doc["vectors"]["B"]["v"] = {"power": 40}
        self.assertEqual(propose(spec)["required_mw"], 104)
        doc["constraints"].append(rule("B", "<=", 37))
        self.assertEqual(propose(spec)["reason"], "contradictory_power_bounds")

    def test_upper_bounds_may_require_dumps_and_dark_ports(self):
        spec = example(steering=False, independent_power=False)
        spec["document"]["constraints"] = [rule(k,"<=",20) for k in "ABC"]
        r = propose(spec)
        self.assertTrue(all(v <= 20 for v in r["output_mw"].values()))
        self.assertGreaterEqual(sum(r["power_balance"]["dump_mw"].values()), 40)
        spec["document"]["constraints"] = [rule(k,"<=",0) for k in "BC"]
        r = propose(spec)
        self.assertEqual(r["output_mw"], {"A":100, "B":0, "C":0})
        self.assertIsNone(r["min_required_eta"]["C"])

    def test_local_rank_does_not_override_other_constraints(self):
        spec = example(steering=False)
        doc = spec["document"]
        del doc["vectors"]["C"]
        doc["maps"]["F"]["out"] = ["A", "B"]
        doc["constraints"] = [dict(use="window", lhs="A.power", cmp="==", rhs="B.power")]
        result = propose(spec)
        self.assertEqual(result["trials"][-1]["rank"], 2)
        self.assertNotIn("nominal", result)
        spec["document"]["constraints"][-1] = dict(
            use="accept", lhs=["+", "A.power", "B.power"], cmp="<=", rhs=39)
        self.assertNotIn("nominal", propose(spec))

    def test_nonsymmetric_intent_and_rotated_steering(self):
        spec = example(steering=True, direction=[0, -1], board_mm=[350, 450])
        doc = spec["document"]
        doc["maps"]["Fan"] = doc["maps"].pop("F")
        doc["root"] = "Fan"
        doc["constraints"] = [rule(k, ">=", p) for k,p in zip("ABC", (5, 40, 15))]
        r = propose(spec)
        self.assertEqual([p["direction"] for p in r["outputs"]], [[0, -1]]*3)
        self.assertAlmostEqual(r["output_mw"]["B"], 40 + 20/3)
        self.assertAlmostEqual(r["output_mw"]["A"], 5 + 20/3)
        parts = r["design"]["views"]["parts"]["payload"]
        self.assertEqual([p["proxy"] for p in parts if p["kind"] == "mount"], ["MT-AM1S5"]*6)

    def test_undefined_observation_is_not_a_witness(self):
        spec = example(steering=False)
        spec["document"]["constraints"].append(
            dict(use="accept", lhs=["/", 1, 0], cmp=">=", rhs=0))
        result = propose(spec)
        self.assertNotIn("nominal", result)
        self.assertTrue(all(t["state"] == "unknown" for t in result["trials"]))

    def test_infeasible_geometry(self):
        r = propose(example(output_positions_mm=[[420, 100], [420, 200], [420, 310]]))
        self.assertNotIn("design", r)
        self.assertTrue(all("spacing" in str(t["issues"]) for t in r["trials"]))

    def test_unverified_parts_are_visible(self):
        spec = example(steering=False)
        src = spec["document"]["vectors"]["I"]["v"]
        src["power"] = 51_000
        self.assertEqual(propose(spec)["unresolved"], ["D1", "D2", "D3"])
        src.update({"lambda":1600, "power":100})
        self.assertIn("F2", propose(spec)["unresolved"])

    def test_bad_requirements_and_unknown_input(self):
        for key, value in (("steering", 1), ("coupling_efficiency", True), ("budget", 0),
                           ("input_efficiency", 1.01), ("direction", {}), ("direction", [True, 0]),
                           ("output_positions_mm", True), ("sizes", {"P9":[5, 3]}),
                           ("sizes", {"F1":[1, -2]}), ("board_mm", [50]), ("spacing_mm", None)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                propose(example(**{key:value}))
        for val in ({}, {"lambda":399, "power":None}, {"lambda":"*", "power":100}):
            spec = example()
            spec["document"]["vectors"]["I"]["v"] = val
            with self.assertRaises(core.Unknown):
                propose(spec)
        spec = example()
        spec["document"]["units"]["power"] = "W"
        with self.assertRaises(ValueError):
            propose(spec)
        spec["document"] = {}
        with self.assertRaises(ValueError):
            propose(spec)


if __name__ == "__main__":
    unittest.main()
