"""Legacy geometry and optical trace are adapters of a revisioned design."""
from components.selection import suggest
from .database import Design
from .migrate import migrate
from .budget import inspect_budget


def projections(raw, package):
    """Recompute projections from the accepted graph; no edits to legacy files."""
    project, trace, checks, planning = package
    db = Design(migrate(trace), raw)
    db.record("trials", project["alternatives"])
    db.record("engineering", dict(board=project["board"], paths=project["paths"],
                                  parts=project["parts"], checks=checks, manufacturing_released=False))
    parts = suggest(trace, project)
    db.record("selection", parts)
    if "branches" in raw:
        doc, compiled, report, comparisons = inspect_budget(trace, project["goals"])
        if not all(c["passed"] for c in comparisons):
            raise ValueError("Selected-order budget disagrees with the routed trace or requirements")
        db.record("budget", dict(document=doc, compiled=compiled, analysis=report, checks=comparisons))
    return {"design.json":db.as_dict(), "optical.hksop.json":db.as_dict()["document"],
            "components.json":parts}
