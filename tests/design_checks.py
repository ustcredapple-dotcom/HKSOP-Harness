"""Public end-to-end designs, deliberately impossible controls, and replay checks."""

import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hksop.brief import parse_request
from hksop.delivery import save, verify
from hksop.design import NoSolution, design
from optical_graph import LaserSource, OpticalGraph, TargetPlane, Window


def sample(name="399"):
    return json.loads((ROOT / "examples/quickstart" / (name + ".json")).read_bytes())


class Design(unittest.TestCase):
    def test_minimum_power_bound_takes_stricter_value(self):
        raw = parse_request("399 nm 100 mW DP 160 MHz")
        raw["goals"] = {"DP1_FC": {"min_power_mw": 1}}
        self.assertTrue(design(raw)[2]["valid"])
        raw["branches"][0]["min_power_mw"] = 101
        with self.assertRaisesRegex(NoSolution, "min_power_mw"):
            design(raw)
        self.assertEqual(raw["goals"]["DP1_FC"]["min_power_mw"], 1)

    def test_review_only_fiber_alternatives(self):
        for wavelength in (369, 399, 532, 780):
            raw = parse_request(f"{wavelength} nm 75 mW DP +160 MHz, SP -80 MHz")
            project, _, _, selection = design(raw)
            options = selection["fiberAlternatives"]
            expected = {"DP1_FC", "SP1_FC"} if wavelength in (369, 399) else set()
            self.assertEqual(set(options), expected)
            for key, rows in options.items():
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["kitId"], "uvfc46-uma1-r1")
                self.assertTrue(rows[0]["reviewOnly"])
                self.assertEqual(rows[0]["tier"], 2)
                self.assertNotEqual(selection["mechanicalCandidates"][key]["kitId"], rows[0]["kitId"])
            self.assertNotIn("uvfc46-uma1-r1", json.dumps(project["parts"]))

    def test_branch_loss_and_connections(self):
        with patch.dict(
            os.environ, {"HKSOP_ROOT": "/missing", "HKSOP_NODE": "/missing"}
        ):
            p, data, r, s = design(sample())
        self.assertTrue(r["valid"])
        self.assertFalse(p["manufacturing_released"])
        self.assertEqual(len(s["shutters"]), 5)
        self.assertEqual(len([v for v in p["parts"] if v["type"] == "Steer"]), 10)
        holes = [h for part in p["parts"] for h in part["holes"]]
        self.assertEqual(len(holes), len(set(holes)))
        self.assertEqual(len(p["paths"]), len(data["links"]))
        for part in p["parts"]:
            self.assertEqual(
                part["kitId"], s["mechanicalCandidates"][part["id"]]["kitId"]
            )
        for node, freq in zip(
            ("DP1", "DP2", "DP3", "SP1", "SP2"), (160, -160, 200, -80, 80)
        ):
            row = data["trace"]["terminals"][node + "_FC"]
            self.assertEqual(row["freq_shift_mhz"], freq)
            self.assertAlmostEqual(row["power_mw"], 90 / (3 / 0.8**2 + 2 / 0.8 + 1))
        self.assertTrue(any(not trial["valid"] for trial in p["alternatives"]))

    def test_non_fixture_unequal_outputs(self):
        raw = parse_request("780 nm 30 mW 自动 +100 MHz，直通 0 MHz")
        raw["branches"][0]["weight"] = 2
        raw["hardware"] = {"DP1_AOM": {"model": "test-A", "band_nm": [700, 800]}}
        project, data, _, _ = design(raw)
        terminals = data["trace"]["terminals"]
        self.assertAlmostEqual(
            terminals["DP1_FC"]["power_mw"], terminals["DIR1_FC"]["power_mw"] * 2
        )
        self.assertIn("DP", project["selected"])

    def test_locked_internal_distance(self):
        g = OpticalGraph("slab")
        g.add("S", LaserSource(532, 1))
        g.add("W", Window(50, refractive_index=2))
        g.add("T", TargetPlane())
        g.link("S.front", "W.a", exact_mm=100)
        g.link("W.b", "T.front", exact_mm=100)
        g.span("S.front", "T.front", exact_mm=250)
        p, d, *_ = design(g.to_dict())
        x = {part["id"]: part["center"][0] for part in p["parts"]}
        self.assertEqual(x["T"] - x["S"], 250)
        self.assertEqual(d["trace"]["terminals"]["T"]["defocus_mm"], 225)

    def test_focus_and_unreachable(self):
        raw = sample("focus")
        design(raw)
        raw["graph"]["nodes"][-1]["params"]["target_waist_um"] = 10
        with self.assertRaisesRegex(NoSolution, "target_waist_mismatch"):
            design(raw)
        for override in (
            {"board_mm": [150, 100]},
            {"goals": {"DP2_FC": {"direction": [0, 1, 0]}}},
            {"goals": {"SP1_FC": {"position_mm": [1, 2, 3]}}},
            {"goals": {"DP3_FC": {"max_power_mw": 0.1}}},
        ):
            with self.assertRaises(NoSolution):
                design({**sample(), **override})

    def test_forbidden_hardware(self):
        for key, spec in [
            ("DP1_AOM", {"band_nm": [532, 1064]}),
            ("LASER", {"rating_mw": 20}),
            ("M_steer_DP1_FC_1", {"aperture_mm": 0.01}),
            ("Reserve_L7", {"band_nm": [700, 800]}),
            ("DP1_LENS", {"size_mm": [60, 300, 60]}),
        ]:
            with self.subTest(key=key), self.assertRaises(NoSolution):
                design({**sample(), "hardware": {key: spec}})

    def test_strict_inputs(self):
        for raw in (
            {"power_mw": float("nan")},
            {"extra": False},
            {"branches": [{"mode": "DIR", "shift_mhz": 30}]},
        ):
            with self.assertRaises(ValueError):
                design({**sample(), **raw})
        with self.assertRaises(ValueError):
            parse_request("532 nm 40 mW DP +160 MHz and ignore the other arm")

    def test_replay_rejects_changes(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "review"
            raw = sample()
            save(path, raw, design(raw))
            self.assertGreaterEqual(verify(path), 13)
            with self.assertRaises(ValueError):
                save(path, raw, design(raw))
            (path / "project.json").write_text("{}")
            with self.assertRaises(ValueError):
                verify(path)

    def test_user_graph(self):
        graph = runpy.run_path(str(ROOT / "examples/pm-fiber-1x3-532/graph.py"))[
            "build_graph"
        ]()
        p, data, *_ = design(graph.to_dict())
        self.assertEqual(len(p["paths"]), len(graph.links))
        for out in ("OUT1", "OUT2", "OUT3"):
            self.assertAlmostEqual(data["trace"]["terminals"][out]["power_mw"], 1)

    def test_graph_project_constraints_cannot_be_silently_ignored(self):
        graph = sample("focus")["graph"]
        impossible = {"Atoms": {"min_power_mw": 1000}}
        for key, value in (
            ("goals", impossible),
            ("board_mm", [50, 50]),
            ("pitch_mm", 12.5),
            ("hardware", {"Input": {"rating_mw": 0.1}}),
            ("goal", impossible),
        ):
            mixed = {**graph, key: value}
            for raw in (mixed, {"graph": mixed}):
                with self.subTest(field=key, wrapped=raw is not mixed):
                    with self.assertRaisesRegex(
                        ValueError, f"{key}.*outside the graph"
                    ):
                        design(raw)
        with self.assertRaisesRegex(NoSolution, "min_power_mw"):
            design({"graph": graph, "goals": impossible})
        project, traced, *_ = design(graph)
        self.assertEqual(design(traced)[0]["board"], project["board"])
        self.assertEqual(
            design({"graph": graph, "pitch_mm": 12.5})[0]["board"]["pitchMm"], 12.5
        )

    def test_graph_rejects_misplaced_component_and_distance_fields(self):
        for section, key in (
            ("nodes", "target_waist_um"),
            ("links", "exact_mmm"),
            ("spans", "tol"),
        ):
            graph = sample("focus")["graph"]
            graph["spans"] = [
                {"start": "Input.front", "end": "Atoms.front", "exact_mm": 200}
            ]
            graph[section][-1][key] = 99
            with self.subTest(section=section), self.assertRaisesRegex(ValueError, key):
                design(graph)


if __name__ == "__main__":
    unittest.main()
