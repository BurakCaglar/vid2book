"""The mindmap block: the concepts of a section's subject as a tree (one root).

It maps the subject, not the section's headings or the speaker's wording: each node
is a concept with a short note, and may point at the heading (``anchor``) where the
text explains it. The site draws it as the section's mind map at the end of the
section; without the block, the map is derived from the headings
(``derived.mind_map``).
"""

from __future__ import annotations

from html import escape
from typing import ClassVar

from pydantic import Field

from vid2book.document.blocks.base import (
    Block,
    HtmlContext,
    MarkdownContext,
    Part,
    escape_markdown,
    unique,
)
from vid2book.document.blocks.diagram import ID_PATTERN

MAX_MAP_NODES = 30


class MapNode(Part):
    id: str
    label: str = Field(min_length=1)
    # Plain text: a sentence or two the reader sees when opening the node.
    note: str = ""
    # The id of the parent node; empty for the root.
    parent: str = ""
    # The id of the `##`/`###` heading of this section that explains the concept.
    anchor: str = ""


class MindMap(Block):
    kind: ClassVar[str] = "mindmap"
    nodes: list[MapNode] = Field(min_length=2)

    def problems(self) -> list[str]:
        problems = super().problems()
        ids = [node.id for node in self.nodes]
        problems += [
            f"Node id `{n.id}` is not a simple name."
            for n in self.nodes
            if not ID_PATTERN.match(n.id)
        ]
        problems += [f"Node id `{i}` is used twice." for i in unique(ids)]
        if len(self.nodes) > MAX_MAP_NODES:
            problems.append(
                f"A mind map has at most {MAX_MAP_NODES} nodes; it has {len(self.nodes)}."
            )
        roots = [node for node in self.nodes if not node.parent]
        if len(roots) != 1:
            problems.append(
                f"A mind map has exactly one node without `parent`; it has {len(roots)}."
            )
        known = set(ids)
        problems += [
            f"Parent `{n.parent}` is not a node."
            for n in self.nodes
            if n.parent and n.parent not in known
        ]
        if not problems:
            parent = {node.id: node.parent for node in self.nodes}
            for node in self.nodes:
                seen, current = {node.id}, parent[node.id]
                while current:
                    if current in seen:
                        return [f"The mind map has a cycle through `{node.id}`."]
                    seen.add(current)
                    current = parent[current]
        return problems

    def root(self) -> MapNode:
        return next(node for node in self.nodes if not node.parent)

    def children(self, node_id: str) -> list[MapNode]:
        return [node for node in self.nodes if node.parent == node_id]

    def body_html(self, ctx: HtmlContext) -> str:
        def item(node: MapNode) -> str:
            note = f'<span class="mm-note">{escape(node.note)}</span>' if node.note else ""
            kids = "".join(item(child) for child in self.children(node.id))
            return f"<li>{escape(node.label)}{note}{f'<ul>{kids}</ul>' if kids else ''}</li>"

        return f'<ul class="mm-list">{item(self.root())}</ul>'

    def body_markdown(self, ctx: MarkdownContext) -> str:
        lines: list[str] = []

        def item(node: MapNode, depth: int) -> None:
            note = f": {escape_markdown(node.note)}" if node.note else ""
            lines.append(f"{'  ' * depth}- **{escape_markdown(node.label)}**{note}")
            for child in self.children(node.id):
                item(child, depth + 1)

        item(self.root(), 0)
        return "\n".join(lines)
