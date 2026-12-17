"""Bounded planar placement on declared 2-D envelopes. Only an explicit part can bend a ray."""
from __future__ import annotations

from html import escape
from itertools import product
from math import atan2, cos, degrees, dist, isfinite, radians, sin
from numbers import Real

EPS = 1e-7
SCOPE = "2D nominal beam axes and axis-aligned envelopes, mm. No CAD, drilling or manufacturing release."


def _allowed(row, fields):
    if not isinstance(row, dict) or row.keys() - set(fields.split()):
        raise ValueError(f"expected an object restricted to {fields}")


def _num(x, minimum=None):
    if not isinstance(x, Real) or isinstance(x, bool) or not isfinite(x):
        raise ValueError("a finite number is required")
    if minimum is not None and x < minimum:
        raise ValueError(f"value below {minimum}")
    return float(x)


def _pair(x, positive=False):
    if not isinstance(x, (list, tuple)) or len(x) != 2:
        raise ValueError("expected two coordinates or dimensions")
    return [_num(v, EPS if positive else None) for v in x]


def _budget(n):
    if type(n) is not int or n < 1:
        raise ValueError("budget must be a positive integer")
    return n


def _result(board, state, issues, visits=0, parts=(), routes=()):
    return {"scope": SCOPE, "state": state, "dimensions": board,
            "units": "mm", "parts": list(parts), "routes": list(routes),
            "outputs": [], "issues": issues, "evaluated": visits,
            "manufacturing_released": False}


def _err(a, b):
    return abs((a - b + 180) % 360 - 180)


def _hits(a, b, box, pad):
    """Clip the segment to a box inflated by the beam radius."""
    lo, hi = 0., 1.
    for x, y, c, size in zip(a, b, box["center_mm"], box["size_mm"]):
        r = size / 2 + pad
        if abs(y - x) <= EPS:
            if abs(x - c) > r + EPS:
                return False
        else:
            near, far = sorted(((c - r - x)/(y - x), (c + r - x)/(y - x)))
            lo, hi = max(lo, near), min(hi, far)
            if lo > hi + EPS:
                return False
    return True


def _at(center, offset):
    return [x + y for x, y in zip(center, offset)]


def _endpoint(ref, table):
    pid, dot, pin = ref.partition(".")
    node = table[pid]
    port = node.get("ports", {})[pin] if dot else {}
    offset = _pair(port.get("offset_mm", [0, 0]))
    if any(abs(x) > dim/2 + EPS for x, dim in zip(offset, node["size_mm"])):
        raise ValueError("port outside envelope: " + ref)
    return pid, offset, port.get("angle_deg")


def _edge(raw, table, index):
    _allowed(raw, "id from to angle_deg angles_deg length_mm lengths_mm min_mm max_mm radius_mm")
    if "id" in raw and (not isinstance(raw["id"], str) or not raw["id"]):
        raise ValueError("route IDs must be nonempty strings")
    if "angle_deg" in raw and "angles_deg" in raw:
        raise ValueError("use angle_deg or angles_deg")
    u, a, ao = _endpoint(raw["from"], table)
    v, b, bi = _endpoint(raw["to"], table)
    if u == v:
        raise ValueError("self route: " + u)
    fixed = [x for x in (ao, bi, raw.get("angle_deg"),
                         table[u].get("out_angle_deg"), table[v].get("in_angle_deg"))
             if x is not None]
    if fixed and any(_err(_num(x), _num(fixed[0])) > EPS for x in fixed):
        raise ValueError(f"port angle mismatch: {u} → {v}")
    angles = raw.get("angles_deg")
    if fixed:
        if angles is not None and not any(_err(_num(x), fixed[0]) <= EPS for x in angles):
            raise ValueError(f"angle excluded: {u} → {v}")
        angles = fixed[:1]
    if angles is not None:
        angles = [_num(x) for x in angles]
        if not angles:
            raise ValueError("empty angle domain")
    lengths = raw.get("lengths_mm")
    if "length_mm" in raw:
        if lengths is not None:
            raise ValueError("use length_mm or lengths_mm")
        lengths = [raw["length_mm"]]
    lo = _num(raw.get("min_mm", 0), 0)
    hi = _num(raw["max_mm"], 0) if "max_mm" in raw else float("inf")
    if lo > hi:
        raise ValueError("inverted route interval")
    if lengths is not None:
        lengths = [_num(x, EPS) for x in lengths]
        if not lengths or any(not lo <= x <= hi for x in lengths):
            raise ValueError("invalid route lengths")
    return dict(u=u, v=v, a=a, b=b, angles=angles, lengths=lengths, lo=lo, hi=hi,
                start=raw["from"], end=raw["to"], radius=_num(raw.get("radius_mm", 0), 0),
                id=raw.get("id", f"R{index + 1}"))


def _audit(board, gap, margin, table, placed, edges, distances):
    """Return the first concrete counterexample. Run on partial and complete layouts."""
    parts = []
    for pid, center in placed.items():
        size = table[pid]["size_mm"]
        if any(x < margin + w/2 - EPS or x > span - margin - w/2 + EPS
               for x, w, span in zip(center, size, board)):
            return f"outside board: {pid}", [], []
        for other in parts:
            if all(abs(x - y) < (w + h)/2 + gap - EPS
                   for x, y, w, h in zip(center, other["center_mm"], size, other["size_mm"])):
                return f"envelope clash: {pid} / {other['id']}", [], []
        parts.append(dict(id=pid, kind=table[pid]["kind"], center_mm=center, size_mm=size))
    for rule in distances:
        u, v = rule["from"], rule["to"]
        if u not in placed or v not in placed:
            continue
        a, b = placed[u], placed[v]
        axis = rule.get("axis")
        d = dist(a, b) if axis is None else abs(a["xy".index(axis)] - b["xy".index(axis)])
        if abs(d - _num(rule["distance_mm"], 0)) > _num(rule.get("tol_mm", 0), 0) + EPS:
            return f"distance: {u} / {v}", [], []
    incoming, outgoing, routes = {}, {}, []
    for edge in edges:
        u, v, rid = edge["u"], edge["v"], edge["id"]
        if u not in placed or v not in placed:
            continue
        a, b = _at(placed[u], edge["a"]), _at(placed[v], edge["b"])
        length = dist(a, b)
        if (length < EPS or not edge["lo"]-EPS <= length <= edge["hi"]+EPS
                or edge["lengths"] and not any(abs(length - d) <= EPS for d in edge["lengths"])):
            return f"route length: {rid}", [], []
        angle = degrees(atan2(b[1]-a[1], b[0]-a[0])) % 360
        if edge["angles"] and not any(_err(angle, k) <= EPS for k in edge["angles"]):
            return f"route angle: {rid}", [], []
        radius = edge["radius"]
        if any(min(x, w - x) < radius - EPS for point in (a, b) for x, w in zip(point, board)):
            return f"beam outside board: {rid}", [], []
        for part in parts:
            if part["id"] not in (u, v) and _hits(a, b, part, radius):
                return f"beam obstruction: {rid} / {part['id']}", [], []
        incoming.setdefault(v, []).append(angle)
        outgoing.setdefault(u, []).append(angle)
        routes.append({"id": rid, "from": edge["start"], "to": edge["end"],
                       "points_mm": [a, b], "angle_deg": angle, "length_mm": length,
                       "radius_mm": radius})
    for pid in sorted(incoming.keys() & outgoing.keys()):
        turn = table[pid].get("turn_deg")
        if turn is not None:
            if any(_err(b - a, _num(turn)) > EPS for a in incoming[pid] for b in outgoing[pid]):
                return "turn angle: " + pid, [], []
    return None, parts, routes


class _Limit(Exception):
    pass


def layout(spec):
    """Enumerate finite placement choices. Return unknown on budget or sampling limits."""
    _allowed(spec, "board_mm gap_mm margin_mm step_mm budget nodes edges distances")
    board = _pair(spec["board_mm"], True)
    gap = _num(spec.get("gap_mm", 1), 0)
    margin = _num(spec.get("margin_mm", 0), 0)
    budget = _budget(spec.get("budget", 4096))
    table, domains, placed = {}, {}, {}
    for node in spec["nodes"]:
        _allowed(node, "id kind center_mm positions_mm size_mm ports in_angle_deg out_angle_deg turn_deg")
        for port in node.get("ports", {}).values():
            _allowed(port, "offset_mm angle_deg")
        key = node["id"]
        if not isinstance(key, str) or not key or "." in key or key in table:
            raise ValueError("node IDs must be unique, nonempty and contain no dot")
        if not isinstance(node.get("kind"), str):
            raise ValueError("node kind must be a string")
        table[key] = dict(node, size_mm=_pair(node["size_mm"], True))
        if "center_mm" in node and "positions_mm" in node:
            raise ValueError("use center_mm or positions_mm")
        if "center_mm" in node:
            placed[key] = _pair(node["center_mm"])
        elif "positions_mm" in node:
            domains[key] = [_pair(p) for p in node["positions_mm"]]
    if not table:
        raise ValueError("empty placement")
    edges = [_edge(e, table, i) for i, e in enumerate(spec["edges"])]
    if len({e["id"] for e in edges}) != len(edges):
        raise ValueError("duplicate route IDs")
    distances = spec.get("distances", [])
    for rule in distances:
        _allowed(rule, "from to axis distance_mm tol_mm")
        if rule["from"] not in table or rule["to"] not in table or rule.get("axis") not in (None, "x", "y"):
            raise ValueError("invalid distance endpoints or axis")
    tried, sampled, issues = 0, False, []

    def options():
        nonlocal sampled
        # Prefer exact finite supports over sampled directions and intervals.
        bounded = [k for k in domains if k not in placed]
        if bounded:
            k = min(bounded, key=lambda i: len(domains[i]))
            return k, domains[k]
        links = [e for e in edges if (e["u"] in placed) != (e["v"] in placed)]
        if not links:
            raise ValueError("each component needs an anchored node or a list of positions")
        e = max(links, key=lambda x: int(bool(x["lengths"])) + int(bool(x["angles"])))
        sign = 1 if e["u"] in placed else -1
        u, v, off, dest = ((e["u"],e["v"],e["a"],e["b"]) if sign == 1 else
                            (e["v"],e["u"],e["b"],e["a"]))
        start = _at(placed[u], off)
        angles = e["angles"] or [0, 90, 180, 270]
        lengths = e["lengths"]
        if not e["angles"]:
            sampled = True
        if lengths is None:
            far = min(e["hi"], dist([0, 0], board))
            step = _num(spec.get("step_mm", 12.5), EPS)
            sampled |= far > e["lo"] + EPS
            count = min(budget, max(0, int((far - e["lo"])/step)))
            lengths = [e["lo"] + i*step for i in range(count + 1)] + [far]
        return v, ([start[0] - dest[0] + sign * d * cos(radians(t)),
                    start[1] - dest[1] + sign * d * sin(radians(t))]
                   for d, t in product(lengths, angles) if d > 0)

    def visit():
        nonlocal tried
        if tried >= budget:
            raise _Limit
        tried += 1
        error, parts, routes = _audit(board, gap, margin, table, placed, edges, distances)
        if error:
            if len(issues) < 8 and error not in issues:
                issues.append(error)
            return None
        if len(placed) == len(table):
            return _result(board, "pass", [], tried, parts, routes)
        k, points = options()
        for pt in points:
            placed[k] = pt
            found = visit()
            del placed[k]
            if found:
                return found
        return None

    try:
        found = visit()
    except (_Limit, RecursionError):
        return _result(board, "unknown", ["search budget or depth exceeded"] + issues, tried)
    if found:
        return found
    message = "sampled positions exhausted" if sampled else "finite placement domain exhausted"
    return _result(board, "unknown" if sampled else "fail", [message] + issues, tried)


_DEFAULT = {
    "source": (24, 24), "hwp": (20, 18), "pbs": (30, 30),
    "mirror": (22, 22), "coupler": (28, 22),
    "gate": (52, 26), "dump": (16, 16),
}
_DIR = {"+x": [1, 0], "-x": [-1, 0], "+y": [0, 1], "-y": [0, -1]}


def fanout_layout(n, board_mm=(450,350), spacing_mm=100, *, steering=False,
                  independent=False, budget=4096, direction="+x", sizes=None,
                  output_positions_mm=None, gap_mm=3, margin_mm=5, radius_mm=1):
    """Search a serial HWP/PBS trunk with optional output control and steering pairs.

    spacing_mm is the Euclidean distance between the last two coupler centers.
    Direction is a cardinal axis. Envelope overrides are given before rotation.
    """
    board = _pair(board_mm, True)
    if type(n) is not int or n < 1:
        raise ValueError("n must be a positive integer")
    if type(independent) is not bool or (steering is not None and type(steering) is not bool):
        raise ValueError("use boolean independent, boolean or null steering")
    budget = _budget(budget)
    spacing = _num(spacing_mm, EPS)
    gap, margin, radius = _num(gap_mm, 0), _num(margin_mm, 0), _num(radius_mm, 0)
    if isinstance(direction, (list, tuple)):
        direction = next((k for k, d in _DIR.items() if d == list(direction)), None)
    if direction not in _DIR:
        raise ValueError("direction must be a board axis")
    swap, invert = direction[1] == 'y', direction[0] == '-'
    width, height = board[::-1] if swap else board

    def transform(x, y):
        a = width - x if invert else x
        return [y, a] if swap else [a, y]

    def local(pt):
        a, b = _pair(pt)
        if swap:
            a, b = b, a
        return [width - a if invert else a, b]

    sizes = sizes or {}

    def size(key, kind):
        return _pair(sizes.get(key, sizes.get(kind, _DEFAULT[kind])), True)

    requested = None
    if output_positions_mm is not None:
        if len(output_positions_mm) != n:
            raise ValueError("one center is required for each output")
        requested = [local(p) for p in output_positions_mm]
        if n > 1 and abs(dist(*requested[-2:]) - spacing) > EPS:
            return _result(board, "fail", ["requested final pair violates spacing_mm"])
    if n > 1 and spacing < (min(size(f"F{n-1}", "coupler")) + min(size(f"F{n}", "coupler")))/2 + gap - EPS:
        return _result(board, "fail", ["final pair violates minimum coupler clearance"])
    if n > 1 and spacing > dist(board, [0, 0]) + EPS:
        return _result(board, "fail", ["final spacing exceeds board diagonal"])
    if n > 1 and (n - 2) * gap + spacing > height + EPS and not requested:
        return _result(board, "fail", ["insufficient transverse span for collinear ports"])
    if n * (4 if independent else 2) > 10000:
        return _result(board, "unknown", ["fan-out exceeds planar search capacity"])

    # Packing constraints for vertical propagation through the trunk.
    def emitter(i):
        return (f"P{i}", "pbs") if i < n else ("TURN", "mirror")

    def h(key, kind):
        return size(key, kind)[1] / 2

    def w(key, kind):
        return size(key, kind)[0] / 2

    first = margin + 2*h("IN","source") + gap + h(*emitter(1))
    if n > 1:
        first += 2*h("H1","hwp") + gap
    pitch = max((h(*emitter(i-1)) + 2*h(f"H{i}","hwp") + h(*emitter(i)) + 2*gap
                 for i in range(2, n)), default=0)
    x0 = margin + max(w("IN","source"), w("TURN","mirror"),
                      max((max(w(f"H{i}", "hwp"), w(f"P{i}","pbs"))
                           for i in range(1, n)), default=0))
    outx = width - margin - max(w(f"F{i}","coupler") for i in range(1, n + 1))
    if requested is None and n > 1 and first + (n-2)*pitch + spacing + margin + h("TURN","mirror") > height+EPS:
        return _result(board, "fail", ["trunk envelopes and final spacing exceed transverse span"])
    tries, problems = 0, []

    def trial(rows, ports, offset, sign, stagger):
        nodes, edges = [], []
        def add(key, kind, x, y, **extra):
            dims = size(key, kind)
            nodes.append(dict(id=key, kind=kind, center_mm=transform(x,y),
                              size_mm=dims[::-1] if swap else dims, **extra))
        def link(u, v):
            edges.append({"from":u, "to":v, "radius_mm":radius})
        add("IN", "source", x0, margin+h("IN","source"))
        last = "IN"
        for i, (y, (fx, fy)) in enumerate(zip(rows, ports), 1):
            src, typ = emitter(i)
            if i < n:
                plate = f"H{i}"
                add(plate, "hwp", x0, y - h(src, typ) - gap - h(plate, "hwp"))
                link(last, plate)
                last = plate
            add(src, typ, x0, y)
            link(last, src)
            last, branch = src, src
            x = x0 + max(w(src, typ), w("IN", "source"))
            if independent:
                g, d = f"G{i}", f"D{i}"
                gx = x + gap + w(g, "gate")
                add(g, "gate", gx, y)
                add(d, "dump", gx, y + sign*(h(g, "gate") + gap + h(d, "dump")))
                link(branch, g)
                link(g, d)
                branch, x = g, gx + w(g, "gate")
            if offset:
                a, b = f"M{i}a", f"M{i}b"
                mx = x + gap + max(w(a,"mirror"), w(b,"mirror"))
                # Stagger adjacent vertical legs when their mirror envelopes overlap.
                if stagger and i % 2 == 0:
                    mx += gap + 2 * max(w(a, "mirror"), w(b, "mirror"))
                if mx <= x0 or fx <= mx:
                    return _result(board, "fail", [f"no forward run for {a} / {b}"])
                add(a, "mirror", mx, y)
                add(b, "mirror", mx, fy)
                link(branch, a)
                link(a, b)
                branch = b
            elif fx <= x:
                return _result(board, "fail", [f"no forward run for F{i}"])
            add(f"F{i}", "coupler", fx, fy)
            link(branch, f"F{i}")
        rules = ([{"from":f"F{n-1}", "to":f"F{n}", "distance_mm":spacing}] if n > 1 else [])
        return layout(dict(board_mm=board, nodes=nodes, edges=edges, gap_mm=gap,
                           margin_mm=margin, distances=rules, budget=1))

    # Positive and negative offsets retain the original propagation direction.
    offsets = [0] if steering is not True else []
    if steering is not False:
        dy = gap + max(h(f"M{i}a","mirror") + h(f"M{i}b","mirror") for i in range(1,n+1))
        offsets.extend([-dy, dy, -dy-10, dy+10])
    steps = [pitch] if requested or n <= 2 else sorted({pitch, max(pitch,spacing), pitch+10}, reverse=True)
    for delta, step, sign, stagger in product(offsets, steps, (-1,1) if independent else (-1,), (False, True)):
        if stagger and (not delta or n == 1):
            continue
        if requested:
            ports = requested
            rows = [y - delta for x, y in ports]
        else:
            y0 = max(first, margin + h("F1","coupler") - delta)
            rows = [y0 + i*step for i in range(max(1,n-1))]
            if n > 1:
                rows.append(rows[-1]+spacing)
            ports = [[outx,y+delta] for y in rows]
        if tries >= budget:
            return _result(board, "unknown", ["fan-out search budget exceeded"] + problems, tries)
        tries += 1
        if rows[0] < first - EPS or any(b <= a for a, b in zip(rows,rows[1:])):
            reason = "outputs require different trunk origin, ordering or routing"
        else:
            result = trial(rows, ports, delta, sign, stagger)
            if result["state"] == "pass":
                checks = ["Reference envelopes only. Verify mounted dimensions and clear apertures."]
                if independent:
                    checks.append("Gate G contains HWP and PBS. Internal beam clearance not checked.")
                result.update(evaluated=tries, steering=bool(delta), independent=independent,
                              staggered_steering=stagger,
                              outputs=[dict(id=f"F{i}",center_mm=transform(*p),direction=_DIR[direction][:])
                                       for i,p in enumerate(ports,1)],
                              spacing_mm=dist(*ports[-2:]) if n > 1 else None, review=checks)
                return result
            reason = result["issues"][-1]
        if reason not in problems and len(problems) < 8:
            problems.append(reason)
    return _result(board, "unknown", ["no fit in tested trunk patterns"] + problems, tries)


def svg(result):
    """Standalone SVG. The board origin is lower left. Titles contain dimensions."""
    width, height = _pair(result["dimensions"], True)
    size = max(width, height)
    font = size / 70
    pad = 5 * font
    span = width + 2*pad
    total = height + 2*pad
    colors = {"hwp": "#fce3a5", "pbs": "#b8dff3", "mirror": "#bde8dd",
              "coupler": "#b6ddfa", "source": "#ffd5bc", "gate": "#e2d8ff",
              "dump": "#f9c5d2"}
    state = escape(result["state"])
    detail = escape(result["scope"])
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{1120*total/span:.2f}" '
        f'viewBox="{-pad:g} {-pad:g} {span:g} {total:g}" role="img">',
        f'<title>HKSOP · {width:g} × {height:g} mm · {state}</title><desc>{detail}</desc>',
        '<rect x="-50%" y="-50%" width="200%" height="200%" fill="#f7fafc"/>',
        f'<g font-family="system-ui,sans-serif" fill="#16344a" font-size="{font:g}">',
        f'<text x="0" y="{-2.15*font:g}" font-size="{1.45*font:g}" font-weight="700">'
        f'HKSOP   /   {width:g} × {height:g} mm   ·   {state}</text>',
        f'<rect width="{width:g}" height="{height:g}" fill="white" stroke="#32566b" '
        f'stroke-width="{font/7:g}"/>',
    ]
    if result.get("spacing_mm") is not None:
        out.append(f'<text x="{width:g}" y="{-2.15*font:g}" text-anchor="end">'
                   f'Final pair  {result["spacing_mm"]:g} mm</text>')
    for route in result.get("routes", []):
        (x0,y0),(x1,y1) = route["points_mm"]
        x, y = (x0+x1)/2, height-(y0+y1)/2
        color = "#b84629" if route["to"].startswith("D") else "#007776"
        out.extend([
            f'<g stroke="{color}" fill="{color}" stroke-width="{font/6:g}">',
            f'<title>{escape(route["from"])} → {escape(route["to"])} · '
            f'{route["length_mm"]:.4g} mm / {route["angle_deg"]:.3f}°</title>',
            f'<path d="M{x0:g} {height-y0:g} L{x1:g} {height-y1:g}"/>',
            f'<path transform="translate({x:g} {y:g}) rotate({-route["angle_deg"]:g}) '
            f'scale({font/7:g})" stroke="none" d="M3 0 L-2 -2 L-2 2 Z"/></g>',
        ])
    for part in result.get("parts", []):
        x, y = part["center_mm"]
        w, h = part["size_mm"]
        name, kind = escape(part["id"]), part["kind"]
        fill = colors.get(kind, "#e5edf4")
        label = min(font, h*.55, w/(.8*max(1,len(part["id"]))))
        out.extend([
            f'<g><title>{name} · {escape(kind)} · ({x:g}, {y:g}) mm · {w:g} × {h:g} mm</title>',
            f'<rect x="{x-w/2:g}" y="{height-y-h/2:g}" width="{w:g}" height="{h:g}" '
            f'rx="{label/3:g}" fill="{fill}" stroke="#244764" stroke-width="{font/10:g}"/>',
            f'<text x="{x:g}" y="{height-y+.34*label:g}" font-size="{label:g}" '
            f'text-anchor="middle" font-weight="650">{name}</text></g>',
        ])
    if result.get("issues"):
        note = escape(result["issues"][0])
        out.append(f'<text x="{width/2:g}" y="{height/2:g}" text-anchor="middle">{note}</text>')
    out.append(f'<text x="0" y="{height+2.6*font:g}">XY · lower left origin · nominal envelopes · '
               'review only</text></g></svg>')
    return "\n".join(out)
