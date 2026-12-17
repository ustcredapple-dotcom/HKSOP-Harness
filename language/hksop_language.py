"""HKSOP 0.6 独立入口。只按显式参数加载模型、器件、规范和分析器。"""
import argparse
from pathlib import Path
import sys

if __package__:
    from . import hksop06 as package
else:
    import hksop06 as package
from importlib import import_module


def module(name):
    return import_module("." + name, package.__name__)


core = module("lang_core")
HOME = Path(__file__).resolve().parent
MODELS = {"ray1@1":"optics_ray", "gaussian@1":"optics_gaussian", "polarization@1":"optics_polarization"}


def read(path):
    return core.loads(Path(path).read_text(encoding="utf-8-sig"))


def execute(args):
    doc = read(args.input)
    if args.action == "check":
        return {"format":core.FORMAT,"syntax":"pass","order":core.validate(doc)}
    if args.action == "migrate":
        return module("legacy05").migrate(doc,read(HOME/"standards"/"board-1mm.json"))
    compiled = module("compose_case").compose(
        doc, models=[module(MODELS[k]) for k in args.model],
        catalogs=[read(p) for p in args.components], standards=[read(p) for p in args.standard])
    if args.action == "compile":
        return compiled
    ir = module("affine_adapter").lower(compiled)
    if args.action == "ir":
        return ir
    report = module("solver_affine").solve(ir)
    report["analysis"] = {"format":core.FORMAT,"solver":args.solver,
                          "resolution":compiled.get("meta",{}).get("resolution",{})}
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="HKSOP 0.6")
    commands = parser.add_subparsers(dest="action",required=True)
    for key in ("check","compile","ir","solve","migrate"):
        p = commands.add_parser(key)
        p.add_argument("input",type=Path)
        if key in ("compile","ir","solve"):
            p.add_argument("--model",action="append",choices=tuple(MODELS),default=[])
            p.add_argument("--components",action="append",type=Path,default=[])
            p.add_argument("--standard",action="append",type=Path,default=[])
        if key == "solve":
            p.add_argument("--solver",choices=["affine@1"],default="affine@1")
    try:
        print(core.dumps(execute(parser.parse_args(argv))))
        return 0
    except RuntimeError as exc:
        print(core.dumps({"state":"unknown","reason":str(exc)}),file=sys.stderr)
        return 3
    except (OSError,KeyError,TypeError,ValueError,IndexError,AttributeError,ArithmeticError) as exc:
        print(core.dumps({"state":"invalid","reason":str(exc)}),file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
