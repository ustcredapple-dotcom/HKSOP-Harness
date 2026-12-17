"""单平面镜面响应。gain 属于本次引用，sign 只变换入射坐标。"""
from fractions import Fraction
import re

from ..hksop06 import optics_ray as base

ID = "ray1@2"
UNITS = dict(base.UNITS)


def _terms(turns):
    if not isinstance(turns, list):
        raise ValueError("mirror.turn 须为数组")
    seen = set()
    for term in turns:
        if isinstance(term, str):
            ref, gain = term, 1
        elif isinstance(term, dict) and set(term) in ({"factor"}, {"factor", "gain"}):
            ref, gain = term["factor"], term.get("gain", 1)
        else:
            raise ValueError("镜面响应项须为 @ID 或含 factor 及可选 gain 的对象")
        if not isinstance(ref, str) or not re.fullmatch(r"@[A-Za-z_][A-Za-z0-9_]*", ref):
            raise ValueError("镜面响应须引用 @ID")
        if ref in seen:
            raise ValueError("同一 mirror.turn 中因素重复 " + ref)
        if type(gain) not in (int, Fraction):
            raise ValueError("gain 须为无量纲有理数")
        seen.add(ref)
        yield ref, gain


def emit(m):
    """展开 a′ = sign·a + 2 Σ(gainᵢ·uᵢ)。保留原因素身份与实际行程。"""
    p = m.get("params")
    if m.get("op") != "mirror" or not isinstance(p, dict) or "turn" not in p:
        return base.emit(m)
    # 入射光坐标仍由基础反射模型处理。机械角按出射轴定义。
    out = base.emit({**m, "params": {**p, "turn": []}})
    angle = m["out"][0] + ".da"
    for ref, gain in _terms(p["turn"]):
        out[angle] = ["+", out[angle], ["*", 2 * gain, ref]]
    return out


emit.preserve_fields = True
OPS = {**base.OPS, "mirror": emit}
