"""Planar audit, finite search, independent branch controls and SVG interoperability."""
from copy import deepcopy
import json
from math import dist, sqrt
import unittest
from xml.etree.ElementTree import fromstring

from architecture.placement import fanout_layout, layout, svg


def fold():
    return {
        "board_mm":[180,160], "gap_mm":2, "margin_mm":3,
        "nodes":[
            {"id":"L", "kind":"source", "center_mm":[20,20], "size_mm":[12,12],
             "ports":{"out":{"offset_mm":[6,0],"angle_deg":0}}},
            {"id":"M", "kind":"mirror", "turn_deg":90, "size_mm":[12,12]},
            {"id":"F", "kind":"coupler", "center_mm":[106,120], "size_mm":[12,12],
             "in_angle_deg":90},
        ],
        "edges":[
            {"from":"L.out","to":"M","lengths_mm":[10,50,80]},
            {"from":"M","to":"F","length_mm":100},
        ],
    }


class Placement(unittest.TestCase):
    def test_fold_and_rigid_ports(self):
        spec = fold()
        before = deepcopy(spec)
        r = layout(spec)
        self.assertEqual(spec, before)
        self.assertEqual(r["state"], "pass")
        self.assertEqual(r["evaluated"], 4)
        self.assertEqual(r["routes"][0]["points_mm"], [[26,20],[106,20]])
        self.assertEqual(r["routes"][1]["angle_deg"], 90)
        self.assertFalse(r["manufacturing_released"])
        json.dumps(r, allow_nan=False)
        spec["nodes"][1]["turn_deg"] = -90
        self.assertEqual(layout(spec)["state"], "fail")

    def test_budget_and_interval(self):
        spec = fold()
        spec["budget"] = 2
        self.assertEqual(layout(spec)["state"], "unknown")
        del spec["budget"]
        spec["edges"][0].pop("lengths_mm")
        spec["edges"][0].update(min_mm=35,max_mm=95)
        spec["edges"][1].pop("length_mm")
        self.assertEqual(layout(spec)["state"], "unknown")
        spec["step_mm"] = 5
        self.assertEqual(layout(spec)["state"], "pass")

    def test_non_cardinal_reversed_search(self):
        spec = {"board_mm":[150,150], "nodes":[
            {"id":"L","kind":"source","size_mm":[10,10]},
            {"id":"F","kind":"coupler","size_mm":[10,10],"center_mm":[100,100]}],
            "edges":[{"from":"L","to":"F","angle_deg":45,"length_mm":80*sqrt(2)}],
            "distances":[{"from":"L","to":"F","axis":"x","distance_mm":80}]}
        r = layout(spec)
        self.assertEqual(r["state"], "pass")
        self.assertAlmostEqual(r["routes"][0]["points_mm"][0][0],20)
        spec["distances"][0]["distance_mm"] = 79
        self.assertEqual(layout(spec)["state"], "fail")

    def test_clearance_collision_and_board(self):
        for xy, issue in (([108,120],"clash"), ([179,95],"outside board"), ([114,65],"obstruction")):
            d = fold()
            d["nodes"].append({"id":"Z","kind":"keepout","size_mm":[12,12],"center_mm":xy})
            d["edges"][1]["radius_mm"] = 3
            r=layout(d)
            self.assertEqual(r["state"],"fail")
            self.assertIn(issue,str(r["issues"]))

    def test_branch_and_alternative_positions(self):
        d = fold()
        d["nodes"][1].pop("turn_deg")
        d["nodes"][1].update(kind="pbs",positions_mm=[[60,20],[106,20]])
        d["nodes"].append({"id":"T","kind":"coupler","size_mm":[10,10]})
        d["edges"].append({"from":"M","to":"T","angle_deg":0,"length_mm":50})
        r=layout(d)
        self.assertEqual(r["state"],"pass")
        self.assertEqual(r["routes"][-1]["points_mm"][-1], [156,20])

    def test_one_to_many_patterns(self):
        for n in (1,2,3,4,5):
            for steer in (False,True):
                for ind in (False,True):
                    with self.subTest(n=n,steer=steer,ind=ind):
                        r = fanout_layout(n, [450,350], 100, independent=ind, steering=steer)
                        self.assertEqual(r["state"], "pass", r)
                        self.assertEqual(len(r["outputs"]), n)
                        self.assertEqual(len(r["routes"]), len(r["parts"])-1)
                        self.assertTrue(all(f["direction"] == [1,0] for f in r["outputs"]))
                        if n >= 2:
                            self.assertEqual(dist(*(f["center_mm"] for f in r["outputs"][-2:])),100)
                        self.assertEqual(sum(p["kind"]=="mirror" for p in r["parts"]), 1+2*n*steer)
                        self.assertEqual(sum(p["kind"]=="dump" for p in r["parts"]), n*ind)
                        self.assertEqual(sum(p["kind"]=="gate" for p in r["parts"]), n*ind)
                        for e in r["routes"]:
                            self.assertAlmostEqual(e["length_mm"], dist(*e["points_mm"]))
                            if e["to"].startswith("F"):
                                self.assertEqual(e["angle_deg"],0)
                        self.assertFalse(r["manufacturing_released"])
                        fromstring(svg(r))

    def test_requested_output_geometry(self):
        positions = [[300,90],[350,195],[350,295]]
        r=fanout_layout(3,output_positions_mm=positions,steering=True,independent=True)
        self.assertEqual(r["state"],"pass")
        self.assertEqual([p["center_mm"] for p in r["outputs"]],positions)
        positions[-1][1] = 294
        self.assertEqual(fanout_layout(3,output_positions_mm=positions)["state"],"fail")
        for d in ("+y","-x","-y"):
            r=fanout_layout(3,direction=d)
            self.assertEqual(r["state"],"pass")
            self.assertEqual(r["outputs"][0]["direction"],
                             {"+y":[0,1],"-x":[-1,0],"-y":[0,-1]}[d])

    def test_explicit_failures(self):
        self.assertEqual(fanout_layout(5, [100,100])["state"],"fail")
        self.assertEqual(fanout_layout(3,spacing_mm=5)["state"],"fail")
        self.assertEqual(fanout_layout(9,[600,700])["state"],"pass")
        self.assertEqual(fanout_layout(3,sizes={"P1":[100,300]})["state"],"fail")
        self.assertEqual(fanout_layout(3,[80,350],independent=True,budget=1)["state"],"unknown")
        for v in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                fanout_layout(v)

    def test_unknown_constraints_do_not_pass(self):
        d = fold()
        d["edges"][0]["exact_length_mm"] = 95
        with self.assertRaises(ValueError):
            layout(d)
        with self.assertRaises(ValueError):
            layout(dict(fold(), target_distance=90))

    def test_escape(self):
        d = fold()
        d["nodes"][0]["id"] = "L<&>"
        d["edges"][0]["from"] = "L<&>.out"
        art = svg(layout(d))
        self.assertIn("L&lt;&amp;&gt;", art)
        fromstring(art)


if __name__ == "__main__":
    unittest.main()
