"""End-to-end local editor checks. Run python3 -B tests/studio_checks.py."""

from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hksop import studio


class Studio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = studio.create_server()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def request(self, method="GET", path="/", body=None, headers=None):
        connection = HTTPConnection(*self.server.server_address, timeout=20)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def post(self, data, **updates):
        headers = {
            "Content-Type": "application/json",
            "Origin": self.server.origin,
            "X-HKSOP-Token": self.server.key,
        }
        headers.update(updates)
        for name, value in updates.items():
            if value is None:
                del headers[name]
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        status, _, result = self.request("POST", "/api/design", raw, headers)
        return status, json.loads(result)

    def test_page_and_preloaded_example(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        sample = json.loads((ROOT / "examples/quickstart/399.json").read_bytes())
        self.assertEqual(sample, studio.EXAMPLE)
        status, headers, page = self.request()
        self.assertEqual(status, 200)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertIn(self.server.key.encode(), page)
        self.assertIn(b'sandbox="allow-scripts"', page)
        self.assertNotIn(b"@@", page)
        self.assertNotIn(b"innerHTML", page)

    def test_review_zip(self):
        temporary = []
        real = studio.save

        def watched(path, *args):
            temporary.append(path.parent)
            return real(path, *args)

        with patch.object(studio, "save", watched):
            status, result = self.post(studio.EXAMPLE)
        self.assertEqual(status, 200, result)
        self.assertTrue(temporary and not temporary[0].exists())
        status, headers, preview = self.request(path=result["preview"])
        self.assertEqual((status, headers["X-Frame-Options"]), (200, "SAMEORIGIN"))
        self.assertIn(b"<canvas", preview)
        status, headers, body = self.request(path=result["download"])
        self.assertEqual((status, headers["Content-Type"]), (200, "application/zip"))
        with ZipFile(BytesIO(body)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read("index.html"), preview)
            self.assertEqual(json.loads(archive.read("input.json")), studio.EXAMPLE)
            manifest = json.loads(archive.read("manifest.json"))
            self.assertFalse(manifest["manufacturing_released"])
            self.assertEqual(set(archive.namelist()), set(manifest["files"]) | {"manifest.json"})
            for path, digest in manifest["files"].items():
                self.assertEqual(sha256(archive.read(path)).hexdigest(), digest)
            self.assertEqual(json.loads(archive.read("project.json"))["selected"], result["selected"])

    def test_mixed_modes_and_failure_reasons(self):
        raw = dict(
            studio.EXAMPLE,
            branches=[
                {"mode": "AUTO", "shift_mhz": 160, "weight": 2},
                {"mode": "DIR", "shift_mhz": 0, "weight": 1},
            ],
        )
        status, result = self.post(raw)
        self.assertEqual(status, 200, result)
        self.assertIn("DP / DIR", result["selected"])
        status, result = self.post(dict(raw, board_mm=[50, 50]))
        self.assertEqual(status, 422)
        self.assertTrue(result["trials"])
        status, result = self.post(dict(raw, goals={"DP1_FC": {"max_power_mw": 0.1}}))
        self.assertEqual(status, 422)
        self.assertIn("max_power_mw", result["error"])

    def test_origin_and_type_guards(self):
        for headers in (
            {"Origin": None},
            {"Origin": "null"},
            {"Origin": "https://example.org"},
            {"Host": "example.org"},
            {"X-HKSOP-Token": None},
            {"X-HKSOP-Token": "invalid"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            with self.subTest(headers=headers):
                self.assertEqual(self.post({}, **headers)[0], 403)
        self.assertEqual(self.request(headers={"Host": "localhost"})[0], 403)
        self.assertEqual(self.request("OPTIONS", "/api/design")[0], 403)
        self.assertEqual(self.post({}, **{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.post(b"x" * (studio.MAX_INPUT + 1))[0], 413)
        self.assertEqual(self.request(path="/review/invalid/index.html")[0], 404)
        self.assertEqual(self.request(path="/input.json")[0], 404)

    def test_untrusted_input_rejected_before_planning(self):
        for data in [
            b'{"power_mw":1,"power_mw":2}',
            b'{"foo":NaN}',
            b"{",
            [],
            dict(studio.EXAMPLE, output="./example"),
            dict(studio.EXAMPLE, graph={}),
            dict(studio.EXAMPLE, branches=studio.EXAMPLE["branches"] * 3),
            dict(studio.EXAMPLE, goals={"A": []}),
            dict(studio.EXAMPLE, hardware={"A": {"model": " =1"}}),
        ]:
            with self.subTest(data=data), patch.object(studio, "design") as design:
                self.assertEqual(self.post(data)[0], 400)
                design.assert_not_called()

    def test_one_design_at_a_time(self):
        with self.server.busy:
            self.assertEqual(self.post(studio.EXAMPLE)[0], 429)


if __name__ == "__main__":
    unittest.main()
