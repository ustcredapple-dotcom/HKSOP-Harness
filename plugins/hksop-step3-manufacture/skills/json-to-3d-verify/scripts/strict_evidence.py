"""Shared read-only contract for geometry validation and final export. No CAD dependencies."""
import hashlib
import json
import math


def sha(data):
    return hashlib.sha256(data).hexdigest()


def review_only(record):
    return (record.get("format") == "hksop-reference-v1"
            or record.get("manufacturing_released", True) is not True
            or record.get("reviewOnly") or record.get("review_only")
            or record.get("placeholder") or record.get("review")
            or record.get("pendingCAD") or record.get("unresolved")
            or any(any(word in str(record.get(field, "")).lower()
                       for word in ("review", "reference", "demo", "审阅", "未放行"))
                   for field in ("mode", "status", "releaseStatus", "purpose", "assetMode")))


def ids(rows):
    if not isinstance(rows, list):
        raise ValueError("范围须为清单")
    values = [row["id"] for row in rows]
    if not all(isinstance(x, str) and x.strip() for x in values) or len(values) != len(set(values)):
        raise ValueError("范围 ID 为空或重复")
    return sorted(values)


def bind(project_raw, requirements_raw, selection_raw, geometry_raw):
    project, req, choice, geometry = map(json.loads, (project_raw, requirements_raw, selection_raw, geometry_raw))
    project_sha = sha(project_raw)
    if any(r.get("projectSha256") != project_sha for r in (req, choice, geometry)):
        raise ValueError("需求、选型和几何必须绑定同一工程 SHA256")
    if review_only(project):
        raise ValueError("工程审阅版不允许制造放行")
    layout = project["layout"]
    nodes = layout["instances"]
    candidates = choice["mechanicalCandidates"]
    if any(review_only(r) for r in (project, layout, req, choice, geometry, *nodes, *candidates.values(),
                                     *geometry.get("instances", {}).values())):
        raise ValueError("仅供工程审阅或存在未决项，禁止制造放行")
    checks = req.get("checks")
    if (req.get("valid") is not True or req.get("assumptions") != [] or not isinstance(checks, list)
            or not checks or any(not c.get("name") or c.get("passed") is not True for c in checks)):
        raise ValueError("需求未验证或仍有假设")
    if (choice.get("manufacturing_released") is not True or choice.get("review") != []
            or not nodes or ids(nodes) != sorted(candidates)):
        raise ValueError("选型未确认或未逐实例对应")
    for node in nodes:
        c = candidates[node["id"]]
        if (not node.get("kitId") or c.get("kitId") != node["kitId"]
                or node["kitId"].startswith("ref-")
                or type(c.get("count")) is not int or c["count"] != 1):
            raise ValueError("选型与落板型号/数量不符 " + node["id"])
    coverage, audit = req["coverage"], geometry["audit"]
    if review_only(audit):
        raise ValueError("机械复验未完成")
    spatial = geometry.get("spatialSegments", [])
    ids(spatial)
    if any(review_only(row) for row in [*spatial, *audit["sweeps"], *audit["reservations"]]):
        raise ValueError("存在未放行的几何数据")
    sides = [r for r in spatial if r.get("kind") in ("zeroOrder", "secondary")]
    for ray in sides:
        if (ray.get("source") not in candidates or ray.get("hit") not in candidates
                or ray["source"] == ray["hit"] or not ray.get("datumEvidence")
                or set(ray.get("interactionIds", [])) - {ray["source"], ray["hit"]}):
            raise ValueError("副光缺乏已登记起止端、定位依据或端点不一致 " + ray["id"])
    for node in nodes:
        aom = "aom" in node["kitId"].lower() or candidates[node["id"]].get("type") == "AOM"
        if aom:
            count = sum(r["kind"] == "zeroOrder" and r["source"] == node["id"] for r in sides)
            passes = 2 if candidates[node["id"]].get("role") == "double_pass" else 1
            if count < passes:
                raise ValueError("AOM 缺少零级光段 " + node["id"])
    actual = dict(sweeps=ids(audit["sweeps"]), reservations=ids(audit["reservations"]), sideBeams=ids(sides))
    for category, values in actual.items():
        needed = coverage[category]
        if not isinstance(needed, list) or sorted(needed) != values:
            raise ValueError("需求与实模复验范围不同 " + category)
        reason = coverage.get("notApplicable", {}).get(category)
        if not values and not (isinstance(reason, str) and reason.strip()):
            raise ValueError("必须逐项注明不适用依据 " + category)
    return dict(projectSha256=project_sha, requirementsSha256=sha(requirements_raw),
                selectionSha256=sha(selection_raw), geometrySha256=sha(geometry_raw), coverage=actual)


def verify_strict(receipt, evidence):
    audit = receipt.get("mechanicalAudit", {})
    bodies = audit.get("bodyCount", 0)
    segments = receipt["segments"]
    if (receipt.get("format") != "hksop-beam-clearance-3d-v1" or receipt.get("valid") is not True
            or receipt.get("nativeVerify") is not True or receipt.get("obstructions") != []
            or receipt.get("releaseEvidence") != evidence or review_only(receipt)
            or audit.get("valid") is not True or audit.get("obstructions") != []
            or bodies < 2 or bodies != receipt["bodyCount"] or audit["pairs"] != bodies*(bodies-1)//2
            or ids(audit["sweeps"]) != evidence["coverage"]["sweeps"]
            or any(s["pairs"] < 1 or not s.get("closest") for s in audit["sweeps"])
            or not segments or set(evidence["coverage"]["sideBeams"]) - set(ids(segments))
            or any(not math.isfinite(s["minimumClearanceLowerBoundMm"])
                   or s["minimumClearanceLowerBoundMm"] <= 0 for s in segments)):
        raise ValueError("放行证据与当前工程不符或复验未通过")
