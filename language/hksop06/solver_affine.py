"""HKSOP 0.6 通用仿射求解器。输入须为已展开、已校验的有理数关系。

每个表达式用 unit 和 coeff 表示。coeff 的空键为常数，其他键是全局因素 ID。
联合可达性、锁定误差与线性响应秩各自计算。求解规模超限抛出 RuntimeError。
"""
from fractions import Fraction as Q

from .poly_exact import feasible, project, rank


def _number(value):
    if type(value) not in (int, Q):
        raise ValueError("求解器只接受整数或有理数")
    return Q(value)


def _residual(constraint):
    """先按 ID 合并左右两侧的共同因素，再求界。"""
    lhs, rhs = constraint["lhs"], constraint["rhs"]
    unit = lhs.get("unit") or rhs.get("unit")
    if lhs.get("unit") and rhs.get("unit") and lhs["unit"] != rhs["unit"]:
        raise ValueError("约束两侧单位不一致")
    coeff = dict(lhs["coeff"])
    for key, value in rhs["coeff"].items():
        coeff[key] = coeff.get(key, 0) - value
    cmp = constraint["cmp"]
    tol = _number(constraint.get("tol", 0))
    if cmp not in ("<=", ">=", "==") or tol < 0:
        raise ValueError("比较符或容差无效")
    return coeff, cmp, tol, unit


def _split(coeff, names, values):
    """确定当前自由列，其余列按工作点代入常数项。"""
    row = tuple(coeff.get(k, 0) for k in names)
    c = coeff.get("", 0)
    for k, a in coeff.items():
        if k and k not in names:
            c += a * values[k]
    return row, c


class _Domain:
    """每个域只绑定一组因素。所有分量投影都取自同一个闭多面体。"""

    def __init__(self, names, values, boxes, rules):
        self.names = names
        self.values = values
        self.planes = list(self.halfspaces(rules))
        for k in names:
            lo, hi = boxes[k]
            row = tuple(int(j == k) for j in names)
            self.planes.append((row, hi))
            self.planes.append((tuple(-a for a in row), -lo))
        # 零维可行点为 []，空集为 None。不能以真值判断是否可行。
        self.nonempty = feasible(len(names), self.planes) is not None
        self._cache = {}

    def halfspaces(self, rules):
        for coeff, cmp, tol, _ in rules:
            row, c = _split(coeff, self.names, self.values)
            if cmp in ("<=", "=="):
                yield row, tol - c
            if cmp in (">=", "=="):
                yield tuple(-a for a in row), tol + c

    def witness(self, targets):
        if not self.nonempty:
            return None
        planes = self.planes + list(self.halfspaces(targets))
        point = feasible(len(self.names), planes)
        return None if point is None else dict(zip(self.names, point))

    def bounds(self, coeff):
        if not self.nonempty:
            return None
        row, c = _split(coeff, self.names, self.values)
        if not any(row):
            return [c, c]
        if row not in self._cache:
            self._cache[row] = project(len(self.names), self.planes, row)
        lo, hi = self._cache[row]
        return [lo + c, hi + c]


def solve(ir):
    """求解已校验的 factors、fields、outputs、constraints，不修改输入。"""
    fields, outputs = ir["fields"], ir["outputs"]
    controls, errors, values, boxes = [], [], {}, {}
    for key, factor in sorted(ir["factors"].items()):
        role = factor["role"]
        values[key] = _number(factor["value"])
        if role == "fixed":
            continue
        if role not in ("control", "noise"):
            raise ValueError("无法求解该因素角色 " + str(role))
        if factor.get("range") is None:
            raise ValueError("缺少有界区间 " + key)
        lo, hi = boxes[key] = tuple(map(_number, factor["range"]))
        if not lo <= values[key] <= hi:
            raise ValueError("因素工作点超限 " + key)
        if role == "noise":
            errors.append(key)
        elif lo < hi:
            controls.append(key)

    # 物理域、筛选、主动调节与事后验收的用途不同。验收不参与域裁剪。
    limits, targets, checks = [], [], []
    conditional = False
    for i, constraint in enumerate(ir.get("constraints", [])):
        rule = _residual(constraint)
        use = constraint["use"]
        if use in ("domain", "window"):
            limits.append(rule)
            conditional |= use == "window"
        elif use == "target":
            targets.append(rule)
        elif use == "accept":
            checks.append((i, rule))
        else:
            raise ValueError("未知约束用途 " + str(use))

    nominal = _Domain(controls, values, boxes, limits)
    locked = _Domain(errors, values, boxes, limits)
    solution = nominal.witness(targets) if targets else None

    # 传入的输出分组与行顺序是接口约定。共享变量在全部分组共用一列。
    rows = [k for group in outputs.values() for k in group]

    def matrix(names):
        return [[fields[r]["coeff"].get(k, 0) for k in names] for r in rows]

    J, E = matrix(controls), matrix(errors)
    joint = rank(J)
    # 对闭凸可行域，处处取等号的边界张成仿射包的法空间。
    # 空集没有可调维数。该维数不保证某一边界点的双向可行性。
    tight = []
    if nominal.nonempty:
        seen = set()
        for row, rhs in nominal.planes:
            if not any(row) or row in seen:
                continue
            seen.add(row)
            if row not in nominal._cache:
                nominal._cache[row] = project(len(controls), nominal.planes, row)
            lo, hi = nominal._cache[row]
            if lo == hi:
                tight.append(row)

    def dimension(rows, held=()):
        if not nominal.nonempty:
            return None
        origin = tight + list(held)
        return rank(origin + rows) - rank(origin)

    constrained = {"joint":dimension(J),"branches":{}}
    branches = {}
    start = 0
    for key, group in outputs.items():
        stop = start + len(group)
        held = J[:start] + J[stop:]
        branches[key] = {"rank": rank(J[start:stop]), "while_others_held": joint - rank(held)}
        constrained["branches"][key] = {
            "dimension":dimension(J[start:stop]),
            "while_others_held":dimension(J[start:stop],held),
        }
        start = stop

    predictions = {}
    for row, field in fields.items():
        coeff = field["coeff"]
        predictions[row] = {
            "unit": field["unit"], "value": _split(coeff, (), values)[1],
            "coeff": dict(coeff), "reach": nominal.bounds(coeff), "locked": locked.bounds(coeff),
        }

    reports = []
    for index, (coeff, cmp, tol, unit) in checks:
        bounds = locked.bounds(coeff)
        state = "unknown"
        if bounds is not None:
            lo, hi = bounds
            passed = (cmp == "<=" or lo >= -tol) and (cmp == ">=" or hi <= tol)
            state = "pass" if passed else "fail"
        reports.append(dict(index=index, unit=unit, lhs_minus_rhs=bounds, state=state))

    return {
        "rows": rows, "controls": controls, "noise": errors, "J": J, "E": E,
        "rank": joint, "branches": branches, "reachable_dimension":constrained,
        "nominal_domain": "pass" if nominal.nonempty else "fail",
        "targets": ("pass" if solution is not None else "fail") if targets else "not_requested",
        "witness": solution, "conditional": conditional,
        "locked_domain": "pass" if locked.nonempty else "fail",
        "accept": reports, "fields": predictions,
    }
