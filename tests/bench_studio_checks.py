"""Run python3 -B tests/bench_studio_checks.py against the public package."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from hksop import studio
from architecture.database import Design
from architecture.examples import read_example
from architecture.pipeline import compile_case, evaluate
from language.hksop07.period_core import loads, validate


def waveplate():
    state = {"power": 10, "s1": 10, "s2": 0, "s3": 0}
    return {"format": "HKSOP/0.7", "mode": "candidate", "id": "spin", "root": "H",
            "vectors": {"I": {"v": state}, "O": {}},
            "maps": {"H": {"op": "bench_hwp", "in": ["I"], "out": ["O"],
                           "params": {"fields": list(state), "axis": 11.25}}}}


class LanguageEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = studio.create_server()
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join(timeout=5)

    def request(self, doc, route="/api/language", **overrides):
        headers = {"Origin": self.server.origin, "Content-Type": "application/json",
                   "X-HKSOP-Token": self.server.key}
        headers.update(overrides)
        data = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
        connection = HTTPConnection(*self.server.server_address, timeout=10)
        try:
            connection.request("POST", route, data, headers)
            response = connection.getresponse()
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_editor_and_exact_download(self):
        page = self.server.page.decode()
        for marker in ('id="languageTab"', 'id="document07"', 'id="compiled07"',
                       'id="briefPanel"', 'id="lang"', 'id="preview"',
                       'nonce="' + self.server.nonce + '"', "/api/language"):
            self.assertIn(marker, page)
        self.assertNotIn("innerHTML", page)
        status, reply = self.request(waveplate())
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["scope"], "working_point_only")
        self.assertFalse(reply["manufacturing_released"])
        self.assertAlmostEqual(reply["outputs"]["O"]["s1"], 50 ** 0.5)
        self.assertEqual(json.loads(reply["compiled_json"]), reply["compiled"])
        self.assertIn("$q", reply["compiled_json"])
        validate(loads(reply["compiled_json"]), resolved=True)
        self.assertEqual(reply["compiled"]["maps"]["H"]["op"], "expr")

    def test_sample(self):
        status, doc = self.request({}, "/api/language/example")
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["format"], "HKSOP/0.7")
        status, reply = self.request(doc)
        self.assertEqual(status, 200, reply)
        self.assertEqual(len(reply["outputs"]), 3)
        for beam in reply["outputs"].values():
            self.assertEqual(beam["lambda"], 556)
            self.assertAlmostEqual(beam["power"], 10)
        self.assertTrue(all(c["satisfied"] for c in reply["comparisons"]))

    def test_proposal_example_download_and_replay(self):
        for marker in ('id="load399"', 'id="design07"', "Power control rank", "layout07",
                       "/api/language/requirements", "/api/language/propose", "point?.design_json"):
            self.assertIn(marker, self.server.page.decode())
        status, spec = self.request({}, "/api/language/requirements")
        self.assertEqual(status, 200, spec)
        self.assertEqual(spec, json.loads(read_example("requirements-399.json")))
        spec["document"]["meta"]["stamp"] = 2**53 + 1
        status, result = self.request(spec, "/api/language/propose")
        self.assertEqual(status, 200)
        self.assertEqual(result["kind"], "proposal")
        self.assertEqual((result["state"], result["nominal"]), ("unknown", "pass"))
        self.assertFalse(result["manufacturing_released"])
        self.assertEqual(result["rank"], 3)
        self.assertEqual(set(result["output_mw"]), {"A", "B", "C"})
        self.assertAlmostEqual(sum(result["output_mw"].values()), 80)
        self.assertAlmostEqual(result["angles_deg"]["H2"], 22.5)
        self.assertTrue(result["layout"]["routes"])
        self.assertEqual(result["layout"]["dimensions"], spec["requirements"]["board_mm"])
        self.assertIn("unresolved", result)
        record = Design.from_dict(loads(result["design_json"]))
        self.assertEqual(record.document["meta"]["stamp"], 2**53 + 1)
        self.assertEqual(record.requirements, spec["requirements"])
        self.assertEqual(record.view("analysis")["rank"], result["rank"])
        point = evaluate(compile_case(record.document, ["bench@1"]))
        for port, power in result["output_mw"].items():
            self.assertAlmostEqual(point["outputs"][port]["power"], power)

    def test_proposal_unresolved_and_power_conflict(self):
        spec = json.loads(read_example("requirements-399.json"))
        source = spec["document"]["vectors"]["I"]["v"]
        source["lambda"] = 250
        status, result = self.request(spec, "/api/language/propose")
        self.assertEqual(status, 200)
        self.assertTrue(result["unresolved"])
        self.assertEqual(result["state"], "unknown")
        source["power"] = 40
        status, result = self.request(spec, "/api/language/propose")
        self.assertEqual(status, 200)
        self.assertEqual(result["state"], "fail")
        self.assertEqual(result["reason"], "passive_power_bound")
        self.assertEqual(result["required_mw"], 60)
        self.assertNotIn("design_json", result)
        self.assertFalse(result["manufacturing_released"])

    def test_proposal_limits(self):
        sample = json.loads(read_example("requirements-399.json"))
        doc = sample["document"]
        req = sample["requirements"]
        self.assertEqual(self.request({"path": "../"}, "/api/language/requirements")[0], 400)
        for invalid in (waveplate(), {"file": "requirements-399.json"},
                        dict(sample, models=["custom"]), dict(sample, document=waveplate()),
                        dict(sample, document=dict(doc, maps={"F": {"op": "expr", "in": ["I"], "out": []}})),
                        dict(sample, requirements=dict(req, budget=4097)),
                        dict(sample, requirements=dict(req, budget=True)),
                        dict(sample, requirements=dict(req, plugin="custom")),
                        dict(sample, document=dict(doc, constraints=doc["constraints"] * 22)),
                        dict(sample, document=dict(doc, maps={"F": dict(doc["maps"]["F"], out=["A"]*13)})),
                        b'{"x":1,"x":2}', b'{"value":1e999999999}'):
            with self.subTest(invalid=invalid):
                status, body = self.request(invalid, "/api/language/propose")
                self.assertEqual(status, 400)
                self.assertNotIn("design_json", body)

    def test_shared_guards(self):
        for route in ("/api/language", "/api/language/example",
                      "/api/language/requirements", "/api/language/propose"):
            for header in ({"Host": "localhost"}, {"Origin": "null"},
                           {"X-HKSOP-Token": "expired"}, {"Sec-Fetch-Site": "cross-site"}):
                with self.subTest(route=route, header=header):
                    self.assertEqual(self.request({}, route, **header)[0], 403)
            self.assertEqual(self.request({}, route, **{"Content-Type": "text/plain"})[0], 415)
            self.assertEqual(self.request(b"x" * (studio.MAX_INPUT + 1), route)[0], 413)
            with self.server.busy:
                self.assertEqual(self.request({}, route)[0], 429)

    def test_no_client_code_or_file_paths(self):
        unsupported = waveplate()
        unsupported["maps"]["H"]["op"] = "other_module"
        for invalid in (unsupported, {"filename": "studio.py"}, {"format": "HKSOP/0.6"},
                        b'{"x":1,"x":2}', b'{"value":1e99999}', b"[]",
                        dict(waveplate(), meta={"resolution": {}})):
            with self.subTest(invalid=invalid):
                status, body = self.request(invalid)
                self.assertEqual(status, 400)
                self.assertNotIn("compiled", body)
        self.assertEqual(self.request({"path": "../"}, "/api/language/example")[0], 400)
        self.assertEqual(self.request({}, "/api/language/unknown")[0], 404)


if __name__ == "__main__":
    unittest.main()
