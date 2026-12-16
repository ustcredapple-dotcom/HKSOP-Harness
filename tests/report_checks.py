"""Static, offline report contract and untrusted-content regression."""

import base64
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hksop.delivery import same_result
from hksop.report import render_report
from optical_graph.laser import build_graph
from optical_graph.renderer import render_svg


class Parse(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.ids, self.links, self.scripts = set(), [], 0
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if "id" in attr:
            self.ids.add(attr["id"])
        if tag == "script":
            self.scripts += 1
        self.links += [value for k, value in attrs if k in ("src", "href")]


def payload(html):
    return json.loads(
        base64.b64decode(
            re.search(r'<template id="payload">([^<]*)</template>', html)[1]
        )
    )


class OfflineReport(unittest.TestCase):
    def test_replay_roundoff_only(self):
        expected = {"mW": [13.740458015267182, 0.0], "valid": True}
        self.assertTrue(
            same_result({"mW": [13.740458015267185, 2e-16], "valid": True}, expected)
        )
        for changes in (
            {"mW": [13.7404, 0.0]},
            {"valid": 1},
            {"extra": []},
            {"mW": [13.0]},
        ):
            self.assertFalse(same_result(dict(expected, **changes), expected))

    def test_trace_svg_csp(self):
        graph = build_graph()
        data = graph.to_dict(True)
        svg = render_svg(graph, data)
        html = render_report(
            {"name": "评审 · Δν"}, data["trace"], {"valid": False}, {}, svg
        )
        parsed = Parse(html)
        self.assertEqual(parsed.scripts, 1)
        self.assertFalse(parsed.links)
        self.assertTrue(
            {"canvas", "lang", "graph", "flat", "iso", "pick", "tables"} <= parsed.ids
        )
        script = re.search(r"<script>(.*?)</script>", html, re.S)[1]
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + digest + "'", html)
        project, trace, verify, _, encoded = payload(html)
        self.assertEqual(project["name"], "评审 · Δν")
        self.assertEqual(trace, data["trace"])
        self.assertFalse(verify["valid"])
        self.assertEqual(base64.b64decode(encoded).decode(), svg)

    def test_no_html_injection(self):
        text = '</script><img src="x" onerror="alert(1)"><script>'
        for bad in (
            '<svg onload="alert(1)"/>',
            "<svg><script>alert(1)</script></svg>",
            '<svg><image href="https://example.org"/></svg>',
            "broken",
        ):
            html = render_report(
                {"name": text}, None, None, {"review": [{"reason": text}]}, bad
            )
            self.assertEqual(Parse(html).scripts, 1)
            self.assertNotIn(text, html)
            self.assertNotIn("innerHTML", html)
            self.assertEqual(payload(html)[-1], "")
            self.assertEqual(payload(html)[0]["name"], text)


if __name__ == "__main__":
    unittest.main()
