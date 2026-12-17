"""Acceptance at both front doors, from an untrusted goal to independent replay."""
import json
from fractions import Fraction as Q
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from architecture.api import perform
from architecture.commands import read
from architecture.database import Design
from architecture.examples import read_example
from architecture.issue import issue, verify_issue
from architecture.pipeline import core
from components.selection import suggest

ROOT = Path(__file__).resolve().parents[1]


class Language(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def cli(self, *args, rc=0):
        p = subprocess.run([sys.executable, "-B", ROOT / "harness.py", *args],
                           cwd=self.dir, text=True, capture_output=True)
        self.assertEqual(p.returncode, rc, p.stdout[-450:] + p.stderr[-450:])
        return json.loads(p.stderr if p.stderr else p.stdout)

    def test_selection_and_mapping_discovery(self):
        result = perform("query", dict(field="freqShift", wavelength_nm=399))
        self.assertEqual(result[0]["operation"], "bench_aom")
        self.assertIn("AOM10-399-100", result[0]["candidates"]["aom"])
        self.assertEqual(perform("select", dict(kind="aom", wavelength_nm=399,
                                              filters=dict(rf_mhz=80))), [])
        self.assertEqual(perform("select", dict(kind="aom", wavelength_nm=780,
                                    filters=dict(rf_mhz=80)))[0]["sku"], "AOM20-780-80")

    def test_narrow_coating_is_only_an_inquiry(self):
        data = dict(nodes=[dict(id="I", type="LaserSource", params={"wavelength_nm":398.90264})])
        p = dict(parts=[dict(id="B",type="PBS",params={"aperture_inch":1})])
        item = suggest(data,p)["items"]["B"]
        self.assertEqual(item["state"], "unresolved")
        self.assertFalse(item["skus"])
        self.assertEqual(item["inquiry_only"]["sku"], "PBS24-399")

    def test_multi_source_wavelength_is_local(self):
        nodes = [dict(id=k,type="FiberSource",params=dict(wavelength_nm=w))
                 for k,w in (("A",399),("B",935))]
        result = suggest(dict(nodes=nodes),dict(parts=nodes))
        self.assertEqual(result["items"]["B"]["requirements"]["wavelengths_nm"], [935])

    def test_catalog_bound_record(self):
        doc = read(ROOT/"components/steering.json")
        design = perform("create", dict(document=doc))
        record = perform("inspect", dict(design=design, models=["ray1@2"],
                         catalogs=[read(ROOT/"components/steering-components.json")]))
        self.assertEqual(Design.from_dict(record).view("analysis")["witness"]["tipA"], 10)
        issue(record, self.dir/"s")
        self.assertTrue(verify_issue(self.dir/"s")["verified"])

    def test_locked_mirror_fails_and_local_edit_works(self):
        from architecture.analysis import diagnose
        from architecture.pipeline import compile_case
        doc = core.loads(read_example("locked-mirror.json").decode())
        r = diagnose(compile_case(doc, ["bench@1"]), ["head.dx"])
        self.assertEqual(r["robust"]["state"], "fail")
        self.assertEqual(r["fields"]["head.dx"]["contributions"]["drift"]["delta"],
                         [-Q(23,10),Q(23,10)])
        doc["maps"]["D"]["params"]["length"] = 40
        self.assertEqual(diagnose(compile_case(doc, ["bench@1"]))["robust"]["state"],"pass")

    def test_generic_review_to_replay_and_issue(self):
        sample = ROOT/"examples/locked-mirror.json"
        self.assertTrue(self.cli("design",sample,"-o","original")["verified"])
        self.assertTrue(self.cli("verify","original")["verified"])
        self.cli("issue","original/design.json","-o","new")
        self.assertTrue(self.cli("verify","new")["verified"])
        (self.dir/"original/analysis.json").write_text("{}")
        self.assertEqual(self.cli("verify","original",rc=2)["state"], "invalid")

    def test_proposal_and_passive_bound(self):
        file = self.dir/"req.json"
        file.write_bytes(read_example("requirements-399.json"))
        result = self.cli("design",file,"-o","d")
        self.assertEqual((result["nominal"], result["state"], result["rank"]), ("pass","unknown",3))
        self.assertTrue(result["replay"]["verified"])
        self.assertFalse(self.cli("verify","d")["manufacturing_released"])
        raw = json.loads(file.read_bytes())
        raw["document"]["vectors"]["I"]["v"]["power"] = 55
        file.write_text(json.dumps(raw))
        fail = self.cli("design",file,"-o","impossible",rc=1)
        self.assertEqual(fail["state"],"fail")
        self.assertFalse((self.dir/"impossible").exists())
