"""bench@1: emit HKSOP/0.7 expressions, without any catalog or solver access.

Coordinates are unrolled about each nominal ray.  Stokes components carry
power.  No channel copies power to a second port without a splitting law.
"""
from fractions import Fraction as Q
from math import hypot, isfinite
import re

from language.hksop07.period_core import PI, Unknown

ID = "bench@1"
UNITS = {"power": "mW", "s1": "mW", "s2": "mW", "s3": "mW",
         "dx": "um", "da": "urad", "dh": "um", "db": "urad",
         "qRe": "mm", "qIm": "mm", "lambda": "nm", "freqShift": "MHz"}
_STOKES = ("power", "s1", "s2", "s3")
_PAIRS = (("dx", "da"), ("dh", "db"), ("qRe", "qIm"))
# Additional mandatory and optional keys, beyond fields and scalar eta.
_KEYS = {
    "space": ({"length"}, set()),
    "lens": ({"focal"}, set()),
    "mirror": (set(), {"turn", "tilt", "sign", "sign_y"}),
    "hwp": ({"axis"}, set()),
    "qwp": ({"axis"}, set()),
    "dual": ({"hwp", "qwp"}, {"order"}),
    "pbs": (set(), set()),
    "sampler": ({"reflectance"}, set()),
    "aom": ({"order", "rf"}, set()),
    "coupler": ({"eta"}, set()),
    "isolator": ({"eta"}, {"axis"}),
}
_PARAM_UNITS = {"eta": "1", "reflectance": "1", "rf": "MHz", "length": "mm",
                "focal": "mm", "axis": "deg", "hwp": "deg", "qwp": "deg"}
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_REF = re.compile(r"@[A-Za-z_][A-Za-z0-9_]*")


def _require(test, message):
    if not test:
        raise ValueError("bench@1: " + message)


def _fields(fields):
    _require(isinstance(fields, list) and fields and all(isinstance(f, str) for f in fields),
             "fields must be a nonempty list of component names")
    names = set(fields)
    _require(len(fields) == len(names) and names <= UNITS.keys(),
             "unknown or repeated component in fields")
    if names.intersection(_STOKES[1:]):
        _require(names.issuperset(_STOKES), "polarization requires power, s1, s2, s3 together")
    for x, y in _PAIRS:
        _require((x in names) == (y in names), f"provide {x}, {y} together")
    return names


def _real(value):
    return type(value) in (int, Q) or (type(value) is float and isfinite(value))


def validate_state(values):
    """Validate a single evaluated cross-section, allowing float roundoff."""
    _require(isinstance(values, dict), "expected a component dictionary")
    names = _fields(list(values))
    for k, v in values.items():
        _require(_real(v), f"{k} must be finite")
    for k in ("lambda", "qIm"):
        if k in names:
            _require(values[k] > 0, f"{k} must be positive")
    if "power" in names:
        _require(values["power"] >= 0, "power cannot be negative")
    if "s1" in names:
        p, a, b, c = (values[k] for k in _STOKES)
        if any(type(v) is float for v in (p, a, b, c)):
            valid = hypot(a, b, c) <= p * (1 + 1e-12)
        else:
            valid = a*a + b*b + c*c <= p*p
        _require(valid, "polarized power exceeds total power")


def _value(v, name, unit, factors):
    if type(v) in (int, Q):
        return v
    _require(isinstance(v, str) and _REF.fullmatch(v), f"{name} needs a number or @ID")
    if factors is None:
        return None  # expressions keep this exact global reference
    _require(v[1:] in factors, f"unknown factor {v}")
    f = factors[v[1:]]
    if isinstance(f, dict):
        _require(f.get("unit") == unit, f"{v} must be in {unit}")
        f = f.get("value")
    if f is None or f == "*":
        raise Unknown(f"unresolved {v}")
    _require(_real(f), f"invalid {v}")
    return f


def _turns(terms, factors):
    """Return signed local responses. A given axis cannot count an ID twice."""
    _require(isinstance(terms, list), "turn and tilt must be lists")
    seen = set()
    for t in terms:
        if isinstance(t, dict):
            _require(set(t) in ({"factor"}, {"factor", "gain"}), "bad mirror response")
            ref, g = t["factor"], t.get("gain", 1)
        else:
            ref, g = t, 1
        _require(type(g) in (int, Q), "gain must be a rational constant")
        _value(ref, "mirror angle", "urad", factors)
        if isinstance(ref, str):
            _require(ref not in seen, f"repeated mirror angle {ref}")
            seen.add(ref)
        yield ref, g


def validate_params(m, factors=None):
    """Check mapping and literal parameters, optionally resolving @IDs at a point."""
    _require(isinstance(m, dict) and isinstance(m.get("op"), str)
             and m["op"] in OPS, "unsupported operation")
    op = m["op"][6:]
    ins, outs, p = m.get("in"), m.get("out"), m.get("params")
    nout = 2 if op in ("pbs", "sampler") else 1
    _require(isinstance(ins, list) and len(ins) == 1 and isinstance(outs, list)
             and len(outs) == nout and all(isinstance(x, str) and _NAME.fullmatch(x)
                                            for x in ins + outs)
             and len(set(ins + outs)) == 1 + nout, f"{op} needs 1 input and {nout} distinct output(s)")
    req, opt = _KEYS[op]
    _require(isinstance(p, dict) and req | {"fields"} <= p.keys()
             and p.keys() <= req | opt | {"fields", "eta"}, f"missing or extra {op} params")
    names = _fields(p["fields"])
    for k in p.keys() & _PARAM_UNITS.keys():
        v = _value(p[k], k, _PARAM_UNITS[k], factors)
        if v is None:
            continue
        if k in ("eta", "reflectance"):
            _require(0 <= v <= 1, f"{k} must be in [0,1]")
        elif k == "focal":
            _require(v != 0, "focal cannot be zero")
        elif k in ("length", "rf"):
            _require(v >= 0, f"{k} must be nonnegative")
    if "eta" in p or op == "sampler":
        _require("power" in names, f"{op} throughput requires power")
    if op in ("hwp", "qwp", "dual", "pbs") or "axis" in p:
        _require("s1" in names, f"{op} needs the Stokes vector")
    if op == "dual":
        _require(p.get("order", "QWP_HWP") in ("QWP_HWP", "HWP_QWP"), "invalid plate order")
    if op == "aom":
        _require(type(p["order"]) in (int, Q) and p["order"] in (-1, 0, 1), "invalid AOM order")
        _require("freqShift" in names, "AOM needs freqShift")
        _require("power" not in names or "eta" in p, "AOM needs selected-order efficiency")
    if op == "lens":
        _require(names.intersection(("dx", "dh", "qRe")), "lens requires a ray or q")
    if op == "mirror":
        for key, axis, sign in (("turn", "da", "sign"), ("tilt", "db", "sign_y")):
            s = p.get(sign, 1)
            _require(type(s) in (int, Q) and s in (-1, 1), f"{sign} must be ±1")
            terms = list(_turns(p.get(key, []), factors))
            _require(not terms or axis in names, f"{key} requires {axis}")


# Expression constructors deliberately leave @IDs and input references intact.
def _scale(k, src, dst, x):
    return ["scale", k, src, dst, x]


def _angles(axis, multiple):
    # Preserve exact coefficients for cardinal rotations, including negative angles.
    if type(axis) in (int, Q) and (multiple * axis) % 90 == 0:
        i = int(multiple * axis // 90) % 4
        return ((1, 0), (0, 1), (-1, 0), (0, -1))[i]
    a = _scale(PI * multiple / 180, "deg", "rad", axis)
    return ["cos", a], ["sin", a]


def _plate(d, plate, axis):
    a, b, h = (d[k] for k in _STOKES[1:])
    c, s = _angles(axis, 4 if plate == "hwp" else 2)
    if plate == "hwp":
        d["s1"] = ["+", ["*", c, a], ["*", s, b]]
        d["s2"] = ["-", ["*", s, a], ["*", c, b]]
        d["s3"] = ["neg", h]
    else:  # +pi/2 slow-axis phase, s3 = 2 Im(conj(Ep) Es)
        projection = ["+", ["*", c, a], ["*", s, b]]
        d["s1"] = ["+", ["*", c, projection], ["*", s, h]]
        d["s2"] = ["-", ["*", s, projection], ["*", c, h]]
        d["s3"] = ["-", ["*", c, b], ["*", s, a]]


def _analyze(d, c, s):
    """Ideal linear analyzer projected onto Stokes axis (c,s,0)."""
    projection = ["+", ["*", c, d["s1"]], ["*", s, d["s2"]]]
    p = ["*", Q(1, 2), ["+", d["power"], projection]]
    # Retain the input reference even where the projection coefficient is zero.
    d.update(power=p, s1=["*", c, p], s2=["*", s, p], s3=["*", 0, d["s3"]])


def _ray(d, op, p):
    for x, a, sign, turns in (("dx", "da", "sign", "turn"), ("dh", "db", "sign_y", "tilt")):
        if x not in d:
            continue
        if op == "space":
            # 1 mm × 1 µrad = 1/1000 µm.
            length = _scale(1, "mm", "1", p["length"])
            d[x] = ["+", d[x], ["*", length, _scale(Q(1, 1000), "urad", "um", d[a])]]
        elif op == "lens":
            focal = _scale(1, "mm", "1", p["focal"])
            d[a] = ["-", d[a], ["/", _scale(1000, "um", "urad", d[x]), focal]]
        elif op == "mirror":
            d[x] = ["*", p.get(sign, 1), d[x]]
            d[a] = ["*", p.get(sign, 1), d[a]]
            for ref, gain in _turns(p.get(turns, []), None):
                d[a] = ["+", d[a], ["*", 2 * gain, ref]]
    if "qRe" not in d:
        return
    if op == "space":
        d["qRe"] = ["+", d["qRe"], p["length"]]
    elif op == "lens":
        # q' = q/(1-q/f). Use real dimensionless factors x/f and y/f.
        x, y = d["qRe"], d["qIm"]
        f = _scale(1, "mm", "mm", p["focal"])
        b = ["/", y, f]
        a = ["-", 1, ["/", x, f]]
        den = ["+", ["*", a, a], ["*", b, b]]
        d["qRe"] = ["/", ["-", ["*", x, a], ["*", y, b]], den]
        d["qIm"] = ["/", y, den]


def emit(m):
    """Translate one mapping; two-port order is always transmitted, reflected."""
    validate_params(m)
    op, p = m["op"][6:], m["params"]
    src = m["in"][0]
    result = {}
    for index, port in enumerate(m["out"]):
        d = {k: src + "." + k for k in p["fields"]}
        if op in ("space", "mirror", "lens"):
            _ray(d, op, p)
        elif op in ("hwp", "qwp"):
            _plate(d, op, p["axis"])
        elif op == "dual":
            for plate in p.get("order", "QWP_HWP").lower().split("_"):
                _plate(d, plate, p[plate])
        elif op == "pbs":
            _analyze(d, 1 if index == 0 else -1, 0)
        elif op == "isolator" and "axis" in p:
            _analyze(d, *_angles(p["axis"], 2))
        elif op == "aom":
            d["freqShift"] = ["+", d["freqShift"], ["*", p["order"], p["rf"]]]
        if "power" in d:
            eta = p.get("eta", 1)
            if op == "sampler":
                r = p["reflectance"]
                eta = ["*", eta, (r if index else ["-", 1, r])]
            if eta != 1:
                for k in _STOKES:
                    if k in d:
                        d[k] = ["*", eta, d[k]]
        for k, expr in d.items():
            result[port + "." + k] = expr
    return result


emit.preserve_fields = True
OPS = {"bench_" + name: emit for name in _KEYS}
