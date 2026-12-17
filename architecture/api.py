"""Local, stateless operations for AI clients. No arbitrary imports or filesystem RPC."""
from .database import Design
from .pipeline import core, plain, compile_case
from .analysis import diagnose
from .search import search, query
from .synthesis import propose
from .placement import layout
from components import catalog, select

ACTIONS=("query","select","create","replace","merge","rollback","inspect","search","propose","layout","backend")


def perform(action, request):
    """Return either a serializable result or a typed input/unsupported-operation error."""
    if action=="query":
        core.keys(request,"","field wavelength_nm")
        return query(request.get("field"),request.get("wavelength_nm"))
    if action=="select":
        core.keys(request,"kind wavelength_nm","filters")
        parts=catalog()
        return [parts[k] for k in select(request["kind"],request["wavelength_nm"],**request.get("filters",{}))]
    if action=="layout":
        return layout(plain(request))
    if action=="propose":
        return propose(request)
    if action=="search":
        return search({k:v for k,v in request.items() if k!="budget"},budget=request.get("budget",128))
    if action=="create":
        core.keys(request,"document","requirements")
        return Design(request["document"], request.get("requirements")).as_dict()
    obj=Design.from_dict(request["design"])
    if action=="backend":
        from .backend import to_optical
        core.keys(request,"design")
        result=to_optical(obj.document)
        if obj.requirements:
            result["state"]="unknown"
            result.setdefault("issues",[]).append("External requirements are not evaluated by this adapter")
        return result
    if action=="inspect":
        core.keys(request,"design","models catalogs standards targets")
        c=compile_case(obj.document,request.get("models",["bench@1"]),request.get("catalogs",[]),
                       request.get("standards",[]))
        obj.discard("evaluation")
        if request.get("catalogs") or request.get("standards"):
            obj.record("bindings", {k:request.get(k,[]) for k in ("catalogs","standards")})
        elif obj.view("bindings") is not None:
            obj.record("bindings", {"catalogs":[],"standards":[]})
        obj.record("compiled",c)
        obj.record("analysis",diagnose(c,request.get("targets")))
    else:
        method={"replace":obj.replace,"merge":obj.merge,"rollback":obj.rollback}[action]
        method(**{k:v for k,v in request.items() if k!="design"})
    return obj.as_dict()
