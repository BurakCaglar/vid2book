"""Mermaid source for the Markdown output (syntax checked against mermaid.js.org)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vid2book.document.blocks.diagram import DiagramSpec

_ENTITIES = {
    "#": "#35;",
    '"': "#quot;",
    "<": "#lt;",
    ">": "#gt;",
}
# Colons and semicolons also act as separators in sequence, state and timeline text.
_ENTITIES_TEXT = {**_ENTITIES, ":": "#58;", ";": "#59;"}


def _esc(text: str, table: dict[str, str]) -> str:
    flat = " ".join(text.split())
    out = "".join(table.get(ch, ch) for ch in flat)
    return out or "-"


def _ids(spec: DiagramSpec) -> dict[str, str]:
    """Prefixed, hyphen-free ids (``end`` and friends are reserved words in Mermaid)."""
    ids: dict[str, str] = {}
    used: set[str] = set()
    for i, node in enumerate(spec.nodes):
        name = "n_" + node.id.replace("-", "_")
        if name in used:
            name = f"{name}_{i}"
        used.add(name)
        ids[node.id] = name
    return ids


def _flow_node(ident: str, label: str, shape: str) -> str:
    text = f'"{_esc(label, _ENTITIES)}"'
    if shape == "round":
        return f"{ident}({text})"
    if shape == "diamond":
        return f"{ident}{{{text}}}"
    return f"{ident}[{text}]"


def _label(node_label: str, detail: str) -> str:
    return f"{node_label} ({detail})" if detail else node_label


def to_mermaid(spec: DiagramSpec) -> str:
    ids = _ids(spec)
    lines: list[str]
    if spec.type == "sequence":
        lines = ["sequenceDiagram"]
        for node in spec.nodes:
            lines.append(f"  participant {ids[node.id]} as {_esc(node.label, _ENTITIES_TEXT)}")
        for edge in spec.edges:
            if edge.source not in ids or edge.target not in ids:
                continue
            arrow = "-->>" if edge.reply else "->>"
            text = _esc(edge.label, _ENTITIES_TEXT) if edge.label.strip() else "…"
            lines.append(f"  {ids[edge.source]}{arrow}{ids[edge.target]}: {text}")
        return "\n".join(lines)
    if spec.type == "state":
        lines = ["stateDiagram-v2"]
        if spec.direction == "right":
            lines.append("  direction LR")
        for node in spec.nodes:
            text = _esc(_label(node.label, node.detail), _ENTITIES_TEXT)
            lines.append(f'  state "{text}" as {ids[node.id]}')
        for edge in spec.edges:
            if edge.source not in ids or edge.target not in ids:
                continue
            tail = f" : {_esc(edge.label, _ENTITIES_TEXT)}" if edge.label.strip() else ""
            lines.append(f"  {ids[edge.source]} --> {ids[edge.target]}{tail}")
        return "\n".join(lines)
    if spec.type == "timeline":
        lines = ["timeline"]
        for node in spec.nodes:
            label = _esc(node.label, _ENTITIES_TEXT)
            if node.detail.strip():
                lines.append(f"  {_esc(node.detail, _ENTITIES_TEXT)} : {label}")
            else:
                lines.append(f"  {label}")
        return "\n".join(lines)
    horizontal = spec.direction == "right"
    if spec.type == "architecture":
        return _architecture(spec, ids, horizontal)
    lines = ["flowchart LR" if horizontal else "flowchart TD"]
    for node in spec.nodes:
        label = _label(node.label, node.detail)
        lines.append("  " + _flow_node(ids[node.id], label, node.shape))
    if spec.type == "tree":
        for node in spec.nodes:
            if node.parent in ids:
                lines.append(f"  {ids[node.parent]} --> {ids[node.id]}")
        return "\n".join(lines)
    for edge in spec.edges:
        if edge.source not in ids or edge.target not in ids:
            continue
        mid = f'|"{_esc(edge.label, _ENTITIES)}"|' if edge.label.strip() else ""
        lines.append(f"  {ids[edge.source]} -->{mid} {ids[edge.target]}")
    return "\n".join(lines)


def _architecture(spec: DiagramSpec, ids: dict[str, str], horizontal: bool) -> str:
    """One ``subgraph`` per layer (``subgraph id ["title"]`` ... ``end``), then the edges."""
    lines = ["flowchart LR" if horizontal else "flowchart TB"]
    placed: set[str] = set()
    for group in spec.groups:
        members = [n for n in spec.nodes if n.group == group.id]
        if not members:
            continue
        gid = "g_" + group.id.replace("-", "_")
        lines.append(f'  subgraph {gid}["{_esc(group.label, _ENTITIES)}"]')
        for node in members:
            placed.add(node.id)
            label = _label(node.label, node.detail)
            lines.append("    " + _flow_node(ids[node.id], label, node.shape))
        lines.append("  end")
    for node in spec.nodes:
        if node.id not in placed:
            lines.append(
                "  " + _flow_node(ids[node.id], _label(node.label, node.detail), node.shape)
            )
    for edge in spec.edges:
        if edge.source not in ids or edge.target not in ids:
            continue
        mid = f'|"{_esc(edge.label, _ENTITIES)}"|' if edge.label.strip() else ""
        lines.append(f"  {ids[edge.source]} -->{mid} {ids[edge.target]}")
    return "\n".join(lines)
