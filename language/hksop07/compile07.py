"""绑定 HKSOP 0.7 的可选物理模型，把周期语义保留到求解接口。"""
from ..hksop06 import compose_case, affine_adapter
from .period_core import prepare, restore, comparison, check


def compose(document, *, models=(), catalogs=(), standards=()):
    models = list(models)
    defaults = {}
    for model in models:
        for k,s in getattr(model,"PERIODS",{}).items():
            check(defaults.setdefault(k,s)==s, "重复的周期定义不一致 "+k)
    raw, periods, overrides = prepare(document, defaults=defaults)
    compiled = compose_case.compose(raw,models=models,catalogs=catalogs,standards=standards)
    return restore(compiled,periods,overrides)


def lower(document):
    d, periods, overrides = prepare(document)
    ir = affine_adapter.lower(d)
    restored = restore(d,periods,overrides)
    for ref,f in ir["fields"].items():
        name = ref.split(".")[1]
        if name in periods:
            f["period"] = periods[name]
    cs = restored.get("constraints",[])
    for i,c in enumerate(ir["constraints"]):
        if i < len(cs):
            p = comparison(cs[i],periods,d["units"],d.get("factors",{}))
        else:
            # 输出 v 的核对断言由基础适配器追加。
            p = c["lhs"].get("period")
        if p is not None:
            c.update(period=p,cmp="periodic_eq")
    return ir
