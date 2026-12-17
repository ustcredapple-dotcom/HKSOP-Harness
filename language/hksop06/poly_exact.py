"""HKSOP 0.6 的小型有理数求解器。每条约束为 (row, rhs)，表示 row·x ≤ rhs。

输入限整数与 Fraction。使用闭半空间，等式由一对相反不等式表示。
消元规模超限抛出 RuntimeError，调用方应报告未求解。
"""
from fractions import Fraction as Q


def _row(row, n):
    a = tuple(map(Q, row))
    if len(a) != n:
        raise ValueError("约束或目标行的列数与维度不符")
    return a


def rank(rows):
    """精确行秩。空矩阵与零列矩阵的秩为零。"""
    basis = {}
    n = None
    for row in rows:
        a = tuple(map(Q, row))
        if n is None:
            n = len(a)
        if len(a) != n:
            raise ValueError("矩阵各行列数不一致")
        for j in range(n):
            p = a[j]
            if not p:
                continue
            if j not in basis:
                basis[j] = tuple(x / p for x in a)
                break
            a = tuple(x - p * y for x, y in zip(a, basis[j]))
    return len(basis)


class _Empty(Exception):
    pass


def _clean(rows):
    # 仅除以正数。同向平行的约束只保留最紧的一个。
    bounds = {}
    for a, b in rows:
        s = next((abs(x) for x in a if x), None)
        if s is None:
            if b < 0:
                raise _Empty
            continue
        if s != 1:
            a, b = tuple(x / s for x in a), b / s
        if a in bounds and bounds[a] <= b:
            continue
        opposite = tuple(-x for x in a)
        if opposite in bounds and bounds[opposite] < -b:
            raise _Empty
        bounds[a] = b
        if len(bounds) > 20000:
            raise RuntimeError("消元后保留的约束超过 20000 条")
    return bounds


def _drop(a, j):
    return a[:j] + a[j + 1:]


def _step(rows, j):
    lower, upper = {}, {}
    for a, b in rows.items():
        p = a[j]
        if not p:
            yield _drop(a, j), b
            continue
        # x_j ≤ r - c·x 或 x_j ≥ r - c·x
        c = tuple(x / p for x in _drop(a, j))
        (upper if p > 0 else lower)[c] = b / p
    # 若有等式，只需将其代回其余各行，否则配对所有上下界。
    exact = next((c for c in lower if lower[c] == upper.get(c)), None)
    if exact is None and len(lower) * len(upper) > 100000:
        raise RuntimeError("单步消元的上下界组合超过 100000 对")
    for d, l in lower.items():
        candidates = upper.items() if exact is None or d == exact else [(exact, upper[exact])]
        for c, u in candidates:
            yield tuple(x - y for x, y in zip(c, d)), u - l


def _reduce(n, inequalities, target=None):
    if n < 0:
        raise ValueError("维度不能为负")
    if target is None:
        rows = _clean((_row(a, n), Q(b)) for a, b in inequalities)
    else:
        # 引入最后一列 t = target·x，消去所有原始变量，保留 t。
        a = _row(target, n) + (Q(-1),)
        def augmented():
            yield a, Q(0)
            yield tuple(-v for v in a), Q(0)
            for c, b in inequalities:
                yield _row(c, n) + (Q(0),), Q(b)
        rows = _clean(augmented())
    history = []
    for k in range(n, 0, -1):
        def cost(j):
            positive = sum(a[j] > 0 for a in rows)
            negative = sum(a[j] < 0 for a in rows)
            return positive * negative
        j = min(range(k), key=cost)
        if target is None:
            history.append((j, rows))
        rows = _clean(_step(rows, j))
    return rows, history


def _interval(rows, j, x):
    lo = hi = None
    for a, b in rows.items():
        if a[j]:
            v = (b - sum(c * t for c, t in zip(_drop(a, j), x))) / a[j]
            if a[j] > 0:
                hi = v if hi is None else min(v, hi)
            else:
                lo = v if lo is None else max(v, lo)
    if lo is not None and hi is not None and lo > hi:
        raise _Empty
    return lo, hi


def feasible(n, inequalities):
    """返回满足全部约束的一个有理数点，空集返回 None。零维可行点是 []。"""
    try:
        _, history = _reduce(n, inequalities)
        x = []
        for j, rows in reversed(history):
            lo, hi = _interval(rows, j, x)
            value = Q(0)
            if lo is not None:
                value = max(value, lo)
            if hi is not None:
                value = min(value, hi)
            x.insert(j, value)
        return x
    except _Empty:
        return None


def project(n, inequalities, row):
    """在有界可行集上返回 row·x 的闭区间 (lo, hi)，空集返回 None。"""
    try:
        rows, _ = _reduce(n, inequalities, row)
        lo, hi = _interval(rows, 0, [])
        if lo is None or hi is None:
            raise ValueError("目标投影无界")
        return lo, hi
    except _Empty:
        return None
