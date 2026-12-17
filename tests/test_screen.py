"""Screen only verified portable imports, preserving historical hardware IDs."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from architecture.migrate import BOARD, GRAPH
from architecture.screen import screen_workspace
from architecture.workspace import import_workspace
from language.hksop07 import period_core as core


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(core.dumps(value), encoding="utf-8")


class ScreenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        source, extra = self.base / "src", self.base / "extra"
        self.root = self.base / "import"
        write(source / "library/catalog.json", dict(version="test", components=[], kits=[]))
        instances = [dict(id=key, kitId=kit) for key, kit in [
            ("M", "kungshu-louc1-dr-manual-45-r1"), ("N", "KUNGSHU-LOUC2-DL-fixed"),
            ("B", "kungshu-louc1-dr2"), ("C", "kungshu-louc1-ll-louc2-dl"),
            ("Z", "generic-25.4mm")]]
        write(source / "projects/q/project.zzoptics.json",
              dict(format=BOARD, version=1, layout=dict(instances=instances)))
        trace = dict(format=GRAPH, nodes=[
            dict(id="S", type="LaserSource", ports=["front"], params=dict(wavelength_nm=399)),
            dict(id="P", type="PBS", ports=["in"], params=dict(aperture_inch=1)),
            dict(id="X", type="Uncatalogued")], links=[dict(id="L", u="S.front", v="P.in")],
            trace=dict(valid=True, beams=[{"link_id":"L", "from":"S.front", "to":"P.in",
                        "end":dict(wavelength_nm=399, diameter_mm=1.2, power_mw=10)}]))
        write(extra / "demo/step1/trace.json", trace)
        del trace["trace"]["beams"][0]["end"]
        write(extra / "missing/step1/trace.json", trace)
        self.index = import_workspace(source, self.root, extra=extra)
        self.key = "extra/demo/step1/trace.json.intent.json"
        self.file = self.root / self.key

    def test_trace_summary_and_read_only(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        report = screen_workspace(self.root)
        rows = report["traces"]["extra/demo/step1/trace.json"]["items"]
        self.assertEqual(rows["P"]["skus"], ["PBS24-399"])
        self.assertEqual(rows["S"]["state"], "not_applicable")
        self.assertEqual(rows["X"]["state"], "unresolved")
        stats = report["summary"]
        self.assertEqual(stats["trace_projects"], 2)
        self.assertEqual(stats["projects_with_candidates"], 1)
        self.assertEqual(stats["projects_with_gaps"], 2)
        self.assertEqual(stats["unresolved_instances"], 3)
        self.assertEqual(stats["reasons"]["missing_beam_readout"], 1)
        self.assertEqual(stats["reasons"]["unsupported_optical_part"], 2)
        self.assertFalse(report["manufacturing_released"])
        self.assertNotIn(str(self.base), json.dumps(report, allow_nan=False))
        self.assertEqual(before, {p:p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_only_exact_mount_matches(self):
        report = screen_workspace(self.root)
        rows = report["boards"]["projects/q/project.zzoptics.json"]["instances"]
        self.assertEqual(rows["M"]["kitId"], "kungshu-louc1-dr-manual-45-r1")
        self.assertEqual(rows["M"]["proxy_sku"], "MT-AM1S5")
        self.assertFalse(rows["M"]["proxy_verified"])
        self.assertEqual(rows["N"]["proxy_sku"], "MT-AM2S5")
        self.assertIsNone(rows["B"]["proxy_sku"])
        self.assertIsNone(rows["C"]["proxy_sku"])
        self.assertNotIn("Z", rows)
        self.assertEqual(report["summary"]["proxy_instances"], 2)
        self.assertEqual(report["summary"]["proxy_unresolved"], 2)

    def test_bad_hash_and_omitted_file(self):
        self.file.write_bytes(self.file.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "changed workspace document"):
            screen_workspace(self.root)
        self.file.unlink()
        with self.assertRaisesRegex(ValueError, "document set"):
            screen_workspace(self.root)

    def test_rehashed_edit_does_not_use_stale_archive(self):
        doc = core.loads(self.file.read_bytes())
        doc["id"] = "another"
        write(self.file, doc)
        self.index["documents"][self.key]["sha256"] = sha256(self.file.read_bytes()).hexdigest()
        write(self.root / "index.json", self.index)
        with self.assertRaisesRegex(ValueError, "edited import"):
            screen_workspace(self.root)

    def test_unlisted_documents_and_symlinks(self):
        outside = self.base / "alias"
        outside.write_bytes(self.file.read_bytes())
        other = self.root / "other.intent.json"
        other.write_bytes(outside.read_bytes())
        with self.assertRaises(ValueError):
            screen_workspace(self.root)
        other.unlink()
        self.file.unlink()
        self.file.symlink_to(outside)
        with self.assertRaises(ValueError):
            screen_workspace(self.root)


if __name__ == "__main__":
    unittest.main()
