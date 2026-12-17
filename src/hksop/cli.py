"""Command-line front door. No ambient catalog selection in the standalone workflow."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from .brief import parse_request
from .delivery import save, verify
from .design import NoSolution, design


def read_input(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"Duplicate JSON field {key}")
            obj[key] = value
        return obj

    raw = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON object")
    return raw


def parser():
    p = argparse.ArgumentParser(prog="hksop", description="Plan, trace and review optical assemblies.")
    commands = p.add_subparsers(dest="command", required=True)
    studio = commands.add_parser("studio", help="Start a local browser-based design session")
    studio.add_argument("--port", type=int, default=0)
    studio.add_argument("--no-browser", action="store_true")
    new = commands.add_parser("design", help="Design a laser network or route a directed planar graph")
    source = new.add_mutually_exclusive_group(required=True)
    source.add_argument("input", nargs="?", type=Path, help="Brief or graph JSON file")
    source.add_argument("--request", help='e.g. "556 nm 100 mW DP +160 MHz, SP -80 MHz, DIR 0 MHz"')
    new.add_argument("-o", "--output", type=Path, required=True, help="New or empty output folder")
    new.add_argument(
        "--cad", action="store_true", help="Add STEP models and solid readback (cadquery-ocp)"
    )
    new.add_argument(
        "--native", type=Path, metavar="CORE", help="Also check the same reference layout with Core"
    )
    check = commands.add_parser("verify", help="Verify digests and independently replay the design")
    check.add_argument("folder", type=Path)
    commands.add_parser("doctor", help="List optional dependencies; does not install anything")
    core = commands.add_parser("setup-core", help="Fetch and build the pinned public planning engine")
    core.add_argument("path", type=Path, help="New target directory")
    return p


def main(argv=None):
    from architecture.commands import dispatch, COMMANDS
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in COMMANDS:
        return dispatch(argv)
    p = parser()
    p.epilog = "HKSOP/0.7  ·  " + "  ".join(sorted(COMMANDS)) + "  (use COMMAND --help)"
    args = p.parse_args(argv)
    try:
        if args.command == "doctor":
            from importlib.util import find_spec

            print("Python", sys.version.split()[0], "· standalone design ready")
            print("STEP:", "available" if find_spec("OCP") else "optional, install the cad extra")
            print(
                "Core:",
                "Git and Node found"
                if shutil.which("node") and shutil.which("git")
                else "optional, needs Git and Node 20+",
            )
        elif args.command == "studio":
            from .studio import serve

            serve(port=args.port, open_browser=not args.no_browser)
        elif args.command == "verify":
            if any((args.folder / n).is_file() for n in ("language-manifest.json","views.json")):
                return dispatch(["replay", str(args.folder)])
            total = verify(args.folder)
            print(f"Verified {total} files and replayed design. Manufacturing not released.")
        elif args.command == "setup-core":
            from .bootstrap import prepare

            prepare(args.path)
        elif args.command == "design":
            raw = read_input(args.input) if args.input else parse_request(args.request)
            if "document" in raw or raw.get("format") == "HKSOP-Design/1":
                if args.cad or args.native:
                    raise ValueError("Use a routed and fully dimensioned project for CAD or Core")
                from architecture.commands import read
                from architecture.api import perform
                from architecture.issue import issue, verify_issue
                from architecture.pipeline import core

                request = read(args.input)
                if raw.get("format") == "HKSOP-Design/1":
                    result, db = {}, request
                else:
                    result = perform("search" if "rules" in request else "propose", request)
                    db = result.pop("selected", None) or result.pop("design", None)
                if not db:
                    print(core.dumps(result))
                    return 1 if result.get("state") == "fail" else 3
                issue(db, args.output)
                result["replay"] = verify_issue(args.output)
                print(core.dumps(result))
                return 0 if result["replay"]["verified"] else 3
            if raw.get("format") == "HKSOP/0.7":
                if args.cad or args.native:
                    raise ValueError("A native expression graph alone does not specify board geometry")
                return dispatch(["review", str(args.input), "-o", str(args.output)])
            package = design(raw)
            entry = save(args.output, raw, package, args.cad, args.native)
            project, _, report, _ = package
            print(
                f"Design passed {len(report['checks'])} checks · {len(project['alternatives'])} candidates"
            )
            print("Reference design only. Inspect assumptions and pending hardware before fabrication.")
            print(entry)
        return 0
    except NoSolution as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        ArithmeticError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"hksop: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
