"""Opt-in public catalog integration. Run after the Core design-only build."""
from dataclasses import replace
from itertools import combinations
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from layer2_challenges import challenge_2
from pm_graph_fixture import build_graph
from optical_graph import DualWaveplate, FiberCoupler, FiberSource, OpticalGraph, PBS
from optical_layout import run
from optical_layout.bridge_refactored import native
from optical_layout.footprints import overlaps
from optical_layout.lowering import lower, mirror_kit, xy
from optical_layout.stage_policy import evaluate


def unequal_split():
    """New branch labels, a different board, wavelength and unequal power targets."""
    g = OpticalGraph("unequal-780", default_plane_height_mm=62.5)
    g.add("origin", FiberSource(780, 1.51, pol="P", power_mw=4, connector="FC/APC"))
    g.add("wp", DualWaveplate(split_reflect_ratio=.25))
    g.add("splitter", PBS(1))

    def link(start, end, fold=False):
        g.link(start, end, min_mm=15, max_mm=400, can_fold=fold)

    link("origin.front", "wp.a")
    link("wp.b", "splitter.p1")
    for i in (2, 3):
        g.add(f"WP{i}", DualWaveplate(target_pol="P"))
        g.add(f"FC{i}", FiberCoupler(design_diameter_mm=1.51, required_pol="P"))
        link(f"splitter.p{i}", f"WP{i}.a", i == 3)
        link(f"WP{i}.b", f"FC{i}.front", True)
    return g


class NativePublic(unittest.TestCase):
    def setUp(self):
        if not os.environ.get("HKSOP_ROOT"):
            self.fail("Set HKSOP_ROOT to the public Core checkout after catalog build --design-only")
        self.enterContext(patch.dict(os.environ, {"HKSOP_LAYOUT_PROFILE": "public-manual"}))

    def check_project(self, graph, board, powers, pending, shift=0, policy="fixed"):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            run(graph, folder, board, 12.5, policy)

            def read(name):
                return json.loads((folder / name).read_bytes())

            report = read("verification.json")
            self.assertTrue(report["valid"])
            self.assertEqual(set(report["pendingCAD"]), pending)
            coverage = read("native-coverage.json")
            expected = {(e["from"], e["to"]) for e in coverage["requestedConnections"]}
            self.assertTrue(expected)
            self.assertEqual(expected, {tuple(e) for e in report["observedConnections"]})
            actual = read("board-optical-verification.json")["trace"]
            self.assertTrue(actual["valid"])
            self.assertEqual(set(actual["terminals"]), set(powers))
            for key, target in powers.items():
                terminal = actual["terminals"][key]
                self.assertAlmostEqual(terminal["power_mw"], target)
                self.assertEqual({beam["freq_shift_mhz"] for beam in terminal["beams"]}, {shift})
            measured = sorted(e["powerMw"] for e in report["trace"]["endpoints"] if e["reason"] == "coupled")
            self.assertEqual(len(measured), len(powers))
            for a, b in zip(measured, sorted(powers.values())):
                self.assertTrue(math.isclose(a, b, abs_tol=1e-8))
            ledger = read("step5_hole_ledger.json")
            self.assertFalse(ledger["beamCrossings"])
            self.assertFalse(ledger["wishes"])
            self.assertTrue(ledger["zeroEXED"])
            for left, right in combinations(ledger["nodes"].values(), 2):
                for a in left["operatorKeepout"]:
                    for b in right["operatorKeepout"]:
                        self.assertFalse(overlaps(list(map(xy, a["polygon"])),
                                                  list(map(xy, b["polygon"])), gap=-.001))
            with zipfile.ZipFile(folder / "native-design.zip") as package:
                self.assertIsNone(package.testzip())
                self.assertEqual(json.loads(package.read("verification.json")), report)
                self.assertFalse(report["manufacturing_released"])
            code = native("verify", folder / "project.zzoptics.json", folder / "replay.json")
            self.assertEqual(code, 0)
            self.assertEqual(read("replay.json"), report)
            return ledger

    def test_pm_532(self):
        ledger = self.check_project(build_graph(), "450x350", {"OUT1": 1, "OUT2": 1, "OUT3": 1}, set())
        self.assertEqual(ledger["nodes"]["H_STAGE2"]["kitId"], "new-waveplate-single")
        self.assertEqual(ledger["nodes"]["M_steer_OUT1_1"]["kitId"], "adjustable-1-45")

    def test_new_two_way_split(self):
        self.check_project(unequal_split(), "425x350", {"FC2": 1, "FC3": 3}, set())

    def test_double_pass_with_pending_datums(self):
        ledger = self.check_project(challenge_2(), "450x350", {"Camera": .8, "PM": 39.2},
                                    {"WISH-DATUM-AO", "WISH-DATUM-Camera"}, shift=200, policy="auto")
        self.assertEqual(ledger["nodes"]["End"]["kitId"], "adjustable-1-90")

    def test_explicit_drive_never_silently_changed(self):
        g = build_graph()
        g.nodes["H_STAGE2"] = replace(g.nodes["H_STAGE2"], actuation="motorized")
        data = g.to_dict(True)
        with self.assertRaisesRegex(ValueError, "public-manual"):
            lower(data, evaluate(data, "fixed"))
        with patch.dict(os.environ, {"HKSOP_LAYOUT_PROFILE": "default"}):
            self.assertNotEqual(mirror_kit(True), "adjustable-1-45")


if __name__ == "__main__":
    unittest.main()
