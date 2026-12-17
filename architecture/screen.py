"""Read-only LBTEK screening of a portable workspace import."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

from components import catalog
from components.selection import suggest
from .migrate import BOARD, GRAPH, migrate, restore
from .pipeline import core, plain


def _documents(root, index):
    documents = index["documents"]
    core.check(isinstance(documents, dict), "invalid import document list")
    # Only open paths discovered inside the workspace, never a manifest-supplied path.
    found = {}
    for path in root.rglob("*"):
        core.check(not path.is_symlink(), "unexpected workspace symlink")
        if path.name.endswith(".intent.json"):
            core.check(path.is_file(), "expected a regular import file")
            found[path.relative_to(root).as_posix()] = path
    core.check(found.keys() == documents.keys(), "workspace document set differs")
    for name, path in sorted(found.items()):
        entry = documents[name]
        blob = path.read_bytes()
        core.check(sha256(blob).hexdigest() == entry["sha256"], "changed workspace document: " + name)
        doc = core.loads(blob.decode("utf-8"))
        core.validate(doc)
        raw = restore(doc)
        core.check(entry["source"] + ".intent.json" == name and entry["restore_verified"] is True
                   and entry["source_format"] == raw["format"], "wrong document identity: " + name)
        # A rehashed, edited intent cannot be screened using an obsolete embedded trace.
        core.check(core.dumps(migrate(raw)) == core.dumps(doc), "edited import: " + name)
        yield entry["source"], raw, entry["sha256"]


def _counts(items, candidate, keys):
    states = Counter(row["state"] for row in items.values())
    reasons = Counter(reason for row in items.values() if row["state"] == "unresolved"
                      for reason in row["reasons"])
    a, b, c = keys
    result = {a: states[candidate], b: states["unresolved"], c: dict(sorted(reasons.items()))}
    if candidate == "candidate":
        result["not_applicable"] = states["not_applicable"]
    else:
        result["kungshu_instances"] = len(items)
    return result


def _trace(raw):
    # Keep one physical part per original node even when it sees both passes.
    data = plain(raw)
    nodes = data["nodes"]
    for node in nodes:
        node.setdefault("params", {})
    evidence = data.get("trace") or {}
    incomplete = set()
    beams = []
    for beam in evidence.get("beams", []):
        end = beam.get("end")
        if not isinstance(end, dict) or any(end.get(k) is None for k in
                                            ("wavelength_nm", "diameter_mm", "power_mw")):
            incomplete.add(beam["to"].split(".")[0])
        else:
            beams.append(beam)
    data["trace"] = dict(evidence, beams=beams)
    result = suggest(data, {"parts": nodes, "paths": []})
    result["trace_valid"] = evidence.get("valid")
    items = result["items"]
    for uid, item in items.items():
        if item["state"] == "not_applicable":
            continue
        reasons = []
        if result["trace_valid"] is False:
            reasons.append("invalid_optical_trace")
        if uid in incomplete:
            reasons.append("missing_beam_readout")
        if reasons:
            item.update(state="unresolved", skus=[], reasons=sorted(set(item["reasons"] + reasons)))
            item.pop("required_groups", None)
    active = {sku for item in items.values() for sku in item["skus"]}
    result["candidates"] = {k: v for k, v in result["candidates"].items() if k in active}
    result["unresolved"] = sorted(k for k, row in items.items() if row["state"] == "unresolved")
    result["counts"] = _counts(items, "candidate", ("candidate_instances", "unresolved_instances", "reasons"))
    return result


def _board(raw, proxies):
    instances = {}
    for part in raw["layout"]["instances"]:
        kit = part.get("kitId")
        if not isinstance(kit, str) or "kungshu" not in kit.lower():
            continue
        # Never use diameter alone, a neighbouring model or a current revision
        # of a differently pinned kit as evidence of the installed mount.
        matches = [sku for sku in proxies if re.search(
            r"(?<![A-Z0-9])" + re.escape(sku) + r"(?![A-Z0-9])", kit.upper())]
        item = dict(kitId=kit, sku=None, proxy_sku=None, proxy_verified=False,
                    state="unresolved", reasons=[])
        if part.get("placeholder"):
            item["reasons"].append("placeholder")
        elif len(matches) != 1:
            item["reasons"].append("ambiguous_mount" if matches else "no_exact_kungshu_model")
        else:
            sku = matches[0]
            ref = proxies[sku]
            item.update(state="proxy", sku=sku, proxy_sku=ref["proxy_sku"], source=ref["source"],
                        diameter_mm=ref["diameter_mm"], travel_deg=ref["travel_deg"],
                        deg_per_turn=ref["deg_per_turn"])
        instances[part["id"]] = item
    counts = _counts(instances, "proxy", ("proxy_instances", "proxy_unresolved", "proxy_reasons"))
    return dict(instances=instances, counts=counts, compatibility="unknown", manufacturing_released=False)


def screen_workspace(root):
    """Screen an import without editing the index, snapshots or original projects."""
    root = Path(root)
    manifest = root / "index.json"
    core.check(root.is_dir() and not root.is_symlink() and not manifest.is_symlink()
               and manifest.is_file(), "expected a workspace import directory")
    raw_index = manifest.read_bytes()
    index = core.loads(raw_index.decode("utf-8"))
    core.check(index["format"] == "HKSOP-Workspace/1" and index["manufacturing_released"] is False,
               "unsupported workspace index")
    library = catalog()
    proxies = {sku: row for sku, row in library.items()
               if row["kind"] == "mount" and row["brand"] == "Kungshu"
               and library.get(row.get("proxy_sku"), {}).get("brand") == "LBTEK"}
    traces, boards = {}, {}
    for name, raw, digest in _documents(root, index):
        if raw["format"] == GRAPH:
            traces[name] = dict(_trace(raw), intent_sha256=digest)
        elif raw["format"] == BOARD:
            boards[name] = dict(_board(raw, proxies), intent_sha256=digest)

    totals = dict(documents=len(traces) + len(boards), trace_projects=len(traces),
                  projects_with_candidates=0, projects_with_gaps=0, board_projects=len(boards),
                  boards_with_proxies=0, candidate_instances=0, unresolved_instances=0,
                  not_applicable=0, kungshu_instances=0, proxy_instances=0, proxy_unresolved=0,
                  reasons=Counter(), proxy_reasons=Counter())
    for project in [*traces.values(), *boards.values()]:
        counts = project["counts"]
        for key, value in counts.items():
            if isinstance(value, dict):
                totals[key].update(value)
            else:
                totals[key] += value
        totals["projects_with_candidates"] += int(bool(counts.get("candidate_instances")))
        totals["projects_with_gaps"] += int(bool(counts.get("unresolved_instances")))
        totals["boards_with_proxies"] += int(bool(counts.get("proxy_instances")))
    return plain(dict(format="HKSOP-Screen/1", vendor="LBTEK", summary=totals,
                      index_sha256=sha256(raw_index).hexdigest(), traces=traces, boards=boards,
                      scope=["Counts use physical IDs per trace or board file. Reasons may overlap.",
                             "Screening uses archived trace data without re-solving optical geometry.",
                             "Kungshu matches are unverified mechanical references, not replacements."],
                      manufacturing_released=False))
