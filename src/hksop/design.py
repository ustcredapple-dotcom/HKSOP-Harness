"""Synthesis, routing, optical replay and selection of a feasible design."""

from itertools import product

from optical_graph import OpticalGraph
from optical_graph.schema import FORMAT

from .acceptance import evaluate
from .brief import choices, fields, normalize, synthesize
from .catalog import fiber_options, select
from .layout import solve


class NoSolution(ValueError):
    def __init__(self, trials):
        self.trials = trials
        reasons = list(dict.fromkeys(t["reason"] for t in trials))
        reasons.sort(
            key=lambda r: 0 if " vs " in r else 1 if "Needs at least" in r else 2
        )
        super().__init__(
            "No feasible candidate within search budget. " + " | ".join(reasons[:5])
        )


def read_graph(data):
    """Reject misplaced constraints before the interchange reader discards derived data."""
    if not isinstance(data, dict):
        raise ValueError("graph must be an OpticalGraph JSON object")
    allowed = {
        "format",
        "name",
        "default_plane_height_mm",
        "nodes",
        "links",
        "spans",
        "trace",
    }
    extra = set(data) - allowed
    if extra:
        raise ValueError(
            f"Unexpected OpticalGraph fields: {sorted(extra)}. "
            "Place project constraints outside the graph, e.g. "
            '{"graph": <OpticalGraph>, "goals": {}, "pitch_mm": 25, '
            '"board_mm": [600, 450], "hardware": {}}'
        )
    # Traced interchange files contain additional readouts. Permit these, then
    # independently recompute them from the declared components and distances.
    columns = {
        "nodes": {"id", "type", "category", "ports", "params", "computed"},
        "links": {
            "id",
            "u",
            "v",
            "min_mm",
            "max_mm",
            "exact_mm",
            "tol_mm",
            "can_fold",
            "note",
            "resolved_air_mm",
            "bidirectional",
        },
        "spans": {
            "start",
            "end",
            "exact_mm",
            "tol_mm",
            "note",
            "link_ids",
            "internal_mm",
            "resolved_mm",
        },
    }
    for key, names in columns.items():
        for i, row in enumerate(data.get(key, [])):
            fields(row, names, f"graph.{key}[{i}]")
    return OpticalGraph.from_dict(data)


def designs(raw):
    if raw.get("format") == FORMAT:
        raw = {"graph": raw}
    if "graph" in raw:
        fields(
            raw, {"graph", "goals", "pitch_mm", "board_mm", "hardware"}, "graph project"
        )
        graph = read_graph(raw["graph"])
        yield graph.name, graph, raw.get("goals", {}), raw
        return
    spec = normalize(raw)
    for modes, focal in choices(spec):
        graph, goals = synthesize(spec, modes, focal)
        yield f"{' / '.join(modes)} · f={focal:g} mm", graph, goals, spec


def design(raw, inventory=None):
    trials = []
    best = None
    for name, graph, goals, spec in designs(raw):
        initial = graph.to_dict(True)
        if not initial["trace"]["valid"]:
            reason = ", ".join(
                d["code"] + " @ " + str(d["target"])
                for d in initial["trace"]["diagnostics"]
                if d["level"] == "ERROR"
            )
            trials.append(dict(name=name, valid=False, reason=reason))
            continue
        if "branches" in raw:
            from architecture.budget import inspect_budget

            _, _, _, comparisons = inspect_budget(initial, goals)
            rejected = next((r for r in comparisons if not r["passed"]), None)
            if rejected:
                trials.append(dict(name=name, valid=False, reason=(
                    f"{rejected['name']}: {rejected['actual']} vs {rejected['expected']}")))
                continue
        pitch = spec.get("pitch_mm", 25)
        if pitch not in (12.5, 25):
            raise ValueError("Choose 12.5 or 25 mm pitch")
        board = spec.get("board_mm")
        if board is not None and (
            not isinstance(board, list)
            or len(board) != 2
            or not all(type(v) in (int, float) and 50 <= v <= 5000 for v in board)
        ):
            raise ValueError("Board must be a pair of 50–5000 mm dimensions")
        try:
            selection = select(
                graph, initial, spec.get("hardware", {}), pitch, inventory
            )
        except ValueError as exc:
            trials.append(dict(name=name, valid=False, reason=str(exc)))
            continue
        for spacing, hand in product((50, 75, 100), (1, -1)):
            label = f"{name} · grid run {spacing} · turn {hand:+d}"
            try:
                project, actual = solve(
                    graph, initial, selection, pitch, board, spacing, hand
                )
                result = evaluate(project, actual["trace"], goals)
                if not result["valid"]:
                    fail = next(c for c in result["checks"] if not c["passed"])
                    raise ValueError(
                        f"{fail['name']}: {fail['actual']} vs {fail['expected']}"
                    )
            except ValueError as exc:
                trials.append(dict(name=label, valid=False, reason=str(exc)))
                continue
            b = project["board"]
            score = (
                b["widthMm"] * b["heightMm"],
                len(project["parts"]),
                sum(p["airMm"] for p in project["paths"]),
            )
            trials.append(
                dict(
                    name=label,
                    valid=True,
                    reason=f"{b['widthMm']:g} × {b['heightMm']:g} mm",
                    score=score,
                )
            )
            if best is None or score < best[0]:
                project.update(
                    selected=label,
                    goals=goals,
                    graph=OpticalGraph.from_dict(actual).to_dict(),
                )
                best = score, project, actual, result, selection
    if best is None:
        raise NoSolution(trials)
    _, project, actual, result, selection = best
    selection["fiberAlternatives"] = fiber_options(actual, inventory)
    project["alternatives"] = trials
    return project, actual, result, selection
