"""Geometry: layered (Sugiyama-style) layout for flow/state and a tidy tree layout.

Both work in (along, cross) coordinates: ``along`` runs in the reading direction (layers),
``cross`` runs across a layer. For ``down`` along = y, cross = x; for ``right`` they swap.
"""

from __future__ import annotations

from collections import deque
from itertools import pairwise

Point = tuple[float, float]

_DUMMY_CROSS = 8.0


def to_xy(along: float, cross: float, direction: str) -> Point:
    return (cross, along) if direction == "down" else (along, cross)


def _sizes(
    sizes: list[Point], reserve: list[float], direction: str
) -> tuple[list[float], list[float]]:
    down = direction == "down"
    along = [h if down else w for w, h in sizes]
    cross = [(w if down else h) + r for (w, h), r in zip(sizes, reserve, strict=True)]
    return along, cross


def _back_edges(n: int, edges: list[tuple[int, int]]) -> set[tuple[int, int]]:
    adj: list[list[int]] = [[] for _ in range(n)]
    for s, t in edges:
        if s != t and t not in adj[s]:
            adj[s].append(t)
    state = [0] * n
    back: set[tuple[int, int]] = set()

    def visit(u: int) -> None:
        state[u] = 1
        for v in adj[u]:
            if state[v] == 1:
                back.add((u, v))
            elif state[v] == 0:
                visit(v)
        state[u] = 2

    for u in range(n):
        if state[u] == 0:
            visit(u)
    return back


def layered(
    sizes: list[Point],
    edges: list[tuple[int, int]],
    direction: str,
    reserve: list[float] | None = None,
) -> tuple[list[Point], dict[int, list[Point]]]:
    """Return node centers and, per edge index, the dummy points the edge passes through.

    Cycles are broken with a DFS (back edges are reversed for layering only), layers come
    from the longest path, order within layers from barycenter sweeps. Edges spanning
    several layers get zero-size dummy nodes so they route around real nodes.
    """
    n = len(sizes)
    down = direction == "down"
    along, cross = _sizes(sizes, reserve or [0.0] * n, direction)
    back = _back_edges(n, edges)
    dag = sorted({(t, s) if (s, t) in back else (s, t) for s, t in edges if s != t})

    indeg = [0] * n
    for _u, v in dag:
        indeg[v] += 1
    layer = [0] * n
    queue = deque(i for i in range(n) if indeg[i] == 0)
    while queue:
        u = queue.popleft()
        for a, b in dag:
            if a == u:
                layer[b] = max(layer[b], layer[u] + 1)
                indeg[b] -= 1
                if indeg[b] == 0:
                    queue.append(b)

    chains: dict[tuple[int, int], list[int]] = {}
    for u, v in dag:
        chain = [u]
        for lv in range(layer[u] + 1, layer[v]):
            along.append(0.0)
            cross.append(_DUMMY_CROSS)
            layer.append(lv)
            chain.append(len(layer) - 1)
        chain.append(v)
        chains[(u, v)] = chain
    total = len(layer)
    ups: list[list[int]] = [[] for _ in range(total)]
    downs: list[list[int]] = [[] for _ in range(total)]
    for chain in chains.values():
        for a, b in pairwise(chain):
            downs[a].append(b)
            ups[b].append(a)

    top = max(layer) if layer else 0
    rows: list[list[int]] = [[] for _ in range(top + 1)]
    for i in range(total):
        rows[layer[i]].append(i)

    def reorder(row: list[int], nbrs: list[list[int]], pos: dict[int, int]) -> list[int]:
        def key(item: tuple[int, int]) -> tuple[float, int]:
            idx, node = item
            near = [pos[m] for m in nbrs[node] if m in pos]
            return (sum(near) / len(near) if near else float(idx), idx)

        return [node for _, node in sorted(enumerate(row), key=key)]

    for sweep in range(4):
        order = range(1, top + 1) if sweep % 2 == 0 else range(top - 1, -1, -1)
        for lv in order:
            ref = rows[lv - 1] if sweep % 2 == 0 else rows[lv + 1]
            pos = {node: i for i, node in enumerate(ref)}
            rows[lv] = reorder(rows[lv], ups if sweep % 2 == 0 else downs, pos)

    gap_layer = 48.0 if down else 74.0

    def sep(a: int, b: int) -> float:
        return 12.0 if (a >= n or b >= n) else 26.0

    along_c = [0.0] * total
    cursor = 0.0
    for lv, row in enumerate(rows):
        thick = max((along[i] for i in row), default=0.0)
        mid = cursor + thick / 2
        for i in row:
            along_c[i] = mid
        cursor += thick + (gap_layer if lv < top else 0.0)

    cross_c = [0.0] * total
    widths = [sum(cross[i] for i in row) + sum(sep(a, b) for a, b in pairwise(row)) for row in rows]
    widest = max(widths, default=0.0)
    for row, width in zip(rows, widths, strict=True):
        x = (widest - width) / 2
        for k, i in enumerate(row):
            if k:
                x += sep(row[k - 1], i)
            cross_c[i] = x + cross[i] / 2
            x += cross[i]
    for _ in range(4):
        for row in rows:
            want: list[float] = []
            for i in row:
                near = [cross_c[m] for m in ups[i] + downs[i]]
                want.append(sum(near) / len(near) if near else cross_c[i])
            placed: list[float] = []
            for k, i in enumerate(row):
                lo = (
                    placed[-1] + cross[row[k - 1]] / 2 + sep(row[k - 1], i) + cross[i] / 2
                    if k
                    else -1e9
                )
                placed.append(max(want[k], lo))
            if row:
                shift = sum(w - p for w, p in zip(want, placed, strict=True)) / len(row)
                for i, p in zip(row, placed, strict=True):
                    cross_c[i] = p + shift

    centers = [to_xy(along_c[i], cross_c[i], direction) for i in range(n)]
    via: dict[int, list[Point]] = {}
    for k, (s, t) in enumerate(edges):
        if s == t:
            continue
        rev = (s, t) in back
        chain = chains[(t, s) if rev else (s, t)]
        mids = [to_xy(along_c[i], cross_c[i], direction) for i in chain[1:-1]]
        via[k] = mids[::-1] if rev else mids
    return centers, via


def tree(sizes: list[Point], parents: list[int], direction: str) -> tuple[list[Point], list[int]]:
    """Tidy tree: leaves side by side, parents centered over their children.

    Returns centers and sanitized parents (-1 for roots; unknown parents and cycles are
    turned into extra roots, so any input draws).
    """
    n = len(sizes)
    down = direction == "down"
    along, cross = _sizes(sizes, [0.0] * n, direction)
    children: list[list[int]] = [[] for _ in range(n)]
    roots = [i for i in range(n) if not 0 <= parents[i] < n or parents[i] == i]
    for i in range(n):
        if i not in roots:
            children[parents[i]].append(i)
    order: list[int] = []
    seen: set[int] = set()

    def walk(i: int) -> None:
        if i in seen:
            return
        seen.add(i)
        order.append(i)
        for c in children[i]:
            walk(c)

    for r in roots:
        walk(r)
    for i in range(n):  # leftovers of a parent cycle become roots
        if i not in seen:
            roots.append(i)
            walk(i)
    clean = [-1] * n
    for i in range(n):
        for c in children[i]:
            if c in seen:
                clean[c] = i
    # a cycle member that was walked as a root has no parent; others keep theirs
    for r in roots:
        clean[r] = -1

    cgap = 20.0 if down else 14.0
    ext = [0.0] * n
    depth = [0] * n
    for i in reversed(order):
        kids = [c for c in children[i] if clean[c] == i]
        span = sum(ext[c] for c in kids) + cgap * max(len(kids) - 1, 0)
        ext[i] = max(cross[i], span)
    for i in order:
        depth[i] = 0 if clean[i] < 0 else depth[clean[i]] + 1
    levels = max(depth, default=0) + 1
    thick = [0.0] * levels
    for i in range(n):
        thick[depth[i]] = max(thick[depth[i]], along[i])
    gap_layer = 40.0 if down else 56.0
    start = [0.0] * levels
    for lv in range(1, levels):
        start[lv] = start[lv - 1] + thick[lv - 1] + gap_layer

    cross_c = [0.0] * n
    offset = 0.0

    def place(i: int, c0: float) -> None:
        cross_c[i] = c0 + ext[i] / 2
        kids = [c for c in children[i] if clean[c] == i]
        span = sum(ext[c] for c in kids) + cgap * max(len(kids) - 1, 0)
        x = c0 + (ext[i] - span) / 2
        for c in kids:
            place(c, x)
            x += ext[c] + cgap

    for r in roots:
        place(r, offset)
        offset += ext[r] + 28.0
    centers = [
        to_xy(start[depth[i]] + thick[depth[i]] / 2, cross_c[i], direction) for i in range(n)
    ]
    return centers, clean


def clip(center: Point, size: Point, shape: str, toward: Point) -> Point:
    """Where the ray from the node center toward ``toward`` leaves the node outline."""
    dx, dy = toward[0] - center[0], toward[1] - center[1]
    if dx == 0 and dy == 0:
        return center
    hw, hh = size[0] / 2, size[1] / 2
    if shape == "diamond":
        t = 1 / (abs(dx) / hw + abs(dy) / hh)
    else:
        t = min(hw / abs(dx) if dx else 1e9, hh / abs(dy) if dy else 1e9)
    return center[0] + dx * t, center[1] + dy * t
