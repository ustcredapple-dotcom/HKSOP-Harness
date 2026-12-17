"""Local-only design editor using the same planner and package writer as the CLI."""

import json
import math
import secrets
import tempfile
import threading
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .brief import normalize
from .delivery import save
from .design import NoSolution, design

MAX_INPUT = 64 * 1024
MAX_RESULT = 16 * 1024 * 1024
EXAMPLE = dict(
    wavelength_nm=399,
    power_mw=100,
    diameter_mm=1.2,
    m2=1.05,
    height_mm=62.5,
    efficiency=0.8,
    aperture_mm=4,
    input_dump_fraction=0.1,
    trunk_weight=1,
    focal_lengths_mm=[100, 150],
    rf_range_mhz=[60, 110],
    branches=[
        dict(mode=mode, shift_mhz=freq, min_power_mw=10)
        for mode, freq in zip(("DP", "DP", "DP", "SP", "SP"), (160, -160, 200, -80, 80))
    ],
)


def _object(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate JSON field")
    return result


def _validate(value, depth=0, max_depth=6):
    if depth > max_depth:
        raise ValueError("JSON structure too deep")
    if isinstance(value, dict):
        for key, item in value.items():
            _validate(key, depth + 1, max_depth)
            _validate(item, depth + 1, max_depth)
    elif isinstance(value, list):
        for item in value:
            _validate(item, depth + 1, max_depth)
    elif isinstance(value, str):
        if len(value) > 256 or any(ord(c) < 32 for c in value):
            raise ValueError("Use short, single-line identifiers")
        value.encode("utf-8")
    elif type(value) in (int, float) and not math.isfinite(value):
        raise ValueError("Use finite numbers")


def _brief(data):
    raw = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_object)
    _validate(raw)
    # Only allow bounded splitter briefs. Arbitrary graphs and scripts belong to
    # the separate CLI. Neither paths nor backend switches come from the client.
    spec = normalize(raw)
    for arm in spec["branches"]:
        if arm.get("mode", "AUTO") not in ("SP", "DP", "DIR", "AUTO"):
            raise ValueError("Use SP, DP, DIR or AUTO")
    for key in ("goals", "hardware"):
        if not isinstance(spec[key], dict) or any(not isinstance(v, dict) for v in spec[key].values()):
            raise ValueError(f"{key} must map part IDs to objects")
    for row in spec["hardware"].values():
        model = row.get("model", "")
        if isinstance(model, str) and model.lstrip().startswith(("=", "+", "-", "@")):
            raise ValueError("Invalid hardware model")
    return raw


def _language_number(token):
    # Reject unbounded exponents before the exact reader allocates a Fraction.
    _, _, exponent = token.lower().partition("e")
    if len(token) > 128 or (exponent and abs(int(exponent)) > 100):
        raise ValueError("Number is too large for Studio")
    return 0


def _language_input(data):
    source = data.decode("utf-8-sig")
    raw = json.loads(source, object_pairs_hook=_object, parse_float=_language_number,
                     parse_int=_language_number)
    _validate(raw, max_depth=24)
    return source, raw


def _language_result(payload):
    from language.hksop07 import period_core as core

    encoded = core.dumps(payload).encode("utf-8")
    if len(encoded) > MAX_RESULT:
        raise ValueError("Result is too large for Studio")
    return encoded


def _language_preview(data):
    from architecture import models, pipeline, point
    from language.hksop07 import period_core as core

    # The editor accepts a bounded native graph. Only the registered bench
    # mappings and grouping are enabled. No file names, scripts or plugin paths.
    source, raw = _language_input(data)
    if not isinstance(raw, dict) or raw.get("format") != "HKSOP/0.7":
        raise ValueError("Expected an HKSOP/0.7 document")
    maps = raw.get("maps")
    if not isinstance(maps, dict) or not 1 <= len(maps) <= 64:
        raise ValueError("Use 1–64 mappings in Studio")
    if not isinstance(raw.get("vectors"), dict) or len(raw["vectors"]) > 128:
        raise ValueError("Use at most 128 vectors in Studio")
    if not isinstance(raw.get("meta", {}), dict) or "resolution" in raw.get("meta", {}):
        raise ValueError("Open the original document before compilation")
    for m in maps.values():
        if not isinstance(m, dict) or (
            m.get("op") not in models.OPS and m.get("op") != "group"
            and not (m.get("op") == "expr" and m.get("out") == [] and m.get("expr") == {})
        ):
            raise ValueError("Studio supports bench@1, groups and explicit terminals only")
    if "contract" in raw:
        raise ValueError("Coverage contracts require a dedicated solver")
    try:
        doc = core.loads(source)
        compiled = pipeline.compile_case(doc, model_ids=["bench@1"])
        result = point.evaluate(compiled)
    except core.Unknown as exc:
        raise ValueError(str(exc)) from exc
    # Preserve exact rational numerators even beyond JavaScript's safe range.
    return _language_result(dict(compiled=compiled, compiled_json=core.dumps(compiled),
                                 outputs=result["outputs"], scope=result["scope"],
                                 comparisons=result["comparisons"], manufacturing_released=False,
                                 inside_domain_and_windows=result["inside_domain_and_windows"]))


def _language_propose(data):
    """Run only the built-in passive-fiber proposal with a bounded input."""
    from architecture.synthesis import propose
    from language.hksop07 import period_core as core

    source, raw = _language_input(data)
    core.keys(raw, "document requirements")
    d, req = raw["document"], raw["requirements"]
    if not isinstance(d, dict) or not isinstance(req, dict) or d.get("format") != "HKSOP/0.7":
        raise ValueError("Expected an HKSOP/0.7 document and requirements")
    maps = d.get("maps")
    if not isinstance(maps, dict) or len(maps) != 1:
        raise ValueError("Use a single unbound root for a proposal")
    root = maps[d["root"]]
    if root.get("op") != "unknown" or len(root["in"]) != 1 or not 2 <= len(root["out"]) <= 12:
        raise ValueError("Use one unknown operation with 1 input and 2–12 outputs in Studio")
    if "contract" in d or "resolution" in d.get("meta", {}):
        raise ValueError("Open an uncompiled intent without a coverage contract")
    if len(d["vectors"]) > 13 or len(d.get("constraints", [])) > 64 or len(d.get("factors", {})) > 32:
        raise ValueError("Use at most 13 vectors, 64 constraints and 32 factors in Studio")
    spec = core.loads(source)
    budget = spec["requirements"].get("budget", 4096)
    if type(budget) is not int or not 1 <= budget <= 4096:
        raise ValueError("Use a proposal budget of 1–4096 in Studio")
    try:
        result = propose(spec)
    except core.Unknown as exc:
        raise ValueError(str(exc)) from exc
    design_record = result.pop("design", None)
    if design_record is not None:
        # Keep exactly the bytes a CLI reader needs, never roundtrip through JS numbers.
        result["design_json"] = core.dumps(design_record)
        layout = design_record["views"]["layout"]["payload"]
        result["layout"] = {k: layout[k] for k in ("dimensions", "parts", "routes")}
    return _language_result(dict(result, kind="proposal", manufacturing_released=False))


def _generate(raw):
    package = design(raw)
    with tempfile.TemporaryDirectory(prefix="hksop-studio-") as folder:
        path = save(Path(folder) / "review", raw, package)
        contents = sorted(path.parent.rglob("*"))
        if any(p.is_symlink() for p in contents) or sum(p.stat().st_size for p in contents) > MAX_RESULT:
            raise ValueError("Review package is too large or contains links")
        stream = BytesIO()
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
            for file in contents:
                if file.is_file():
                    archive.write(file, file.relative_to(path.parent).as_posix())
        return path.read_bytes(), stream.getvalue(), package[0]["selected"]


class _Studio(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, port):
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("Invalid port")
        template = files("hksop").joinpath("studio.html").read_text(encoding="utf-8")
        super().__init__(("127.0.0.1", port), _Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.key = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(24)
        self.page = (
            template.replace("@@NONCE@@", self.nonce)
            .replace("@@TOKEN@@", self.key)
            .replace("@@EXAMPLE@@", json.dumps(EXAMPLE, separators=(",", ":")))
        ).encode()
        self.busy = threading.Lock()
        self.results = OrderedDict()
        self.lock = threading.Lock()

    def remember(self, html, package):
        key = secrets.token_hex(20)
        with self.lock:
            self.results[key] = (html, package)
            while len(self.results) > 4:
                self.results.popitem(last=False)
        return f"/review/{key}/"


class _Handler(BaseHTTPRequestHandler):
    server_version = "HKSOP"
    sys_version = ""
    timeout = 12

    def log_message(self, *_):
        # Request paths contain temporary capability URLs.
        pass

    def _reply(self, code, body=b"", kind="application/json", *, editor=False, preview=False):
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if preview else "DENY")
        if preview:
            # The review document also contains its own hash-based script CSP.
            csp = "frame-ancestors 'self'; base-uri 'none'; object-src 'none'; connect-src 'none'"
        else:
            csp = "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
            if editor:
                csp += (
                    f"; script-src 'nonce-{self.server.nonce}'; style-src 'nonce-{self.server.nonce}'"
                    "; connect-src 'self'; frame-src 'self'"
                )
        self.send_header("Content-Security-Policy", csp)
        if kind == "application/zip":
            self.send_header("Content-Disposition", 'attachment; filename="HKSOP-review.zip"')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, **data):
        self._reply(code, json.dumps(data, ensure_ascii=True).encode())

    def _allowed(self, *, post=False):
        if self.headers.get_all("Host", []) != [self.server.host]:
            return False
        origins = self.headers.get_all("Origin", [])
        if (post or origins) and origins != [self.server.origin]:
            return False
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return False
        if post:
            token = self.headers.get_all("X-HKSOP-Token", [])
            return len(token) == 1 and secrets.compare_digest(
                token[0].encode(), self.server.key.encode()
            )
        return True

    def do_GET(self):
        if not self._allowed():
            return self._json(403, error="Local access only")
        if self.path == "/":
            return self._reply(200, self.server.page, "text/html; charset=utf-8", editor=True)
        if self.path == "/favicon.ico":
            return self._reply(204)
        parts = self.path.split("/")
        if len(parts) == 4 and parts[:2] == ["", "review"]:
            with self.server.lock:
                result = self.server.results.get(parts[2])
            if result and parts[3] == "index.html":
                return self._reply(200, result[0], "text/html; charset=utf-8", preview=True)
            if result and parts[3] == "review.zip":
                return self._reply(200, result[1], "application/zip")
        self._json(404, error="Unknown or expired preview. Generate again.")

    def do_OPTIONS(self):
        self._json(403, error="Cross-origin access disabled")

    def do_POST(self):
        if self.path not in ("/api/design", "/api/language", "/api/language/example",
                             "/api/language/requirements", "/api/language/propose"):
            return self._json(404, error="Unknown route")
        if not self._allowed(post=True):
            return self._json(403, error="Use this Studio tab or reload the page")
        if (
            "Transfer-Encoding" in self.headers
            or "Content-Encoding" in self.headers
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            return self._json(400, error="Expected a fixed length request")
        if self.headers.get_content_type() != "application/json":
            return self._json(415, error="Expected application/json")
        length = self.headers["Content-Length"]
        if (
            not length.isascii()
            or not length.isdigit()
            or len(length) > 8
            or not 0 < int(length) <= MAX_INPUT
        ):
            return self._json(413, error="Expected a 1–65536 byte design brief")
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            return self._json(400, error="Incomplete request")
        if not self.server.busy.acquire(blocking=False):
            return self._json(429, error="Studio is already generating a design")
        try:
            if self.path in ("/api/language/example", "/api/language/requirements"):
                if body.strip() != b"{}":
                    return self._json(400, error="Use {} to load the built-in example")
                if self.path == "/api/language/requirements":
                    from architecture.examples import read_example
                    example = read_example("requirements-399.json")
                else:
                    example = files("components").joinpath("splitter-556.json").read_bytes()
                return self._reply(200, example)
            if self.path in ("/api/language", "/api/language/propose"):
                try:
                    process = _language_preview if self.path == "/api/language" else _language_propose
                    return self._reply(200, process(body))
                except (KeyError, AttributeError, IndexError):
                    return self._json(400, error="Invalid graph or missing field in Language input")
            raw = _brief(body)
            html, package, selected = _generate(raw)
            url = self.server.remember(html, package)
        except NoSolution as exc:
            # Give a routed candidate's failed optical requirement priority
            # over earlier geometric failures with different grid choices.
            reasons = list(dict.fromkeys(x["reason"] for x in exc.trials))
            reasons.sort(key=lambda r: 0 if " vs " in r else 1 if "Needs at least" in r else 2)
            return self._json(422, error="\n".join(reasons[:6])[:1200], trials=len(exc.trials))
        except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
            return self._json(400, error=str(exc)[:800])
        except Exception:
            # Do not expose filesystem paths or native exception traces.
            return self._json(
                500, error="Could not render this design. Check the input or run the CLI for details."
            )
        finally:
            self.server.busy.release()
        self._json(200, preview=url + "index.html", download=url + "review.zip", selected=selected)


def create_server(port=0):
    """Return a loopback server. Caller owns shutdown and server_close."""
    return _Studio(port)


def serve(port=0, open_browser=True):
    """Run until Ctrl-C. Keep serving when the desktop has no browser."""
    with create_server(port) as server:
        url = server.origin + "/"
        print(f"HKSOP Studio  {url}  ·  Ctrl+C to stop", flush=True)
        if open_browser:
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
