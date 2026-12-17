"""装配入口。接收显式选择的模型、器件和工程规则，交付可单独解释的表达式图。"""
from copy import deepcopy
from .lang_core import Unknown, check, label, topology, validate


def compose(document, *, models=(), catalogs=(), standards=()):
    d = deepcopy(document)
    topology(d)
    selected = set()

    def use(tag):
        label(tag)
        check(tag not in selected, "不能重复加载 "+tag)
        selected.add(tag)

    for library in catalogs:
        from .component_bind import bind
        use(library["id"])
        d = bind(d,library)
    units, operators = d.setdefault("units",{}), {}
    for model in models:
        use(model.ID)
        for key, u in model.UNITS.items():
            check(units.setdefault(key,u) == u, "分量单位冲突 "+key)
        for key, fn in model.OPS.items():
            check(key not in operators and key not in ("group","expr") and "+" not in key,
                  "模型操作重名 "+key)
            operators[key] = fn
    validate(d)
    sources = {}
    dimensions = {v:set(d["vectors"][v].get("v",{})) for v in d["maps"][d["root"]]["in"]}
    order = topology(d)
    for k in order:
        m = d["maps"][k]
        if m["op"] == "expr":
            for v in m["out"]:
                dimensions[v]={ref.split(".")[1] for ref in m["expr"] if ref.startswith(v+".")}
            continue
        expressions = {}
        for op in m["op"].split("+"):
            if op not in operators:
                raise Unknown("未加载物理操作 "+op)
            output = operators[op](dict(deepcopy(m),op=op))
            check(not expressions.keys() & output.keys(), "多模型输出冲突 "+k)
            expressions.update(output)
        for v in m["out"]:
            dimensions[v]={ref.split(".")[1] for ref in expressions if ref.startswith(v+".")}
        # 对等截面的内置模型不允许隐式丢弃输入通道。转换和降维可用显式 expr。
        if len(m["in"])==1 and all(getattr(operators[op],"preserve_fields",False)
                                   for op in m["op"].split("+")):
            for v in m["out"]:
                missing = dimensions[m["in"][0]] - dimensions[v]
                check(not missing, "未给出输出分量的处理方式 "+str(sorted(missing)))
        sources[k] = {"op":m["op"],"params":m.pop("params",{})}
        m.update(op="expr",expr=expressions)
    for policy in standards:
        from .policy_rules import expand
        use(policy["id"])
        d.setdefault("constraints",[]).extend(expand(d,policy))
    if selected:
        meta = d.setdefault("meta",{})
        check("resolution" not in meta, "请从原文档重新绑定，不能对已展开图重复装配")
        meta["resolution"] = {"selected":sorted(selected),"bindings":sources}
    validate(d,resolved=True)
    return d
