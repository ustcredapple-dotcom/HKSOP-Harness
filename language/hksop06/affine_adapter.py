"""把已解析的通用表达式图投影为仿射 IR。超出能力的表达式不能降级为常数。"""
from copy import deepcopy
from fractions import Fraction as Q
from .lang_core import Unknown, check, number, validate


def plus(a,b):
    out = dict(a)
    for k,v in b.items():
        out[k] = out.get(k,0)+v
    return {k:v for k,v in out.items() if v}


def mult(a,k):
    return {key:k*v for key,v in a.items() if k*v}


def lower(doc):
    order = validate(doc,resolved=True)
    if "contract" in doc:
        raise Unknown("当前求解器不证明覆盖契约")
    fs = doc.get("factors",{})
    for k,f in fs.items():
        if (f["role"] not in ("fixed","control","noise") or "choices" in f or
                type(f["value"]) not in (int,Q) or f["role"] != "fixed" and f.get("range") is None):
            raise Unknown("需要已绑定的连续有界因素 "+k)
    fields, units = {},doc.get("units",{})
    g = doc["maps"][doc["root"]]
    output = {k:[] for k in g["out"]}

    def term(t):
        if isinstance(t,str) and t.startswith("@"):
            f = fs[t[1:]]
            coeff = {"":number(f["value"])} if f["role"]=="fixed" else {t[1:]:Q(1)}
            return {"unit":f["unit"],"coeff":coeff}
        if t is None or t == "*":
            raise Unknown("未指定或待设计分量")
        if isinstance(t,str):
            return fields[t]
        if not isinstance(t,list):
            return {"unit":None,"coeff":{"":number(t)}}
        op = t[0]
        if op == "scale" or op == "neg":
            x = term(t[-1])
            k = number(t[1]) if op=="scale" else -1
            return {"unit":t[3] if op=="scale" else x["unit"],"coeff":mult(x["coeff"],k)}
        if op not in ("+","-","*","/"):
            raise Unknown("非仿射操作或标签 "+op)
        a,b = term(t[1]),term(t[2])
        x,y = a["coeff"],b["coeff"]
        u = a["unit"] or b["unit"]
        if op in ("+","-"):
            z = plus(x,mult(y,1 if op=="+" else -1))
        else:
            if op=="*" and set(y)-{""}:
                x,y = y,x
            if set(y)-{""}:
                raise Unknown("变量乘积或变量作分母")
            c = y.get("",Q(0))
            check(op != "/" or c != 0, "不能除以零")
            z = mult(x,c if op=="*" else 1/Q(c))
            if op == "*" and a["unit"] in (None,"1"):
                u = b["unit"] or a["unit"]
            if op == "/" and a["unit"] and a["unit"] == b["unit"]:
                u = "1"
        return {"unit":u,"coeff":z}

    def put(name,t):
        v,k = name.split(".")
        check(k in units, "数值分量未给单位 "+name)
        x = term(t)
        check(x["unit"] in (None,units[k]), "表达式单位不匹配 "+name)
        fields[name] = dict(x,unit=units[k])
        if v in output:
            output[v].append(name)

    for v in g["in"]:
        for s,t in doc["vectors"][v].get("v",{}).items():
            put(v+"."+s,t)
    assertions = []
    for k in order:
        m = doc["maps"][k]
        for name,t in m["expr"].items():
            put(name,t)
        for v in m["out"]:
            for s,t in doc["vectors"][v].get("v",{}).items():
                assertions.append(dict(use="accept",lhs=v+"."+s,cmp="==",rhs=t,source="v"))
    def frames(x):
        if isinstance(x,list):
            return set().union(*(frames(t) for t in x[1:])) if x[0]!="lit" else set()
        if isinstance(x,str) and x in fields:
            f = doc["vectors"][x.split(".")[0]].get("frame")
            return {f} if f else set()
        return set()

    constraints = []
    for c in doc.get("constraints",[])+assertions:
        if len(frames(c["lhs"]) | frames(c["rhs"]))>1:
            raise Unknown("请先用显式映射把不同参考系转换到同一坐标系")
        constraints.append(dict(c,lhs=term(c["lhs"]),rhs=term(c["rhs"])))
    return deepcopy(dict(fields=fields,factors=fs,outputs=output,constraints=constraints))
