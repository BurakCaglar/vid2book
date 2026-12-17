"""Architecture diagrams: labelled layers (bands) of boxes with arrows between them.

Layout works in (along, cross) coordinates like ``layout.py``: ``along`` runs across the
layers (y for ``down``, x for ``right``), ``cross`` runs inside a layer. A layer holding
many boxes wraps onto several rows (``down`` only); every row is a *level*. Arrows leave
and enter boxes through the faces towards the neighbouring level and bend inside the run
zone below the box row. Arrows that skip a level go around the bands on a side lane.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from html import escape
from itertools import pairwise
from typing import TYPE_CHECKING

from vid2book.document.diagrams import layout
from vid2book.document.diagrams.svg import (
    _EDGE_FONT,
    _LINE,
    Point,
    _Canvas,
    _f,
    _measure,
    _node_group,
)
from vid2book.document.diagrams.text import short, text_width

if TYPE_CHECKING:
    from vid2book.document.blocks.diagram import DiagramSpec

_MAX_ROW = 4
_MAX_ROW_WIDTH = 560.0
_PAD = 24.0
_STRIP = 28.0
_BAND_GAP = 14.0
_ROW_GAP = 12.0
_SLOT = 14.0
_LANE0 = 18.0
_LANE_STEP = 12.0
_PAIR_GAP = 28.0
_LABEL_FONT = 11.0
_BAND = 'fill="currentColor" fill-opacity="0.035" stroke="currentColor" stroke-opacity="0.3"'


def _chip_w(label: str) -> float:
    return text_width(short(label, 26), _EDGE_FONT) + 8


@dataclass
class _Level:
    band: int
    members: list[int]
    gaps: list[float] = field(default_factory=list)
    extent: float = 0.0
    cross: float = 0.0
    a0: float = 0.0
    a1: float = 0.0
    zone: float = 0.0


@dataclass
class _Plan:
    kind: str  # side | arc | adj | skip
    s: int
    t: int
    label: str
    u: int = 0  # box at the lower level (or the source for arcs)
    d: int = 0
    g1: int = 0
    s1: int = 0
    g2: int = 0
    s2: int = 0
    side: int = 1
    lane: float = 0.0
    ports: list[float] = field(default_factory=lambda: [0.0, 0.0])


def _order(
    n: int, group_of: list[int], bands: int, edges: list[tuple[int, int, str]]
) -> list[list[int]]:
    order: list[list[int]] = [[] for _ in range(bands)]
    for i in range(n):
        order[group_of[i]].append(i)
    nb: list[list[int]] = [[] for _ in range(n)]
    for s, t, _ in edges:
        if group_of[s] != group_of[t]:
            nb[s].append(t)
            nb[t].append(s)
    pos = [0.0] * n

    def refresh(lst: list[int]) -> None:
        for k, i in enumerate(lst):
            pos[i] = (k + 0.5) / len(lst)

    for lst in order:
        refresh(lst)
    for sweep in range(4):
        seq = range(bands) if sweep % 2 == 0 else range(bands - 1, -1, -1)
        for b in seq:
            lst = order[b]
            if len(lst) < 2:
                continue

            def bary(i: int) -> float:
                ns = [pos[j] for j in nb[i]]
                return sum(ns) / len(ns) if ns else pos[i]

            lst.sort(key=bary)
            refresh(lst)
    return order


def _rows(members: list[int], widths: list[float], down: bool) -> list[list[int]]:
    if not down or len(members) <= 1:
        return [members]
    rows, cur, w = 1, 0, 0.0
    for i in members:
        if cur and (cur >= _MAX_ROW or w + _PAIR_GAP + widths[i] > _MAX_ROW_WIDTH):
            rows, cur, w = rows + 1, 0, 0.0
        w += widths[i] + (_PAIR_GAP if cur else 0)
        cur += 1
    per = math.ceil(len(members) / rows)
    return [members[k : k + per] for k in range(0, len(members), per)]


def architecture(spec: DiagramSpec, cv: _Canvas, eid: str) -> None:
    down = spec.direction == "down"
    nodes = spec.nodes
    n = len(nodes)
    index = {nd.id: i for i, nd in enumerate(nodes)}
    labels = [g.label for g in spec.groups] or [""]
    gids = [g.id for g in spec.groups] or [""]
    gindex = {g: k for k, g in enumerate(gids)}
    group_of = [gindex.get(nd.group, 0) for nd in nodes]
    ms = [_measure(nd, 18) for nd in nodes]
    asz = [m.h if down else m.w for m in ms]
    csz = [m.w if down else m.h for m in ms]
    edges = [
        (index[e.source], index[e.target], e.label)
        for e in spec.edges
        if e.source in index and e.target in index and e.source != e.target
    ]
    pair_label: dict[tuple[int, int], float] = {}
    for s, t, label in edges:
        if label.strip():
            key = (min(s, t), max(s, t))
            pair_label[key] = max(pair_label.get(key, 0.0), _chip_w(label))

    # --- levels -----------------------------------------------------------------------
    order = _order(n, group_of, len(labels), edges)
    levels: list[_Level] = []
    bands: list[int] = []  # band index per drawn band -> group index
    for b, members in enumerate(order):
        if not members:
            continue
        bands.append(b)
        for row in _rows(members, csz, down):
            lv = _Level(len(bands) - 1, row)
            for left, right in pairwise(row):
                w = pair_label.get((min(left, right), max(left, right)), 0.0)
                need = (w + 14) if down else (34.0 if w else 0.0)
                lv.gaps.append(max(_PAIR_GAP, need))
            lv.cross = sum(csz[i] for i in row) + sum(lv.gaps)
            lv.extent = max(asz[i] for i in row)
            levels.append(lv)
    lvl = [0] * n
    posn = [0] * n
    for li, lv in enumerate(levels):
        for k, i in enumerate(lv.members):
            lvl[i], posn[i] = li, k
    pad_c = _PAD if down else 14.0
    cs = 0.0 if down else _STRIP
    label_w = [text_width(labels[b], _LABEL_FONT) for b in bands]
    width = max([lv.cross + 2 * pad_c + cs for lv in levels] + [w + 24 for w in label_w])
    if not down:
        for lv in levels:
            lv.extent = max(lv.extent, label_w[lv.band] + 16)

    # --- plans and gap slots ----------------------------------------------------------
    counts = [0] * len(levels)
    gap_label = [0.0] * len(levels)

    def take(g: int, label: str) -> int:
        slot = counts[g]
        counts[g] += 1
        if label.strip():
            gap_label[g] = max(gap_label[g], _chip_w(label))
        return slot

    plans: list[_Plan] = []
    for s, t, label in edges:
        ls, lt = lvl[s], lvl[t]
        if ls == lt:
            kind = "side" if abs(posn[s] - posn[t]) == 1 else "arc"
            plans.append(_Plan(kind, s, t, label, u=s, d=t, g1=ls))
            continue
        u, d = (s, t) if ls < lt else (t, s)
        lo, hi = lvl[u], lvl[d]
        kind = "adj" if hi - lo == 1 else "skip"
        plans.append(_Plan(kind, s, t, label, u=u, d=d, g1=lo, g2=hi - 1))
    # Skip edges leave on the slot nearest the boxes and arrive on the one nearest the
    # target, so their runs do not cut across the short arrows of the same gap.
    lanes = 0
    for p in plans:
        if p.kind == "skip":
            p.s1 = take(p.g1, "")
            p.side = 1 if lanes % 2 == 0 else -1
            lanes += 1
    for p in plans:
        if p.kind in ("arc", "adj"):
            p.s1 = take(p.g1, p.label)
    for p in plans:
        if p.kind == "skip":
            p.s2 = take(p.g2, "")

    # --- along positions --------------------------------------------------------------
    cursor = 0.0
    band_a: dict[int, list[float]] = {}
    for li, lv in enumerate(levels):
        if li == 0 or levels[li - 1].band != lv.band:
            cursor += _STRIP if down else 14.0
            band_a[lv.band] = [cursor - (_STRIP if down else 14.0), 0.0]
        lv.a0, lv.a1 = cursor, cursor + lv.extent
        last = li == len(levels) - 1 or levels[li + 1].band != lv.band
        k = counts[li]
        if down:
            lv.zone = _SLOT * (k + 1) + 4
            if last:
                band_a[lv.band][1] = lv.a1 + lv.zone
                cursor = lv.a1 + lv.zone + _BAND_GAP
            else:
                cursor = lv.a1 + lv.zone + _ROW_GAP
        else:
            lv.zone = max(42.0, _SLOT * (k + 1) + 28, gap_label[li] + 28)
            band_a[lv.band][1] = lv.a1 + 14
            cursor = lv.a1 + lv.zone - 14

    ac = [0.0] * n
    cc = [0.0] * n
    for lv in levels:
        x = -lv.cross / 2 + cs / 2
        for k, i in enumerate(lv.members):
            ac[i] = (lv.a0 + lv.a1) / 2
            cc[i] = x + csz[i] / 2
            x += csz[i] + (lv.gaps[k] if k < len(lv.gaps) else 0.0)

    def zpos(g: int, slot: int) -> float:
        return levels[g].a1 + (slot + 1) * levels[g].zone / (counts[g] + 1)

    # --- ports ------------------------------------------------------------------------
    faces: dict[tuple[int, str], list[tuple[float, int, int]]] = {}
    for pi, p in enumerate(plans):
        if p.kind == "adj":
            faces.setdefault((p.u, "hi"), []).append((cc[p.d], pi, 0))
            faces.setdefault((p.d, "lo"), []).append((cc[p.u], pi, 1))
        elif p.kind == "skip":
            faces.setdefault((p.u, "hi"), []).append((p.side * 1e6, pi, 0))
            faces.setdefault((p.d, "lo"), []).append((p.side * 1e6, pi, 1))
        elif p.kind == "arc":
            faces.setdefault((p.s, "hi"), []).append((cc[p.t], pi, 0))
            faces.setdefault((p.t, "hi"), []).append((cc[p.s], pi, 1))
    for (box, _face), lst in faces.items():
        lst.sort()
        for j, (_, pi, end) in enumerate(lst):
            plans[pi].ports[end] = cc[box] - csz[box] / 2 + (j + 1) / (len(lst) + 1) * csz[box]
    for p in plans:
        if p.kind != "adj" or len(faces[(p.u, "hi")]) != 1 or len(faces[(p.d, "lo")]) != 1:
            continue
        lo_ = max(cc[p.u] - csz[p.u] / 2, cc[p.d] - csz[p.d] / 2) + 8
        hi_ = min(cc[p.u] + csz[p.u] / 2, cc[p.d] + csz[p.d] / 2) - 8
        if hi_ > lo_:
            p.ports = [(lo_ + hi_) / 2] * 2
    if down:  # keep arrows out of the band label
        for li, lv in enumerate(levels):
            if li and levels[li - 1].band == lv.band:
                continue
            c0 = -width / 2 + 12 - 4
            c1 = c0 + 8 + label_w[lv.band]
            for p in plans:
                if p.kind in ("adj", "skip") and levels[lvl[p.d]] is lv:
                    port = p.ports[1]
                    box = p.d
                    if c0 <= port <= c1 and c1 + 4 <= cc[box] + csz[box] / 2 - 8:
                        p.ports[1] = c1 + 4

    # --- lanes and side-by-side pairs -------------------------------------------------
    right_n = left_n = 0
    for p in plans:
        if p.kind != "skip":
            continue
        if p.side > 0:
            p.lane = width / 2 + _LANE0 + _LANE_STEP * right_n
            right_n += 1
        else:
            p.lane = -width / 2 - _LANE0 - _LANE_STEP * left_n
            left_n += 1
    pair_edges: dict[tuple[int, int], list[int]] = {}
    for pi, p in enumerate(plans):
        if p.kind == "side":
            pair_edges.setdefault((min(p.s, p.t), max(p.s, p.t)), []).append(pi)

    # --- draw -------------------------------------------------------------------------
    def xy(a: float, c: float) -> Point:
        return layout.to_xy(a, c, spec.direction)

    for bi, b in enumerate(bands):
        a0, a1 = band_a[bi]
        x0, y0 = xy(a0, -width / 2)
        x1, y1 = xy(a1, width / 2)
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        cv.box(x0, y0, x1, y1)
        if down:
            lx, ly, anchor = x0 + 12, y0 + 18, "start"
        else:
            lx, ly, anchor = (x0 + x1) / 2, y0 + 18, "middle"
        cv.add(
            f'<g class="dg-band" data-group="{escape(gids[b])}">'
            f'<rect class="dg-group" x="{_f(x0)}" y="{_f(y0)}" width="{_f(x1 - x0)}" '
            f'height="{_f(y1 - y0)}" rx="10" {_BAND}/>'
            f'<text class="dg-group-label" text-anchor="{anchor}" font-size="{_f(_LABEL_FONT)}" '
            f'font-weight="600" fill="currentColor" fill-opacity="0.75" x="{_f(lx)}" '
            f'y="{_f(ly + 4)}">{escape(labels[b])}</text></g>'
        )

    marker = f'marker-end="url(#{escape(eid)}-arrow)"'
    for pi, p in enumerate(plans):
        pts: list[tuple[float, float]]
        pref = 1
        if p.kind == "side":
            a, b = (p.s, p.t) if posn[p.s] < posn[p.t] else (p.t, p.s)
            grp = pair_edges[(min(p.s, p.t), max(p.s, p.t))]
            off = (grp.index(pi) - (len(grp) - 1) / 2) * 12
            off = max(-asz[a] / 2 + 6, min(asz[a] / 2 - 6, off))
            pts = [(ac[a] + off, cc[a] + csz[a] / 2), (ac[b] + off, cc[b] - csz[b] / 2)]
            if (a, b) != (p.s, p.t):
                pts.reverse()
            pref = 0
        elif p.kind == "arc":
            ar = zpos(p.g1, p.s1)
            pts = [
                (ac[p.s] + asz[p.s] / 2, p.ports[0]),
                (ar, p.ports[0]),
                (ar, p.ports[1]),
                (ac[p.t] + asz[p.t] / 2, p.ports[1]),
            ]
        elif p.kind == "adj":
            ar = zpos(p.g1, p.s1)
            pu, pd = p.ports
            pts = [(ac[p.u] + asz[p.u] / 2, pu), (ar, pu), (ar, pd), (ac[p.d] - asz[p.d] / 2, pd)]
            if abs(pu - pd) < 0.5:
                pts = [pts[0], pts[3]]
            if p.s != p.u:
                pts.reverse()
        else:
            a1_, a2_ = zpos(p.g1, p.s1), zpos(p.g2, p.s2)
            pu, pd = p.ports
            pts = [
                (ac[p.u] + asz[p.u] / 2, pu),
                (a1_, pu),
                (a1_, p.lane),
                (a2_, p.lane),
                (a2_, pd),
                (ac[p.d] - asz[p.d] / 2, pd),
            ]
            if p.s != p.u:
                pts.reverse()
            pref = 2
        xys = [xy(a, c) for a, c in pts]
        for x, y in xys:
            cv.pt(x, y)
        path = "M" + " L".join(f"{_f(x)},{_f(y)}" for x, y in xys)
        cv.add(f'<path class="dg-edge" d="{path}" {_LINE} {marker}/>')
        if p.label.strip():
            segs = list(pairwise(xys))
            length = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in segs]
            k = pref if pref < len(segs) and length[pref] >= 30 else length.index(max(length))
            (ax, ay), (bx, by) = segs[k]
            mx, my = (ax + bx) / 2, (ay + by) / 2
            anchor, dx = "middle", 0.0
            if p.kind == "skip" and down:
                anchor, dx = ("start", 6.0) if p.side > 0 else ("end", -6.0)
            cv.add(_chip(cv, p.label, mx + dx, my, anchor))

    for i, node in enumerate(nodes):
        x, y = xy(ac[i], cc[i])
        cv.box(x - ms[i].w / 2, y - ms[i].h / 2, x + ms[i].w / 2, y + ms[i].h / 2)
        cv.add(_node_group(node, ms[i], "architecture", x, y, ms[i].w, ms[i].h))


def _chip(cv: _Canvas, text: str, x: float, y: float, anchor: str) -> str:
    label = short(text, 26)
    w = text_width(label, _EDGE_FONT) + 8
    x0 = {"middle": x - w / 2, "start": x - 4, "end": x - w + 4}[anchor]
    cv.box(x0, y - 9, x0 + w, y + 9)
    return (
        f'<rect class="dg-edge-label-bg" x="{_f(x0)}" y="{_f(y - 9)}" width="{_f(w)}" '
        f'height="18" rx="3" fill="Canvas" fill-opacity="0.85"/>'
        f'<text class="dg-edge-label" text-anchor="{anchor}" font-size="{_f(_EDGE_FONT)}" '
        f'fill="currentColor" x="{_f(x)}" y="{_f(y + 4)}">{escape(label)}</text>'
    )
