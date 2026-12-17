"""HKSOP 0.6 核心。只依赖标准库，处理名称、端口、拓扑、单位和表达式。"""
from fractions import Fraction as Q
import json
import re

FORMAT = "HKSOP/0.6"


class Unknown(RuntimeError):
    """文档可以表达该问题，当前执行者无法给出结论。"""


def check(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    check(type(x) in (int, Q), f"需要有限有理数，收到 {x!r}")
    return Q(x)


def _obj(pairs):
    d = {}
    for k, v in pairs:
        check(k not in d, f"重复键 {k}")
        d[k] = v
    if "$q" in d:
        a = d["$q"]
        check(len(d) == 1 and isinstance(a, list) and len(a) == 2 and
              all(type(i) is int for i in a) and a[1] > 0, "有理数须为 [整数,正整数]")
        return Q(*a)
    return d


def loads(text):
    return json.loads(text, parse_float=Q, parse_constant=number, object_pairs_hook=_obj)


def dumps(doc):
    def exact(x):
        if isinstance(x, Q):
            return x.numerator if x.denominator == 1 else {"$q": [x.numerator, x.denominator]}
        raise TypeError(type(x).__name__)
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2, default=exact)


def keys(d, required="", optional=""):
    check(isinstance(d, dict), "需要对象")
    missing = set(required.split()) - d.keys()
    extra = d.keys() - set((required + " " + optional).split())
    check(not missing and not extra, f"缺少字段 {missing}，多余字段 {extra}")


def ident(x):
    check(isinstance(x, str) and re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", x), f"非法标识 {x!r}")
    return x


def ids(a):
    check(isinstance(a, list) and len({ident(k) for k in a}) == len(a), "ID 列表错误或重复")
    return set(a)


def label(x):
    check(isinstance(x, str) and x.strip(), "需要非空名称")
    return x


def topology(doc):
    """给出扁平执行顺序。复合端口、单一所有权及隐藏循环在展开前后都检查。"""
    keys(doc, "format id mode root vectors maps", "factors constraints units meta contract")
    check(doc["format"] == FORMAT and doc["mode"] in ("intent","candidate","record"), "文档版本或模式错误")
    ident(doc["id"])
    v, m, f = doc["vectors"], doc["maps"], doc.get("factors", {})
    for table in (v, m, f, doc.get("units", {}), doc.get("meta", {})):
        check(isinstance(table, dict), "表须为字典")
    ids(list(v) + list(m) + list(f))
    for k, vec in v.items():
        keys(vec, "", "v frame anchor shared note source")
        check(type(vec.get("shared", False)) is bool and isinstance(vec.get("v", {}), dict), k+" 矢量格式")
        for s in vec.get("v", {}):
            ident(s)
        for s in ("frame","anchor"):
            if s in vec:
                label(vec[s])
    shared = {k for k, x in v.items() if x.get("shared")}
    seen, leaves = set(), []

    def visit(k):
        check(k in m and k not in seen, f"映射未定义、挂载重复或循环 {k}")
        seen.add(k)
        a = m[k]
        keys(a, "in out op", "params expr children hardware note source")
        name = label(a["op"])
        ins, outs = ids(a["in"]), ids(a["out"])
        check((ins or outs) and not ins & outs and (ins | outs) <= v.keys(), k+" 边界错误")
        if name == "group":
            check("params" not in a and "expr" not in a and a.get("children"), k+" 复合定义错误")
            ids(a["children"])
            read, write = set(), set()
            for j in a["children"]:
                r, w = visit(j)
                check(not ((read & r) - shared) and not write & w, k+" 通道重复读取或写入")
                read.update(r)
                write.update(w)
            check(read-write == ins and write-read == outs, k+" 子图边界不匹配")
        else:
            check("children" not in a and isinstance(a.get("params", {}), dict), k+" 叶子格式")
            check(("expr" in a) == (name == "expr"), k+" 只有 expr 操作能直接定义输出式")
            if name == "expr":
                check("params" not in a and isinstance(a["expr"], dict), k+" 表达式映射格式")
                check({ref.split(".")[0] for ref in a["expr"]} == outs, k+" 输出式不完整")
            leaves.append(k)
        return ins, outs

    ins, outs = visit(ident(doc["root"]))
    check(seen == m.keys(), "存在未挂载映射")
    ready, consumed, order = set(ins), set(), []
    while leaves:
        k = next((k for k in leaves if set(m[k]["in"]) <= ready), None)
        check(k is not None, "有向环或输入悬空")
        a = m[k]
        check(not (set(a["out"]) & ready) and not ((set(a["in"]) & consumed)-shared), k+" 截面重复")
        consumed.update(a["in"])
        ready.update(a["out"])
        order.append(k)
        leaves.remove(k)
    check(ready == v.keys() and ready-consumed == outs, "未绑定矢量或端口泄漏")
    return order


def factor(f, mode):
    keys(f, "role unit value", "range choices note source")
    label(f["unit"])
    role = f["role"]
    check(role in ("fixed","design","install","control","noise","goal"), "非法因素角色")
    val = f["value"]
    check(mode != "record" or val != "*", "记录不能有待选值")
    check(not ("choices" in f and "range" in f), "不能同时给 choices 和 range")
    if "choices" in f:
        a = f["choices"]
        check(isinstance(a, list) and a and (val in a or val in (None,"*")), "离散值域不符")
    elif role != "fixed":
        check("range" in f, "区间未知时须显式给 null")
        a = f["range"]
        if a is not None:
            check(isinstance(a, list) and len(a) == 2 and number(a[0]) <= number(a[1]), "区间格式错误")
            check(val in (None,"*") or a[0] <= number(val) <= a[1], "当前值越界")
    else:
        check("range" not in f, "固定值不应有行程")


def validate(d, *, resolved=False):
    """校验符号和单位。未展开的外部映射允许作为需求，不能假定它是恒等。"""
    order = topology(d)
    F, V, M, units = d.get("factors", {}), d["vectors"], d["maps"], d.get("units", {})
    for k, f in F.items():
        factor(f, d["mode"])
    for k,u in units.items():
        ident(k)
        label(u)
    known = set()
    opaque = set()
    root = M[d["root"]]

    def unit(ref):
        check(ref.count(".") == 1, "非法字段引用 "+ref)
        v, key = ref.split(".")
        check(v in V, "矢量未声明 "+v)
        ident(key)
        return units.get(key)

    def same(x, y):
        check(not x or not y or x == y, f"单位不一致 {x} / {y}")
        return x or y

    def expr(t, allowed):
        if t is None or t == "*":
            check(t is None or d["mode"] != "record", "记录不能有待设计量")
            return None
        if isinstance(t, str):
            if t.startswith("@"):
                check(t[1:] in F, "因素未声明 "+t)
                return F[t[1:]]["unit"]
            u = unit(t)
            v = t.split(".")[0]
            check(v in allowed and (t in known or v in opaque), "越级或未知引用 "+t)
            return u
        if not isinstance(t, list):
            number(t)
            return None
        check(t and isinstance(t[0], str), "表达式错误")
        op = t[0]
        if op == "lit":
            check(len(t) == 2 and type(t[1]) in (str,bool), "标签格式")
            return None
        if op == "scale":
            check(len(t) == 5, "scale 需要倍率、输入单位、输出单位和表达式")
            number(t[1])
            same(label(t[2]), expr(t[4], allowed))
            return label(t[3])
        if op in ("neg","abs","sin","cos","sqrt"):
            check(len(t) == 2, op+" 需一个操作数")
            u = expr(t[1], allowed)
            if op in ("sin","cos"):
                same("rad",u)
                return "1"
            if op == "sqrt":
                same("1",u)
            return u
        check(len(t) == 3 and op in ("+","-","*","/"), "非法运算 "+op)
        a,b = (expr(x, allowed) for x in t[1:])
        if op in ("+","-"):
            return same(a,b)
        if op == "/" and a and a == b:
            return "1"
        if op == "*" and a in (None,"1"):
            return b or a
        check(b in (None,"1"), "复合单位须显式换算")
        return a

    for k in root["in"]:
        for key,val in V[k].get("v",{}).items():
            ref = k+"."+key
            same(unit(ref), expr(val,set()))
            known.add(ref)
    for k in order:
        m = M[k]
        if m["op"] != "expr":
            check(not resolved, "仍有未绑定模型 "+m["op"])
            opaque.update(m["out"])
        else:
            for ref, val in m["expr"].items():
                same(unit(ref), expr(val, set(m["in"])))
                known.add(ref)
        for out in m["out"]:
            for key,val in V[out].get("v",{}).items():
                ref = out+"."+key
                check(out in opaque or ref in known, "输出断言无对应字段 "+ref)
                same(unit(ref),expr(val,set()))
    check(isinstance(d.get("constraints",[]), list), "约束须为数组")
    for c in d.get("constraints", []):
        keys(c, "use lhs cmp rhs", "tol at source note")
        check(c["use"] in ("domain","window","target","accept") and c["cmp"] in ("==",">=","<=")
              and number(c.get("tol",0)) >= 0, "非法比较或用途")
        if "at" in c:
            check(c["at"] in V or c["at"] in M, "约束定位无效")
        same(expr(c["lhs"],V), expr(c["rhs"],V))
    if resolved:
        for k in known:
            check(unit(k) is not None, "缺少分量单位 "+k)
    if "contract" in d:
        a = d["contract"]
        keys(a,"goals observe")
        check(ids(a["goals"]) == {k for k,f in F.items() if f["role"]=="goal"}
              and isinstance(a["observe"],list), "覆盖契约格式")
        for t in a["observe"]:
            expr(t,V)
    return order
