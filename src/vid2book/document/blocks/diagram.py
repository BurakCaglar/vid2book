"""The diagram block: a small structured diagram drawn as SVG (DECISIONS.md, D42).

Types: ``flow`` and ``state`` (nodes and directed edges), ``sequence``
(participants are nodes, messages are edges in time order), ``timeline`` (nodes in
order), ``tree`` (nodes with ``parent``) and ``architecture`` (boxes stacked in
labelled layers, e.g. API → services → data, with arrows between them). Labels are
plain text, not Markdown. The site and PDF
draw the SVG; the Markdown output carries Mermaid source.
"""

from __future__ import annotations

import re
from html import escape
from typing import ClassVar, Literal

from pydantic import Field

from vid2book.document.blocks.base import (
    Block,
    HtmlContext,
    MarkdownContext,
    Part,
    escape_markdown,
    unique,
)
from vid2book.document.diagrams import render_svg, to_mermaid

MAX_NODES = 12
MAX_MESSAGES = 16
MAX_GROUPS = 6
ID_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")

DiagramType = Literal["flow", "sequence", "state", "timeline", "tree", "architecture"]


class DiagramNode(Part):
    id: str
    label: str = Field(min_length=1)
    # A second, smaller line (a timeline date, a state's note).
    detail: str = ""
    shape: Literal["box", "round", "diamond"] = "box"
    # Tree diagrams only: the id of the parent node; empty for the root.
    parent: str = ""
    # Architecture diagrams only: the id of the layer the box sits in.
    group: str = ""


class DiagramGroup(Part):
    """A layer of an architecture diagram (drawn as a labelled band)."""

    id: str
    label: str = Field(min_length=1)


class DiagramEdge(Part):
    source: str = Field(alias="from")
    target: str = Field(alias="to")
    label: str = ""
    # Sequence diagrams only: drawn as a dashed return message.
    reply: bool = False


class DiagramSpec(Part):
    """The drawing itself; also embedded in step-through blocks."""

    type: DiagramType
    direction: Literal["down", "right"] = "down"
    nodes: list[DiagramNode] = Field(min_length=1)
    edges: list[DiagramEdge] = Field(default_factory=list)
    # Architecture diagrams only: the layers, top to bottom (or left to right).
    groups: list[DiagramGroup] = Field(default_factory=list)
    # What the diagram shows, for screen readers and as the figure caption.
    caption: str = ""

    def spec_problems(self) -> list[str]:
        problems = [
            f"Node id `{n.id}` is not a simple name."
            for n in self.nodes
            if not ID_PATTERN.match(n.id)
        ]
        ids = [node.id for node in self.nodes]
        problems += [f"Node id `{i}` is used twice." for i in unique(ids)]
        known = set(ids)
        if len(self.nodes) > MAX_NODES:
            problems.append(
                f"A diagram has at most {MAX_NODES} nodes; split this one ({len(self.nodes)})."
            )
        for edge in self.edges:
            for end in (edge.source, edge.target):
                if end not in known:
                    problems.append(f"Edge end `{end}` is not a node.")
        if self.type != "tree" and any(node.parent for node in self.nodes):
            problems.append("Only tree diagrams use `parent`.")
        if self.type in ("tree", "timeline") and self.edges:
            problems.append(f"A {self.type} diagram has no `edges`.")
        if self.type == "sequence":
            if not self.edges:
                problems.append("A sequence diagram needs messages in `edges`.")
            if len(self.edges) > MAX_MESSAGES:
                problems.append(f"A sequence diagram has at most {MAX_MESSAGES} messages.")
        elif any(edge.reply for edge in self.edges):
            problems.append("Only sequence diagrams use `reply`.")
        if self.type == "tree":
            problems += _tree_problems(self.nodes, known)
        problems += self._group_problems()
        return problems

    def _group_problems(self) -> list[str]:
        if self.type != "architecture":
            if self.groups or any(node.group for node in self.nodes):
                return ["Only architecture diagrams use `groups` and `group`."]
            return []
        if not self.groups:
            return ["An architecture diagram needs `groups` (its layers)."]
        problems = [f"Group id `{g}` is used twice." for g in unique([g.id for g in self.groups])]
        if len(self.groups) > MAX_GROUPS:
            problems.append(f"An architecture diagram has at most {MAX_GROUPS} groups.")
        names = {group.id for group in self.groups}
        problems += [
            f"Node `{node.id}` needs a `group` of the diagram."
            for node in self.nodes
            if node.group not in names
        ]
        return problems


def _tree_problems(nodes: list[DiagramNode], known: set[str]) -> list[str]:
    roots = [node.id for node in nodes if not node.parent]
    if len(roots) != 1:
        return [f"A tree has exactly one node without `parent`; it has {len(roots)}."]
    problems = [
        f"Parent `{n.parent}` is not a node." for n in nodes if n.parent and n.parent not in known
    ]
    if problems:
        return problems
    parent = {node.id: node.parent for node in nodes}
    for node in nodes:
        seen = {node.id}
        current = parent[node.id]
        while current:
            if current in seen:
                return [f"The tree has a cycle through `{node.id}`."]
            seen.add(current)
            current = parent[current]
    return []


def figure_html(spec: DiagramSpec, ctx: HtmlContext) -> str:
    eid = f"{ctx.element_id}-svg"
    if spec.direction == "right" and spec.type != "sequence":
        # A wide layout shrinks to unreadable on a phone; the site switches to a
        # top-down drawing of the same diagram on narrow screens (CSS).
        down = spec.model_copy(update={"direction": "down"})
        svg = render_svg(spec, element_id=eid, css_class="dg-wide") + render_svg(
            down, element_id=f"{eid}-down", css_class="dg-narrow"
        )
    else:
        svg = render_svg(spec, element_id=eid)
    caption = f"<figcaption>{escape(spec.caption)}</figcaption>" if spec.caption else ""
    return f'<figure class="lb-diagram" data-type="{spec.type}">{svg}{caption}</figure>'


def mermaid_markdown(spec: DiagramSpec, ctx: MarkdownContext) -> str:
    lines = ["```mermaid", to_mermaid(spec), "```"]
    if spec.caption:
        lines += ["", f"*{escape_markdown(spec.caption)}*"]
    return "\n".join(lines)


class Diagram(Block, DiagramSpec):
    kind: ClassVar[str] = "diagram"

    def variant(self) -> str:
        return self.type

    def problems(self) -> list[str]:
        return super().problems() + self.spec_problems()

    def body_html(self, ctx: HtmlContext) -> str:
        return figure_html(self, ctx)

    def body_markdown(self, ctx: MarkdownContext) -> str:
        return mermaid_markdown(self, ctx)
