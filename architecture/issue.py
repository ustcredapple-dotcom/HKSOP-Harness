"""Issue and independently replay revision-bound projections of a design."""
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import tempfile

from .database import Design
from .pipeline import MODELS, compile_case, core, plain
from .placement import svg

PROJECTED = {"compiled", "analysis", "layout", "trials", "parts", "selection",
             "trace", "engineering", "budget", "power_balance", "bindings", "evaluation"}


def _encode(value):
    return (core.dumps(value) + "\n").encode("utf-8")


def _render(data):
    """All filenames are fixed here. Never resolve paths received in a manifest."""
    files = {"design.json": _encode(data), "document.json": _encode(data["document"])}
    views = data["views"]
    for name in sorted(PROJECTED.intersection(views)):
        files[name + ".json"] = _encode(views[name]["payload"])
    layout = views.get("layout", {}).get("payload")
    if isinstance(layout, dict) and layout.get("state") == "pass":
        files["board.svg"] = svg(plain(core.loads(core.dumps(layout)))).encode("utf-8")
    parts = views.get("parts", {}).get("payload")
    if isinstance(parts, list):
        stream = StringIO(newline="")
        table = csv.writer(stream)
        table.writerow(["Instance", "Kind", "Candidate", "Proxy", "State", "Reference"])
        for item in parts:
            row = [str(item.get(k) or "") for k in
                   ("instance", "kind", "sku", "proxy", "status", "source")]
            table.writerow(["'" + s if s.lstrip().startswith(("=", "-", "+", "@")) else s for s in row])
        files["bom.csv"] = stream.getvalue().encode("utf-8-sig")
    return files


def issue(data, root):
    root = Path(root)
    db = Design.from_dict(data)
    files = _render(db.as_dict())
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.is_symlink() or root.exists():
        raise ValueError("use a new output directory")
    with tempfile.TemporaryDirectory(dir=root.parent) as folder:
        stage = Path(folder) / "out"
        stage.mkdir()
        for name, content in files.items():
            (stage / name).write_bytes(content)
        manifest = dict(format="HKSOP-Views/1", source_rev=db.rev, manufacturing_released=False,
                        files={name: sha256(blob).hexdigest() for name, blob in files.items()})
        (stage / "views.json").write_bytes(_encode(manifest))
        stage.rename(root)
    return {"source_rev": db.rev, "files": sorted(files), "manufacturing_released": False}


def _recompute(db, data):
    """Return only stages whose full normalized contents were independently reproduced."""
    req, views = db.requirements, data["views"]
    checked = set()

    def compare(name, expected):
        core.check(name in views and views[name]["sha256"] == expected["sha256"],
                   "recomputed projection differs: " + name)
        checked.add(name)

    def compare_design(result, stages):
        core.check(result and result["rev"] == db.rev, "regenerated design differs")
        for name in stages:
            compare(name, result["views"][name])

    if (data["history"] and isinstance(req, dict)
            and {"board_mm", "spacing_mm", "independent_power"} <= req.keys()
            and {"layout", "trials", "parts"}.intersection(views)):
        from .synthesis import propose
        source = data["history"][0]["document"]
        result = propose({"document": source, "requirements": req}).get("design")
        # A later inspect may legitimately select other rows. Recheck those below.
        compare_design(result, ("layout", "parts", "trials", "compiled", "power_balance"))
        core.check("analysis" in views, "missing proposal diagnostics")
    elif ("engineering" in views and isinstance(req, dict)
          and "migration" in db.document.get("meta", {})):
        try:
            from hksop.design import design
        except ModuleNotFoundError as exc:
            if exc.name != "hksop":
                raise
        else:
            from .orchestration import projections
            raw = plain(req)
            result = projections(raw, design(raw))["design.json"]
            compare_design(result, result["views"])

    if "compiled" in views:
        from .analysis import diagnose
        compiled = db.view("compiled")
        selected = compiled.get("meta", {}).get("resolution", {}).get("selected", [])
        core.check(isinstance(selected, list), "invalid resolution")
        # Catalogs and standards cannot be inferred just from their identifiers.
        env = core.loads(core.dumps(db.view("bindings") or {"catalogs":[],"standards":[]}))
        core.keys(env,"catalogs standards","models")
        ids = env.pop("models", [k for k in selected if k in MODELS])
        names = [lib["id"] for lib in env["catalogs"] + env["standards"]]
        if all(k in MODELS or k in names for k in selected):
            computed = compile_case(db.document, ids, **env)
            if "bindings" in views:
                checked.add("bindings")
            probe = Design(db.document, req)
            compare("compiled", probe.record("compiled", computed))
            if "evaluation" in views:
                from .commands import execute
                compare("evaluation", probe.record("evaluation",execute(computed)))
            if "analysis" in views:
                rows = db.view("analysis")["rows"]
                report = diagnose(computed, rows)
                compare("analysis", probe.record("analysis", report))
    return checked


def verify_issue(folder, *, expected_rev=None):
    """Reject inconsistent files and false replayable results.

    Pass a trusted expected_rev to pin the document and requirements. A manifest
    alone cannot authenticate the author or detect replacement of an entire design.
    """
    folder = Path(folder)
    core.check(not folder.is_symlink() and folder.is_dir(), "expected a regular issue directory")
    entries = {path.name: path for path in folder.iterdir()}
    core.check({"views.json", "design.json"} <= entries.keys(), "incomplete issue directory")
    for path in entries.values():
        core.check(not path.is_symlink() and path.is_file(), "unexpected entry: " + path.name)
    manifest = core.loads(entries["views.json"].read_text(encoding="utf-8"))
    core.keys(manifest, "format source_rev manufacturing_released files")
    core.check(manifest["format"] == "HKSOP-Views/1" and manifest["manufacturing_released"] is False
               and isinstance(manifest["files"], dict), "invalid issue manifest")
    try:
        db = Design.from_dict(core.loads(entries["design.json"].read_text(encoding="utf-8")))
        core.check(manifest["source_rev"] == db.rev and expected_rev in (None, db.rev),
                   "unexpected design revision")
        data = db.as_dict()
        for row in data["views"].values():
            core.keys(row, "source_rev sha256 payload")
        expected = _render(data)
        core.check(expected.keys() == manifest["files"].keys() == entries.keys() - {"views.json"},
                   "unexpected issue file set")
        for name, content in expected.items():
            core.check(entries[name].read_bytes() == content and
                       sha256(content).hexdigest() == manifest["files"][name],
                       "changed issue file: " + name)
        checked = _recompute(db, data)
    except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError, core.Unknown) as exc:
        raise ValueError("invalid or irreproducible projection: " + str(exc)) from exc
    unknown = sorted(data["views"].keys() - checked)
    scope = ["The manifest, revision history hashes and all rendered files match the design.",
             "Recomputation uses the recorded model IDs and diagnostic rows.",
             "This check does not authenticate authorship or approve optical performance or manufacture."]
    if unknown:
        scope.append("Unverified stages match their stored snapshots only.")
    return dict(state="unknown" if unknown else "pass", verified=not unknown, source_rev=db.rev,
                files=sorted(expected), recomputed=sorted(checked), unverified=unknown,
                scope=scope, manufacturing_released=False)
