"""在仓库根目录运行 python3 -B language/test_hksop07.py。"""
from copy import deepcopy
from fractions import Fraction as Q
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from language.hksop07 import period_core as core, ray_gain, linear_polarization as polar
from language.hksop07.compile07 import compose, lower
from language.hksop07.solver_periodic import arcs, solve


def read(name):
    return core.loads((HERE/"examples"/(name+".json")).read_text(encoding="utf-8"))


def run(d,models=(),**options):
    return solve(lower(compose(d,models=models,**options)))


def rule(lhs,rhs=0,tol=0,use="accept",**kw):
    return dict(lhs=lhs,rhs=rhs,cmp="==",use=use,tol=tol,**kw)


def pair(role="control"):
    return {"id":"pair","mode":"candidate","format":core.FORMAT,"root":"G",
            "units":{"p":{"unit":"deg","period":180}},
            "vectors":{"I":{"v":{"p":"@u"}},"A":{},"B":{}},
            "factors":{"u":{"role":role,"value":0,"unit":"deg","range":[0,180]}},
            "maps":{"G":{"op":"expr","in":["I"],"out":["A","B"],
                         "expr":{"A.p":"I.p","B.p":["neg","I.p"]}}},
            "constraints":[]}


class Periodic(unittest.TestCase):
    def test_fields_and_signed_residual(self):
        r=run(read("periodic-angles"))
        self.assertEqual([v["state"] for v in r["accept"]],["pass","fail","pass","fail"])
        self.assertEqual([v["signed_residual"] for v in r["periodic"]],[Q(-1,2),Q(359,2),0])
        self.assertEqual(r["periodic"][0]["distance"],Q(1,2))
        self.assertNotIn("period",r["fields"]["O.dx"])
        for a,b,y in [(0,Q("179.5"),Q(".5")),(90,0,-90),(-90,0,-90),(270,0,-90)]:
            self.assertEqual(core.signed_delta(a,b,180),y)
            self.assertEqual(core.distance(a,b,180),abs(y))

    def test_periodic_locked_intervals(self):
        d=pair("noise")
        d["constraints"]=[rule("A.p",tol=1)]
        for lo,hi,ok,worst in [(179,181,True,1),(178,181,False,2),(-1,179,False,90),
                               (89,91,False,90),(90,90,False,90),(-181,-179,True,1)]:
            d["factors"]["u"].update(value=lo,range=[lo,hi])
            result=run(d)["accept"][0]
            self.assertEqual(result["state"],"pass" if ok else "fail")
            self.assertEqual(result["worst_distance"],worst)
        self.assertEqual(arcs([(89,90)],180),
                         [dict(lo=-90,hi=-90,hi_closed=True),dict(lo=89,hi=90,hi_closed=False)])
        self.assertEqual(arcs([(-1,1)],180,signed=False),
                         [dict(lo=0,hi=1,hi_closed=True),dict(lo=179,hi=180,hi_closed=False)])

    def test_joint_integer_copies(self):
        d=pair()
        a,b=rule("A.p",45,use="target"),rule("B.p",45,use="target")
        for c in [a,b]:
            d["constraints"]=[c]
            self.assertEqual(run(d)["targets"],"pass")
        d["constraints"]=[a,b]
        self.assertEqual(run(d)["targets"],"fail")
        b["rhs"]=135
        self.assertEqual(run(d)["witness"],{"u":45})

    def test_window_uses_union(self):
        d=pair()
        d["constraints"]=[rule("A.p",tol=1,use="window"),rule("A.p",90,use="target")]
        result=run(d)
        self.assertEqual(result["fields"]["A.p"]["reach_parts"],[[0,1],[179,180]])
        self.assertEqual(result["targets"],"fail")
        d["constraints"][1]["rhs"]=179
        self.assertEqual(run(d)["witness"],{"u":179})
        d["constraints"][0]["tol"]=0
        self.assertEqual(run(d)["reachable_dimension"]["joint"],0)
        d["factors"]["u"]["role"]="noise"
        d["constraints"]=[rule("A.p",tol=1,use="window"),rule("A.p",tol=1)]
        r=run(d)
        self.assertTrue(r["conditional"])
        self.assertEqual(r["accept"][0]["residual_parts"],[[0,1],[179,180]])
        self.assertEqual(r["accept"][0]["state"],"pass")

    def test_empty_is_not_pass(self):
        d=pair("noise")
        d["constraints"]=[rule("A.p",use="window"),rule("B.p",15,use="domain"),rule("A.p",tol=90)]
        r=run(d)
        self.assertEqual(r["locked_domain"],"fail")
        self.assertEqual(r["accept"][0]["state"],"unknown")
        self.assertIsNone(r["reachable_dimension"]["joint"])
        d["constraints"]=d["constraints"][-1:]
        self.assertEqual(run(d)["accept"][0]["state"],"pass")

    def test_mechanical_stops(self):
        d=read("periodic-waveplate")
        x=run(d,[polar])
        self.assertEqual(x["fields"]["O.phi"]["reach_parts"],[[0,1],[179,180]])
        self.assertEqual(x["targets"],"fail")
        self.assertEqual(x["accept"][0]["state"],"pass")
        d["constraints"]=[rule("O.phi",Q("179.5"),use="target")]
        d["factors"]["theta"].update(value=0,range=[0,20])
        self.assertEqual(run(d,[polar])["targets"],"fail")
        d["factors"]["theta"]["range"]=[-1,20]
        self.assertEqual(run(d,[polar])["witness"],{"theta":Q(-1,4)})

    def test_compound_and_shared_noise(self):
        d=pair("noise")
        d["constraints"]=[rule(["+","A.p","B.p"],period=180)]
        self.assertEqual(run(d)["accept"][0]["worst_distance"],0)
        del d["constraints"][0]["period"]
        with self.assertRaises(ValueError):
            run(d)
        d["constraints"]=[rule("A.p",180,period=None)]
        self.assertEqual(run(d)["accept"][0]["state"],"fail")
        d["constraints"]=[rule("A.p",1,cmp_override="bad")]
        with self.assertRaises(ValueError):
            run(d)

    def test_errors(self):
        for p in [0,-180,True,"2*pi","180",{"invalid":1}]:
            d=pair()
            d["units"]["p"]["period"]=p
            with self.assertRaises(ValueError):
                core.validate(d)
        d=read("periodic-angles")
        d["constraints"]=[rule("O.phi","O.azimuth")]
        with self.assertRaises(ValueError):
            core.validate(d)
        d["constraints"]=[dict(rule("O.phi"),cmp="<=")]
        with self.assertRaises(ValueError):
            core.validate(d)
        d["constraints"][0]["period"]=None
        self.assertEqual(run(d)["accept"][0]["state"],"fail")
        d=pair()
        d["constraints"]=[rule("A.p",use="target")]
        d["factors"]["u"]["range"]=[0,10**9]
        with self.assertRaises(core.Unknown):
            run(d)

    def test_symbolic_radian_period(self):
        d=read("periodic-angles")
        d["constraints"]=[rule(["scale",1,"rad","um","O.phase"],period="2*pi")]
        with self.assertRaises(ValueError):
            run(d)
        d["factors"]={"z":{"unit":"rad","role":"fixed","value":{"$pi":[4,1]}}}
        d["constraints"]=[rule("@z",period="2*pi"),rule(["scale",1,"um","rad","O.dx"],period="2π")]
        r=run(d)
        self.assertEqual([v["state"] for v in r["accept"]],["pass","fail"])

    def test_implicit_check_and_replay(self):
        d=read("periodic-angles")
        d["constraints"]=[]
        d["vectors"]["O"]["v"]={"phase":0}
        self.assertEqual(run(d)["accept"][0]["state"],"pass")
        for name,models in [("periodic-waveplate",[polar]),("linkage",[ray_gain]),("periodic-angles",[])]:
            d=read(name)
            old=deepcopy(d)
            compiled=compose(d,models=models)
            self.assertEqual(old,d)
            self.assertEqual(run(d,models),run(core.loads(core.dumps(compiled))))


class Gain(unittest.TestCase):
    def test_opposite_gain(self):
        r=run(read("linkage"),[ray_gain])
        self.assertEqual((r["rank"],r["controls"],r["noise"]),(1,["u"],["e"]))
        self.assertEqual(r["J"],[[0],[2],[0],[-2]])
        self.assertEqual(r["E"],[[0],[2],[0],[2]])
        self.assertEqual(r["witness"],{"u":3})
        self.assertEqual([a["lhs_minus_rhs"] for a in r["accept"]],[[-4,4],[0,0]])

    def test_incident_sign_separate(self):
        d=read("linkage")
        d["vectors"]["I"]["v"]["da"]=7
        d["maps"]["MA"]["params"].update(sign=-1,turn=[{"factor":"@u","gain":Q(-1,4)},"@e"])
        d["factors"]["u"]["value"]=2
        r=run(d,[ray_gain])
        self.assertEqual(r["fields"]["A.da"]["value"],-8)
        self.assertEqual((r["J"][1],r["E"][1]),([Q(-1,2)],[2]))
        d["maps"]["MA"]["params"]["turn"]=[{"factor":"@u","gain":0},{"factor":"@e"}]
        self.assertEqual(run(d,[ray_gain])["J"][1],[0])

    def test_old_forms_and_rejections(self):
        d=read("linkage")
        d["maps"]["MA"]["params"]["turn"]=["@u","@e"]
        self.assertEqual(run(d,[ray_gain]),run(read("linkage"),[ray_gain]))
        for t in [[{"factor":"@u","gain":True}],["@u",{"factor":"@u"}],
                  [{"factor":"@u","gain":"-1"}],[{"factor":"@missing"}],[{"factor":"u"}]]:
            d["maps"]["MA"]["params"]["turn"]=t
            with self.assertRaises(ValueError):
                run(d,[ray_gain])
        d=read("linkage")
        d["factors"]["u"]["unit"]="um"
        with self.assertRaises(ValueError):
            run(d,[ray_gain])


class Entry(unittest.TestCase):
    def test_entry(self):
        for name,opts,rc in [
            ("linkage",["--model","ray1@2"],0),
            ("periodic-waveplate",["--model","polarization@2"],0),
            ("periodic-angles",[],0),
            ("periodic-angles",["--solver","affine@1"],2),
            ("gain",[],0),
            ("gain",["--solver","periodic@1"],2)]:
            p=subprocess.run([sys.executable,"-B",str(HERE/"hksop_language.py"),"solve",
                              str(HERE/"examples"/(name+".json")),*opts],capture_output=True,text=True)
            self.assertEqual(p.returncode,rc,p.stderr)
            core.loads(p.stdout or p.stderr)


if __name__=="__main__":
    unittest.main(verbosity=2)
