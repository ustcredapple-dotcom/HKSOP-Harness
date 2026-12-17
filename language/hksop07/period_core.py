"""HKSOP 0.7 数值空间。展开坐标用于映射，周期只参与比较与投影。"""
from copy import deepcopy
from fractions import Fraction as Q

from ..hksop06 import lang_core as base
from ..hksop06.lang_core import check, keys, label, number, loads, dumps, Unknown

FORMAT = "HKSOP/0.7"
# 为跨语言重放固定精度。角度为弧度时可显式使用同一 π 的有理倍数。
PI = Q("3.14159265358979323846264338327950288419716939937510")


def period_value(p, unit):
    if p in ("2*pi","2π"):
        check(unit == "rad", "2*pi 需要 rad 单位")
        return 2 * PI
    p = number(p)
    check(p > 0, "周期必须为正数")
    return p


def signed_delta(actual, target, period):
    p = number(period)
    check(p > 0, "周期必须为正数")
    return (number(actual) - number(target) + p/2) % p - p/2


def distance(actual, target, period):
    return abs(signed_delta(actual, target, period))


def _literal(x):
    if isinstance(x, list):
        return [_literal(y) for y in x]
    if isinstance(x, dict):
        if "$pi" in x:
            a = x["$pi"]
            check(len(x)==1 and isinstance(a,list) and len(a)==2 and
                  all(type(v) is int for v in a) and a[1]>0, "$pi 需要 [整数,正整数]")
            return PI * Q(*a)
        return {k:_literal(v) for k,v in x.items()}
    return x


def _field(t):
    return t.split(".")[1] if isinstance(t,str) and t.count(".")==1 and not t.startswith("@") else None


def _refs(t):
    if isinstance(t,list):
        if t[0]=="lit":
            return set()
        return set().union(*(_refs(x) for x in t[1:]))
    return {_field(t)} if _field(t) else set()


def _result_unit(t, units, factors):
    """在基础类型检查之后，用表达式输出的单位解释符号周期。"""
    if isinstance(t,str):
        if t.startswith("@"):
            return factors[t[1:]]["unit"]
        return units.get(_field(t))
    if not isinstance(t,list) or t[0]=="lit":
        return None
    op = t[0]
    if op=="scale":
        return t[3]
    if op in ("sin","cos","sqrt"):
        return "1"
    a = _result_unit(t[1],units,factors)
    if len(t)==2:
        return a
    b = _result_unit(t[2],units,factors)
    if op=="*" and a in (None,"1"):
        return b or a
    if op=="/" and a and a==b:
        return "1"
    return a or b


def comparison(c, periods, units, factors):
    """推断直接字段的周期。复合量要求显式指定，null 明确比较展开值。"""
    a,b = c["lhs"], c["rhs"]
    fields = _refs(a) | _refs(b)
    periodic = fields & periods.keys()
    direct = {k for k in (_field(a), _field(b)) if k}
    if "period" in c:
        if c["period"] is None:
            return None
        p = c["period"]
        unit = _result_unit(a,units,factors) or _result_unit(b,units,factors)
        p = period_value(p,unit)
        check(all(periods[k]==p for k in direct & periodic), "直接字段周期冲突")
    elif periodic:
        check(not isinstance(a,list) and not isinstance(b,list),
              "复合表达式须明确写 period 或用 null 比较展开量")
        check(direct==periodic and len({periods[k] for k in direct})==1, "比较两侧的周期不一致")
        p = periods[next(iter(direct))]
    else:
        return None
    check(c["cmp"]=="==", "周期量无天然顺序，请用 == 与 tol 或显式 period:null")
    return p


def prepare(document, *, defaults=None):
    """分离周期元数据后复用基础语法。返回的中间对象不能直接用作求解输入。"""
    check(document["format"]==FORMAT, "需要 HKSOP/0.7")
    d = _literal(document)
    d["format"] = base.FORMAT
    units = d.setdefault("units",{})
    periods = {}
    for k,s in units.items():
        if isinstance(s,dict):
            keys(s,"unit period")
            units[k] = label(s["unit"])
            periods[k] = period_value(s["period"],units[k])
    for k,s in (defaults or {}).items():
        u,p = s["unit"],period_value(s["period"],s["unit"])
        check(units.setdefault(k,u)==u and periods.setdefault(k,p)==p,
              "模型和文档的周期或单位冲突 "+k)
    overrides = {}
    for i,c in enumerate(d.get("constraints",[])):
        if "period" in c:
            overrides[i] = c.pop("period")
    return d, periods, overrides


def restore(d, periods, overrides):
    doc = deepcopy(d)
    doc["format"] = FORMAT
    units = d["units"]
    for k,p in periods.items():
        doc["units"][k] = dict(unit=units[k],period=p)
    for i,c in enumerate(doc.get("constraints",[])):
        if i in overrides:
            c["period"] = overrides[i]
        comparison(c,periods,units,d.get("factors",{}))
    return doc


def validate(document, *, resolved=False):
    d, periods, overrides = prepare(document)
    order = base.validate(d,resolved=resolved)
    restore(d,periods,overrides)
    return order
