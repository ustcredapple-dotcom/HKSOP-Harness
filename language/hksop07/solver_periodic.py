"""有界仿射图上的周期等式。以整周期副本的并集保留所有共享变量关系。"""
from fractions import Fraction as Q
from math import ceil, floor

from ..hksop06 import solver_affine as affine
from .period_core import Unknown, check, number, signed_delta

LIMIT = 4096


def merge(spans):
    """合并闭区间。不会跨越空隙取凸包。"""
    result = []
    for a,b in sorted(spans):
        if result and a <= result[-1][1]:
            result[-1][1] = max(result[-1][1], b)
        else:
            result.append([a,b])
    return result


def arcs(spans, period, *, signed=True):
    """切口处的右端点为开端点；若输入恰好落在切口，另保留左端单点。"""
    p = number(period)
    check(p>0, "周期须为正")
    low = -p/2 if signed else Q(0)
    high = low + p
    pieces = []
    for a,b in spans:
        if b-a >= p:
            pieces = [[low,high]]
            break
        start = (a-low)%p + low
        end = start + b-a
        if end < high:
            pieces.append([start,end])
        else:
            pieces.extend([[start,high],[low,end-p]])
    return [dict(lo=a,hi=b,hi_closed=b!=high) for a,b in merge(pieces)]


def _extent(spans):
    return [spans[0][0],spans[-1][1]] if spans else None


def _equation(c):
    return affine._residual(dict(c,cmp="==") if c["cmp"]=="periodic_eq" else c)


def _copies(c, domain):
    """求有交集的整数 k，使 |lhs-rhs-kP| ≤ tol。各副本仍使用同一变量空间。"""
    if c["cmp"]!="periodic_eq":
        yield c
        return
    p = number(c["period"])
    coeff,_,tol,_ = _equation(c)
    if 2*tol>=p:
        yield None
        return
    lo,hi = domain.bounds(coeff)
    first,last = ceil((lo-tol)/p),floor((hi+tol)/p)
    if last-first+1 > LIMIT:
        raise Unknown("可达的周期副本过多")
    for k in range(first,last+1):
        rhs = c["rhs"]
        terms = dict(rhs["coeff"])
        terms[""] = terms.get("",0) + k*p
        yield dict(c,cmp="==",rhs=dict(rhs,coeff=terms))


def _intersect(branches, more, make, budget):
    for c in more:
        next_branches = []
        for domain, rules in branches:
            for copy in _copies(c,domain):
                budget[0] -= 1
                if budget[0]<0:
                    raise Unknown("联合分支超出求解预算，未以采样或凸包代替")
                if copy is None:
                    next_branches.append((domain,rules))
                else:
                    rows = rules + [copy]
                    other = make(rows)
                    if other.nonempty:
                        next_branches.append((other,rows))
        branches = next_branches
        if not branches:
            break
    return branches


def _dimensions(ir, nominal):
    """有限个多面体之并，按分支取最大维数。离散的多个点仍为零维。"""
    results = [affine.solve(dict(ir,constraints=rules))["reachable_dimension"]
               for _,rules in nominal]
    def largest(values):
        return max(values,default=None)
    return dict(joint=largest(v["joint"] for v in results),
                branches={k:{s:largest(v["branches"][k][s] for v in results)
                             for s in ("dimension","while_others_held")} for k in ir["outputs"]})


def solve(ir):
    constraints = ir["constraints"]
    fixed, cyclic, targets = [], [], []
    for c in constraints:
        if c["cmp"]=="periodic_eq":
            check(number(c["period"])>0,"周期须为正")
        if c["use"] in ("domain","window"):
            (cyclic if c["cmp"]=="periodic_eq" else fixed).append(c)
        elif c["use"]=="target":
            targets.append(c)
        elif c["use"]!="accept":
            raise ValueError("未知约束用途")
    out = affine.solve(dict(ir,constraints=fixed))
    values = {k:number(f["value"]) for k,f in ir["factors"].items()}
    boxes = {k:list(map(number,f["range"])) for k,f in ir["factors"].items() if "range" in f}
    def builder(names):
        return lambda rows: affine._Domain(names,values,boxes,[_equation(c) for c in rows])
    free, locked = builder(out["controls"]),builder(out["noise"])
    budget = [LIMIT]
    def start(make):
        d = make(fixed)
        return _intersect([(d,fixed)],cyclic,make,budget) if d.nonempty else []
    nominal, noise = start(free), start(locked)
    out["nominal_domain"] = "pass" if nominal else "fail"
    out["locked_domain"] = "pass" if noise else "fail"
    out["conditional"] = any(c["use"]=="window" for c in constraints)
    if cyclic:
        out["reachable_dimension"] = _dimensions(ir,nominal)
    out["domains"] = {"nominal_parts":len(nominal),"locked_parts":len(noise)}
    if targets:
        # 先联立线性目标，减少不必要的整数副本。
        ordered = sorted(targets,key=lambda c:c["cmp"]=="periodic_eq")
        found = _intersect(nominal,ordered,free,budget)
        out["targets"] = "pass" if found else "fail"
        out["witness"] = found[0][0].witness([]) if found else None
    for name, f in out["fields"].items():
        p = ir["fields"][name].get("period")
        if p:
            f.update(period=p,wrapped_value=f["value"]%p)
        for key,domains in (("reach",nominal),("locked",noise)):
            parts = merge(d.bounds(f["coeff"]) for d,_ in domains)
            f[key] = _extent(parts)
            f[key+"_parts"] = parts
            if p:
                f[key+"_arcs"] = arcs(parts,p,signed=False)
    out["accept"] = []
    out["periodic"] = []
    for i,c in enumerate(constraints):
        if c["cmp"]!="periodic_eq" and c["use"]!="accept":
            continue
        coeff,cmp,tol,unit = _equation(c)
        parts = merge(d.bounds(coeff) for d,_ in noise)
        bounds = _extent(parts)
        item = dict(index=i,unit=unit,lhs_minus_rhs=bounds,residual_parts=parts)
        passed = False
        if c["cmp"]=="periodic_eq":
            p = number(c["period"])
            _,current = affine._split(coeff,(),values)
            delta = signed_delta(current,0,p)
            folded = arcs(parts,p)
            worst = max((max(abs(t["lo"]),abs(t["hi"])) for t in folded),default=None)
            passed = worst is not None and worst <= tol
            item.update(period=p,signed_residual=delta,distance=abs(delta),tolerance=tol,
                        locked_arcs=folded,worst_distance=worst)
            out["periodic"].append(dict(item,use=c["use"]))
        elif bounds:
            lo,hi = bounds
            passed = (cmp=="<=" or lo>=-tol) and (cmp==">=" or hi<=tol)
        if c["use"]=="accept":
            item["state"] = ("pass" if passed else "fail") if bounds else "unknown"
            out["accept"].append(item)
    return out
