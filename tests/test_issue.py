"""Distinguish file integrity, reproducibility, and external revision pinning."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from architecture.analysis import diagnose
from architecture.database import Design
from architecture.issue import issue, verify_issue
from architecture.pipeline import compile_case, core
from architecture.synthesis import propose


def simple():
    db = Design(dict(format="HKSOP/0.7", id="line", mode="candidate", root="M",
                     units={"x": "mm"}, vectors={"I": {"v": {"x": 1}}, "O": {}},
                     maps={"M": {"op": "expr", "in": ["I"], "out": ["O"],
                                 "expr": {"O.x": "I.x"}}}))
    compiled = compile_case(db.document, ["bench@1"])
    db.record("compiled", compiled)
    db.record("analysis", diagnose(compiled))
    return db


def fanout():
    return Design.from_dict(propose(dict(
        document=dict(format=core.FORMAT, id="fanout", root="F", mode="intent",
                      units={"lambda": "nm", "power": "mW"},
                      vectors={"I": {"v": {"lambda": 399, "power": 60}}, "A": {}, "B": {}},
                      maps={"F": {"op": "unknown", "in": ["I"], "out": ["A", "B"]}}),
        requirements=dict(independent_power=True, spacing_mm=100, board_mm=[450, 350])
    ))["design"])


class IssueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "out"

    def rehash(self, name):
        path = self.root / "views.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["files"][name] = sha256((self.root / name).read_bytes()).hexdigest()
        path.write_text(core.dumps(manifest) + "\n", encoding="utf-8")

    def test_replay_diagnostics_and_source_pin(self):
        db = simple()
        issued = issue(db.as_dict(), self.root)
        result = verify_issue(self.root, expected_rev=db.rev)
        self.assertEqual(result["files"], issued["files"])
        self.assertEqual(result["recomputed"], ["analysis", "compiled"])
        self.assertTrue(result["verified"])
        self.assertFalse(result["manufacturing_released"])
        with self.assertRaises(ValueError):
            verify_issue(self.root, expected_rev="0" * 64)

    def test_forged_report_with_new_database_and_manifest_checksums(self):
        db = simple()
        report = db.view("analysis")
        report["rank"] = 25
        db.record("analysis", report)
        issue(db.as_dict(), self.root)
        with self.assertRaisesRegex(ValueError, "differs: analysis"):
            verify_issue(self.root)

    def test_forged_compiler_output_even_with_consistent_diagnostics(self):
        db = simple()
        compiled = db.view("compiled")
        compiled["vectors"]["I"]["v"]["x"] = 8
        db.record("compiled", compiled)
        db.record("analysis", diagnose(compiled))
        issue(db.as_dict(), self.root)
        with self.assertRaisesRegex(ValueError, "differs: compiled"):
            verify_issue(self.root)

    def test_missing_extra_symlink_and_unsafe_manifest_name(self):
        issue(simple().as_dict(), self.root)
        extra = self.root / "extra"
        extra.write_bytes(b"")
        with self.assertRaises(ValueError):
            verify_issue(self.root)
        extra.unlink()
        target = self.root / "analysis.json"
        saved = self.root.parent / "copy"
        target.rename(saved)
        with self.assertRaises(ValueError):
            verify_issue(self.root)
        target.symlink_to(saved)
        with self.assertRaises(ValueError):
            verify_issue(self.root)
        target.unlink()
        saved.rename(target)
        manifest = self.root / "views.json"
        raw = json.loads(manifest.read_text(encoding="utf-8"))
        raw["files"]["../other"] = raw["files"].pop("analysis.json")
        manifest.write_text(core.dumps(raw), encoding="utf-8")
        with self.assertRaises(ValueError):
            verify_issue(self.root)

    def test_unavailable_replay_is_unknown(self):
        db = simple()
        db.record("manual", {"result": "pass"})
        issue(db.as_dict(), self.root)
        replay = verify_issue(self.root)
        self.assertEqual(replay["state"], "unknown")
        self.assertFalse(replay["verified"])
        self.assertEqual(replay["unverified"], ["manual"])

    def test_proposal_and_rehashed_board_and_csv(self):
        db = fanout()
        issue(db.as_dict(), self.root)
        self.assertEqual(verify_issue(self.root)["recomputed"],
                         ["analysis", "compiled", "layout", "parts", "power_balance", "trials"])
        for name in ("board.svg", "bom.csv", "document.json"):
            path = self.root / name
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            self.rehash(name)
            with self.assertRaisesRegex(ValueError, "changed issue file"):
                verify_issue(self.root)
            path.write_bytes(original)
            self.rehash(name)

    def test_forged_parts_and_rerendered_bom(self):
        db = fanout()
        parts = db.view("parts")
        parts[0]["sku"] = "=forged"
        db.record("parts", parts)
        issue(db.as_dict(), self.root)
        self.assertIn("'=forged", (self.root / "bom.csv").read_text(encoding="utf-8-sig"))
        with self.assertRaisesRegex(ValueError, "differs: parts"):
            verify_issue(self.root)

    @unittest.skipUnless(importlib.util.find_spec("hksop"), "optional legacy design engine")
    def test_legacy_engineering(self):
        from architecture.orchestration import projections
        from hksop.design import design
        doc = Path(__file__).resolve().parents[1] / "examples/quickstart/399.json"
        raw = json.loads(doc.read_text(encoding="utf-8"))
        issue(projections(raw, design(raw))["design.json"], self.root)
        self.assertEqual(verify_issue(self.root)["recomputed"],
                         ["budget", "engineering", "selection", "trials"])


if __name__ == "__main__":
    unittest.main()
