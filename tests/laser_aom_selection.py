"""Offline policy checks. No private kit files or HKSOP installation needed."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "plugins/hksop-step1-optics/skills/optics-graph-design/scripts/examples"
BOARD = ROOT / "plugins/hksop-step2-board/skills/board-auto-layout/scripts/optical_graph_to_board.py"
sys.path[:0] = [str(ROOT / "src"), str(EXAMPLE)]
from laser_aom import build_graph, laser_split
from optical_graph import BeamDump, FiberCoupler, OpticalGraph, SpatialFold
from optical_layout.laser_plan import BLOCK, DUMP, RETURN, STEER, TAP, laser_plan
from optical_layout.lowering import MOTORIZED_WAVEPLATE, UVFC46, kit_for
from optical_layout.laser_plan import fiber_alternatives, fiber_port_alternatives
from pm_graph_fixture import build_graph as pm_graph


def inventory():
    ids = (TAP, RETURN, STEER, BLOCK, DUMP, MOTORIZED_WAVEPLATE, "new-waveplate-single",
           "waveplate-single-05-m1", "adjustable-1-90", "motor-1-90-flip-3dp-r1",
           "compact-beam-dump-pd-bd1-r4", "fiber-coupling-mft-rear-r3",
           "waveplate-centered-dual-1-wpc2-r1")
    slim = {k: dict(kitId=k, primitive="fixture", placementAllowed=True,
                    opticalAxisHeightMm=62.5, tier=2) for k in ids}
    slim["shift"] = dict(kitId="shift", primitive="height_shift", placementAllowed=True,
                         parameters=dict(mode="straight", inputHeightMm=100, outputHeightMm=62.5))
    return dict.fromkeys(slim), slim, {"version": "test"}


class LaserPlan(unittest.TestCase):
    def test_uvfc46_review_only_in_both_directions(self):
        for wavelength in (369, 399):
            graph = pm_graph()
            graph.nodes["IN"] = replace(graph.nodes["IN"], wavelength_nm=wavelength)
            inv = inventory()
            primary = laser_plan(graph, inv)
            inv[0][UVFC46] = {"id": UVFC46}
            inv[1][UVFC46] = dict(kitId=UVFC46, tier=2, primitive="fiber_port", placementAllowed=True,
                                 parameters=dict(kind="collimator"), opticalAxisHeightMm=62.5, clearApertureMm=4.8)
            plan = laser_plan(graph, inv)
            for key in ("IN", "OUT1", "OUT2", "OUT3"):
                row = plan["mechanicalCandidates"][key]
                alt, = row.pop("alternatives")
                self.assertEqual(row["kitId"], "fiber-coupling-mft-rear-r3")
                self.assertEqual((alt["kitId"], alt["tier"], alt["wavelengthNm"]), (UVFC46, 2, wavelength))
                self.assertTrue(alt["reviewOnly"] and alt["catalogAvailable"])
                self.assertFalse(alt["physicalTrial"])
                self.assertIn("verify_pm_axis_and_extinction", alt["checks"])
                self.assertEqual("reverse_coupling_efficiency_unmeasured" in alt["checks"], key != "IN")
            self.assertEqual(primary, plan)
            del inv[0]["fiber-coupling-mft-rear-r3"]
            self.assertIsNone(laser_plan(graph, inv)["mechanicalCandidates"]["OUT1"]["kitId"])
            inv[1][UVFC46]["placementAllowed"] = False
            self.assertNotIn("alternatives", laser_plan(graph, inv)["mechanicalCandidates"]["IN"])

    def test_uvfc46_limits_and_offline_review(self):
        request = dict(role="fiber_output", wavelength_nm=399, connector="FC/APC",
                       height_mm=62.5, diameter_mm=1)
        alt, = fiber_alternatives(**request)
        self.assertIsNone(alt["catalogAvailable"])
        self.assertIn("verify_catalog_availability", alt["checks"])
        for key, value in (("wavelength_nm", 350), ("wavelength_nm", 532), ("wavelength_nm", 780),
                           ("connector", "FC/PC"), ("diameter_mm", 4.8), ("diameter_mm", float("nan")),
                           ("role", "source"), ("height_mm", 75), ("inventory", inventory())):
            with self.subTest(field=key, value=value):
                self.assertFalse(fiber_alternatives(**{**request, key: value}))
        graph = pm_graph()
        graph.nodes["IN"] = replace(graph.nodes["IN"], wavelength_nm=399)
        data = graph.to_dict(True)
        node = next(n for n in data["nodes"] if n["id"] == "OUT1")
        beam = next(b for b in data["trace"]["beams"] if b["to"] == "OUT1.front")
        self.assertTrue(fiber_port_alternatives(node, data))
        beam["end"]["height_mm"] = 87.5
        self.assertFalse(fiber_port_alternatives(node, data))
        beam["end"].update(height_mm=62.5, diameter_mm=5)
        self.assertFalse(fiber_port_alternatives(node, data))

    def test_review_not_release(self):
        plan = laser_plan(build_graph(), inventory())
        self.assertFalse(plan["manufacturing_released"])
        rows = plan["mechanicalCandidates"]
        self.assertEqual(rows["PBS3A"]["kitId"], TAP)
        self.assertEqual(rows["PBS3B"]["candidateKitId"], RETURN)
        self.assertIsNone(rows["PBS3B"]["kitId"])  # 532 nm reference only
        self.assertEqual(rows["DP1_RETRO"]["kitId"], "adjustable-1-90")
        self.assertEqual(rows["HEIGHT"]["kitId"], "shift")
        self.assertEqual(rows["DP1_AOM"]["role"], "double_pass")
        self.assertEqual(rows["SP1_AOM"]["role"], "single_pass")
        self.assertIsNone(rows["DP1_AOM"]["kitId"])
        self.assertEqual(sum(v["count"] for v in rows.values() if v["kitId"] == STEER), 6)
        targets = plan["layoutTargets"]
        self.assertEqual({a["before"] for a in targets["shutterLinks"]},
                         {"SP1_COMP.a", "DP1_COMP.a", "DIR1_OUT_QH.a"})
        self.assertEqual(targets["pitchMm"], 25)
        self.assertEqual(rows["DP1_DUMP"]["kitId"], DUMP)
        self.assertTrue(plan["opticalDiagnostics"])
        self.assertEqual(kit_for(dict(type="PBS", params={})), "mt-cube-pbs-1inch-m1-r1")

    def test_cw_ceiling_mount_and_monitor(self):
        graph = build_graph()
        graph.nodes["TRUNK_DUMP"] = BeamDump(monitor_pd=True)
        for pitch, power, choice in [(25, 500, None), (12.5, 500, BLOCK), (25, 501, DUMP)]:
            plan = laser_plan(graph, inventory(), pitch=pitch, max_cw_mw=power)
            self.assertEqual(plan["layoutTargets"]["edgeOffsetMm"], 12.5)
            rows = plan["mechanicalCandidates"]
            self.assertEqual(rows["DP1_DUMP"]["kitId"], choice)
            self.assertEqual(rows["TRUNK_DUMP"]["kitId"], "compact-beam-dump-pd-bd1-r4")
            reasons = [r["reason"] for r in plan["review"]]
            self.assertEqual("WISH-LBC1-25MM-BASE" in reasons, choice is None)
        for ceiling in (99, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                laser_plan(graph, inventory(), max_cw_mw=ceiling)

    def test_wrong_wavelength_height_and_missing_kit(self):
        for nm in (399, 780):
            graph = laser_split(wavelength_nm=nm)
            inv = inventory()
            inv[1][STEER]["placementAllowed"] = False
            del inv[0]["adjustable-1-90"]
            plan = laser_plan(graph, inv, max_cw_mw=100)
            rows = plan["mechanicalCandidates"]
            self.assertIsNone(rows["PBS0"]["kitId"])
            self.assertIsNone(rows["SP1_FC.steering"]["kitId"])
            self.assertIsNone(rows["DP1_RETRO"]["kitId"])
            self.assertEqual(rows["DP1_DUMP"]["candidateKitId"], DUMP if nm == 399 else BLOCK)
        plan = laser_plan(laser_split(plane_height_mm=75), inventory())
        self.assertIsNone(plan["mechanicalCandidates"]["PBS0"]["kitId"])

    def test_actuation_and_actual_clear_aperture(self):
        graph = laser_split(branches=(("DIR", 0, 1),), diameter_mm=6)
        graph.nodes["ISO"] = replace(graph.nodes["ISO"], clear_aperture_mm=12)
        key = "PBS1A_HWP"
        graph.nodes[key] = replace(graph.nodes[key], aperture_inch=1)
        plan = laser_plan(graph, inventory())
        self.assertIn("check_clear_aperture_and_margin", [r["reason"] for r in plan["review"]])
        graph.nodes[key] = replace(graph.nodes[key], actuation="manual")
        rows = laser_plan(graph, inventory())["mechanicalCandidates"]
        self.assertEqual(rows[key]["kitId"], "new-waveplate-single")

    def test_explicit_coupling_mirrors(self):
        graph = laser_split(branches=(("DIR", 0, 1),))
        graph.nodes["DIR1_FC"] = FiberCoupler(steering_mirrors=0)
        data = graph.to_dict()
        link = next(e for e in data["links"] if e["v"] == "DIR1_FC.front")
        graph = OpticalGraph.from_dict({**data, "links": [e for e in data["links"] if e != link]})
        graph.add("first", SpatialFold(0, 90))
        graph.add("second", SpatialFold(0, -90))
        for a, b in [(link["u"], "first.a"), ("first.b", "second.a"), ("second.b", "DIR1_FC.front")]:
            graph.link(a, b, min_mm=50, max_mm=75)
        rows = laser_plan(graph, inventory())["mechanicalCandidates"]
        self.assertEqual({k for k, r in rows.items() if r["kitId"] == STEER}, {"first", "second"})

    def test_installed_cli_replays_trace(self):
        with TemporaryDirectory() as td:
            tmp = Path(td)
            lib = tmp / "core/library"
            lib.mkdir(parents=True)
            kits, slim, meta = inventory()
            for name, obj in (("catalog", dict(meta, kits=[{"id": k} for k in kits])),
                              ("catalog-ai-slim", dict(catalogVersion="test", kits=list(slim.values()))),
                              ("curation", {"fixture": True})):
                (lib / (name + ".json")).write_text(json.dumps(obj))
            trace = tmp / "trace.json"
            data = build_graph().to_dict(True)
            trace.write_text(json.dumps(data))
            cmd = [sys.executable, "-B", str(BOARD), str(trace), "--laser-aom-plan",
                   "--root", str(lib.parent), "-o", str(tmp / "out")]
            subprocess.run(cmd, cwd=tmp, check=True)
            self.assertEqual(json.loads((tmp / "out/laser-aom-plan.json").read_bytes())["catalogVersion"], "test")
            self.assertFalse((tmp / "out/project.zzoptics.json").exists())
            data["spans"][0]["exact_mm"] = 180  # Supplied trace still claims success.
            trace.write_text(json.dumps(data))
            result = subprocess.run(cmd, cwd=tmp, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"valid optical trace", result.stderr)


if __name__ == "__main__":
    unittest.main()
