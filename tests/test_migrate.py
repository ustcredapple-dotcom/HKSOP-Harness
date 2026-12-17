"""Synthetic fixtures only. No external projects or network are required."""
from copy import deepcopy
from fractions import Fraction
import unittest

from architecture.migrate import BOARD, GRAPH, migrate, restore
from language.hksop07 import period_core as core


def project():
    return dict(format=BOARD, version=1, catalogVersion="v1",
                catalogReferenced=[dict(id="kit", revision="e")],
                layout=dict(board={"pitchMm": 12.5}, instances=[
                    dict(id="A", xMm=25, kitId="kit", optics={"elementType": "mirror"}),
                    dict(id="B", xMm=50, kitId="kit")]))


def loop():
    nodes = [
        dict(id="S", type="LaserSource", ports=["front"]),
        dict(id="P", type="PBS", ports=["p1", "p2", "p3", "p4"]),
        dict(id="T", type="TargetPlane", ports=["a"]),
        dict(id="R", type="TargetPlane", ports=["a"]),
        dict(id="A", type="AOM", ports=["a", "b"], params={"order": 1}),
        dict(id="M", type="RetroMirror", ports=["m"]),
    ]
    links = [dict(id=str(i), u=a, v=b, bidirectional=both, resolved_air_mm=11.2)
             for i, (a, b, both) in enumerate([
                 ("S.front", "P.p1", False), ("P.p2", "T.a", False),
                 ("P.p3", "A.a", True), ("A.b", "M.m", True), ("P.p4", "R.a", False)])]
    beams = []
    for idx, reverse in [(0, False), (1, False), (2, False), (3, False),
                         (3, True), (2, True), (4, False)]:
        a, b = ("v", "u") if reverse else ("u", "v")
        beams.append({"link_id": str(idx), "from": links[idx][a], "to": links[idx][b]})
    return dict(format=GRAPH, nodes=nodes, links=links, trace=dict(valid=True, beams=beams))


class TestMigration(unittest.TestCase):
    def test_round_trip(self):
        for raw in (project(), loop()):
            original = deepcopy(raw)
            imported = migrate(raw)
            self.assertEqual(raw, original)
            self.assertEqual(imported["mode"], "intent")
            core.validate(imported)
            with self.assertRaises(ValueError):
                core.validate(imported, resolved=True)
            self.assertEqual(restore(core.loads(core.dumps(imported))), raw)
            imported["maps"].clear()
            self.assertEqual(restore(imported), original)
            raw = core.loads(core.dumps(raw))
            self.assertEqual(restore(migrate(raw)), raw)

    def test_two_pass_and_branch(self):
        result = migrate(loop())
        maps = result["maps"]
        info = result["meta"]["migration"]
        self.assertEqual(info["geometry"], "unknown")
        self.assertFalse(info["manufacturing_released"])
        self.assertEqual(info["devices"]["A"]["bench_op"], "bench_aom")
        p = info["devices"]["P"]["visits"]
        self.assertEqual(len(maps[p["forward"]]["out"]), 2)
        self.assertEqual(len(maps[p["return"]]["out"]), 1)
        a = info["devices"]["A"]["visits"]
        self.assertEqual([maps[k]["hardware"] for k in a.values()], ["A", "A"])
        self.assertEqual(len(info["devices"]["M"]["visits"]), 1)
        self.assertEqual(len(info["beam_indices"]), 7)
        returning = [m for m in maps.values() if m["op"] == "Propagation"
                     and m["params"]["direction"] == "reverse"]
        self.assertEqual({m["params"]["from"] for m in returning}, {"M.m", "A.a"})
        self.assertEqual(returning[0]["params"]["length_mm"], 11.2)
        self.assertFalse(info["unresolved_routes"])

    def test_unknown_pass_and_multiplexed_link(self):
        raw = loop()
        raw["trace"]["beams"].pop(1)
        raw["trace"]["beams"].append(deepcopy(raw["trace"]["beams"][-1]))
        info = migrate(raw)["meta"]["migration"]
        self.assertEqual(len(info["unresolved_routes"]), 1)
        self.assertEqual(len(info["beam_indices"]), 7)
        self.assertIn([5, 6], info["beam_indices"].values())

    def test_geometry_never_infers_optical_links(self):
        raw = project()
        raw["layout"]["instances"][0]["yMm"] = Fraction(1, 8)
        d = migrate(raw)
        info = d["meta"]["migration"]
        self.assertEqual(info["devices"]["A"]["placement"]["kitId"], "kit")
        self.assertEqual(info["board"]["pitchMm"], 12.5)
        self.assertEqual(info["connectivity"], "unknown")
        self.assertEqual(list(d["maps"]), ["SYS"])
        self.assertEqual(restore(d), raw)
        raw["layout"]["planningConnections"] = [{"from": "A", "to": "B"}]
        d = migrate(raw)
        self.assertEqual(d["meta"]["migration"]["connectivity"], "planning_only")
        self.assertIsNone(d["maps"]["P0"]["params"]["length_mm"])

    def test_planned_reciprocal_and_unresolved_feedback(self):
        d = project()
        d["layout"]["instances"].append(dict(id="C"))
        def plan(edges):
            d["layout"]["planningConnections"] = [{"from": a, "to": b} for a, b in edges]
            return migrate(d)["meta"]["migration"]
        self.assertEqual(len(plan(["AB", "BC", "CB", "BA"])["beam_indices"]), 4)
        self.assertEqual(plan(["AB", "BC", "CA"])["connectivity"], "unknown")

    def test_reject_unsupported_or_inconsistent_input(self):
        for edit in (lambda x: x["nodes"].append(x["nodes"][0]),
                     lambda x: x["links"][0].update(v="P.p9"),
                     lambda x: x["links"][0].update(resolved_air_mm=-1),
                     lambda x: x["trace"]["beams"][0].update(to="P.p2")):
            raw = loop()
            edit(raw)
            with self.assertRaises(ValueError):
                migrate(raw)
        with self.assertRaises(ValueError):
            migrate(dict(project(), version=2))
        with self.assertRaises(ValueError):
            restore({"format": core.FORMAT})


if __name__ == "__main__":
    unittest.main()
