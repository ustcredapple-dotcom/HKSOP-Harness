"""唯一的旧版入口。只接收可无歧义解释的 0.5 ray1 格式。"""
from copy import deepcopy
from .lang_core import FORMAT, check, Unknown
from .compose_case import compose
from . import optics_ray


def migrate(document, board_policy=None):
    old = deepcopy(document)
    if old.get("format") != "HKSOP-ODL/0.5" or old.pop("profile",None) != "ray1":
        raise Unknown("只支持旧版 0.5 的 ray1 迁移")
    old["format"] = FORMAT
    scope = []
    for k,v in old["vectors"].items():
        flag = v.pop("board",False)
        check(type(flag) is bool,"旧版 board 不是布尔值")
        if flag:
            scope.append(k)
    standards = []
    if scope:
        check(board_policy is not None,"迁移缺少原有定位规则")
        p = deepcopy(board_policy)
        check(p["id"] == "board-1mm@1" and len(p["rules"]) == 1, "迁移必须保留原规范")
        expected = dict(scope="*",fields=["dx"],unit="um",use="window",cmp="==",rhs=0,tol=1000)
        check(p["rules"][0] == expected, "旧版逐级窗口的定义已改变")
        p["rules"][0]["scope"] = scope
        standards.append(p)
    return compose(old,models=[optics_ray],standards=standards)
