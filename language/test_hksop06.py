"""在 Harness 根目录执行 python3 -B language/test_hksop06.py。"""
from copy import deepcopy
from fractions import Fraction as Q
from pathlib import Path
import subprocess
import sys
import unittest

from hksop06 import lang_core as core
from hksop06 import optics_ray as rays, optics_gaussian as gauss, optics_polarization as polar
from hksop06.affine_adapter import lower
from hksop06.compose_case import compose
from hksop06.legacy05 import migrate
from hksop06.solver_affine import solve

HERE = Path(__file__).resolve().parent


def read(name, folder="examples"):
    return core.loads((HERE/folder/(name+".json")).read_text(encoding="utf-8"))


def board():
    return read("board-1mm","standards")


def mounts():
    return read("steering-demo","components")


def resolve(d, models=(rays,), catalogs=(), standards=()):
    return compose(d,models=models,catalogs=catalogs,standards=standards)


def evaluate(d):
    return solve(lower(d))


class HKSOP06(unittest.TestCase):
    def test_core_without_plugins(self):
        code = """import sys
from hksop06.lang_core import loads,validate
d=loads(open('examples/gain.json', encoding='utf-8').read())
assert validate(d)==['G']
assert set(x for x in sys.modules if x.startswith('hksop06.'))=={'hksop06.lang_core'}
from hksop06.affine_adapter import lower
from hksop06.solver_affine import solve
r=solve(lower(d))
assert r['rank']==1 and r['fields']['Y.s']['reach']==[-3,3]
assert not any(k.startswith(('hksop06.optics','hksop06.policy','hksop06.component')) for k in sys.modules)
"""
        subprocess.run([sys.executable,"-B","-c",code],cwd=HERE,check=True)
        self.assertEqual(evaluate(read("gain"))["witness"], {"u":Q(2,3)})

    def test_joint(self):
        d = read("three-branches")
        cat = mounts()
        r = evaluate(resolve(d,catalogs=[cat]))
        self.assertEqual(r["controls"],["u0","uA","uB","uC"])
        self.assertEqual(r["J"],r["E"])
        self.assertEqual(r["rank"],4)
        self.assertTrue(all(v=={"rank":2,"while_others_held":1} for v in r["branches"].values()))
        self.assertEqual(r["targets"],"fail")
        self.assertEqual([(v["state"],v["lhs_minus_rhs"]) for v in r["accept"]],
                         [("pass",[-4,4]),("fail",[-16,16])])
        for k,t in zip("ABC",[2,3,2]):
            part = deepcopy(d)
            part["constraints"] = [c for c in d["constraints"] if c["use"]=="target" and c["lhs"][0]==k]
            self.assertEqual(evaluate(resolve(part,catalogs=[cat]))["witness"]["u0"],t)
        d["constraints"][2]["rhs"] = Q("-0.48")
        r = evaluate(resolve(d,catalogs=[cat]))
        self.assertEqual(r["witness"],dict(u0=2,uA=-2,uB=2,uC=-2))
        self.assertEqual(r["accept"][1]["state"],"fail")
        cat["types"]["common"]["factors"]["residual"]["range"]=[Q(-1,4),Q(1,4)]
        tighter = evaluate(resolve(d,catalogs=[cat]))
        self.assertEqual(tighter["J"],r["J"])
        self.assertEqual(tighter["accept"][1]["state"],"pass")

    def test_instances(self):
        d, cat = read("three-branches"),mounts()
        # 同一个型号的两台器件各有一列。改成同一实物的两次使用只保留一列。
        instances = cat["instances"]
        instances.pop("holderB")
        instances["holderA"]["maps"].append("MB")
        r = evaluate(resolve(d,catalogs=[cat]))
        self.assertEqual((r["controls"],r["rank"]),(["u0","uA","uC"],3))
        self.assertEqual(r["J"][1][1], r["J"][3][1])
        self.assertEqual(len(r["noise"]),3)
        with self.assertRaises(ValueError):
            resolve(d,catalogs=[cat,cat])

    def test_rules_without_mutation(self):
        d = read("shared-window")
        initial = deepcopy(d)
        base = resolve(d)
        b1,b2 = board(),read("board-0.9mm","standards")
        b3 = board()
        b3["rules"][0]["tol"]=750
        for rules,x,t in [([],[-200,1800],10000),([b1],[600,1000],2000),([b2],[700,900],1000),
                          ([b3],None,None),([],[-200,1800],10000)]:
            case = resolve(d,standards=rules)
            self.assertEqual(base["maps"],case["maps"])
            r = evaluate(case)
            self.assertEqual(r["J"],evaluate(base)["J"])
            self.assertEqual(r["fields"]["I.da"]["reach"], None if t is None else [-t,t])
            self.assertEqual(r["fields"]["A.dx"]["reach"],x)
            self.assertEqual(r["fields"]["B.dx"]["reach"],x)
            self.assertEqual(r["nominal_domain"], "fail" if t is None else "pass")
            self.assertEqual(r["targets"],"fail")
        self.assertEqual(d,initial)
        d["constraints"].append({"use":"accept","lhs":"A.dx","cmp":"<=","rhs":999})
        self.assertEqual(evaluate(resolve(d,standards=[b3]))["accept"][0]["state"],"unknown")
        with self.assertRaises(ValueError):
            resolve(d,standards=[b1,b1])
        with self.assertRaises(ValueError):
            resolve(d,standards=[read("board-xy-1mm","standards")])

    def test_semantics(self):
        d = read("shared-window")
        d["factors"]["t"]["role"]="noise"
        d["constraints"]=[dict(use="accept",lhs="A.dx",cmp="<=",rhs=900)]
        result=evaluate(resolve(d,standards=[board()]))
        self.assertEqual(result["accept"][0]["state"],"fail")
        self.assertEqual(result["fields"]["A.dx"]["locked"],[600,1000])
        self.assertEqual(result["controls"],[])
        self.assertEqual(result["rank"],0)

    def test_reuse_resolved_document(self):
        d = resolve(read("three-branches"),catalogs=[mounts()])
        replay = core.loads(core.dumps(d))
        self.assertEqual(evaluate(replay), evaluate(d))
        self.assertEqual(evaluate(resolve(replay,[])),evaluate(d))
        with self.assertRaises(ValueError):
            resolve(replay,standards=[board()])

    def test_model_composition(self):
        source=read("mixed-propagation")
        r=evaluate(resolve(source,[rays,gauss,polar]))
        self.assertEqual([r["fields"][k]["value"] for k in r["rows"]],[1,10,102,3])
        with self.assertRaises(core.Unknown):
            resolve(source,[rays])
        with self.assertRaises(ValueError):
            resolve(source,[rays,rays,gauss])
        wave=evaluate(resolve(read("waveplate"),[polar]))
        self.assertEqual(wave["fields"]["O.phi"]["reach"],[0,90])
        self.assertEqual(wave["witness"],{"theta":Q(45,2)})

    def test_legacy_windows(self):
        raw = read("shared-window")
        expected = evaluate(resolve(raw,standards=[board()]))
        raw.update(format="HKSOP-ODL/0.5",profile="ray1")
        for v in raw["vectors"].values():
            v["board"]=True
        with self.assertRaises(ValueError):
            migrate(raw)
        new = migrate(raw,board())
        self.assertEqual(expected,evaluate(new))
        self.assertTrue(all("board" not in v for v in new["vectors"].values()))
        raw["vectors"]["B"]["board"]=False
        self.assertFalse(any(c.get("at")=="B" for c in migrate(raw,board())["constraints"]))

    def test_implicit_and_invalid(self):
        with self.assertRaises(ValueError):
            core.loads('{"a":1,"a":2}')
        for update in (lambda d:d["vectors"]["I"].update(board=True),
                       lambda d:d["maps"]["S"]["params"].update(signs=[0,1]),
                       lambda d:d["maps"]["G"]["children"].append("G"),
                       lambda d:d["maps"]["T"].update({"in":["P"]}),
                       lambda d:d["factors"]["t"].update(unit="um"),
                       lambda d:d["constraints"][0].update(rhs="A.da")):
            d = read("shared-window")
            update(d)
            with self.assertRaises(ValueError):
                resolve(d)

    def test_no_silent_nonlinear_approval(self):
        d = read("gain")
        d["maps"]["G"]["expr"]["Y.s"] = ["*","X.s","X.s"]
        core.validate(d)
        with self.assertRaises(core.Unknown):
            lower(d)
        d["maps"]["G"]["expr"]["Y.s"]="Y.s"
        with self.assertRaises(ValueError):
            core.validate(d)

    def test_dimension_after_constraints(self):
        d = read("gain")
        d["constraints"] += [dict(use="domain",lhs="@u",cmp="==",rhs=0)]
        r = evaluate(d)
        self.assertEqual(r["rank"],1)
        self.assertEqual(r["reachable_dimension"]["joint"],0)
        self.assertEqual(r["fields"]["Y.s"]["reach"],[0,0])
        d["constraints"].append(dict(use="window",lhs="@u",cmp=">=",rhs=1))
        self.assertIsNone(evaluate(d)["reachable_dimension"]["joint"])
        d = read("three-branches")
        d["constraints"].append(dict(use="domain",lhs="@u0",cmp="==",rhs=0))
        self.assertEqual(evaluate(resolve(d,catalogs=[mounts()]))["reachable_dimension"]["joint"],3)

    def test_unit_and_coordinate_guards(self):
        for formula in (["*",2,"@u"],["*","@u",2]):
            d = read("gain")
            d["units"]["s"]="um"
            d["vectors"]["X"]["v"]["s"]=0
            d["maps"]["G"]["expr"]["Y.s"]=formula
            with self.assertRaises(ValueError):
                core.validate(d)
        d = read("gain")
        d["vectors"]["X"]["frame"]="local"
        d["vectors"]["Y"]["frame"]="table"
        d["constraints"][0]["rhs"]="X.s"
        with self.assertRaises(core.Unknown):
            lower(d)
        d = read("mixed-propagation")
        d["maps"]["D"]["op"]="space"
        d.pop("constraints")
        with self.assertRaises(ValueError):
            resolve(d)

    def test_legacy_rejects_changed_rule(self):
        d = read("shared-window")
        d.update(format="HKSOP-ODL/0.5",profile="ray1")
        d["vectors"]["I"]["board"]=True
        p=board()
        p["rules"][0]["tol"]=900
        with self.assertRaises(ValueError):
            migrate(d,p)

    def test_custom_model_and_solver(self):
        class Alternate:
            ID = "custom@1"
            UNITS = {"s":"1"}
            OPS = {"gain":lambda m:{"Y.s":["*","@scale","X.s"]}}
        d = read("gain")
        d["factors"]["scale"]=dict(unit="1",value=4,role="fixed")
        d["maps"]["G"]["op"]="gain"
        del d["maps"]["G"]["expr"]
        bound=resolve(d,[Alternate])
        ir=lower(bound)
        # 独立的工作点读取器与完整求解器消费同一个 IR。
        def nominal(ir):
            def value(f):
                return sum(coeff * (ir["factors"][k]["value"] if k else 1)
                           for k,coeff in f["coeff"].items())
            return {k:value(f) for k,f in ir["fields"].items()}
        self.assertEqual(nominal(ir)["Y.s"],solve(ir)["fields"]["Y.s"]["value"])
        self.assertEqual(solve(ir)["witness"],{"u":Q(1,2)})


    def test_command(self):
        runner=[sys.executable,"-B",str(HERE/"hksop_language.py")]
        for args,ret in [(["solve","examples/gain.json"],0),
                         (["solve","examples/waveplate.json"],3),
                         (["compile","examples/shared-window.json","--model","ray1@1","--standard",
                           "standards/board-xy-1mm.json"],2)]:
            r=subprocess.run(runner+args,cwd=HERE,capture_output=True,text=True)
            self.assertEqual(r.returncode,ret,r.stderr)
            core.loads(r.stdout or r.stderr)


if __name__=="__main__":
    unittest.main(verbosity=2)
