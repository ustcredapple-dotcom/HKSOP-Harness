"""Integration checks for the public search API with two user-defined operations."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import unittest

from architecture.api import perform
from architecture.database import Design
from architecture.pipeline import compile_case, core, evaluate


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "novel-rewrite.json"
DRIVE, BIAS = "System__Pair__drive", "System__Pair__bias"


class RewriteTests(unittest.TestCase):
    def setUp(self):
        self.problem = core.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.doc = self.problem["document"]
        self.pair = self.problem["rules"]["UserPair"]

    def search(self, **fields):
        return perform("search", dict(self.problem, **fields))

    def test_rewrite_replay_and_common_noise(self):
        original = deepcopy(self.problem)
        result = self.search()
        self.assertEqual(self.problem, original)
        self.assertEqual(result["state"], "pass")
        self.assertFalse(result["manufacturing_released"])
        self.assertFalse(result["conditional"])
        self.assertFalse(result["budget_exhausted"])
        trace = result["tried"]
        self.assertEqual([t["state"] for t in trace], ["expand", "expand", "fail", "pass"])
        self.assertEqual(trace[2]["reason"], "nominal_infeasible")
        self.assertEqual(trace[3]["choices"], [["System", 0], ["System__Pair", 1]])
        self.assertEqual(trace[3]["witness"], {DRIVE: 4})

        design = Design.from_dict(result["selected"])
        self.assertEqual(design.rev, trace[3]["rev"])
        self.assertEqual([h["map_id"] for h in design.history], ["System", "System__Pair"])
        self.assertEqual(design.document["constraints"], self.doc["constraints"])
        analysis = design.view("analysis")
        self.assertEqual(analysis["method"], "exact_affine")
        self.assertEqual(analysis["controls"], [DRIVE])
        self.assertEqual(analysis["noise"], [BIAS])
        self.assertEqual(analysis["J"], [[2], [-2]])
        self.assertEqual(analysis["E"], [[2], [2]])
        self.assertEqual(analysis["rank"], 1)
        self.assertEqual(analysis["accept"][0]["state"], "fail")  # drive is still zero
        robust = analysis["robust"]
        self.assertEqual(robust["witness"], {DRIVE: 4})
        self.assertTrue(robust["recheck"]["nominal"])
        checks = robust["recheck"]["accept"]
        self.assertEqual([c["state"] for c in checks], ["pass", "pass"])
        self.assertEqual([c["lhs_minus_rhs"] for c in checks], [[0, 0], [-4, 4]])

        graph = compile_case(design.document, self.problem["models"])
        self.assertEqual(graph, core.loads(core.dumps(design.view("compiled"))))
        graph["factors"][DRIVE]["value"] = robust["witness"][DRIVE]
        for bias in (-1, 0, 1):
            graph["factors"][BIAS]["value"] = bias
            out = evaluate(graph)["outputs"]
            self.assertEqual([out[k]["da"] for k in ("A", "B")], [8 + 2*bias, -8 + 2*bias])
            self.assertEqual([out[k]["power"] for k in ("A", "B")], [5, 5])

    def test_budget_counts_expansion_and_terminal_nodes(self):
        for limit in (1, 2, 3, 4):
            with self.subTest(limit=limit):
                result = self.search(budget=limit)
                self.assertEqual(len(result["tried"]), limit)
                self.assertEqual(result["budget_exhausted"], limit < 4)
                self.assertEqual(result["state"], "unknown" if limit < 4 else "pass")
                self.assertEqual(result["selected"] is None, limit < 4)
        self.pair.reverse()
        early = self.search(budget=3)
        self.assertTrue(early["budget_exhausted"])
        self.assertEqual(early["state"], "pass")
        self.assertEqual(early["tried"][-1]["witness"], {DRIVE: 4})

    def test_invalid_budget_and_rules(self):
        for n in (False, True, 0, -1, 4097, 4.0):
            with self.subTest(n=n), self.assertRaises(ValueError):
                self.search(budget=n)
        for rules in ({"group": self.pair}, {"expr": self.pair}, {"UserPair": []}):
            with self.assertRaises(ValueError):
                self.search(rules=rules)

    def test_just_outside_control_range(self):
        self.pair[1]["factors"]["drive"]["range"][1] = Fraction(3999, 1000)
        result = self.search()
        self.assertEqual(result["state"], "fail")
        self.assertEqual(result["tried"][-1]["targets"], "fail")
        self.assertIsNone(result["selected"])

    def test_nominal_success_does_not_replace_robust_acceptance(self):
        self.doc["constraints"][-1]["tol"] = Fraction(3999, 1000)
        result = self.search()
        self.assertEqual(result["state"], "fail")
        final = result["tried"][-1]
        self.assertEqual(final["targets"], "pass")
        self.assertEqual(final["nominal_witness"], {DRIVE: 4})
        self.assertEqual(final["reason"], "noise_wider_than_tolerance")
        self.assertIsNone(final["witness"])
        self.assertIsNone(result["selected"])

    def test_nominal_only_and_diagnostic_subset(self):
        del self.doc["constraints"][4:]
        result = self.search(targets=["A.da"])
        self.assertEqual(result["state"], "pass")
        # Selecting one row for display must preserve the other target.
        self.assertEqual(result["tried"][-2]["state"], "fail")
        self.assertEqual(result["tried"][-1]["reason"], "nominal_targets_only")
        self.assertEqual(result["tried"][-1]["witness"], {DRIVE: 4})

    def test_no_parent_objective_even_when_rule_supplies_one(self):
        goal = self.doc.pop("constraints")[2]
        self.pair[1]["constraints"] = [dict(goal, lhs="a.power")]
        result = self.search()
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["tried"][-1]["reason"], "missing_objective")
        self.assertIsNone(result["selected"])

    def test_external_standard_can_define_objective(self):
        del self.doc["constraints"]
        rules = [{"scope": ["A", "B"], "fields": ["power"], "unit": "mW",
                  "use": "accept", "cmp": "==", "rhs": 5}]
        policy = dict(format="HKSOP-Standard/1", id="Balance", rules=rules)
        result = self.search(standards=[policy])
        self.assertEqual(result["state"], "pass")
        self.assertEqual(result["selected"]["rev"], result["tried"][2]["rev"])

    def test_wrong_port_count_and_unsupported_leaf_remain_unknown(self):
        rule = self.pair[1]
        rule["vectors"] = {"x": {}, "a": {}}
        rule["maps"] = {"G": {"op": "UserOne", "in": ["x"], "out": ["a"]}}
        result = self.search()
        self.assertEqual(result["state"], "unknown")
        invalid = next(t for t in result["tried"] if t["state"] == "invalid")
        self.assertIn("incompatible boundary", invalid["reason"])
        self.assertIsNone(result["selected"])
        rule["maps"]["G"]["out"].append("b")
        rule["vectors"]["b"] = {}
        unresolved = self.search()
        self.assertEqual(unresolved["state"], "unknown")
        self.assertEqual(unresolved["tried"][-1]["state"], "unknown")

    def test_parent_params_contract_and_external_requirements(self):
        self.doc["maps"]["System"]["params"] = {"gain": 2}
        self.assertEqual(self.search()["state"], "unknown")
        del self.doc["maps"]["System"]["params"]
        self.doc["contract"] = {"goals": [], "observe": []}
        self.assertEqual(self.search()["state"], "unknown")
        del self.doc["contract"]
        result = self.search(requirements={"min_spacing_mm": 30})
        self.assertEqual(result["state"], "unknown")
        self.assertIsNone(result["selected"])

    def test_nonlinear_point_is_not_a_certificate(self):
        self.doc["constraints"].append(dict(use="target", lhs=["abs", "A.da"], cmp="==", rhs=8))
        self.pair[1]["factors"]["drive"]["value"] = 4
        result = self.search()
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["tried"][-1]["reason"], "local_only")
        self.assertIsNone(result["selected"])

    def test_replay_rejects_mathematical_witness_with_negative_power(self):
        self.doc["factors"] = {"p": dict(role="control", unit="mW", value=10, range=[-10, 10])}
        self.doc["vectors"]["I"]["v"]["power"] = "@p"
        for c in self.doc["constraints"][2:4]:
            c["rhs"] = -5
        result = self.search()
        self.assertEqual(result["state"], "unknown")
        self.assertIn("witness_replay_failed", result["tried"][-1]["reason"])
        self.assertIsNone(result["selected"])

    def test_window_is_conditional_and_restricted_noise_is_unproved(self):
        self.doc["constraints"].append(dict(use="window", lhs="A.power", cmp="<=", rhs=5))
        result = self.search()
        self.assertEqual(result["state"], "pass")
        self.assertTrue(result["conditional"])
        self.pair[1]["constraints"] = [dict(use="domain", lhs="@bias", cmp="<=", rhs=0)]
        result = self.search()
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["tried"][-1]["reason"], "restricted_noise_domain")


if __name__ == "__main__":
    unittest.main()
