"""Independent checks of bench@1 against analytic limiting cases."""
import math
import operator
import unittest
from fractions import Fraction as Q

from architecture import models
from language.hksop06.lang_core import Unknown, dumps, loads
from language.hksop07.compile07 import compose, lower
from language.hksop07.period_core import validate
from language.hksop07.solver_periodic import solve


def mapping(op, state, **params):
    return {"op": "bench_" + op, "in": ["I"],
            "out": ["T", "R"] if op in ("pbs", "sampler") else ["T"],
            "params": dict(fields=list(state), **params)}


def compile_case(m, state, factors=None):
    document = {"format": "HKSOP/0.7", "mode": "candidate", "id": "test",
                "root": "M", "vectors": {"I": {"v": state}, **{k: {} for k in m["out"]}},
                "maps": {"M": m}, "factors": factors or {}}
    compiled = compose(document, models=[models])
    replay = loads(dumps(compiled))
    validate(replay, resolved=True)
    return replay


def evaluate(t, env):
    # Only the expression subset emitted by this plugin. No solver assumptions.
    if isinstance(t, str):
        return env[t]
    if not isinstance(t, list):
        return t
    if t[0] == "scale":
        return t[1] * evaluate(t[4], env)
    fn = {"+": operator.add, "-": operator.sub, "*": operator.mul,
          "/": operator.truediv, "neg": operator.neg, "sin": math.sin, "cos": math.cos}
    return fn[t[0]](*(evaluate(x, env) for x in t[1:]))


def stage(op, state, factors=None, **params):
    models.validate_state(state)
    m = mapping(op, state, **params)
    models.validate_params(m, factors or {})
    doc = compile_case(m, state, factors)
    env = {"I." + k: v for k, v in state.items()}
    env.update({"@" + k: f["value"] for k, f in (factors or {}).items()})
    result = {port: {} for port in m["out"]}
    for key, t in doc["maps"]["M"]["expr"].items():
        port, field = key.split(".")
        result[port][field] = evaluate(t, env)
    for row in result.values():
        models.validate_state(row)
    return list(result.values())


H = dict(power=2, s1=2, s2=0, s3=0)
D = dict(power=2, s1=0, s2=2, s3=0)
RAY = dict(dx=2, da=10, dh=-3, db=-5, qRe=2, qIm=3)
FULL = {**H, **RAY, "lambda": 556, "freqShift": 0}


class Models(unittest.TestCase):
    def test_mixed_propagation(self):
        out, = stage("space", FULL, length=100)
        self.assertEqual(out, dict(FULL, dx=3, dh=Q(-7, 2), qRe=102))
        variable = {"L": dict(role="fixed", value=100, unit="mm")}
        self.assertEqual([out], stage("space", FULL, variable, length="@L"))

    def test_lens_and_complex_q(self):
        for focal in (100, -100):
            fc = {"f": dict(role="fixed", value=focal, unit="mm")}
            out, = stage("lens", FULL, fc, focal="@f")
            self.assertEqual(out["da"], 10 - 2000 / focal)
            self.assertEqual(out["db"], -5 + 3000 / focal)
            q = complex(FULL["qRe"], FULL["qIm"])
            self.assertAlmostEqual(complex(out["qRe"], out["qIm"]), q / (1 - q / focal))
        # Fixed data evaluate exactly. A variable focal length needs nonlinear analysis.
        lower(compile_case(mapping("lens", FULL, focal=100), FULL))
        variable = {"f": dict(role="control", value=100, unit="mm", range=[90, 110])}
        with self.assertRaises(Unknown):
            lower(compile_case(mapping("lens", FULL, focal="@f"), FULL, variable))

    def test_mirror_shared_axes(self):
        factors = {"u": dict(role="control", unit="urad", value=2, range=[-5, 5])}
        args = dict(turn=[{"factor": "@u", "gain": Q(-1, 2)}], tilt=["@u"], sign=-1)
        out, = stage("mirror", FULL, factors, **args)
        self.assertEqual(out, dict(FULL, dx=-2, da=-12, db=-1))
        report = solve(lower(compile_case(mapping("mirror", FULL, **args), FULL, factors)))
        self.assertEqual(report["controls"], ["u"])
        self.assertEqual(report["rank"], 1)

    def test_retarders_and_order(self):
        self.assertEqual(stage("hwp", H, axis=Q(45, 2)), [D])
        circular, = stage("qwp", D, axis=0)
        self.assertEqual(circular, dict(power=2, s1=0, s2=0, s3=2))
        self.assertEqual(stage("qwp", circular, axis=0), [dict(D, s2=-2)])
        self.assertEqual(stage("dual", H, qwp=0, hwp=Q(45, 2)), [D])
        self.assertEqual(stage("dual", H, qwp=0, hwp=Q(45, 2), order="HWP_QWP"), [circular])

    def test_arbitrary_axis_with_shared_factor(self):
        params = {"a": dict(role="control", unit="deg", value=15, range=[-90, 90])}
        out, = stage("hwp", H, params, axis="@a")
        self.assertAlmostEqual(out["s1"], 1)
        self.assertAlmostEqual(out["s2"], math.sqrt(3))
        q, = stage("qwp", H, params, axis="@a")
        self.assertAlmostEqual(q["s1"], 1.5)
        self.assertAlmostEqual(q["s2"], math.sqrt(3) / 2)
        self.assertAlmostEqual(q["s3"], -1)

    def test_pbs_transmission_reflection(self):
        t, r = stage("pbs", dict(D, s1=1, s2=0), eta=Q(4, 5))
        self.assertEqual(t, dict(power=Q(6, 5), s1=Q(6, 5), s2=0, s3=0))
        self.assertEqual(r, dict(power=Q(2, 5), s1=Q(-2, 5), s2=0, s3=0))
        self.assertEqual(stage("pbs", H)[1]["power"], 0)

    def test_sampler_and_coupling(self):
        factors = {"r": dict(role="fixed", unit="1", value=Q(1, 10))}
        t, r = stage("sampler", FULL, factors, reflectance="@r", eta=Q(9, 10))
        for k in ("power", "s1", "s2", "s3"):
            self.assertEqual(t[k] + r[k], Q(9, 10) * FULL[k])
        self.assertEqual(r["power"], Q(9, 50))
        self.assertEqual(stage("coupler", D, eta=Q(1, 2)), [dict(D, power=1, s2=1)])
        self.assertEqual(stage("isolator", H, axis=90, eta=1)[0]["power"], 0)

    def test_double_pass_reuses_one_rf(self):
        src = dict(power=100, freqShift=0)
        first = mapping("aom", src, order=-1, rf="@rf", eta=Q(4, 5))
        second = dict(first, **{"in": ["T"], "out": ["U"]})
        group = {"op": "group", "in": ["I"], "out": ["U"], "children": ["M1", "M2"]}
        doc = {"format": "HKSOP/0.7", "id": "double", "mode": "candidate", "root": "G",
               "vectors": {"I": {"v": src}, "T": {}, "U": {}},
               "maps": {"G": group, "M1": first, "M2": second},
               "factors": {"rf": dict(role="control", unit="MHz", value=100, range=[90, 110])}}
        r = solve(lower(compose(doc, models=[models])))
        self.assertEqual(r["controls"], ["rf"])
        self.assertEqual(r["fields"]["U.freqShift"]["value"], -200)
        self.assertEqual(r["fields"]["U.freqShift"]["reach"], [-220, -180])
        self.assertEqual(r["fields"]["U.power"]["value"], 64)

    def test_invalid_numbers_and_units(self):
        for x in (dict(H, s1=3), dict(power=-1), dict(da=0), dict(qRe=0, qIm=0),
                  dict(freqShift=math.inf), {"lambda": 0}, {"power": True}, dict(H, phi=0)):
            with self.subTest(x=x), self.assertRaises(ValueError):
                models.validate_state(x)
        for m in (mapping("pbs", {"power": 10}), mapping("space", FULL, length=-1),
                  mapping("lens", FULL, focal=0), mapping("mirror", FULL, turn=["@a", "@a"]),
                  mapping("aom", FULL, order=1, rf=80), mapping("aom", FULL, order=2, rf=80, eta=1),
                  mapping("hwp", FULL, axis=True), mapping("dual", FULL, order="x", hwp=0, qwp=0),
                  mapping("sampler", FULL, reflectance=2), mapping("coupler", FULL, eta=-1)):
            with self.subTest(m=m), self.assertRaises(ValueError):
                models.emit(m)
        bad = mapping("sampler", FULL, reflectance="@r")
        with self.assertRaises(ValueError):
            models.validate_params(bad, {"r": 2})
        with self.assertRaises(ValueError):
            compile_case(bad, FULL, {"r": dict(unit="deg", role="fixed", value=1)})

    def test_no_implicit_drop_or_created_stokes(self):
        with self.assertRaises(ValueError):
            compile_case(mapping("space", RAY, length=0), FULL)
        with self.assertRaises(ValueError):
            compile_case(mapping("pbs", H), {"power": 1, "s1": 1, "s2": 0})
