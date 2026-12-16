"""Static, offline report contract and untrusted-content regression."""

import base64
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hksop.delivery import same_result
from hksop.report import render_report
from optical_graph.laser import build_graph
from optical_graph.renderer import render_svg
from optical_layout.laser_plan import fiber_alternatives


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
    def test_secondary_fiber_options(self):
        primary = {"id": "OUT", "kitId": "primary", "center": [0, 0, 62.5]}
        options = fiber_alternatives(
            role="fiber_output",
            wavelength_nm=399,
            height_mm=62.5,
            connector="FC/APC",
            diameter_mm=1.2,
        )
        selection = {"fiberAlternatives": {"OUT": options}}
        html = render_report({"parts": [primary]}, {}, {}, selection, None)
        project, _, _, data, _ = payload(html)
        self.assertEqual(project["parts"][0]["kitId"], "primary")
        self.assertEqual(data["fiberAlternatives"], selection["fiberAlternatives"])
        self.assertEqual(options[0]["model"], "ADFCA-4.6-APC")
        self.assertTrue(options[0]["reviewOnly"])
        self.assertEqual(options[0]["tier"], 2)
        self.assertIn("reverse_coupling_efficiency_unmeasured", options[0]["checks"])
        empty = render_report({}, {}, {}, {}, None)
        self.assertEqual(payload(empty)[3]["fiberAlternatives"], {})
        if shutil.which("node"):
            zh, en = rendered_tables(html)
            for text in (zh, en):
                for term in ("OUT", "UVFC46", "ADFCA-4.6-APC", "uvfc46-uma1-r1", "Tier 2"):
                    self.assertIn(term, text)
                self.assertFalse(any(code in text for code in options[0]["checks"]))
            self.assertIn("仅评审", zh)
            self.assertIn("反向耦合效率未实测", zh)
            self.assertIn("Review only", en)
            self.assertIn("Reverse coupling efficiency unmeasured", en)
            self.assertEqual(rendered_tables(empty), ["", ""])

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


def rendered_tables(html):
    """Exercise the embedded report in both languages with a minimal text-only DOM."""
    encoded = re.search(r'<template id="payload">([^<]*)</template>', html)[1]
    script = re.search(r"<script>(.*?)</script>", html, re.S)[1]
    harness = """
    class Element {
      children=[]; textContent=''; style={};
      getContext(){} setAttribute(){} addEventListener(){}
      append(child){this.children.push(child);}
      replaceChildren(){this.children=[];}
      text(){return this.textContent+this.children.map(n=>n.text()).join('');}
    }
    const nodes=new Map(),window={devicePixelRatio:1};
    const document={documentElement:{},createElement:()=>new Element(),querySelectorAll:()=>[],
      getElementById(id){if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);}};
    class ResizeObserver {observe(){}}
    document.getElementById('payload').content={textContent:'PAYLOAD'};
    """.replace("PAYLOAD", encoded)
    run = """
    const zh=el('tables').text();
    el('lang').onclick();
    console.log(JSON.stringify([zh,el('tables').text()]));
    """
    output = subprocess.run(
        ["node", "-"],
        input=harness + script + run,
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=10,
    )
    return json.loads(output.stdout)


if __name__ == "__main__":
    unittest.main()
