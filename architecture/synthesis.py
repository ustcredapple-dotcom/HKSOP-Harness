"""One bounded optical decomposition rule for arbitrary numbers of passive power outputs.

Callers can replace any functional block, or provide a different rule system to search().
The chosen setpoint is a design assumption, never a measured coupling efficiency.
"""
from math import atan2, degrees, fsum, isfinite, sqrt
from fractions import Fraction as Q

from components import select, catalog
from .analysis import diagnose
from .database import Design
from .pipeline import compile_case, plain, core
from .placement import fanout_layout
from .models import UNITS

FIELDS = ["lambda","power","s1","s2","s3","dx","da","dh","db"]
DEFAULT_SIZES = {"mirror":[36,36], "hwp":[28,28], "gate":[65,32],
                 "source":[34,32], "coupler":[34,32],"dump":[26,26],"pbs":[36,36]}


def _half_angle(fraction):
    """Inverse sin²(2θ), stable near either endpoint of the principal branch."""
    return degrees(atan2(sqrt(fraction), sqrt(1 - fraction))) / 2


def _allocate(lower, upper, available, gates):
    """All values here are in equivalent delivered mW, including output η."""
    reserve = available - sum(lower)
    if gates:
        # Bias each attenuator inside its allowable interval where possible.
        weights = [p + reserve / len(lower) for p in lower]
        targets = [(lo + min(w, hi)) / 2 for lo, hi, w in zip(lower, upper, weights)]
        return weights, targets

    # Without dumps all available power must leave through the fiber ports.
    if sum(upper) < available:
        return None
    weights = lower.copy()
    active = list(range(len(weights)))
    while reserve:
        step = min(reserve / len(active), min(upper[i] - weights[i] for i in active))
        for i in active:
            weights[i] += step
        reserve -= step * len(active)
        active = [i for i in active if weights[i] < upper[i]]
    return weights, weights


def _tree(wave, power, weights, targets, graph, gates, steer, eta, launch_eta):
    """Assign independent mechanical IDs and propagate at realized separations."""
    n = len(weights)
    axes, parts, stage, vec = {}, [], {}, {"Input":{"v":{
        "lambda":wave,"power":power,"s1":power,"s2":0,"s3":0,"dx":0,"da":0,"dh":0,"db":0}}}
    table = catalog()
    paths = {(x["from"],x["to"]):Q(str(x["length_mm"])) for x in graph["routes"]}
    def choose(name, kind, **filters):
        options=select(kind,wave,**filters)
        options.sort(key=lambda x: (table[x]["band_nm"][0]!=table[x]["band_nm"][1],x))
        sku=options[0] if options else None
        parts.append(dict(instance=name,kind=kind,sku=sku,options=options,
                          source=table[sku]["source"] if sku else None,
                          brand="LBTEK", filters=filters,
                          status="candidate" if sku else "unresolved"))
        return name if not sku else sku+"/"+name

    def op(name, operation, src, ends, hardware=None, **params):
        stage[name]={"op":"bench_"+operation,"in":[src],"out":ends,
                     "params":dict(params, fields=FIELDS)}
        if hardware:
            stage[name]["hardware"]=hardware
        for k in ends:
            vec[k]={}
        return ends[0]

    def air(a,b,v):
        key=a+"_to_"+b
        return op("Space_"+key,"space",v,["Into_"+key],length=paths[a,b])

    def angle(name,theta):
        axes[name]=dict(role="control", unit="deg", value=Q(str(theta)),range=[0,45],
                        source="Design interval for a manual waveplate, check rotation hardware.")
        return "@"+name

    def plate(name,src,theta):
        return op(name,"hwp",src,[name+"Out"],choose(name,"hwp",clear_mm=21.5),
                  axis=angle("axis"+name,theta))

    def pbs(name,src,t,r):
        return op(name,"pbs",src,[t,r],choose(name,"pbs",edge_mm=25.4))

    def mirror(name,src,adjustable):
        params={}
        if adjustable:
            for k in ("turn","tilt"):
                key=k+name
                axes[key]=dict(role="control", unit="urad", value=0, range=[-100,100],
                               source="Illustrative local scan, not measured lock stability.")
                params[k]=["@"+key]
            ref=table["LOUC1-DR"]
            parts.append(dict(instance=name+"Mount",kind="mount",sku="LOUC1-DR",
                              proxy=ref["proxy_sku"],source=ref["source"],status="proxy"))
        return op(name,"mirror",src,[name+"Out"],choose(name,"mirror",diameter_mm=25.4),**params)

    previous = "IN"
    trunk = op("IN","coupler","Input",["Launched"],choose("IN","coupler"),eta=launch_eta)
    branches=[]
    for i in range(1,n):
        h,p=f"H{i}",f"P{i}"
        remaining = sum(weights[i-1:])
        take = weights[i-1] / remaining if remaining else 0
        w=plate(h,air(previous,h,trunk),_half_angle(take))
        t,r=p+"T",p+"R"
        pbs(p,air(h,p,w),t,r)
        previous,trunk=p,t
        branches.append((p,r))
    branches.append(("TURN",mirror("TURN",air(previous,"TURN",trunk),False)))
    outs=[]
    for i,(last,v) in enumerate(branches,1):
        if gates:
            name=f"G{i}"
            # The first n-1 beams are reflected S. The last arrives with P.
            target = targets[i-1] / weights[i-1] if weights[i-1] else 0
            theta = _half_angle(target if i < n else 1 - target)
            w=plate(name+"H",air(last,name,v),theta)
            v,dump=name+"T",name+"R"
            pbs(name+"P",w,v,dump)
            d=f"D{i}"
            dst=air(name,d,dump)
            # A single dump can see the full launch when the splitters are rotated.
            sink = choose(d, "dump", operation="CW", min_max_power_w=power*launch_eta/1000)
            stage["End"+d]={"op":"expr","in":[dst],"out":[],"expr":{},"hardware":sink}
            last=name
        if steer:
            for m in (f"M{i}a",f"M{i}b"):
                v=mirror(m,air(last,m,v),True)
                last=m
        f=f"F{i}"
        outs.append(op(f,"coupler",air(last,f,v),[f"Fiber{i}"],choose(f,"coupler"),eta=eta))
    stage["System"]=dict(op="group",out=outs,children=list(stage),**{"in":["Input"]})
    doc=dict(format=core.FORMAT,id="PassiveDistribution",mode="candidate",root="System",
             maps=stage,vectors=vec,factors=axes)
    return doc,parts


def _finite(x, name):
    x = core.number(x)
    try:
        valid = isfinite(x) and (x == 0 or float(x) != 0)
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(name + " is outside floating-point range")
    return x


def _positive(x, name, efficiency=False):
    x = _finite(x, name)
    if x <= 0 or (efficiency and x > 1):
        raise ValueError(f"{name} must be positive and finite" + (" and at most 1" if efficiency else ""))
    return x


def _requirements(req, n):
    """Validate geometry even if a power contradiction would short-circuit placement."""
    for flag in ("independent_power", "steering"):
        if flag in req and type(req[flag]) is not bool:
            raise ValueError(flag + " must be boolean")
    if type(req.get("budget", 1)) is not int or req.get("budget", 1) < 1:
        raise ValueError("budget must be a positive integer")
    direction = req.get("direction", "+x")
    if isinstance(direction, list):
        if any(type(x) not in (int, Q) for x in direction) or direction not in (
                [1, 0], [-1, 0], [0, 1], [0, -1]):
            raise ValueError("expected a cardinal unit vector")
    elif direction not in ("+x", "-x", "+y", "-y"):
        raise ValueError("expected a cardinal direction")

    def pair(x, name, size=True):
        if not isinstance(x, list) or len(x) != 2:
            raise ValueError(name + " must be a pair")
        for v in x:
            if size:
                _positive(v, name)
            else:
                _finite(v, name)

    pair(req["board_mm"], "board_mm")
    _positive(req["spacing_mm"], "spacing_mm")
    positions = req.get("output_positions_mm")
    if positions is not None:
        if not isinstance(positions, list) or len(positions) != n:
            raise ValueError("provide exactly one output center per output")
        for point in positions:
            pair(point, "output_positions_mm", False)

    keys = set(DEFAULT_SIZES) | {"IN", "TURN"}
    for i in range(1, n + 1):
        keys.update([f"F{i}", f"G{i}", f"D{i}", f"M{i}a", f"M{i}b"])
        if i < n:
            keys.update([f"H{i}", f"P{i}"])
    sizes = req.get("sizes", {})
    if not isinstance(sizes, dict) or sizes.keys() - keys:
        raise ValueError("sizes must map known layout IDs or kinds to [width, height]")
    for key, val in sizes.items():
        pair(val, key)
    return (_positive(req.get("input_efficiency", 1), "input_efficiency", True),
            _positive(req.get("coupling_efficiency", 1), "coupling_efficiency", True))


def _bounds(doc, outputs):
    """Necessary, unwrapped scalar bounds only. Recheck every original rule later."""
    ports = {key+".power": i for i, key in enumerate(outputs)}
    lower = [Q(0)] * len(outputs)
    upper = [None] * len(outputs)

    def add(field, cmp, value, tol):
        if not isinstance(field, str) or field not in ports:
            return
        if isinstance(value, str) and value.startswith("@"):
            f = doc["factors"][value[1:]]
            value = f["value"] if f["role"] == "fixed" else None
        if type(value) not in (int, Q):
            return
        i = ports[field]
        if cmp in (">=", "=="):
            lower[i] = max(lower[i], Q(value) - tol)
        if cmp in ("<=", "=="):
            hi = Q(value) + tol
            upper[i] = hi if upper[i] is None else min(upper[i], hi)

    reverse = {"==":"==", ">=":"<=", "<=":">="}
    for rule in doc.get("constraints", []):
        if rule.get("period") is not None:
            continue
        left, right, tol = rule["lhs"], rule["rhs"], rule.get("tol", 0)
        add(left, rule["cmp"], right, tol)
        add(right, reverse[rule["cmp"]], left, tol)
    for key in outputs:
        add(key+".power", "==", doc["vectors"][key].get("v", {}).get("power"), 0)
    return lower, upper


def _independent(doc, r, names, gates):
    """Require a separate, interior, nonzero scalar power control per fiber."""
    n = len(r["rows"])
    if not gates or r["rank"] != n or any(v != 1 for v in r["while_others_held"].values()):
        return False
    for i in range(n):
        k = names[f"axisG{i+1}H"]
        j = r["controls"].index(k)
        if not 0 < r["operating_point"][k] < 45:
            return False
        for row, gains in enumerate(r["J"]):
            if (abs(gains[j]) > r["rank_tolerance"]) != (row == i):
                return False
    # Diagnostic rank is unconstrained. Do not infer two-sided freedom through
    # an active domain/window boundary involving any output.
    def has_output(x):
        if isinstance(x, list):
            return x[0] != "lit" and any(has_output(v) for v in x[1:])
        return isinstance(x, str) and x.split(".")[0] in doc["maps"][doc["root"]]["out"]

    for rule, result in zip(doc.get("constraints", []), r["point"]["comparisons"]):
        if rule["use"] not in ("window", "domain") or not (
                has_output(rule["lhs"]) or has_output(rule["rhs"])):
            continue
        delta, tol = result["residual"], rule.get("tol", 0)
        if delta is None or {"==":abs(delta), "<=":delta, ">=":-delta}[rule["cmp"]] >= tol:
            return False
    return True


def _balance(compiled, r, names, outputs, gates, power, lower):
    """Read the evaluated sections, not the settings requested by the allocator."""
    ports = r["point"]["vectors"]
    maps = compiled["maps"]

    def incoming(key):
        return float(ports[maps[names[key]]["in"][0]]["power"])

    launched = float(ports[names["Launched"]]["power"])
    values = {k: float(ports[k]["power"]) for k in outputs}
    incident = {k: incoming(f"F{i}") for i,k in enumerate(outputs, 1)}
    dumps = {k: incoming(f"EndD{i}") if gates else 0. for i,k in enumerate(outputs, 1)}
    losses = {k: incident[k]-values[k] for k in outputs}
    residual = launched - fsum([*values.values(), *dumps.values(), *losses.values()])
    return dict(input_mw=float(power), launched_mw=launched,
                input_loss_mw=float(power)-launched, pre_coupler_mw=incident,
                dump_mw=dumps, coupling_loss_mw=losses, output_total_mw=fsum(values.values()),
                residual_mw=residual, minimum_common_eta=float(sum(lower))/launched)


def propose(spec):
    """Try a bounded family of passive, fiber-to-fiber HKSOP/0.7 candidates."""
    core.keys(spec, "document requirements")
    original, req = spec["document"], spec["requirements"]
    core.keys(req, "board_mm spacing_mm independent_power",
              "direction steering input_efficiency coupling_efficiency sizes budget output_positions_mm")
    try:
        design = Design(original, req)
    except (KeyError, AttributeError, IndexError, TypeError, OverflowError) as exc:
        raise ValueError("malformed HKSOP document or requirements") from exc
    d, req = design.document, design.requirements
    m = d["maps"][d["root"]]
    outputs = m["out"]
    n = len(outputs)
    if (m["op"] != "unknown" or len(m["in"]) != 1 or not 2 <= n <= 32
            or len(d["maps"]) != 1 or d.get("contract") or d["mode"] == "record"
            or m.get("params") or "hardware" in m):
        raise core.Unknown("This rule needs one unbound input and 2–32 outputs. Use search with custom rules.")
    if any(d.get("meta", {}).get(side, "fiber") != "fiber" for side in ("input","outputs")):
        raise core.Unknown("This rule models fiber input and fiber outputs")
    for field in FIELDS:
        if d.get("units", {}).get(field, UNITS[field]) != UNITS[field]:
            raise ValueError(f"expected non-periodic {field} in {UNITS[field]}")
    src = d["vectors"][m["in"][0]].get("v", {})
    if set(src) != {"lambda", "power"} or any(type(x) not in (int, Q) for x in src.values()):
        raise core.Unknown("Provide numeric input lambda and power only, or use a custom rule")
    wave = _positive(src["lambda"], "lambda")
    power = _positive(src["power"], "power")
    launch_eta, eta = _requirements(req, n)
    available = _positive(power * launch_eta * eta, "available power")
    lower, upper = _bounds(d, outputs)
    for i, hi in enumerate(upper):
        if hi is not None and lower[i] > hi:
            return dict(state="fail", reason="contradictory_power_bounds", port=outputs[i],
                        lower_mw=plain(lower[i]), upper_mw=plain(hi), manufacturing_released=False)
    if sum(lower) > available:
        return dict(state="fail", reason="passive_power_bound", required_mw=plain(sum(lower)),
                    available_mw=plain(available), manufacturing_released=False)

    trials, solutions = [], []
    sizes = {**DEFAULT_SIZES, **req.get("sizes", {})}
    steering = [req["steering"]] if "steering" in req else [False, True]
    caps = [available if hi is None else min(hi, available) for hi in upper]
    families = [False, True] if req["independent_power"] or any(hi is not None for hi in upper) else [False]
    for gates in families:
        allocation = _allocate(lower, caps, available, gates)
        if allocation is None:
            trials.append(dict(local_power_controls=gates, steering=None, state="fail",
                               issues=["upper bounds require a dump path"]))
            continue
        weights, targets = allocation
        for steer in steering:
            row = dict(local_power_controls=gates, steering=steer)
            trials.append(row)
            layout = fanout_layout(n, req["board_mm"], req["spacing_mm"], steering=steer,
                independent=gates, budget=req.get("budget", 4096), direction=req.get("direction", "+x"),
                sizes=sizes, output_positions_mm=req.get("output_positions_mm"))
            if layout["state"] != "pass":
                row.update(state=layout["state"], issues=layout["issues"])
                continue
            candidate, bom = _tree(wave, power, weights, targets, layout, gates, steer, eta, launch_eta)
            for key in ("source", "note"):
                if key in m:
                    candidate["maps"]["System"][key] = m[key]
            chosen = Design(d, req)
            chosen.replace(d["root"], candidate)
            names = chosen.history[-1]["names"]
            compiled = compile_case(chosen.document, ["bench@1"])
            try:
                r = diagnose(compiled, [k+".power" for k in outputs])
            except ArithmeticError as exc:
                row.update(state="unknown", issues=["undefined working point: " + str(exc)])
                continue
            errors = [f"constraint {i}" for i,x in enumerate(r["point"]["comparisons"]) if not x["satisfied"]]
            if req["independent_power"] and not _independent(d, r, names, gates):
                errors.append("insufficient independent power controls")
            balance = _balance(compiled, r, names, outputs, gates, power, lower)
            if abs(balance["residual_mw"]) > 1e-12 * balance["launched_mw"]:
                errors.append("power balance residual too large")
            row.update(state="fail" if errors else "pass", issues=errors, rank=r["rank"], items=len(bom))
            if not errors:
                solutions.append((chosen, compiled, r, bom, layout, balance, names))
    if not solutions:
        return dict(state="unknown", reason="candidate family exhausted", trials=trials,
                    manufacturing_released=False)
    chosen, c, r, bom, layout, balance, names = min(solutions, key=lambda s:len(s[3]))
    scope = ["Ideal P-polarized CW launch, lossless waveplates, taps and mirrors.",
             "Coupling efficiency, mode overlap, steering range and locking noise need calibration.",
             "Apertures, mounted envelopes, thermal limits and mounting holes need physical review.",
             "Jacobian rank is local. Optical constraints checked only at this working point."]
    angles = {k[4:]: float(r["operating_point"][target])
              for k, target in names.items() if k.startswith("axis") and target in r["operating_point"]}
    for key, val in [("layout",layout), ("compiled",c), ("analysis",r), ("parts",bom),
                     ("trials",trials), ("power_balance",balance)]:
        chosen.record(key, val)
    incident = balance["pre_coupler_mw"]
    return dict(state="unknown", nominal="pass", scope=scope, rank=r["rank"], trials=trials,
                unresolved=[b["instance"] for b in bom if not b["sku"]],
                assumed_input_eta=plain(launch_eta), assumed_coupling_eta=plain(eta),
                output_mw={k:float(r["point"]["outputs"][k]["power"]) for k in outputs},
                outputs=layout["outputs"], angles_deg=angles, power_balance=balance,
                min_required_eta={k:float(v)/incident[k] if incident[k] else None
                                  for k,v in zip(outputs, lower)},
                design=chosen.as_dict(), manufacturing_released=False)
