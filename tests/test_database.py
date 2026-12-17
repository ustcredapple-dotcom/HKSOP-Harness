"""Check edits, identity and stale state independent of any optical plugin."""
import json
from fractions import Fraction as Q
import unittest

from architecture.database import Design
from language.hksop07 import period_core as core
from language.hksop07.compile07 import lower
from language.hksop07.solver_periodic import solve


def chain():
    return dict(format="HKSOP/0.7", id="chain", mode="candidate", units={"x": "mm"},
                root="G", vectors={"I": {"v": {"x": "@a"}}, "X": {}, "Y": {}, "O": {}},
                maps={
                    "G": {"op": "group", "in": ["I"], "out": ["O"], "children": ["A", "B", "C"]},
                    "A": {"op": "expr", "in": ["I"], "out": ["X"], "expr": {"X.x": "I.x"}},
                    "B": {"op": "expr", "in": ["X"], "out": ["Y"], "expr": {"Y.x": "X.x"}},
                    "C": {"op": "expr", "in": ["Y"], "out": ["O"], "expr": {"O.x": "Y.x"}}},
                factors={"a": {"role": "control", "unit": "mm", "range": [-2, 2], "value": 0}},
                constraints=[{"use": "target", "at": "C", "lhs": "O.x", "cmp": "==", "rhs": 2}])


def block():
    return dict(format="HKSOP/0.7", id="gain", mode="candidate", units={"x": "mm"},
                root="F", vectors={"i": {"v": {"x": "@u"}}, "o": {"note": "i.x"}},
                maps={"F": {"op": "expr", "in": ["i"], "out": ["o"],
                            "expr": {"o.x": ["+", "i.x", "@u"]}}},
                factors={"u": {"role": "control", "unit": "mm", "range": [-2, 2], "value": 0}},
                constraints=[{"use": "accept", "lhs": "o.x", "rhs": 4, "cmp": "<=", "at": "F"}])


class DesignTests(unittest.TestCase):
    def test_replace_and_rebind(self):
        db = Design(chain(), {"purpose": "test"})
        original = db.rev
        db.replace("A", block(), bindings={"u": "a"}, expected_rev=original)
        self.assertNotEqual(db.rev, original)
        d = db.document
        self.assertEqual(d["maps"]["A"]["expr"], {"X.x": ["+", "I.x", "@a"]})
        self.assertEqual(d["vectors"]["X"]["note"], "i.x")
        self.assertEqual(d["constraints"][1]["lhs"], "X.x")
        self.assertEqual(d["constraints"][1]["at"], "A")
        self.assertEqual(solve(lower(d))["witness"], {"a": 1})

    def test_nested_replace_and_rollback(self):
        db = Design(chain())
        first = db.rev
        expanded = chain()
        expanded["vectors"]["I"] = {"v": {"x": None}}
        db.replace("B", expanded)
        self.assertIn("B__A", db.document["maps"])
        db.merge(["B__B", "B__A"], "nested")
        db.merge(["B", "C"], "backend")
        self.assertEqual(db.document["maps"]["nested"]["children"], ["B__A", "B__B"])
        db.record("report", {"score": 1})
        self.assertEqual(db.rollback(first), first)
        self.assertEqual(db.document, chain())
        self.assertIsNone(db.view("report"))
        self.assertEqual(len(db.history), 4)
        restored = Design.from_dict(json.loads(json.dumps(db.as_dict())))
        self.assertEqual(restored.as_dict(), db.as_dict())
        restored.rollback(db.history[-1]["before"])
        self.assertIn("nested", restored.document["maps"])

    def test_internal_assertion_requires_binding(self):
        d = chain()
        d["constraints"].append({"use": "target", "at": "A", "lhs": "X.x", "cmp": "==", "rhs": 2})
        db = Design(d)
        db.merge(["A", "B"], "AB")
        sub = chain()
        with self.assertRaises(ValueError):
            db.replace("AB", sub, bindings={"a": "a"})
        db.replace("AB", sub, bindings={"a": "a", "X": "X", "A": "A"})
        self.assertIn("A", db.document["maps"])
        self.assertEqual(db.document["maps"]["AB"]["out"], ["Y"])
        core.validate(db.document)

    def test_atomic_rejection(self):
        db = Design(chain())
        db.record("cad", {"body": "synthetic"})
        original = db.as_dict()
        for args in [(["A", "C"], "skip"), (["A", "B"], "X"), (["A", "A"], "twice")]:
            with self.assertRaises(ValueError):
                db.merge(*args)
        for edit in (lambda x: x["vectors"]["i"]["v"].update(x=1),
                     lambda x: x["factors"]["u"].update(range=[-1, 1]),
                     lambda x: x["units"].update(x={"unit": "mm", "period": 1})):
            sub = block()
            edit(sub)
            with self.assertRaises(ValueError):
                db.replace("A", sub, bindings={"u": "a"})
        with self.assertRaises(ValueError):
            db.replace("A", block(), expected_rev="old")
        self.assertEqual(db.as_dict(), original)

    def test_invalidation_and_independent_copies(self):
        source = chain()
        d = Design(source)
        rev = d.rev
        source["maps"].clear()
        payload = {"counts": [1, 2]}
        row = d.record("bom", payload, expected_rev=rev)
        payload["counts"].append(3)
        self.assertEqual(d.view("bom"), {"counts": [1, 2]})
        self.assertEqual(row["source_rev"], rev)
        d.merge(["A", "B"], "grouped")
        self.assertIsNone(d.view("bom"))
        with self.assertRaises(ValueError):
            d.record("bom", payload, expected_rev=rev)
        self.assertEqual(d.history[-1]["invalidated"], ["bom"])

    def test_checksum_and_exact_numbers(self):
        db = Design(chain(), {"tolerance": Q(1, 3)})
        db.record("trace", {"x": 0.5})
        db2 = Design.from_dict(core.loads(core.dumps(db.as_dict())))
        self.assertEqual(db2.rev, db.rev)
        self.assertEqual(db2.requirements["tolerance"], Q(1, 3))
        raw = db.as_dict()
        raw["views"]["trace"]["payload"] = {"x": 0}
        with self.assertRaises(ValueError):
            Design.from_dict(raw)

    def test_param_and_boundary_conflicts(self):
        parent = chain()
        parent["maps"]["A"] = {"op": "lens", "in": ["I"], "out": ["X"], "params": {"focal": 50}}
        db = Design(parent)
        sub = block()
        sub["maps"]["F"] = {"op": "lens", "in": ["i"], "out": ["o"], "params": {"focal": 25}}
        with self.assertRaises(ValueError):
            db.replace("A", sub, bindings={"u": "a"})
        sub["maps"]["F"]["out"].append("other")
        sub["vectors"]["other"] = {}
        with self.assertRaises(ValueError):
            db.replace("A", sub, bindings={"u": "a"})
