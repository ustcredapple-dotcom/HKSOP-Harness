"""单平面近轴光线模型。每个表达式只读本级输入与显式指定的镜面角。"""
import re
from fractions import Fraction

ID = "ray1@1"
UNITS = {"dx": "um", "da": "urad"}


def _number(value):
    if type(value) not in (int, Fraction):
        raise ValueError("光线参数须为数值")
    return Fraction(value)


def _sign(value):
    if _number(value) not in (-1, 1):
        raise ValueError("光轴符号须为 +1 或 -1")
    return int(value)


def _ports(m):
    ins, outs = m.get("in"), m.get("out")
    if not isinstance(ins, list) or len(ins) != 1 or not isinstance(outs, list) or not outs:
        raise ValueError("光线模型需要一个输入和至少一个输出")
    ports = ins + outs
    if not all(isinstance(k, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) for k in ports):
        raise ValueError("端口标识无效")
    if len(set(ports)) != len(ports):
        raise ValueError("不能重复使用同一截面")
    return ins[0], outs


def emit(m):
    """把映射转成带单位的表达式。传播与焦距用 mm，机械转角用 µrad。"""
    op = m.get("op")
    src, outs = _ports(m)
    p = m.get("params", {})
    if not isinstance(p, dict):
        raise ValueError("params 须为对象")
    x, a = src + ".dx", src + ".da"
    if op == "split":
        signs = p.get("signs")
        if (set(p) != {"signs"} or len(outs) < 2 or not isinstance(signs, list)
                or len(signs) != len(outs)):
            raise ValueError("split 至少两出，每个输出须指定一个坐标符号")
        result = {}
        for dst, sign in zip(outs, signs):
            s = _sign(sign)
            result[dst + ".dx"] = ["*", s, x]
            result[dst + ".da"] = ["*", s, a]
        return result

    if len(outs) != 1:
        raise ValueError("只有 split 允许多输出")
    dst = outs[0]
    if op == "space" and set(p) == {"length"}:
        length = _number(p["length"])
        if length < 0:
            raise ValueError("space.length 不能为负")
        x = ["+", x, ["scale", length / 1000, "urad", "um", a]]
    elif op == "lens" and set(p) == {"focal"}:
        focal = _number(p["focal"])
        if not focal:
            raise ValueError("lens.focal 不能为零")
        a = ["+", a, ["scale", -1000 / focal, "um", "urad", x]]
    elif op == "mirror" and set(p) in ({"turn"}, {"turn", "sign"}):
        turns = p["turn"]
        if (not isinstance(turns, list)
                or not all(isinstance(t, str) and re.fullmatch(r"@[A-Za-z_][A-Za-z0-9_]*", t)
                           for t in turns)
                or len(set(turns)) != len(turns)):
            raise ValueError("mirror.turn 须为不重复的机械角引用数组")
        s = _sign(p.get("sign", 1))
        x, a = ["*", s, x], ["*", s, a]
        # 约定机械角增加的正方向按输出轴定义，符号只作用于入射偏差。
        for t in turns:
            a = ["+", a, ["*", 2, t]]
    elif op != "identity" or "params" in m:
        raise ValueError("未知光线操作或参数不符")
    return {dst + ".dx": x, dst + ".da": a}


emit.preserve_fields = True
OPS = {op: emit for op in ("space", "mirror", "split", "identity", "lens")}
