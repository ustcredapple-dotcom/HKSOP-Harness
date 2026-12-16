"""Conservative convex projections of measured component outlines for planar clearance."""
from functools import lru_cache
from .lowering import public_manual, MOTORIZED_WAVEPLATE,bounds,catalog,rectangle,rot,xy
def hull(points):
    def cross(o,a,b):return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
    pts=sorted(set(points))
    def half(order):
        v=[]
        for p in order:
            while len(v)>1 and cross(v[-2],v[-1],p)<=.000001:v.pop()
            v.append(p)
        return v
    return tuple(half(pts)[:-1]+half(pts[::-1])[:-1])

@lru_cache(maxsize=100)
def local(kit,r):
    g=catalog()[0][kit]["layout"]
    polys=g.get("collisionPolygonsMm") or []
    return tuple(hull([rot(xy(p),r) for p in poly]) for poly in polys)
def polygons(q,box=None):
    if q.stage or not q.kit or box is not None and any(abs(a-b)>.001 for a,b in zip(box,q.box)):
        return (tuple(rectangle(*(box or q.box))),)
    return tuple(tuple((x+q.base[0],y+q.base[1]) for x,y in poly) for poly in local(q.kit,q.rotation)) or (tuple(rectangle(*q.box)),)
def overlaps(a,b,gap=.08):
    ax,ay,bx,by=bounds(a);cx,cy,dx,dy=bounds(b)
    if ax>dx+gap or cx>bx+gap or ay>dy+gap or cy>by+gap:return False
    for poly in (a,b):
        for i,(x,y) in enumerate(poly):
            u,v=poly[i-1];nx,ny=y-v,u-x
            pad=gap*(nx*nx+ny*ny)**.5
            pa=[p*nx+q*ny for p,q in a];pb=[p*nx+q*ny for p,q in b]
            if max(pa)+pad<min(pb) or max(pb)+pad<min(pa):return False
    return True
def overlapping_controls(state):
    corridors = [(k, i, poly) for k, q in state.poses.items() for i, (_, poly) in enumerate(q.keep)]
    for i, (k, index, poly) in enumerate(corridors):
        for other, j, previous in corridors[:i]:
            if k != other and overlaps(poly, previous, gap=-.001):
                return ((k, index), (other, j))
    return None


def fit_comb_controls(state, shifted=frozenset()):
    """Offset a hand sideways on a dial while keeping its approach face and full depth."""
    from dataclasses import replace
    clash = overlapping_controls(state)
    if not clash:
        return state
    for key, index in clash:
        q = state.poses[key]
        label, poly = q.keep[index]
        if (key,index) in shifted or label not in ("QWP rotation B","HWP rotation A","CS30 X side","CS30 Y upper access"):
            continue
        # The actuator remains at least 10 mm from either end of the 30 mm hand face.
        a,b = next((a,b) for a,b in zip(poly,poly[1:]+poly[:1])
                   if abs((a[0]-b[0])**2+(a[1]-b[1])**2-30**2)<.001)
        for sign in (1,-1):
            dx,dy = (sign*(b[0]-a[0])/6, sign*(b[1]-a[1])/6)
            hand = tuple((x+dx,y+dy) for x,y in poly)
            if any(overlaps(hand,rectangle(*bb)) for _,_,bb in state.lines):
                continue
            if any(overlaps(hand,part) for k,other in state.poses.items() if k!=key for part in polygons(other)):
                continue
            keep = q.keep[:index]+((label,hand),)+q.keep[index+1:]
            trial = replace(state,poses={**state.poses,key:replace(q,keep=keep)})
            result = fit_comb_controls(trial,shifted|{(key,index)})
            if result is not None:
                return result
    return None


def conflicts(state,boxes=None):
    if public_manual() or any(q.kit == MOTORIZED_WAVEPLATE for q in state.poses.values()):
        clash = overlapping_controls(state)
        if clash:
            return " 与 ".join(k for k, _ in clash)+" 手位重叠"
    outlines={k:polygons(q,boxes[k] if boxes else None) for k,q in state.poses.items()}
    # Tail including its connector is a solid obstacle for neighbours.
    for k,q in state.poses.items():
        if q.kit=="fiber-coupling-mft-rear-r3":
            from .access_rules import REAR_LIMIT_MM
            b=q.base
            geom=[rot(p,q.rotation) for p in rectangle(-6,21,6,max(REAR_LIMIT_MM.values()))]
            outlines[k]+= (tuple((x+b[0],y+b[1]) for x,y in geom),)
    seen=[]
    for k,q in state.poses.items():
        for kk in seen:
            if any(overlaps(p,r) for p in outlines[k] for r in outlines[kk]):return k+" 与 "+kk+" 实体投影重叠"
        seen.append(k)
        for a,b,bb in state.lines:
            if k not in (a,b) and any(overlaps(p,rectangle(*bb)) for p in outlines[k]):return k+" 遮挡 "+a+" → "+b
        for label,poly in q.keep:
            for key,parts in outlines.items():
                if key!=k and any(overlaps(poly,part) for part in parts):return k+" "+label+" 手位占用 "+key
            for a,b,bb in state.lines:
                if overlaps(poly,rectangle(*bb)):return k+" "+label+" 手位穿光 "+a+" → "+b
    return ""
