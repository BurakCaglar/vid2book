"""SVG drawing of diagrams: measuring, node shapes, edges and the five layouts."""

from __future__ import annotations

import math
from dataclasses import dataclass
from html import escape
from typing import TYPE_CHECKING

from vid2book.document.diagrams import layout
from vid2book.document.diagrams.text import (
    DETAIL_FONT,
    DETAIL_LH,
    FONT,
    LINE_H,
    short,
    text_width,
    wrap,
)

if TYPE_CHECKING:
    from vid2book.document.blocks.diagram import DiagramNode, DiagramSpec

Point = tuple[float, float]
_FILL = 'fill="currentColor" fill-opacity="0.06" stroke="currentColor" stroke-width="1.5"'
_LINE = 'fill="none" stroke="currentColor" stroke-width="1.5"'
_EDGE_FONT = 11.0
_EDGE_LH = 14.0


def _f(v: float) -> str:
    s = f"{v:.1f}"
    if s.endswith(".0"):
        s = s[:-2]
    return "0" if s == "-0" else s


class _Canvas:
    def __init__(self) -> None:
        self.parts: list[str] = []
        self.x0 = self.y0 = math.inf
        self.x1 = self.y1 = -math.inf

    def pt(self, x: float, y: float) -> None:
        self.x0, self.x1 = min(self.x0, x), max(self.x1, x)
        self.y0, self.y1 = min(self.y0, y), max(self.y1, y)

    def box(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.pt(x0, y0)
        self.pt(x1, y1)

    def add(self, markup: str) -> None:
        self.parts.append(markup)

    def finish(self, eid: str, title: str, css_class: str = "") -> str:
        if self.x0 == math.inf:
            self.box(0, 0, 40, 20)
        pad = 10.0
        w = math.ceil(self.x1 - self.x0 + 2 * pad)
        h = math.ceil(self.y1 - self.y0 + 2 * pad)
        dx, dy = pad - self.x0, pad - self.y0
        e = escape(eid)
        marker = (
            f'<marker id="{e}-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
            'markerHeight="8" orient="auto-start-reverse">'
            '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker>'
        )
        cls = f' class="{escape(css_class)}"' if css_class else ""
        return (
            f'<svg id="{e}"{cls} xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'width="100%" style="max-width:{w}px" role="img" aria-labelledby="{e}-title" '
            f'font-family="system-ui, sans-serif" font-size="{_f(FONT)}">'
            f'<title id="{e}-title">{escape(title)}</title><defs>{marker}</defs>'
            f'<g transform="translate({_f(dx)} {_f(dy)})">{"".join(self.parts)}</g></svg>'
        )


@dataclass
class _Measured:
    lines: list[str]
    detail: list[str]
    w: float
    h: float

    @property
    def block(self) -> float:
        return len(self.lines) * LINE_H + len(self.detail) * DETAIL_LH


def _measure(node: DiagramNode, limit: int = 22) -> _Measured:
    lines = wrap(node.label, limit, 3)
    detail = wrap(node.detail, limit + 6, 2) if node.detail.strip() else []
    tw = max([text_width(s, FONT) for s in lines] + [text_width(s, DETAIL_FONT) for s in detail])
    m = _Measured(lines, detail, 0.0, 0.0)
    w, h = tw + 24, m.block + 16
    if node.shape == "diamond":
        w, h = w * 1.5, h * 1.5
    elif node.shape == "round":
        w += 8
    m.w, m.h = max(w, 56.0), max(h, 34.0)
    return m


def _text(
    cls: str, lines: list[str], x: float, top: float, size: float, lh: float, anchor: str = "middle"
) -> str:
    extra = ' fill-opacity="0.75"' if cls == "dg-detail" else ""
    spans = "".join(
        f'<tspan x="{_f(x)}" y="{_f(top + i * lh + lh / 2 + size * 0.35)}">{escape(s)}</tspan>'
        for i, s in enumerate(lines)
    )
    return (
        f'<text class="{cls}" text-anchor="{anchor}" font-size="{_f(size)}" '
        f'fill="currentColor"{extra}>{spans}</text>'
    )


def _node_text(m: _Measured, x: float, top: float, anchor: str = "middle") -> str:
    out = _text("dg-label", m.lines, x, top, FONT, LINE_H, anchor)
    if m.detail:
        out += _text(
            "dg-detail", m.detail, x, top + len(m.lines) * LINE_H, DETAIL_FONT, DETAIL_LH, anchor
        )
    return out


def _shape(kind: str, shape: str, cx: float, cy: float, w: float, h: float) -> str:
    x0, y0 = cx - w / 2, cy - h / 2
    if shape == "diamond":
        corners = [(cx, y0), (cx + w / 2, cy), (cx, cy + h / 2), (x0, cy)]
        pts = " ".join(f"{_f(x)},{_f(y)}" for x, y in corners)
        return f'<polygon class="dg-shape" points="{pts}" {_FILL}/>'
    rx = 4.0
    if shape == "round" or (kind == "state" and shape == "box"):
        rx = min(h / 2, 18.0) if shape == "round" else 10.0
    return (
        f'<rect class="dg-shape" x="{_f(x0)}" y="{_f(y0)}" width="{_f(w)}" height="{_f(h)}" '
        f'rx="{_f(rx)}" {_FILL}/>'
    )


def _node_group(
    node: DiagramNode, m: _Measured, kind: str, cx: float, cy: float, w: float, h: float
) -> str:
    top = cy - m.block / 2
    body = _shape(kind, node.shape, cx, cy, w, h) + _node_text(m, cx, top)
    return f'<g class="dg-node" data-node="{escape(node.id)}">{body}</g>'


def _label_chip(cv: _Canvas, text: str, x: float, y: float, anchor: str, cls: str) -> str:
    label = short(text, 26)
    w = text_width(label, _EDGE_FONT) + 8
    x0 = x - w / 2 if anchor == "middle" else x - 4
    cv.box(x0, y - 9, x0 + w, y + 9)
    return (
        f'<rect class="dg-edge-label-bg" x="{_f(x0)}" y="{_f(y - 9)}" width="{_f(w)}" '
        f'height="18" rx="3" fill="Canvas" fill-opacity="0.85"/>'
        f'<text class="{cls}" text-anchor="{anchor}" font-size="{_f(_EDGE_FONT)}" '
        f'fill="currentColor" x="{_f(x)}" y="{_f(y + 4)}">'
        f"{escape(label)}</text>"
    )


def _title(spec: DiagramSpec) -> str:
    if spec.caption.strip():
        return " ".join(spec.caption.split())
    names = ", ".join(" ".join(n.label.split()) for n in spec.nodes)
    return f"{spec.type.capitalize()} diagram with {len(spec.nodes)} nodes: {names}."


# --- flow and state ------------------------------------------------------------------


def _flow(spec: DiagramSpec, cv: _Canvas, eid: str) -> None:
    nodes = spec.nodes
    index = {n.id: i for i, n in enumerate(nodes)}
    ms = [_measure(n) for n in nodes]
    edges = [
        (index[e.source], index[e.target], e.label)
        for e in spec.edges
        if e.source in index and e.target in index
    ]
    down = spec.direction == "down"
    reserve = [0.0] * len(nodes)
    for s, t, label in edges:
        if s == t:
            lw = text_width(short(label, 14), _EDGE_FONT) if label.strip() else 0.0
            reserve[s] = max(reserve[s], 2 * (34 + lw) if down else 80.0)
    centers, via = layout.layered(
        [(m.w, m.h) for m in ms], [(s, t) for s, t, _ in edges], spec.direction, reserve
    )
    for m, (cx, cy) in zip(ms, centers, strict=True):
        cv.box(cx - m.w / 2, cy - m.h / 2, cx + m.w / 2, cy + m.h / 2)

    groups: dict[frozenset[int], list[int]] = {}
    for k, (s, t, _) in enumerate(edges):
        if s != t:
            groups.setdefault(frozenset((s, t)), []).append(k)

    marker = f'marker-end="url(#{escape(eid)}-arrow)"'
    for k, (s, t, label) in enumerate(edges):
        cs, ct = centers[s], centers[t]
        if s == t:
            _self_loop(cv, nodes[s].id, ms[s], cs, label, down, marker)
            continue
        mids = via.get(k, [])
        group = groups[frozenset((s, t))]
        ctrl: Point | None = None
        if len(group) > 1 and not mids:
            a, b = (s, t) if s < t else (t, s)
            vx, vy = centers[b][0] - centers[a][0], centers[b][1] - centers[a][1]
            norm = math.hypot(vx, vy) or 1.0
            off = (group.index(k) - (len(group) - 1) / 2) * 34 or 22.0
            ctrl = (
                (cs[0] + ct[0]) / 2 - vy / norm * off,
                (cs[1] + ct[1]) / 2 + vx / norm * off,
            )
        first = ctrl or (mids[0] if mids else ct)
        last = ctrl or (mids[-1] if mids else cs)
        p0 = layout.clip(cs, (ms[s].w, ms[s].h), nodes[s].shape, first)
        p1 = layout.clip(ct, (ms[t].w, ms[t].h), nodes[t].shape, last)
        if ctrl:
            d = f"M{_f(p0[0])},{_f(p0[1])} Q{_f(ctrl[0])},{_f(ctrl[1])} {_f(p1[0])},{_f(p1[1])}"
            mid = (
                0.25 * p0[0] + 0.5 * ctrl[0] + 0.25 * p1[0],
                0.25 * p0[1] + 0.5 * ctrl[1] + 0.25 * p1[1],
            )
            cv.pt(*mid)
        else:
            pts = [p0, *mids, p1]
            d = "M" + " L".join(f"{_f(x)},{_f(y)}" for x, y in pts)
            if len(pts) % 2:
                mid = pts[len(pts) // 2]
            else:
                q0, q1 = pts[len(pts) // 2 - 1], pts[len(pts) // 2]
                mid = ((q0[0] + q1[0]) / 2, (q0[1] + q1[1]) / 2)
            for x, y in pts:
                cv.pt(x, y)
        cv.add(f'<path class="dg-edge" d="{d}" {_LINE} {marker}/>')
        if label.strip():
            cv.add(_label_chip(cv, label, mid[0], mid[1], "middle", "dg-edge-label"))

    for node, m, (cx, cy) in zip(nodes, ms, centers, strict=True):
        cv.add(_node_group(node, m, spec.type, cx, cy, m.w, m.h))


def _self_loop(
    cv: _Canvas, node_id: str, m: _Measured, c: Point, label: str, down: bool, marker: str
) -> None:
    cx, cy = c
    if down:
        xr = cx + m.w / 2
        d = (
            f"M{_f(xr)},{_f(cy - m.h / 4)} C{_f(xr + 34)},{_f(cy - m.h / 2)} "
            f"{_f(xr + 34)},{_f(cy + m.h / 2)} {_f(xr)},{_f(cy + m.h / 4)}"
        )
        cv.pt(xr + 26, cy)
        lab = (xr + 30, cy, "start") if label.strip() else None
    else:
        yt = cy - m.h / 2
        d = (
            f"M{_f(cx - m.w / 4)},{_f(yt)} C{_f(cx - m.w / 2)},{_f(yt - 34)} "
            f"{_f(cx + m.w / 2)},{_f(yt - 34)} {_f(cx + m.w / 4)},{_f(yt)}"
        )
        cv.pt(cx, yt - 26)
        lab = (cx, yt - 32, "middle") if label.strip() else None
    cv.add(f'<path class="dg-edge dg-loop" d="{d}" {_LINE} {marker}/>')
    if lab:
        cv.add(_label_chip(cv, label, lab[0], lab[1], lab[2], "dg-edge-label"))


# --- sequence --------------------------------------------------------------------------


def _edge_text(lines: list[str], x: float, first_y: float, anchor: str) -> str:
    spans = "".join(
        f'<tspan x="{_f(x)}" y="{_f(first_y + i * _EDGE_LH)}">{escape(s)}</tspan>'
        for i, s in enumerate(lines)
    )
    return (
        f'<text class="dg-edge-label" text-anchor="{anchor}" font-size="{_f(_EDGE_FONT)}" '
        f'fill="currentColor">{spans}</text>'
    )


def _sequence(spec: DiagramSpec, cv: _Canvas, eid: str) -> None:
    nodes = spec.nodes
    index = {n.id: i for i, n in enumerate(nodes)}
    ms = [_measure(n, 18) for n in nodes]
    box_h = max(m.h for m in ms)
    # Long labels wrap to two lines instead of being cut short.
    msgs = [
        (index[e.source], index[e.target], wrap(e.label, 30, 2) if e.label.strip() else [], e.reply)
        for e in spec.edges
        if e.source in index and e.target in index
    ]
    gaps = [ms[i].w / 2 + ms[i + 1].w / 2 + 16 for i in range(len(nodes) - 1)]
    tail = 0.0
    for a, b, label, _ in msgs:
        lw = max((text_width(s, _EDGE_FONT) for s in label), default=0.0) + 24
        if a == b:
            if a < len(gaps):
                gaps[a] = max(gaps[a], ms[a].w / 2 + lw + 46)
            else:
                tail = max(tail, lw + 46)
            continue
        lo, hi = min(a, b), max(a, b)
        total = sum(gaps[lo:hi])
        if total < lw:
            for k in range(lo, hi):
                gaps[k] += (lw - total) / (hi - lo)
    xs = [ms[0].w / 2]
    for g in gaps:
        xs.append(xs[-1] + g)

    y = box_h + 34
    ys: list[float] = []
    for a, b, label, _ in msgs:
        extra = _EDGE_LH * max(len(label) - 1, 0)
        if a != b:
            y += extra
        ys.append(y)
        y += 46 + extra if a == b else 38
    end = (ys[-1] + 30) if ys else box_h + 30
    for m, x in zip(ms, xs, strict=True):
        cv.add(
            f'<line class="dg-lifeline" x1="{_f(x)}" y1="{_f(box_h)}" x2="{_f(x)}" y2="{_f(end)}" '
            'stroke="currentColor" stroke-width="1" stroke-dasharray="4 4" stroke-opacity="0.5"/>'
        )
        cv.box(x - m.w / 2, 0, x + m.w / 2, end)
    cv.pt(xs[-1] + tail, 0)
    marker = f'marker-end="url(#{escape(eid)}-arrow)"'
    for (a, b, label, reply), y in zip(msgs, ys, strict=True):
        cls = "dg-message dg-reply" if reply else "dg-message"
        dash = ' stroke-dasharray="6 4"' if reply else ""
        if a == b:
            x = xs[a]
            d = (
                f"M{_f(x)},{_f(y)} C{_f(x + 42)},{_f(y - 4)} "
                f"{_f(x + 42)},{_f(y + 20)} {_f(x)},{_f(y + 16)}"
            )
            cv.add(f'<path class="{cls}" d="{d}" {_LINE}{dash} {marker}/>')
            if label:
                cv.add(_edge_text(label, x + 36, y + 12, "start"))
            continue
        cv.add(
            f'<line class="{cls}" x1="{_f(xs[a])}" y1="{_f(y)}" x2="{_f(xs[b])}" y2="{_f(y)}" '
            f"{_LINE}{dash} {marker}/>"
        )
        if label:
            top = y - 6 - _EDGE_LH * (len(label) - 1)
            cv.add(_edge_text(label, (xs[a] + xs[b]) / 2, top, "middle"))
    for node, m, x in zip(nodes, ms, xs, strict=True):
        cv.add(_node_group(node, m, "sequence", x, box_h / 2, m.w, box_h))


# --- timeline --------------------------------------------------------------------------


def _timeline(spec: DiagramSpec, cv: _Canvas) -> None:
    nodes = spec.nodes
    axis = 'class="dg-axis" stroke="currentColor" stroke-width="2" stroke-opacity="0.5"'
    if spec.direction == "down":
        ms = [_measure(n, 34) for n in nodes]
        ax, y = 6.0, 0.0
        groups: list[str] = []
        dots: list[float] = []
        for node, m in zip(nodes, ms, strict=True):
            dot_y = y + LINE_H / 2
            dots.append(dot_y)
            body = (
                f'<circle class="dg-shape" cx="{_f(ax)}" cy="{_f(dot_y)}" r="5" {_FILL}/>'
                + _node_text(m, ax + 18, y, "start")
            )
            groups.append(f'<g class="dg-node" data-node="{escape(node.id)}">{body}</g>')
            width = max(text_width(s, FONT) for s in m.lines)
            cv.box(ax - 6, y, ax + 18 + width, y + m.block)
            y += max(m.block, LINE_H) + 16
        cv.add(f'<line {axis} x1="{_f(ax)}" y1="{_f(dots[0])}" x2="{_f(ax)}" y2="{_f(dots[-1])}"/>')
        cv.parts.extend(groups)
        return
    ms = [_measure(n, 16) for n in nodes]
    xs: list[float] = []
    x = 0.0
    for m in ms:
        w = max(m.w, 64.0)
        xs.append(x + w / 2)
        x += w + 8
    cv.add(f'<line {axis} x1="{_f(xs[0])}" y1="0" x2="{_f(xs[-1])}" y2="0"/>')
    for node, m, cx in zip(nodes, ms, xs, strict=True):
        body = f'<circle class="dg-shape" cx="{_f(cx)}" cy="0" r="5" {_FILL}/>' + _node_text(
            m, cx, 14
        )
        cv.add(f'<g class="dg-node" data-node="{escape(node.id)}">{body}</g>')
        cv.box(cx - m.w / 2, -6, cx + m.w / 2, 14 + m.block)


# --- tree ------------------------------------------------------------------------------


def _tree(spec: DiagramSpec, cv: _Canvas) -> None:
    nodes = spec.nodes
    index = {n.id: i for i, n in enumerate(nodes)}
    ms = [_measure(n, 18) for n in nodes]
    parents = [index.get(n.parent, -1) for n in nodes]
    centers, clean = layout.tree([(m.w, m.h) for m in ms], parents, spec.direction)
    down = spec.direction == "down"
    for i, p in enumerate(clean):
        if p < 0:
            continue
        (px, py), (cx, cy) = centers[p], centers[i]
        if down:
            sy, ey = py + ms[p].h / 2, cy - ms[i].h / 2
            my = (sy + ey) / 2
            d = f"M{_f(px)},{_f(sy)} V{_f(my)} H{_f(cx)} V{_f(ey)}"
        else:
            sx, ex = px + ms[p].w / 2, cx - ms[i].w / 2
            mx = (sx + ex) / 2
            d = f"M{_f(sx)},{_f(py)} H{_f(mx)} V{_f(cy)} H{_f(ex)}"
        cv.add(f'<path class="dg-edge" d="{d}" {_LINE}/>')
    for node, m, (cx, cy) in zip(nodes, ms, centers, strict=True):
        cv.box(cx - m.w / 2, cy - m.h / 2, cx + m.w / 2, cy + m.h / 2)
        cv.add(_node_group(node, m, "tree", cx, cy, m.w, m.h))


def render_svg(spec: DiagramSpec, *, element_id: str, css_class: str = "") -> str:
    cv = _Canvas()
    if spec.type in ("flow", "state"):
        _flow(spec, cv, element_id)
    elif spec.type == "sequence":
        _sequence(spec, cv, element_id)
    elif spec.type == "timeline":
        _timeline(spec, cv)
    elif spec.type == "architecture":
        from vid2book.document.diagrams.architecture import architecture

        architecture(spec, cv, element_id)
    else:
        _tree(spec, cv)
    return cv.finish(element_id, _title(spec), css_class)
