"""Translate an actual split tree into a separate, executable optical budget.

The light budget uses one input and every tap. It does not read computed powers.
Geometry, polarization purity, apertures and mechanical verification stay separate.
"""
from fractions import Fraction as Q
from .pipeline import compile_case, analyze, plain
from . import models


def budget(data, goals):
    nodes = {n["id"]: n["params"] for n in data["nodes"]}
    src = nodes["LASER"]
    fields = ["power", "freqShift", "lambda"]
    outputs, vectors, maps, factors, checks = [], {}, {}, {}, []
    def fixed(name, value, unit):
        factors[name] = dict(role="fixed", unit=unit, value=Q(str(value)))
        return "@"+name

    vectors["Input"] = dict(v={"power":fixed("inputPower",src["power_mw"],"mW"),
                                "freqShift":0, "lambda":fixed("sourceNm",src["wavelength_nm"],"nm")})
    def add(name, action, input_id, ends, hardware, **params):
        maps[name] = {"in":[input_id], "out":ends, "op":"bench_"+action, "hardware":hardware,
                      "params":dict(fields=fields, **params)}
        for end in ends:
            vectors[end] = {}

    def tap(i, entry, rest, branch):
        stage = "PBS0_QH" if i==0 else f"PBS{i}A_HWP"
        ratio = fixed(f"tapRatio{i}", nodes[stage]["split_reflect_ratio"], "1")
        add("Tap"+str(i),"sampler",entry,[rest,branch],stage,reflectance=ratio)
    tap(0,"Input","Through0","EntryReject")
    outputs.append("EntryReject")
    endpoints = {}
    # The synthesizer emits terminals in tap order. Match each graph branch by ID.
    arms = [n["id"][:-3] for n in data["nodes"] if n["type"]=="FiberCoupler" and n["id"].endswith("_FC")]
    for i, arm in enumerate(arms,1):
        name = arm+"_FC"
        count = 2 if arm.startswith("DP") else 1 if arm.startswith("SP") else 0
        channel = arm+"Start"
        tap(i,f"Through{i-1}",f"Through{i}",channel)
        if count:
            aom = arm+"_AOM"
            p = nodes[aom]
            rf = fixed("rf"+arm,p["rf_mhz"],"MHz")
            eta = fixed("eta"+arm,1 if p.get("efficiency") is None else p["efficiency"],"1")
            for pass_no in range(1,count+1):
                end = arm+"Pass"+str(pass_no)
                add("Shift"+end,"aom",channel,[end],aom,rf=rf,order=p["order"],eta=eta)
                channel = end
        outputs.append(channel)
        endpoints[name] = channel
        for key,field,cmp in (("min_power_mw","power",">="),("max_power_mw","power","<="),
                                ("freq_shift_mhz","freqShift","=="),("wavelength_nm","lambda","==")):
            if key in goals.get(name,{}):
                checks.append(dict(use="accept",lhs=channel+"."+field,cmp=cmp,
                                   rhs=Q(str(goals[name][key])),tol=Q(1,10**8),source=name+"."+key))
    outputs.append("Through"+str(len(arms)))
    maps["System"] = {"op":"group","in":["Input"],"out":outputs,"children":list(maps)}
    doc = dict(format="HKSOP/0.7", id="laserBudget",mode="candidate",root="System",
               vectors=vectors, maps=maps,factors=factors,constraints=checks,
               meta=dict(terminals=endpoints,scope="Ideal taps and selected diffraction orders. "
                         "Excludes propagation/coupling losses, zero-order trajectories and alignment."))
    return doc


def inspect_budget(data, goals):
    doc = budget(data,goals)
    compiled = compile_case(doc,[models.ID])
    report = analyze(compiled)
    checks = []
    for item, rule in zip(report["accept"], doc["constraints"], strict=True):
        checks.append(dict(name=rule["source"],passed=item["state"]=="pass",
                           actual=plain(report["fields"][rule["lhs"]]["value"]), expected=plain(rule["rhs"])))
    for node,channel in doc["meta"]["terminals"].items():
        terminal = data["trace"]["terminals"][node]
        for key,field in (("power_mw","power"),("freq_shift_mhz","freqShift"),("wavelength_nm","lambda")):
            value = plain(report["fields"][channel+"."+field]["value"])
            expected = terminal[key]
            checks.append(dict(name=node+".replay."+field,actual=value,expected=expected,
                               passed=abs(value-expected) <= 1e-8*max(1,abs(expected))))
    return doc,compiled,report,checks
