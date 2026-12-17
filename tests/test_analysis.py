"""End-to-end checks of exact inverse design and local sensitivities."""
from copy import deepcopy
from fractions import Fraction as Q
from pathlib import Path
import unittest

from architecture.analysis import diagnose
from architecture.pipeline import compile_case, core


def rule(use, cmp, rhs, tol=0, lhs="A.y"):
    return dict(use=use, lhs=lhs, cmp=cmp, rhs=rhs, tol=tol)


def graph(formula=None, *, limits=(-8, 8), errors=(-1, 1), nominal=0, period=None):
    unit = "deg" if period else "urad"
    return {
        "format": "HKSOP/0.7", "id": "example", "mode": "candidate", "root": "M",
        "vectors": {"I": {"v": {"y": "@u"}}, "A": {}},
        "maps": {"M": {"op": "expr", "in": ["I"], "out": ["A"],
                       "expr": {"A.y": formula or ["+", "I.y", "@e"]}}},
        "units": {"y": dict(unit=unit, period=period) if period else unit},
        "factors": {"u": dict(role="control", unit=unit, value=0, range=list(limits)),
                    "e": dict(role="noise", unit=unit, value=nominal,
                              range=list(errors), source="mount residual")},
        "constraints": []
    }


class Analysis(unittest.TestCase):
    def test_current_not_witness(self):
        d = graph(["*", 2, ["+", "I.y", "@e"]])
        d["constraints"] = [rule("target", ">=", 8), rule("accept", "<=", 9)]
        before = deepcopy(d)
        r = diagnose(d)
        self.assertEqual(before, d)
        self.assertEqual(r["method"], "exact_affine")
        self.assertEqual((r["J"], r["E"]), ([[2]], [[2]]))
        self.assertEqual(r["witness"], {"u": 4})
        self.assertEqual(r["accept"][0]["state"], "pass")
        self.assertEqual(r["at_witness"]["accept"][0]["state"], "fail")
        self.assertEqual(r["robust"]["state"], "fail")
        self.assertEqual(r["robust"]["counterexample"]["noise"], {"e": 1})
        self.assertEqual(r["robust"]["counterexample"]["residual"], 1)
        self.assertEqual(core.loads(core.dumps(r)), r)

    def test_asymmetric_nonzero_nominal(self):
        d = graph(errors=(-1, 3), nominal=2)
        d["constraints"] = [rule("target", ">=", 0), rule("accept", "==", 0, 2)]
        r = diagnose(d)
        self.assertEqual(r["robust"]["state"], "pass")
        self.assertEqual(r["robust"]["witness"], {"u": -1})
        self.assertTrue(r["robust"]["recheck"]["nominal"])
        self.assertEqual(r["robust"]["recheck"]["accept"][0]["state"], "pass")
        self.assertEqual(r["fields"]["A.y"]["contributions"]["e"],
                         dict(gain=1, delta=[-3, 1], source="mount residual"))
        self.assertEqual(r["fields"]["A.y"]["locked"], [-1, 3])

    def test_negative_coefficient_and_lower_bound(self):
        d = graph(["-", "I.y", "@e"], errors=(-1, 3))
        d["constraints"] = [rule("accept", ">=", 2), rule("accept", "<=", 6)]
        r = diagnose(d)
        self.assertEqual(r["targets"], "not_requested")
        self.assertEqual(r["robust"]["state"], "pass")
        self.assertEqual(r["robust"]["witness"], {"u": 5})
        self.assertEqual(r["fields"]["A.y"]["contributions"]["e"]["delta"], [-3, 1])

    def test_shared_columns_and_selection(self):
        d = graph()
        d["vectors"]["B"] = {}
        m = d["maps"]["M"]
        m["out"] = ["B", "A"]
        m["expr"]["B.y"] = ["-", "I.y", "@e"]
        d["constraints"] = [rule("target", "==", 3, lhs="B.y")]
        r = diagnose(d)
        self.assertEqual(r["rows"], ["B.y", "A.y"])
        self.assertEqual(r["rank"], 1)
        self.assertEqual(r["E"], [[-1], [1]])
        self.assertEqual(r["while_others_held"], {"B.y": 0, "A.y": 0})
        one = diagnose(d, ["A.y"])
        self.assertEqual(one["while_others_held"], {"A.y": 1})
        self.assertEqual(one["witness"], {"u": 3})  # unselected target retained
        self.assertEqual(diagnose(d, ["I.y"])["E"], [[0]])
        for bad in (["A.y", "A.y"], ["X.y"], "A.y", [True]):
            with self.assertRaises(ValueError):
                diagnose(d, bad)

    def test_domain_and_window(self):
        d = graph()
        d["constraints"] = [rule("domain", "==", 0, lhs="@u"), rule("accept", "<=", 1)]
        r = diagnose(d)
        self.assertEqual(r["rank"], 1)
        self.assertEqual(r["reachable_dimension"], 0)
        self.assertEqual(r["reachable_while_others_held"]["A.y"], 0)
        self.assertEqual(r["robust"]["state"], "pass")
        d["constraints"].append(rule("window", ">=", 0))
        r = diagnose(d)
        self.assertEqual(r["fields"]["A.y"]["locked"], [0, 1])
        self.assertEqual(r["robust"]["state"], "unknown")
        self.assertTrue(r["conditional"])

    def test_periodic_recenter_and_wrap(self):
        d = graph(limits=(0, 181), period=180)
        d["constraints"] = [rule("target", "==", 179, 1), rule("accept", "==", 0, 1)]
        r = diagnose(d)
        self.assertEqual(r["robust"]["state"], "pass")
        self.assertEqual(r["robust"]["witness"]["u"] % 180, 0)
        self.assertEqual(r["robust"]["recheck"]["accept"][0]["worst_distance"], 1)

    def test_counterexample_inside_period(self):
        d = graph(errors=(0, 180), limits=(0, 0), period=180)
        d["constraints"] = [rule("accept", "==", 0, 1)]
        r = diagnose(d)
        self.assertEqual(r["robust"]["state"], "fail")
        example = r["robust"]["counterexample"]
        self.assertEqual(example["noise"], {"e": 90})
        self.assertEqual(example["residual"], -90)
        d["constraints"][0]["tol"] = 90
        self.assertEqual(diagnose(d)["robust"]["state"], "pass")

    def test_nonlinear_splitter(self):
        case = Path(__file__).resolve().parents[1] / "components" / "splitter-556.json"
        doc = core.loads(case.read_text(encoding="utf-8"))
        for name in ("a", "b"):
            doc["factors"][name].update(role="control", range=[0, 45])
        report = diagnose(compile_case(doc, ["bench@1"]), ["A.power", "B.power", "C.power"])
        self.assertEqual(report["method"], "local_jacobian")
        self.assertEqual(report["rank"], 2)
        self.assertEqual(report["units"]["A.power"], "mW")
        self.assertEqual(report["units"]["a"], "deg")
        self.assertEqual(list(report["while_others_held"].values()), [0, 0, 0])
        for j in range(2):
            self.assertAlmostEqual(sum(row[j] for row in report["J"]), 0)
        self.assertAlmostEqual(report["J"][0][0], 0.98730731959)
        self.assertEqual(report["robust"]["state"], "unknown")
        self.assertTrue(all(t["state"] == "unknown" for t in report["accept"]))
        self.assertIsNone(report["fields"]["A.power"]["locked"])
        self.assertIn("local_jacobian", core.dumps(report))

    def test_inverse_conflict(self):
        d = graph()
        d["constraints"] = [rule("target", ">=", 1), rule("target", "<=", 0),
                            rule("target", "<=", 4)]
        r = diagnose(d)
        self.assertEqual(r["targets"], "fail")
        self.assertEqual(r["conflict"]["indices"], [0, 1])
        self.assertIsNone(r["witness"])

    def test_mixed_label_fields(self):
        d = graph()
        d["units"]["mode"] = "label"
        d["vectors"]["I"]["v"]["mode"] = ["lit", "fiber"]
        d["maps"]["M"]["expr"]["A.mode"] = "I.mode"
        r = diagnose(d)
        self.assertEqual(r["rows"], ["A.y"])
        self.assertEqual(r["point"]["outputs"]["A"]["mode"], "fiber")

    def test_cusp_and_local_noise(self):
        d = graph(["abs", "I.y"])
        r = diagnose(d)
        self.assertEqual(r["J"], [[None]])
        self.assertIsNone(r["rank"])
        d = graph(["sin", ["scale", Q(1, 1000000), "urad", "rad", ["+", "I.y", "@e"]]])
        d["units"]["w"] = "1"
        x = d["maps"]["M"]["expr"]
        x["A.w"] = x.pop("A.y")
        r = diagnose(d)
        self.assertAlmostEqual(r["E"][0][0], 1e-6)
        self.assertIsNone(r["fields"]["A.w"]["contributions"]["e"]["delta"])
