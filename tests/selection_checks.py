"""Exercise the optional reviewed CLI against a prepared public Core checkout."""
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
sys.path.insert(0,str(ROOT/"plugins/hksop-step1-optics/skills/optics-graph-design/scripts/examples"))
from laser_aom import laser_split
from pm_graph_fixture import build_graph
from optical_layout.selection import audit

CLI=ROOT/"scripts/optical_graph_to_board.py"


def write(path, payload):
    path.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf-8")


def read(path):
    return json.loads(path.read_bytes())


class SelectionCLI(unittest.TestCase):
    def setUp(self):
        if not os.environ.get("HKSOP_ROOT"):
            self.fail("Set HKSOP_ROOT to the public Core after catalog build --design-only")
        self.tmp=Path(self.enterContext(TemporaryDirectory()))
        self.graph=self.tmp/"trace.json"
        self.reviewed=self.tmp/"reviewed.json"
        self.dest=self.tmp/"board"

    def call(self,*args,expected=0):
        cmd=[sys.executable,"-I","-B",str(CLI),str(self.graph),"--profile","public-manual",*args]
        result=subprocess.run(cmd,cwd=self.tmp,capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,expected,result.stdout+result.stderr)
        return result.stderr

    def plan(self,graph):
        write(self.graph,graph.to_dict(True))
        self.call("--laser-aom-plan","--pitch","12.5","-o",self.tmp/"plan")
        return read(self.tmp/"plan/laser-aom-plan.json")

    def test_uv_review_with_registered_core(self):
        plan = self.plan(laser_split(wavelength_nm=399))
        ports = [row for key, row in plan["mechanicalCandidates"].items() if key.endswith("_FC")]
        self.assertEqual(len(ports),3)
        for port in ports:
            self.assertEqual(port["kitId"],"fiber-coupling-mft-rear-r3")
            option, = port["alternatives"]
            self.assertEqual(option["kitId"],"uvfc46-uma1-r1")
            self.assertEqual(option["tier"],2)
            self.assertTrue(option["catalogAvailable"])
            self.assertTrue(option["reviewOnly"])

    def approve_fixture(self,d):
        # Synthetic data in a throw-away test directory. Never approve a user plan.
        d["approval"]["confirmed"]=True
        for row in d["approval"]["review"]:
            row["evidence"]="Synthetic nominal test only, no physical review."

    def route(self,d,*extra,expected=0):
        write(self.reviewed,d)
        return self.call("--selection",self.reviewed,"--board","550x450","-o",self.dest,*extra,expected=expected)

    def reject(self,d,reason,*extra):
        error=self.route(d,*extra,expected=1)
        self.assertIn(reason,error)
        self.assertFalse((self.dest/"selection-verification.json").exists())
        self.assertFalse((self.dest/"project.zzoptics.json").exists())

    def test_three_outputs_and_four_free_holes_each(self):
        d=self.plan(build_graph())
        self.approve_fixture(d)
        self.route(d)
        result=read(self.dest/"selection-verification.json")
        self.assertTrue(result["valid"])
        self.assertFalse(result["manufacturing_released"])
        self.assertEqual(len(result["shutters"]),3)
        ids={q["id"] for s in result["shutters"] for q in s["freeM6"]}
        self.assertEqual(len(ids),12)
        self.assertEqual(result["kits"]["M_steer_OUT1_1"],"adjustable-1-45")
        self.assertEqual(result["kits"]["PBS1"],d["mechanicalCandidates"]["PBS1"]["kitId"])
        self.assertEqual(read(self.dest/"reviewed-selection.json"),d)
        path=self.dest/"step5_hole_ledger.json"
        ledger=read(path)
        for kind in ("hole","kit","volume","beam"):
            with self.subTest(kind=kind):
                bad=deepcopy(ledger)
                if kind=="hole":
                    bad["shutterReservations"][0]["freeM6"][0]=bad["nodes"]["PBS1"]["screws"][0]
                elif kind=="kit":
                    bad["nodes"]["M_steer_OUT1_2"]["kitId"]="fixed-1-45"
                elif kind=="volume":
                    bad["shutterReservations"][0]["zMm"][1]=10
                else:
                    bad["nodes"]["IN"]["collisionBoundsMm"]=bad["shutterReservations"][0]["boxMm"]
                write(path,bad)
                with self.assertRaises(ValueError):
                    audit(d,self.dest)

    def test_missing_review_and_tampered_selection(self):
        d=self.plan(build_graph())
        self.reject(d,"approval.confirmed")
        d["approval"]["confirmed"]=True
        self.reject(d,"review evidence")
        self.approve_fixture(d)
        self.reject(d,"pitch","--pitch","25")
        for kind in ("kit","targets","alternatives","fingerprint"):
            with self.subTest(kind=kind):
                bad=deepcopy(d)
                if kind=="kit":
                    bad["mechanicalCandidates"]["OUT1.steering"]["kitId"]="fixed-1-45"
                elif kind=="alternatives":
                    bad["mechanicalCandidates"]["OUT1"]["alternatives"]=[{"kitId":"uvfc46-uma1-r1"}]
                elif kind=="targets":
                    bad["layoutTargets"]["freeM6PerShutter"]=3
                else:
                    bad["fingerprints"]["catalog.json"]="0"*64
                self.reject(bad,"fingerprint" if kind=="fingerprint" else "Selection or profile changed")
        graph=build_graph()
        graph.nodes["IN"]=replace(graph.nodes["IN"],power_mw=4.0)
        write(self.graph,graph.to_dict(True))
        self.reject(d,"fingerprint")

    def test_out_of_band_and_unregistered_aom(self):
        d=self.plan(laser_split(wavelength_nm=780))
        self.approve_fixture(d)
        self.reject(d,"replace_PBS641_out_of_band")
        d=self.plan(laser_split())
        self.approve_fixture(d)
        self.reject(d,"DP1_AOM=model_required")

    def test_ordinary_layout_inputs(self):
        write(self.graph,build_graph().to_dict(True))
        rationale=self.tmp/"brief.md"
        rationale.write_text("Synthetic ordinary-layout brief",encoding="utf-8")
        hardware=self.tmp/"hardware.json"
        write(hardware,{"H_STAGE2":{"actuation":"manual"}})
        self.call("--rationale",rationale,"--hardware",hardware,"--pitch","12.5","--board","450x350","-o",self.dest)
        self.assertIn(rationale.read_text(),(self.dest/"step1_design_rationale.md").read_text())
        write(hardware,{"H_STAGE2":{"actuation":"motorized"}})
        self.assertIn("cannot substitute",self.call("--hardware",hardware,"-o",self.tmp/"other",expected=1))
        write(hardware,{"OUT1":{"fixedFocus":True,"kitId":"uvfc46-uma1-r1"}})
        self.assertIn("review-only",self.call("--hardware",hardware,"-o",self.tmp/"other",expected=1))
        write(hardware,{"unknown":{}})
        self.assertIn("known node IDs",self.call("--hardware",hardware,"-o",self.tmp/"other",expected=1))


if __name__=="__main__":
    unittest.main()
