"""Public CLI and standalone replay. The input cannot import Python plugins."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from components import select, catalog
from .pipeline import MODELS, compile_case, analyze, evaluate, core, compile07, plain
from .migrate import migrate, restore
from .database import Design


COMMANDS = ("api","issue","diagnose","check","compile","ir","solve","trace","migrate","restore","parts","review","replay","workspace","screen")


def read(path):
    return core.loads(path.read_text(encoding="utf-8-sig"))


def encode(value):
    return (core.dumps(value)+"\n").encode("utf-8")


def save(path, data):
    with path.open("xb") as f:
        f.write(data)


def execute(compiled):
    result = {"format":"HKSOP-analysis/1","manufacturing_released":False}
    for name, fn in (("point",evaluate),("analysis",analyze)):
        try:
            result[name] = fn(compiled)
        except core.Unknown as exc:
            result[name] = {"state":"unknown","reason":str(exc)}
    return result


def review_design(doc, context, compiled, results):
    db = Design(doc)
    db.record("bindings",context)
    db.record("compiled",compiled)
    db.record("evaluation",results)
    return db.as_dict()


def review(args, doc, compiled):
    root = args.output
    if root.is_symlink() or root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError("review requires a new or empty directory")
    root.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        work = Path(temp) / "package"
        work.mkdir()
        context = dict(models=args.model, catalogs=[read(p) for p in args.components],
                       standards=[read(p) for p in args.standard])
        entries = {"input.json":doc,"bindings.json":context,"compiled.json":compiled,
                   "analysis.json":execute(compiled)}
        entries["design.json"]=review_design(doc,context,compiled,entries["analysis.json"])
        hashes = {}
        for k, obj in entries.items():
            blob = encode(obj)
            save(work/k,blob)
            hashes[k] = hashlib.sha256(blob).hexdigest()
        save(work/"language-manifest.json",encode(dict(format="HKSOP-review/2",files=hashes,
                                                       manufacturing_released=False)))
        replay(work)
        if root.exists():
            root.rmdir()
        work.rename(root)
    return {"review":str(root),"manufacturing_released":False,"verified":True}


def replay(folder):
    if (folder/"views.json").exists():
        from .issue import verify_issue
        return verify_issue(folder)
    manifest = read(folder/"language-manifest.json")
    names = {"input.json","bindings.json","compiled.json","analysis.json"}
    if manifest["format"]=="HKSOP-review/2":
        names.add("design.json")
    if (manifest["format"] not in ("HKSOP-review/1","HKSOP-review/2") or manifest["manufacturing_released"] is not False
            or set(manifest["files"])!=names):
        raise ValueError("unexpected review format or file set")
    for k in names:
        p = folder/k
        if p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest()!=manifest["files"][k]:
            raise ValueError("changed review file "+k)
    env = read(folder/"bindings.json")
    compiled = compile_case(read(folder/"input.json"),env["models"],env["catalogs"],env["standards"])
    if compiled!=read(folder/"compiled.json") or core.loads(core.dumps(execute(compiled)))!=read(folder/"analysis.json"):
        raise ValueError("language replay differs")
    if "design.json" in names:
        saved=Design.from_dict(read(folder/"design.json"))
        rebuilt=review_design(read(folder/"input.json"),env,compiled,execute(compiled))
        if saved.as_dict()!=rebuilt:
            raise ValueError("review database differs")
    return {"verified":True, "files":len(names),"manufacturing_released":False}


def run(a):
    if a.action=="parts":
        rows = catalog()
        if a.nm is None:
            return {k:v for k,v in rows.items() if not a.kind or v["kind"]==a.kind}
        return {k:rows[k] for kind in sorted({v["kind"] for v in rows.values()})
                if not a.kind or a.kind==kind for k in select(kind,a.nm)}
    if a.action=="screen":
        from .screen import screen_workspace
        return screen_workspace(a.input)
    if a.action=="workspace":
        from .workspace import import_workspace, index_workspace
        return (import_workspace(a.input,a.output,extra=a.extra) if a.output else index_workspace(a.input))
    if a.action=="replay":
        return replay(a.input)
    d = read(a.input)
    if a.action=="api":
        from .api import perform
        return perform(a.operation,d)
    if a.action=="issue":
        from .issue import issue
        return issue(d.get("design", d.get("selected", d)), a.output)
    if a.action=="migrate":
        if d.get("format")=="HKSOP-ODL/0.5":
            from language.hksop06.legacy05 import migrate as upgrade
            path = Path(__file__).resolve().parents[1]/"language"/"standards"/"board-1mm.json"
            d = upgrade(d,read(path))
        if d.get("format")=="HKSOP/0.6":
            from language.hksop06.lang_core import validate
            validate(d)
            return dict(d, format=core.FORMAT)
        return migrate(d)
    if a.action=="restore":
        return restore(d)
    if a.action=="check":
        order=core.validate(d)
        if all(m["op"] in {"group","expr"} for m in d["maps"].values()):
            from .pipeline import validate_observations
            validate_observations(d)
        return {"format":core.FORMAT,"syntax":"pass","order":order,"physics":"not_evaluated"}
    if not a.model and any(m["op"].startswith("bench_") for m in d["maps"].values()):
        a.model.append("bench@1")
    c = compile_case(d,a.model,[read(p) for p in a.components],[read(p) for p in a.standard])
    if a.action=="compile":
        return c
    if a.action=="diagnose":
        from .analysis import diagnose
        return diagnose(c,a.rows)
    if a.action=="review":
        return review(a,d,c)
    return {"ir":compile07.lower,"solve":analyze,"trace":evaluate}[a.action](c)


def dispatch(argv):
    name = argv[0]
    p=argparse.ArgumentParser(prog="hksop "+name)
    if name=="api":
        from .api import ACTIONS
        p.add_argument("operation",choices=ACTIONS)
    if name=="diagnose":
        p.add_argument("--row",dest="rows",action="append")
    if name=="parts":
        p.add_argument("--kind")
        p.add_argument("--nm",type=float)
    else:
        p.add_argument("input",type=Path)
    if name not in ("api","issue","parts","migrate","restore","check","replay","workspace","screen"):
        p.add_argument("--model",choices=sorted(MODELS),action="append",default=[])
        p.add_argument("--components",type=Path,action="append",default=[])
        p.add_argument("--standard",type=Path,action="append",default=[])
    if name=="workspace":
        p.add_argument("--extra",type=Path)
    p.add_argument("-o","--output",type=Path,required=name in ("review","issue"))
    a=p.parse_args(argv[1:])
    a.action=name
    try:
        result=run(a)
        if name=="workspace" and a.output:
            result={"index":str(a.output/"index.json"),"manufacturing_released":False}
        blob=encode(result)
        if a.output and name not in ("review","workspace","issue"):
            save(a.output,blob)
        else:
            sys.stdout.write(blob.decode())
        if name=="replay" and result.get("verified") is False:
            return 3
        return 0
    except RuntimeError as exc:
        print(core.dumps({"state":"unknown","reason":str(exc)}),file=sys.stderr)
        return 3
    except (OSError,ValueError,KeyError,TypeError,IndexError,ArithmeticError,AttributeError) as exc:
        print(core.dumps({"state":"invalid","reason":str(exc)}),file=sys.stderr)
        return 2
