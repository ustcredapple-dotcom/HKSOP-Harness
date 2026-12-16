"""Single-sheet first-angle board drawing and top marking review, SVG in paper mm."""

from html import escape
from pathlib import Path


def write_drawings(project, output: Path):
    if (
        project.get("format") != "hksop-reference-v1"
        or project.get("manufacturing_released") is not False
    ):
        raise ValueError("Reference drawings require an unreleased reference project")
    board = project["board"]
    w, h, t, p = (board[k + "Mm"] for k in ("width", "height", "thickness", "pitch"))
    nx, ny = round(w / p), round(h / p)
    if min(w, h, t) <= 0 or p <= 5 or abs(nx * p - w) + abs(ny * p - h) > 1.0e-6 or nx * ny > 20000:
        raise ValueError("Invalid reference grid")
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    for marking, stem in [(False, "review-board"), (True, "review-marking")]:
        # A larger plotting sheet keeps the individual optical IDs readable when zoomed.
        page = 2 if marking else 1
        denominator = next(
            d
            for d in (0.5, 1, 1.25, 2, 2.5, 4, 5, 6.25, 8, 10, 12.5, 16, 20, 25, 40, 50)
            if w <= 340 * page * d and (h + t) <= 143 * page * d
        )
        s = 1 / (page * denominator)
        width, height = w * s, h * s
        x, y = 210 - width / 2, (127 if marking else 140) - height / 2
        right, bottom = x + width, y + height
        e = p * s / 2
        caption = "顶面定位图" if marking else "光学面包板"
        number = "REF-MK-01" if marking else "REF-BB-01"
        title = "工程审阅版 · 未放行加工"
        scale = "2:1" if denominator == 0.5 else f"1:{denominator:g}"
        ink, accent, warning = "#132a36", "#0a6471", "#ab3b2a"
        lines = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{420 * page}mm" height="{297 * page}mm" viewBox="0 0 420 297">',
            f"<title>{caption} · {title}</title>",
            '<rect width="420" height="297" fill="white"/>',
            '<defs><marker id="arrow" viewBox="0 0 2 1.4" markerWidth="2" markerHeight="1.4" refX="2" refY=".7" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path d="M0 0L2 .7L0 1.4Z"/></marker></defs>',
            '<g font-family="Arial, PingFang SC, STHeiti, Microsoft YaHei, sans-serif">',
        ]

        def path(d, weight=0.22, color=ink, attrs=""):
            lines.append(
                f'<path d="{d}" stroke="{color}" stroke-width="{weight:g}" fill="none" {attrs}/>'
            )

        def rect(a, b, dx, dy, weight=0.35, color=ink, attrs=""):
            lines.append(
                f'<rect x="{a:g}" y="{b:g}" width="{dx:g}" height="{dy:g}" stroke="{color}" stroke-width="{weight:g}" fill="none" {attrs}/>'
            )

        def text(a, b, value, size=3, anchor="middle", color=ink, bold=400, attrs=""):
            lines.append(
                f'<text x="{a:g}" y="{b:g}" font-size="{size:g}" text-anchor="{anchor}" fill="{color}" font-weight="{bold}" {attrs}>{escape(str(value))}</text>'
            )

        def dim(a, b, start, stop, value, vertical=False):
            def point(j, k):
                return f"{k:g} {j:g}" if vertical else f"{j:g} {k:g}"

            d = 1 if stop > start else -1
            for j in (a, b):
                path(f"M{point(j, start)}L{point(j, stop + 1.4 * d)}", 0.17)
            if abs(a - b) > 5:
                path(
                    f"M{point(a, stop)}L{point(b, stop)}",
                    0.2,
                    attrs='marker-start="url(#arrow)" marker-end="url(#arrow)"',
                )
            else:
                for j, delta in ((a, -4), (b, 4)):
                    path(
                        f"M{point(j + delta, stop)}L{point(j, stop)}",
                        0.2,
                        attrs='marker-end="url(#arrow)"',
                    )
            mid = (a + b) / 2
            if vertical and abs(a - b) < 11:
                text(stop + 2.5, mid + 1.1, value, 3, "start")
            elif not vertical and abs(a - b) < 11:
                path(f"M{a - 12:g} {stop:g}H{a:g}", 0.2)
                text(a - 7, stop - 1.3, value, 3)
            elif vertical:
                tx = stop - 1.4
                text(tx, mid, value, 3, attrs=f'transform="rotate(-90 {tx:g} {mid:g})"')
            else:
                text(mid, stop - 1.4, value)

        rect(7, 7, 406, 283, 0.52)
        path("M7 25H413M7 242H413", 0.32)
        text(14, 18, "HKSOP", 5.6, "start", accent, 700)
        text(46, 18, caption, 5.2, "start", ink, 700)
        text(210, 18, f"{w:g} × {h:g} × {t:g} mm", 4.4)
        text(406, 18, title, 4, "end", warning, 700)
        rect(x, y, width, height, 0.45)
        if not marking:
            front = 39
            rect(x, front, width, t * s, 0.4)
            for i in range(nx):
                u = x + e + i * p * s
                for offset in (-2.5 * s, 2.5 * s):
                    path(
                        f"M{u + offset:g} {front:g}v{t * s:g}", 0.13, attrs='stroke-dasharray=".65 .42"'
                    )
                path(f"M{u:g} {front - 1:g}v{t * s + 2:g}", 0.1, accent)
            dim(front, front + t * s, right, right + 13, f"{t:g}", True)
            text(x - 4, front + 1 + t * s / 2, "主视", 3, "end")
            text(x, y - 5, "俯视", 3, "start")
            # A leader points to the top-right bore without obscuring the grid.
            path(
                f"M{right - 45:g} {y - 8:g}H{right - 9:g}L{right - e:g} {y + e - 2.5 * s:g}",
                0.2,
                attrs='marker-end="url(#arrow)"',
            )
            text(right - 46, y - 9.6, f"{nx * ny} × M6-6H", 3.2, "start", ink, 600)
        else:
            text(210, 34, "面包板顶面  /  定位轮廓、光轴与预留区", 3.5)
        # Model coordinates use a lower-left origin. Mirror only the display Y axis.
        step = p * s
        for i in range(nx):
            for j in range(ny):
                cx, cy = x + e + i * step, bottom - e - j * step
                c = "#abc0c7" if marking else ink
                lines.append(
                    f'<g class="bore" data-column="{i}" data-row="{j}"><circle cx="{cx:g}" cy="{cy:g}" r="{2.5 * s:g}" fill="white" stroke="{c}" stroke-width="{min(0.18, s):g}"/>'
                )
                length = min(e * 0.8, 4.5 * s)
                path(
                    f"M{cx - length:g} {cy:g}h{length * 2:g}M{cx:g} {cy - length:g}v{length * 2:g}",
                    min(0.12, s * 0.6),
                    c,
                )
                lines.append("</g>")
        if marking:
            for route in project["paths"]:
                coords = [f"{x + u * s:g} {bottom - v * s:g}" for u, v, _ in route["points"]]
                path("M" + " L".join(coords), 0.32, warning, 'stroke-dasharray="1.25 .5"')
            for part in project["parts"]:
                u, v, _ = part["center"]
                cx, cy = x + u * s, bottom - v * s
                dx, dy = (q * s for q in part["size"][:2])
                reserve = part["type"] == "Shutter"
                color = "#9e5508" if reserve else accent
                rect(
                    cx - dx / 2,
                    cy - dy / 2,
                    dx,
                    dy,
                    0.26,
                    color,
                    'stroke-dasharray=".9 .45"' if reserve else "",
                )
                label = part["id"]
                text(
                    cx,
                    cy - dy * 0.24,
                    label,
                    min(1.75, dy * 0.19, dx * 1.52 / max(1, len(label))),
                    color=color,
                    bold=600,
                    attrs='paint-order="stroke" stroke="white" stroke-width=".32"',
                )
                ax, ay, _ = part["axis"]
                tx, ty = cx + 0.31 * dx * abs(ay), cy + 0.25 * dy
                path(
                    f"M{tx - ax * dx * 0.18:g} {ty + ay * dy * 0.15:g}l{ax * dx * 0.36:g} {-ay * dy * 0.30:g}",
                    0.2,
                    color,
                    'marker-end="url(#arrow)"',
                )
            text(x - 3, bottom + 4, "O", 3, "end", accent, 700)
            for index, (label, color, style) in enumerate(
                [
                    ("器件轮廓", accent, ""),
                    ("光闸预留", "#9e5508", 'stroke-dasharray="1 .5"'),
                    ("名义光轴", warning, 'stroke-dasharray="1.5 .6"'),
                    ("入射方向", ink, 'marker-end="url(#arrow)"'),
                ]
            ):
                left = 126 + index * 47
                path(f"M{left:g} 227h10", 0.4, color, style)
                text(left + 13, 228, label, 3.2, "start", color)
        else:
            if nx > 1:
                dim(x + e, right - e, bottom - e, bottom + 10, f"{nx - 1} × {p:g} = {w - p:g}")
            if ny > 1:
                dim(y + e, bottom - e, x + e, x - 11, f"{ny - 1} × {p:g} = {h - p:g}", True)
            dim(x, x + e, bottom - e, bottom + 10, f"{p / 2:g}")
            dim(y, y + e, right - e, right + 12, f"{p / 2:g}", True)
        dim(x, right, bottom, bottom + 21, f"{w:g}")
        dim(y, bottom, x, x - 25, f"{h:g}", True)
        # Fixed lower-right title block. The side view of the cone is left of its end view.
        path(
            "M221 242V290M221 254H413M221 266H413M221 278H413M313 242V278M369 242V278M275 278V290M325 278V290M369 278V290",
            0.25,
        )
        for tx, ty, label in [
            (225, 250, number + "  /  R0"),
            (317, 250, caption),
            (373, 250, "数量  1"),
            (225, 262, "材料  待选定"),
            (317, 262, "表面处理  待选定"),
            (373, 262, "单位  mm"),
            (225, 274, "未注公差  GB/T 1804-m"),
            (317, 274, "粗糙度  Ra 3.2"),
            (373, 274, "内螺纹  6H"),
            (249, 285.5, "第一角法"),
            (279, 285.5, "比例  " + scale),
            (329, 285.5, "页码  1 / 1"),
            (373, 285.5, "未放行加工"),
        ]:
            text(tx, ty, label, 3.35, "start", warning if tx == 373 and ty > 280 else ink)
        path("M226 282L234 280.5V287.5L226 286Z", 0.35)
        for radius in (1.8, 3.5):
            lines.append(
                f'<circle cx="241" cy="284" r="{radius}" fill="none" stroke="{ink}" stroke-width=".3"/>'
            )
        path("M225 284H246M241 279V289", 0.15, attrs='stroke-dasharray="2 .4 .4 .4"')
        text(14, 252, "定位说明" if marking else "技术要求", 3.9, "start", ink, 700)
        if marking:
            notes = [
                "以左下角 O 为基准，长边水平，短边竖直。",
                "按各器件安装孔中心对位，预留区内不得布置其他器件。",
                "仅用于核对布局，禁止直接镭雕。",
            ]
        else:
            notes = [
                f"阵列共 {nx} 列 × {ny} 行，四边孔心距边均为 {p / 2:g} mm。",
                f"M6-6H 螺纹贯穿板厚 {t:g} mm，底孔 Ø5。",
                "去毛刺，保持安装面平整。",
            ]
        for i, note in enumerate(notes, 1):
            text(14, 254 + 9 * i, f"{i}   {note}", 3.35, "start")
        lines.append("</g></svg>")
        (out / (stem + ".svg")).write_text("\n".join(lines), encoding="utf-8")
