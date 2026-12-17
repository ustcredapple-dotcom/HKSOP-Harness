"""HKSOP 0.7 独立入口（兼容 0.6）。只按显式参数加载模型、器件、规范和分析器。"""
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
    if doc.get("format") == "HKSOP/0.7" and args.action != "migrate":
        return version7(args,doc)
    if args.action == "migrate" and doc.get("format")==core.FORMAT:
        core.validate(doc)
        return dict(doc,format="HKSOP/0.7")
    if args.action == "check":
        return {"format":core.FORMAT,"syntax":"pass","order":core.validate(doc)}
    if args.action == "migrate":
        return module("legacy05").migrate(doc,read(HOME/"standards"/"board-1mm.json"))
    if any(k not in MODELS for k in args.model) or getattr(args,"solver",None) == "periodic@1":
        raise ValueError("新模型和周期语义需要 HKSOP/0.7 文档")
    compiled = module("compose_case").compose(
        doc, models=[module(MODELS[k]) for k in args.model],
        catalogs=[read(p) for p in args.components], standards=[read(p) for p in args.standard])
    if args.action == "compile":
        return compiled
    ir = module("affine_adapter").lower(compiled)
    if args.action == "ir":
        return ir
    report = module("solver_affine").solve(ir)
    report["analysis"] = {"format":core.FORMAT,"solver":args.solver or "affine@1",
                          "resolution":compiled.get("meta",{}).get("resolution",{})}
    return report


V7_MODELS = {"ray1@2":"ray_gain", "polarization@2":"linear_polarization"}


def version7(args, doc):
    # 以命名空间包加载共用引擎，支持脚本入口和 python -m 两种方式。
    root = __package__ or HOME.name
    if not __package__ and str(HOME.parent) not in sys.path:
        sys.path.insert(0,str(HOME.parent))

    def v7(name):
        return import_module(root+".hksop07."+name)

    api = v7("period_core")
    if args.action == "check":
        return {"format":api.FORMAT,"syntax":"pass","order":api.validate(doc)}
    models = [v7(V7_MODELS[k]) if k in V7_MODELS else module(MODELS[k]) for k in args.model]
    transform = v7("compile07")
    compiled = transform.compose(doc,models=models,catalogs=[read(p) for p in args.components],
                                 standards=[read(p) for p in args.standard])
    if args.action == "compile":
        return compiled
    ir = transform.lower(compiled)
    if args.action == "ir":
        return ir
    if args.solver=="affine@1":
        if any("period" in f for f in ir["fields"].values()) or any(
                c["cmp"]=="periodic_eq" for c in ir["constraints"]):
            raise ValueError("纯仿射求解器不接受周期量，请使用 periodic@1")
        result = module("solver_affine").solve(ir)
    else:
        result = v7("solver_periodic").solve(ir)
    result["analysis"] = {"format":api.FORMAT,"solver":args.solver or "periodic@1",
                          "resolution":compiled.get("meta",{}).get("resolution",{})}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="HKSOP 0.7 / 0.6")
    commands = parser.add_subparsers(dest="action",required=True)
    for key in ("check","compile","ir","solve","migrate"):
        p = commands.add_parser(key)
        p.add_argument("input",type=Path)
        if key in ("compile","ir","solve"):
            p.add_argument("--model",action="append",choices=tuple(MODELS | V7_MODELS),default=[])
            p.add_argument("--components",action="append",type=Path,default=[])
            p.add_argument("--standard",action="append",type=Path,default=[])
        if key == "solve":
            p.add_argument("--solver",choices=["affine@1","periodic@1"])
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
