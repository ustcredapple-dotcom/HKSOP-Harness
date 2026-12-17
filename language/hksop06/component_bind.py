"""器件库只实例化实际参数和因素。绝不以型号或数值相同推断同一实物。"""
from copy import deepcopy
from .lang_core import check, ident, ids, keys, label


def bind(doc, catalog):
    keys(catalog,"format id types instances","note")
    check(catalog["format"] == "HKSOP-Components/1", "器件库版本错误")
    label(catalog["id"])
    d = deepcopy(doc)
    fs = d.setdefault("factors", {})
    for name, item in catalog["instances"].items():
        ident(name)
        keys(item,"type maps bind","note")
        check(item["type"] in catalog["types"], "未知器件类型")
        kind = catalog["types"][item["type"]]
        keys(kind,"params factors","source note")
        slots = item["bind"]
        check(slots.keys() == kind["factors"].keys() and len(ids(list(slots.values()))) == len(slots),
              name+" 实物绑定不完整或因素重名")
        check(ids(item["maps"]), name+" 需要对应映射")
        for slot, key in slots.items():
            ident(slot)
            check(key not in fs, "因素已经存在 "+key)
            fs[key] = dict(deepcopy(kind["factors"][slot]))
            fs[key].setdefault("source",catalog["id"]+"/"+name+"/"+slot)

        def sub(x):
            if isinstance(x, str) and x.startswith("@"):
                check(x[1:] in slots, "未知槽位 "+x)
                return "@"+slots[x[1:]]
            if isinstance(x, list):
                return [sub(y) for y in x]
            if isinstance(x, dict):
                return {k:sub(v) for k,v in x.items()}
            return x

        for k in item["maps"]:
            check(k in d["maps"],"器件引用悬空 "+k)
            m = d["maps"][k]
            check("hardware" not in m and m["op"] not in ("expr","group"),"重复或无效实物绑定 "+k)
            p = m.setdefault("params",{})
            check(not p.keys() & kind["params"].keys(), "禁止覆盖参数 "+k)
            p.update(sub(kind["params"]))
            m["hardware"] = catalog["id"]+"/"+name
    return d
