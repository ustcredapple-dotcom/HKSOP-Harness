"""工程规范只展开为 C，不改写光路、模型、设定、预测值或变量的行程。"""
from .lang_core import check, ids, keys, label, number


def expand(doc, policy):
    keys(policy, "format id rules", "note")
    check(policy["format"] == "HKSOP-Standard/1", "工程规范版本错误")
    name = label(policy["id"])
    check(isinstance(policy["rules"],list) and policy["rules"], "空规范")
    out = []
    for i, rule in enumerate(policy["rules"]):
        keys(rule, "scope fields unit use cmp rhs", "tol note")
        scope = rule["scope"]
        if scope == "*":
            scope = list(doc["vectors"])
        check(ids(scope) and ids(rule["fields"]), "规则必须有明确作用范围")
        check(rule["use"] in ("window","accept","target"), "外部规范不得改写物理域")
        number(rule["rhs"])
        for k in scope:
            check(k in doc["vectors"], "不存在的工程截面 "+k)
            for field in rule["fields"]:
                check(doc.get("units",{}).get(field) == label(rule["unit"]), "规范单位不符 "+field)
                out.append({"use":rule["use"],"at":k,"lhs":k+"."+field,"cmp":rule["cmp"],
                            "rhs":rule["rhs"],"tol":rule.get("tol",0),"source":name+"#"+str(i)})
    return out
