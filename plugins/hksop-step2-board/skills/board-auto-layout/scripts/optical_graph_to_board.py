#!/usr/bin/env python3
"""Generate a six-step optical board design using only the Python standard library."""
import argparse
import os
import math
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
# Isolated Python omits the script directory, which holds the bundled graph reader.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from optical_graph_render import read_graphs
from optical_layout import run_layer2_pipeline
from optical_layout.hksop_runtime import library_root


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("input",type=Path)
    p.add_argument("--func");p.add_argument("--board",default="auto");p.add_argument("--pitch",choices=(25.,12.5),type=float,default=None)
    p.add_argument("--height-policy",choices=("fixed","auto"),default="auto")
    p.add_argument("--mounting-holes",choices=(4,8),type=int,default=4);p.add_argument("-o","--output",required=True,type=Path)
    p.add_argument("--profile", choices=["public-manual"], help="Explicitly request public manual mounts")
    p.add_argument("--root", type=Path, help="HKSOP core checkout")
    p.add_argument("--hardware", type=Path, help="Per-node hardware JSON for ordinary layout")
    p.add_argument("--rationale", type=Path, help="UTF-8 Markdown explaining the design")
    choice=p.add_mutually_exclusive_group()
    choice.add_argument("--selection",type=Path,help="Apply an explicitly reviewed laser-aom-plan.json")
    choice.add_argument("--laser-aom-plan", action="store_true",
                   help="Write a laser splitter hardware shortlist only, without routing a board")
    p.add_argument("--max-cw-mw", type=float,
                   help="Confirmed upper bound for continuous source power, including adjustment")
    a=p.parse_args(argv)
    if (a.selection or a.laser_aom_plan) and (a.hardware or a.rationale):
        p.error("--hardware/--rationale apply to ordinary layout only")
    if a.max_cw_mw is not None and not a.laser_aom_plan:
        p.error("--max-cw-mw requires --laser-aom-plan")
    try:
        if a.profile:
            os.environ["HKSOP_LAYOUT_PROFILE"] = a.profile
        if a.root is not None:
            os.environ["HKSOP_ROOT"] = str(library_root(a.root))
        path=a.input.resolve(strict=True)
        if path.suffix.lower()==".json":
            supplied=json.loads(path.read_bytes())
            if "trace" in supplied and supplied["trace"].get("valid") is not True:raise ValueError("上游 trace 未通过体检")
        _,graph=read_graphs(path,a.func,False)[0]
        if a.laser_aom_plan:
            from optical_layout import output_directory
            from optical_layout.bridge_refactored import save
            from optical_layout.selection import selection_plan
            plan = selection_plan(graph, pitch=a.pitch or 25, max_cw_mw=a.max_cw_mw)
            dest = output_directory(a.output) / "laser-aom-plan.json"
            if dest.resolve() == path:
                raise ValueError("Plan would overwrite its input")
            save(dest, plan)
            print(f"选型预审 · 待核 {len(plan['review'])} 项 · 未排板，未放行 · {dest}")
            return 0
        if a.selection:
            from optical_layout.selection import apply_selection
            q=apply_selection(graph,a.selection,a.output,a.board,a.pitch,a.height_policy,a.mounting_holes)
            print(f"{q['name']} · 选型与光闸预留核对通过 · 未制造放行 · {a.output.resolve()/'selection-verification.json'}")
            return 0
        rationale=a.rationale.read_text(encoding="utf-8") if a.rationale else ""
        hardware=json.loads(a.hardware.read_bytes()) if a.hardware else {}
        if not isinstance(hardware,dict) or any(k not in graph.nodes or not isinstance(v,dict) for k,v in hardware.items()):
            raise ValueError("--hardware must map known node IDs to objects")
        for key,row in hardware.items():
            unknown=set(row)-{"entrancePort","hardware","envelopeMm","bareHeightMm","exitSide","containEntireHead","fixedFocus","collimator","lensModel","kitId","actuation"}
            if unknown:
                raise ValueError(f"Unsupported hardware fields for {key}: {sorted(unknown)}")
            for field in ("entrancePort","containEntireHead","fixedFocus"):
                if field in row and not isinstance(row[field],bool):
                    raise ValueError(f"{key}.{field} requires a boolean")
            lengths=row.get("envelopeMm",[1,1])
            if not isinstance(lengths,list) or len(lengths)!=2 or not all(type(n) in (int,float) and math.isfinite(n) and n>0 for n in lengths+[row.get("bareHeightMm",1)]):
                raise ValueError(f"Invalid mechanical dimensions on {key}")
            node_type = type(graph.nodes[key]).__name__
            fixed_head = node_type in ("FiberSource","FiberCoupler") and (
                row.get("fixedFocus") or str(row.get("collimator",row.get("lensModel",""))).upper().startswith("F240"))
            if "kitId" in row and (not isinstance(row["kitId"],str) or not row["kitId"].strip()):
                raise ValueError(f"Expected a nonempty kit ID for {key}")
            if "kitId" in row and node_type not in ("HalfWaveplate","QuarterWaveplate","DualWaveplate") and not fixed_head:
                raise ValueError(f"Unsupported kit override for {key}; use --selection to lock the full plan")
            if "actuation" in row and (type(graph.nodes[key]).__name__ not in ("HalfWaveplate","QuarterWaveplate") or row["actuation"] not in ("motorized","manual")):
                raise ValueError(f"Unsupported drive request for {key}")
        q=run_layer2_pipeline(graph,a.output,a.board,a.pitch,a.height_policy,rationale,hardware,a.mounting_holes)
        print(f'{q["name"]} · {q["board"]} mm · {q["stages"]} LS30 · verify 0 · {a.output.resolve()/"step_by_step_walkthrough.html"}')
    except (RuntimeError,ValueError,KeyError,OSError,AttributeError) as exc:
        print(str(exc),file=sys.stderr);return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
