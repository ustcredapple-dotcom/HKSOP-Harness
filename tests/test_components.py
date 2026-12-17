"""Offline catalogue checks plus native Language 0.7 compile and solve."""
import json
from components.selection import suggest
from fractions import Fraction as Q
from pathlib import Path
import unittest
from urllib.parse import urlparse

from components import catalog, native_lens, native_mount, select
from language.hksop06.lang_core import dumps, loads
from language.hksop07 import compile07, ray_gain, solver_periodic

BASE = Path(__file__).resolve().parents[1] / "components"


class TestComponents(unittest.TestCase):
    def test_coverage_and_provenance(self):
        parts = catalog()
        self.assertEqual({v["kind"] for v in parts.values()},
                         set("mirror lens hwp qwp pbs aom isolator coupler dump mount sampler".split()))
        for sku, row in parts.items():
            with self.subTest(sku=sku):
                self.assertEqual(sku, row["sku"])
                u = urlparse(row["source"])
                self.assertEqual(u.scheme, "https")
                self.assertIn(u.hostname, {"lbtek.com", "www.lbtek.com", "en.lbtek.com", "m.lbtek.com"})
                if row["kind"] != "mount":
                    self.assertEqual(row["brand"], "LBTEK")
                    lo, hi = row["band_nm"]
                    for w in (lo, hi):
                        self.assertIn(sku, select(row["kind"], w))
                    self.assertNotIn(sku, select(row["kind"], hi + 1))

    def test_band_edges_and_single_lines(self):
        self.assertEqual(select("mirror", 399, diameter_mm=25.4), ["BDM1-UVA"])
        self.assertNotIn("BDM1-A", select("mirror", Q("399.99")))
        self.assertIn("BDM1-A", select("mirror", 400))
        self.assertNotIn("PBS24-399", select("pbs", 399.01))
        self.assertIn("PBS22-935-SP", select("pbs", 935, edge_mm=12.7))
        self.assertEqual(select("qwp", 369, min_clear_mm=15), ["SAQWP25-325-1200-M"])
        self.assertEqual(select("hwp", 399, sleeve="SM05"), ["SAHWP13-325-1200-M"])
        self.assertEqual(select("isolator", 399), ["ISO405-3-1.5W"])
        self.assertEqual(select("dump", 399), ["LBT1"])
        self.assertNotIn("LBC1", select("dump", 369))
        self.assertEqual(select("coupler", 935, focal_mm=4.6), ["ADFCB-4.6-APC"])
        self.assertEqual(select("aom", 399, rf_mhz=100), ["AOM10-399-100"])
        for wave in (369, 553, 556, 935):
            self.assertEqual(select("aom", wave), [])

    def test_fail_closed(self):
        for invalid in (None, float("nan"), float("inf"), False, 0, -1):
            self.assertEqual(select("mirror", invalid), [])
        for filters in ({"rf_mhz": None}, {"efficiency": 0}, {"clear_mm": True},
                        {"min_efficiency": 0}, {"bad": 1}, {"min_clear_mm": 2}):
            self.assertEqual(select("aom", 399, **filters), [])
        c = catalog()
        c["LBC1"]["band_nm"][0] = 10
        self.assertEqual(catalog()["LBC1"]["band_nm"][0], 400)

    def test_proxy_preserves_identity(self):
        rows = catalog()
        for key in ("LOUC1-DR", "LOUC1-LL", "LOUC2-DL"):
            mount = rows[key]
            self.assertEqual(mount["brand"], "Kungshu")
            self.assertFalse(mount["proxy_verified"])
            self.assertIsNone(mount["motor_steps_per_turn"])
            self.assertIsNone(mount["lock_error_urad"])
            ref = rows[mount["proxy_sku"]]
            self.assertEqual(ref["brand"], "LBTEK")
            for field in ("travel_deg", "deg_per_turn", "diameter_mm", "source"):
                self.assertEqual(mount[field], ref[field])
            self.assertIn(key, select("mount", None, diameter_mm=ref["diameter_mm"]))

    def test_native_steering(self):
        graph, lib = (loads((BASE / name).read_text(encoding="utf-8"))
                      for name in ("steering.json", "steering-components.json"))
        m = graph["meta"]
        self.assertIn(m["mirror"], select("mirror", m["wavelength_nm"],
                                       diameter_mm=catalog()[m["mount"]]["diameter_mm"]))
        self.assertEqual(m["proxy_sku"], catalog()[m["mount"]]["proxy_sku"])
        case = compile07.compose(graph, models=[ray_gain], catalogs=[lib])
        r = solver_periodic.solve(compile07.lower(loads(dumps(case))))
        self.assertEqual(r["witness"], {"tipA": 10})
        self.assertEqual(r["fields"]["O.da"]["coeff"], {"tipA": 2})
        self.assertEqual(r["accept"], [])

    def test_mount_turns(self):
        d = loads((BASE / "steering.json").read_text(encoding="utf-8"))
        pack = native_mount("LOUC1-DR", ["M"], turns=Q(1, 100))
        case = compile07.compose(d, models=[ray_gain], catalogs=[loads(dumps(pack))])
        r = solver_periodic.solve(compile07.lower(case))
        # 0.01 turns × 0.4 deg/turn × two on reflection.
        self.assertAlmostEqual(float(r["fields"]["O.da"]["value"]), 139.62634016)
        self.assertEqual(r["witness"], {"tip": 10})
        self.assertEqual(r["noise"], [])
        for opts in ({"turns":11}, {"limit_urad":70000}, {"turns":1,"limit_urad":100}):
            with self.assertRaises(ValueError):
                native_mount("LOUC1-DR", ["M"], **opts)

    def test_routed_selection(self):
        data = {"nodes": [{"type":"LaserSource", "id":"S", "params":{"wavelength_nm":399}}],
                "trace": {"beams": [{"from":"S.front", "to":"A.a", "link_id":"P",
                       "start":{"diameter_mm":1, "power_mw":100, "wavelength_nm":399},
                       "end":{"diameter_mm":0.4, "power_mw":100, "wavelength_nm":399}}]}}
        project = {"parts":[{"id":"S","type":"LaserSource"},
                            {"id":"F","type":"Steer","size":[36,36,36]},
                            {"id":"A","type":"AOM","params":{"rf_mhz":100,"active_aperture_mm":1}},
                            {"id":"QH","type":"DualWaveplate","params":{"aperture_inch":1}},
                            {"id":"B","type":"PBS","params":{"aperture_inch":0.5}},
                            {"id":"ISO","type":"Isolator","apertureMm":4.5}],
                   "paths":[{"id":"P","nodes":["S","F","A"],"wavelength_nm":399}]}
        result = suggest(data, project)
        json.dumps(result, allow_nan=False)
        self.assertFalse(result["manufacturing_released"])
        self.assertEqual(result["unresolved"], ["B","ISO"])
        self.assertEqual(result["items"]["A"]["skus"], ["AOM10-399-100"])
        self.assertEqual(result["items"]["F"]["skus"], ["BDM05-UVA","BDM1-UVA"])
        self.assertEqual(result["items"]["QH"]["skus"], ["SAQWP25-325-1200-M","SAHWP25-325-1200-M"])
        self.assertEqual(result["items"]["A"]["requirements"]["beam_diameter_mm"], 0.4)
        self.assertEqual(result["items"]["F"]["requirements"]["beam_diameter_mm"], 1)
        project["parts"][2]["params"]["rf_mhz"]=80
        self.assertIn("rf_mhz", suggest(data,project)["items"]["A"]["reasons"])
        project["parts"][2]["params"]["active_aperture_mm"]=4
        self.assertIn("clear_aperture_mm", suggest(data,project)["items"]["A"]["reasons"])

    def test_splitter_and_mismatch(self):
        data={"nodes":[{"id":"S","type":"LaserSource","params":{"wavelength_nm":556}}]}
        project={"parts":[
            {"id":"BS","type":"NPBS","params":{"aperture_inch":0.5,"reflect_ratio":0.1}},
            {"id":"plate","type":"SamplerPlate","params":{"aperture_inch":0.5,"reflect_ratio":0.1}},
            {"id":"wrong","type":"AOM","params":{"rf_mhz":100}},
            {"id":"other","type":"FiberCoupler","params":{"connector":"FC/PC"}},
            {"id":"too_much","type":"BeamDump","ratingMw":50001}]}
        result=suggest(data,project)
        self.assertEqual(result["items"]["BS"]["skus"], ["BS1219-A"])
        self.assertEqual(result["unresolved"], ["other","plate","too_much","wrong"])
        self.assertEqual(select("sampler", 935, reflect_ratio=0.5), ["BS1255-B"])

    def test_native_lens(self):
        d = {"format":"HKSOP/0.7", "id":"test", "mode":"candidate", "root":"L",
             "vectors":{"I":{"v":{"dx":1,"da":0}}, "O":{}},
             "maps":{"L":{"op":"lens","in":["I"],"out":["O"]}}}
        for sku, item in catalog().items():
            if item["kind"] != "lens":
                continue
            with self.subTest(sku=sku):
                lib = native_lens(sku, item["band_nm"][0], ["L"])
                case = compile07.compose(d, models=[ray_gain], catalogs=[lib])
                r = solver_periodic.solve(compile07.lower(case))
                self.assertEqual(r["fields"]["O.da"]["value"], -Q(1000) / item["focal_mm"])
        with self.assertRaises(ValueError):
            native_lens("CX10611-A", 399, ["L"])
        with self.assertRaises(ValueError):
            native_lens("BDM1-UVA", 399, ["L"])


if __name__ == "__main__":
    unittest.main()
