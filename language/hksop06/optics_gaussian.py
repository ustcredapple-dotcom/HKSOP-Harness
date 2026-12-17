"""均匀介质内高斯束的自由传播。沿用同一复参数 q 的基准与符号约定。"""
import re
from fractions import Fraction

ID = "gaussian@1"
UNITS = {"qRe": "mm", "qIm": "mm"}


def emit(m):
    """q_space 的 length 为非负毫米数。q' = q + length。"""
    ins, outs, p = m.get("in"), m.get("out"), m.get("params")
    if (m.get("op") != "q_space" or not isinstance(p, dict) or set(p) != {"length"}
            or type(p["length"]) not in (int, Fraction) or p["length"] < 0):
        raise ValueError("q_space 需要非负的 length 参数")
    if (not isinstance(ins, list) or not isinstance(outs, list) or len(ins) != 1
            or len(outs) != 1 or ins == outs
            or not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s)
                       for s in ins + outs)):
        raise ValueError("q_space 需要不同的输入和输出截面各一个")
    src, dst = ins[0], outs[0]
    return {
        dst + ".qRe": ["+", src + ".qRe", p["length"]],
        dst + ".qIm": src + ".qIm",
    }


emit.preserve_fields = True
OPS = {"q_space": emit}
