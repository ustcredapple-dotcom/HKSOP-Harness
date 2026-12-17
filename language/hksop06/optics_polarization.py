"""理想半波片对线偏振方位角的作用。输入和输出共用局部偏振基底。"""
import re
from fractions import Fraction

ID = "polarization@1"
UNITS = {"phi": "deg"}


def emit(m):
    """axis 为快轴方位或其因素引用。输出角度连续展开，不折回主值区间。"""
    ins, outs, p = m.get("in"), m.get("out"), m.get("params")
    if m.get("op") != "hwp" or not isinstance(p, dict) or set(p) != {"axis"}:
        raise ValueError("hwp 需要 axis 参数")
    axis = p["axis"]
    if not (type(axis) in (int, Fraction)
            or isinstance(axis, str) and re.fullmatch(r"@[A-Za-z_][A-Za-z0-9_]*", axis)):
        raise ValueError("hwp.axis 须为以度计的数值或快轴方位引用")
    if (not isinstance(ins, list) or not isinstance(outs, list) or len(ins) != 1
            or len(outs) != 1 or ins == outs
            or not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s)
                       for s in ins + outs)):
        raise ValueError("hwp 需要不同的输入和输出截面各一个")
    return {outs[0] + ".phi": ["-", ["*", 2, axis], ins[0] + ".phi"]}


emit.preserve_fields = True
OPS = {"hwp": emit}
