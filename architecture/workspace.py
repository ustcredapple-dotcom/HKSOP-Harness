"""Read-only catalogue joins and independently replayable project imports."""
import hashlib
import json
from pathlib import Path, PureWindowsPath

from language.hksop07 import period_core as core
from .migrate import BOARD, migrate, restore


def _read(path):
    return core.loads(path.read_text(encoding="utf-8-sig"))


def _pick(row, fields):
    return {key: row[key] for key in fields.split() if key in row}


def _table(rows, fields):
    table = {}
    for row in rows:
        key = core.label(row.get("id"))
        core.check(key not in table, "duplicate catalogue ID " + key)
        table[key] = _pick(row, fields)
    return table


def _catalog(root):
    source = _read(root / "library/catalog.json")
    components = _table(source["components"], "id name kind model revision unit status")
    kits = _table(source["kits"], "id name category variant revision")
    boards = _table(source.get("registeredBoards", []),
                    "id name revision widthMm heightMm thicknessMm pitchMm edgeOffsetMm")
    gaps = []
    for row in source["kits"]:
        kit = kits[row["id"]]
        kit["components"] = [_pick(part, "componentId quantity") for part in row.get("components", [])]
        kit["optical_slots"] = [_pick(slot, "id type label quantity diameterMm")
                                for slot in row.get("opticalSlots", [])]
        kit["bom_gaps"] = []
        if not kit["components"]:
            kit["bom_gaps"].append(dict(reason="empty_bom"))
        for part in kit["components"]:
            key, qty = part.get("componentId"), part.get("quantity")
            if key not in components:
                kit["bom_gaps"].append(dict(componentId=key, reason="missing_component"))
            if type(qty) is not int or qty < 1:
                kit["bom_gaps"].append(dict(componentId=key, reason="check_quantity"))
        gaps.extend(dict(gap, kitId=row["id"]) for gap in kit["bom_gaps"])
    return dict(format="HKSOP-Workspace/1", catalog_version=source["version"],
                components=components, kits=kits, boards=boards, bom_gaps=gaps,
                projects={}, documents={}, manufacturing_released=False)


def _project(index, doc, lock):
    """Revision equality is a metadata check. Never promote it to physical approval."""
    requested = doc.get("catalogVersion")
    pinned = lock.get("declaredCatalogVersion", lock.get("catalogVersion"))
    same = bool(requested and pinned and requested == pinned == index["catalog_version"])
    layout = doc["layout"]
    refs = _table(doc.get("catalogReferenced", []), "id revision name")
    rows = {}
    for item in layout["instances"]:
        uid, kit = item["id"], item.get("kitId")
        core.check(uid not in rows, "duplicate instance " + uid)
        specified = item.get("kitRevision") or refs.get(kit, {}).get("revision")
        current = index["kits"].get(kit)
        revision = current.get("revision") if current else None
        if not kit or item.get("placeholder"):
            state = "unresolved"
        elif current is None:
            state = "missing_kit"
        elif current["bom_gaps"]:
            state = "bom_gap"
        elif not same or not specified or specified != revision:
            state = "review"
        else:
            state = "revision_match"
        rows[uid] = dict(kitId=kit, requested_revision=specified, current_revision=revision,
                         status=state, boardId=item.get("boardId"))
    board = layout.get("board") or {}
    board_id = board.get("registeredBoardId")
    current_board = index["boards"].get(board_id, {}).get("revision")
    board_match = bool(board_id and current_board and board.get("registeredBoardRevision") == current_board)
    exact = same and board_match and bool(rows) and all(v["status"] == "revision_match" for v in rows.values())
    return dict(catalog_version=requested, current_catalog_version=index["catalog_version"],
                lock_version=pinned, lock_mode=lock.get("mode"),
                historical_catalog_retained=lock.get("historicalCatalogRetained"),
                board_id=board_id, board_revision=board.get("registeredBoardRevision"),
                current_board_revision=current_board, instances=rows,
                status="revision_match" if exact else "review",
                geometry="unknown", compatibility="unknown", manufacturing_released=False)


def _files(root, extra):
    for path in sorted((root / "projects").glob("*/project.zzoptics.json")):
        yield "projects", path.parent, path
    if extra is not None:
        core.check(extra.is_dir(), "expected additional project directory")
        for pattern in ("*/step1/trace.json", "*/step2/*.zzoptics.json"):
            for path in sorted(extra.glob(pattern)):
                yield "extra", path.parent.parent, path


def _portable(value):
    """Do not silently redact paths in a reversible archive."""
    if isinstance(value, dict):
        for key, item in value.items():
            _portable(key)
            _portable(item)
    elif isinstance(value, list):
        for item in value:
            _portable(item)
    elif isinstance(value, str):
        core.check(not (value.startswith("/") or PureWindowsPath(value).is_absolute()),
                   "absolute path in source data; provide a portable source copy")


def _write_new(path, payload):
    data = core.dumps(payload).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(data)
    verified = path.read_bytes()
    core.check(data == verified, "import read-back mismatch")
    return core.loads(verified.decode("utf-8")), hashlib.sha256(verified).hexdigest()


def _build(root, dest=None, extra=None):
    index = _catalog(root)
    for family, folder, path in _files(root, extra):
        source = path.relative_to(folder.parent)
        name = family + "/" + source.as_posix()
        raw = _read(path)
        if raw["format"] == BOARD:
            lock_path = folder / "library-lock.json"
            lock = _read(lock_path) if lock_path.exists() else {}
            key = family + "/" + folder.name
            if key in index["projects"]:
                key = name
            index["projects"][key] = dict(_project(index, raw, lock), source=name)
        if dest is None:
            continue
        _portable(raw)
        intent = migrate(raw)
        rel = name + ".intent.json"
        replay, sha = _write_new(dest / rel, intent)
        core.validate(replay)
        core.check(restore(replay) == raw, "legacy data round-trip failed")
        meta = intent["meta"]["migration"]
        index["documents"][rel] = dict(source=name, source_format=raw["format"], sha256=sha,
                                      connectivity=meta["connectivity"], restore_verified=True,
                                      devices=len(meta["devices"]), segments=len(meta["beam_indices"]),
                                      physics="unknown", geometry="unknown")
    _portable(index)
    return index


def index_workspace(root: Path) -> dict:
    """Index current IDs and project references without copying assets or writing."""
    return _build(Path(root))


def import_workspace(root, dest, *, extra=None):
    """Create a new import only. index.json is written last after round-trip checks."""
    root, dest = Path(root).resolve(), Path(dest).absolute()
    extra = None if extra is None else Path(extra).resolve()
    for origin in (root, extra):
        if origin is not None and dest.resolve().is_relative_to(origin):
            raise ValueError("destination must be separate from the input workspace")
    dest.mkdir(parents=True, exist_ok=False)
    index = _build(root, dest, extra)
    stored, _ = _write_new(dest / "index.json", index)
    core.check(stored == index, "index round-trip mismatch")
    return index
