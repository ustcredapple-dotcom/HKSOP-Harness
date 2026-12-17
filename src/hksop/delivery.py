"""Write a self-contained, replayable design. Publish a directory only after validation."""

import csv
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from optical_graph import OpticalGraph
from optical_graph.renderer import render_svg

from .catalog import bom
from .design import design
from .drawing import write_drawings


def encoded(value):
    return (
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    ).encode()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(folder, raw, package, cad=False, native_root=None):
    from .report import render_report

    project, data, report, selection = package
    root = folder.resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or (
        root.exists() and (not root.is_dir() or any(root.iterdir()))
    ):
        raise ValueError("Use a new or empty output directory: " + str(folder))
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".hksop-") as tmp:
        dest = Path(tmp) / "design"
        dest.mkdir()

        def write(file, content):
            (dest / file).write_bytes(
                content.encode() if isinstance(content, str) else encoded(content)
            )

        from architecture.orchestration import projections

        for name, value in projections(raw, package).items():
            write(name, value)
        write("input.json", raw)
        write("project.json", project)
        sha = digest(dest / "project.json")
        write("requirements.json", dict(report, projectSha256=sha))
        write("selection.json", dict(selection, projectSha256=sha))
        write("trace.json", data)
        write("graph.json", project["graph"])
        svg = render_svg(OpticalGraph.from_dict(data), data)
        ElementTree.fromstring(svg)
        write("schematic.svg", svg)
        write(
            "index.html", render_report(project, data["trace"], report, selection, svg)
        )
        write_drawings(project, dest)
        items = bom(project["parts"])
        write(
            "bom.json",
            dict(projectSha256=sha, lineItems=items, manufacturing_released=False),
        )
        with (dest / "bom.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "Model (planning only)",
                    "Type",
                    "Quantity",
                    "Sources",
                    "Envelope / mm",
                    "Optical parameters",
                ]
            )
            for item in items:
                writer.writerow(
                    [
                        item["model"],
                        item["type"],
                        item["quantity"],
                        " ".join(item["sources"]),
                        " × ".join(map(str, item["size_mm"])),
                        json.dumps(item["parameters"], ensure_ascii=False),
                    ]
                )
        with (dest / "mounts.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "ID",
                    "X / mm",
                    "Y / mm",
                    "Axis height / mm",
                    "Grid X / mm",
                    "Grid Y / mm",
                    "Role",
                ]
            )
            for part in project["parts"]:
                for x, y in part["holes"]:
                    writer.writerow(
                        [
                            part["id"],
                            *part["center"],
                            x,
                            y,
                            "reserved" if part["type"] == "Shutter" else "datum",
                        ]
                    )
        b = project["board"]
        write(
            "assembly.md",
            f"""# {project["name"]} · design review

Digital reference only. This document does not authorize procurement or machining.

1. Check the {b["widthMm"]:g} × {b["heightMm"]:g} mm board, {b["pitchMm"]:g} mm grid and orientation. Coordinates use the lower left corner of the top face.
2. Match part IDs in mounts.csv to the optical path in index.html. Keep all reserved footprints clear. Replace trial models with measured mount datums and inspect bolt access.
3. Read the two-way paths once for hardware quantities. Check each direction separately for apertures, zero orders and terminations.
4. Compare the measured outputs to requirements.json. Redo the design after any geometry or optical change.
5. Resolve selection.json review items, register authorized geometry and complete independent production checks before release.

Project SHA-256 \x60{sha}\x60
""",
        )
        if cad:
            from .cad import export_cad

            result = export_cad(project, dest)
            if not result["valid"]:
                raise ValueError("Reference CAD checks failed")
        if native_root:
            from .native import run_native

            run_native(project, native_root, dest / "native")
        entries = {
            file.relative_to(dest).as_posix(): digest(file)
            for file in sorted(dest.rglob("*"))
            if file.is_file()
        }
        write(
            "manifest.json",
            dict(format="hksop-review-1", manufacturing_released=False, files=entries),
        )
        verify(dest, replay=False)
        if root.exists():
            root.rmdir()
        os.rename(dest, root)
    return root / "index.html"


def same_result(saved, actual):
    """Permit only roundoff in re-computed JSON floats, never in file digests."""
    if type(saved) is not type(actual):
        return False
    if isinstance(actual, float):
        return math.isclose(saved, actual, rel_tol=1e-12, abs_tol=1e-12)
    if isinstance(actual, dict):
        return saved.keys() == actual.keys() and all(
            same_result(saved[k], v) for k, v in actual.items()
        )
    if isinstance(actual, list):
        return len(saved) == len(actual) and all(
            same_result(a, b) for a, b in zip(saved, actual, strict=True)
        )
    return saved == actual


def verify(root, replay=True):
    manifest = json.loads((root / "manifest.json").read_bytes())
    if (
        manifest.get("format") != "hksop-review-1"
        or manifest.get("manufacturing_released") is not False
    ):
        raise ValueError("Expected an HKSOP reference review")
    files = manifest["files"]
    required = {
        "input.json",
        "project.json",
        "selection.json",
        "requirements.json",
        "index.html",
        "graph.json",
        "trace.json",
        "review-board.svg",
        "review-marking.svg",
        "bom.csv",
        "bom.json",
        "mounts.csv",
        "assembly.md",
        "schematic.svg",
    }
    if not required.issubset(files):
        raise ValueError("Missing mandatory files in manifest")
    for name, expected in files.items():
        path = root / name
        if (
            Path(name).is_absolute()
            or ".." in Path(name).parts
            or path.is_symlink()
            or not path.resolve().is_relative_to(root.resolve())
            or digest(path) != expected
        ):
            raise ValueError("Changed or invalid file: " + name)
    cad_names = {
        "reference-cad.json",
        "reference-assembly.step",
        "reference-board.step",
    }
    if cad_names.intersection(files):
        if not cad_names.issubset(files):
            raise ValueError("Incomplete CAD output")
        receipt = json.loads((root / "reference-cad.json").read_bytes())
        if (
            receipt.get("projectSha256") != files["project.json"]
            or not receipt.get("valid")
            or receipt.get("manufacturing_released") is not False
            or receipt.get("sha256")
            != {k: files[k] for k in cad_names if k.endswith(".step")}
        ):
            raise ValueError("CAD files are not bound to this reference design")
    if replay:
        project, data, checks, selection = design(
            json.loads((root / "input.json").read_bytes())
        )
        associated = {"design.json", "optical.hksop.json", "components.json"}
        if associated.intersection(files):
            from architecture.orchestration import projections
            from architecture.database import Design

            if not associated.issubset(files):
                raise ValueError("Incomplete design database")
            raw = json.loads((root / "input.json").read_bytes())
            Design.from_dict(json.loads((root / "design.json").read_bytes()))
            for name, value in projections(raw, (project, data, checks, selection)).items():
                if not same_result(json.loads((root / name).read_bytes()), value):
                    raise ValueError("Design projection differs: " + name)
        # 2.0 review packages predating the fiber options have no secondary shortlist.
        legacy = json.loads((root / "selection.json").read_bytes())
        if legacy.get("format") == "hksop-selection-v2":
            selection = dict(selection, format="hksop-selection-v2")
            del selection["fiberAlternatives"]
        for name, value in {
            "project.json": project,
            "trace.json": data,
            "requirements.json": dict(checks, projectSha256=files["project.json"]),
            "selection.json": dict(selection, projectSha256=files["project.json"]),
            "graph.json": project["graph"],
        }.items():
            if not same_result(
                json.loads((root / name).read_bytes()), json.loads(encoded(value))
            ):
                raise ValueError("Replay differs: " + name)
    return len(files)
