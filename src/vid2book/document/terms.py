"""Glossary terms in text and the concept map, shared by the pipeline and exporters.

The concept map is derived from the outline and the glossary without a model call:
its nodes are the sections with the terms they introduce, its edges are the
prerequisites and "a term introduced in A is used in B".
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from functools import cache

from vid2book.schemas import (
    ConceptEdge,
    ConceptMap,
    ConceptNode,
    Glossary,
    GlossaryEntry,
    KnowledgeUnit,
    Outline,
    OutlineSection,
)


def term_key(term: str) -> str:
    return " ".join(term.casefold().split())


@cache
def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.IGNORECASE)


def mentions(text: str, entry: GlossaryEntry) -> bool:
    """Whether ``text`` uses the term, in its original form or its rendering."""
    return any(
        _term_pattern(form).search(text) for form in {entry.term, entry.rendering} if form.strip()
    )


def introduced_in(
    entry: GlossaryEntry, outline: Outline, units: dict[str, KnowledgeUnit]
) -> OutlineSection | None:
    """The first section that holds one of the term's units, else the first whose units
    use the term."""
    own = set(entry.units)
    for section in outline.sections:
        if own & set(section.unit_ids()):
            return section
    for section in outline.sections:
        if any(u in units and mentions(units[u].content, entry) for u in section.unit_ids()):
            return section
    return None


def build_concept_map(
    outline: Outline, glossary: Glossary | None, units: dict[str, KnowledgeUnit]
) -> ConceptMap:
    entries = glossary.entries if glossary is not None else []
    homes = {term_key(entry.term): introduced_in(entry, outline, units) for entry in entries}
    nodes = []
    for section in outline.sections:
        terms = [
            entry.rendering
            for entry in entries
            if (home := homes[term_key(entry.term)]) is not None and home.id == section.id
        ]
        nodes.append(ConceptNode(section=section.id, title=section.title, terms=terms))
    edges = [
        ConceptEdge(source=item, target=section.id, kind="prerequisite")
        for section in outline.sections
        for item in section.prerequisites
    ]
    order = {section.id: index for index, section in enumerate(outline.sections)}
    for section in outline.sections:
        texts = [units[u].content for u in section.unit_ids() if u in units]
        used: dict[str, list[str]] = {}
        for entry in entries:
            home = homes[term_key(entry.term)]
            if home is None or home.id == section.id or order[home.id] > order[section.id]:
                continue
            if any(mentions(text, entry) for text in texts):
                used.setdefault(home.id, []).append(entry.rendering)
        edges += [
            ConceptEdge(source=source, target=section.id, kind="uses", terms=terms)
            for source, terms in sorted(used.items(), key=lambda item: order[item[0]])
        ]
    return ConceptMap(
        language=outline.language, nodes=nodes, edges=edges, generated_at=datetime.now(tz=UTC)
    )


def _mermaid_label(text: str) -> str:
    # Mermaid labels are quoted; quotes and angle brackets become entity codes.
    return (
        text.replace("&", "#amp;")
        .replace('"', "#quot;")
        .replace("<", "#lt;")
        .replace(">", "#gt;")
        .replace("\n", " ")
    )


def concept_map_mermaid(concept_map: ConceptMap) -> str:
    """The concept map as Mermaid flowchart source (rendered by GitHub, Obsidian, ...)."""
    names = {node.section: f"s{index}" for index, node in enumerate(concept_map.nodes, 1)}
    lines = ["flowchart TD"]
    for node in concept_map.nodes:
        lines.append(f'  {names[node.section]}["{_mermaid_label(node.title)}"]')
    seen: set[tuple[str, str]] = set()
    for edge in concept_map.edges:
        if edge.source not in names or edge.target not in names:
            continue
        pair = (edge.source, edge.target)
        if pair in seen:
            continue
        seen.add(pair)
        arrow = "-->" if edge.kind == "prerequisite" else "-.->"
        lines.append(f"  {names[edge.source]} {arrow} {names[edge.target]}")
    return "\n".join(lines)
