"""Aids derived from the document without a model call: the mind map of a section, the
references page and the list of corrections (spec section 3, cost class "0 tokens")."""

from __future__ import annotations

from dataclasses import dataclass

from vid2book.document.blocks import Correction, Docs, MindMap, parse_block
from vid2book.document.blocks.simple import is_web_url
from vid2book.document.book import Book, Section, SourceVideo, Term
from vid2book.document.compose import normalize_heading
from vid2book.document.format import iter_learning_blocks
from vid2book.document.render import heading_leads, section_headings

NOTE_LENGTH = 180


@dataclass(frozen=True)
class MindNode:
    label: str
    # Heading id inside the section ("" for the section itself).
    anchor: str
    children: tuple[MindNode, ...] = ()
    is_term: bool = False
    # A short note shown when the reader opens the node: the start of the subsection,
    # the term's definition, or the section summary.
    note: str = ""


def short_note(text: str, limit: int = NOTE_LENGTH) -> str:
    """The first sentences of ``text`` that fit in ``limit`` characters (at least one
    sentence, cut at a word with an ellipsis when even that is too long)."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = max(text.rfind(mark, 0, limit + 1) for mark in (". ", "? ", "! "))
    if cut > 0:
        return text[: cut + 1]
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def section_concept_map(section: Section) -> MindMap | None:
    """The section's own ``mindmap`` block, if it has a valid one."""
    for raw in iter_learning_blocks(section.body):
        if raw.kind == "mindmap":
            block, problems = parse_block(raw.kind, raw.text)
            if isinstance(block, MindMap) and not problems:
                return block
    return None


def mind_map(section: Section, glossary: tuple[Term, ...]) -> MindNode:
    """The section's mind map: its ``mindmap`` block (the concepts of the subject) when
    it has one; otherwise derived from the structure: section → its ``##`` and ``###``
    headings → the terms the section introduces, each under the heading where it first
    appears (or under the section)."""
    concepts = section_concept_map(section)
    if concepts is not None:
        # `anchor` is a heading id or, as the writing stage gives it, the heading's text.
        by_text = {
            normalize_heading(text): anchor
            for _level, text, anchor, _line in section_headings(section.body)
        }

        def convert(node_id: str) -> MindNode:
            node = next(item for item in concepts.nodes if item.id == node_id)
            kids = tuple(convert(child.id) for child in concepts.children(node_id))
            anchor = by_text.get(normalize_heading(node.anchor), node.anchor)
            return MindNode(node.label, anchor, kids, note=short_note(node.note))

        return convert(concepts.root().id)
    headings = section_headings(section.body)
    leads = heading_leads(section.body)
    terms = [term for term in glossary if term.section_id == section.id]
    home: dict[str, str] = {}
    starts = {line: anchor for _level, _text, anchor, line in headings}
    current = ""
    for number, line in enumerate(section.body.splitlines()):
        current = starts.get(number, current)
        folded = line.casefold()
        for term in terms:
            if term.rendering not in home and term.rendering.casefold() in folded:
                home[term.rendering] = current
    for term in terms:
        home.setdefault(term.rendering, "")

    def term_nodes(anchor: str) -> list[MindNode]:
        return [
            MindNode(term.rendering, anchor, is_term=True, note=short_note(term.definition))
            for term in terms
            if home[term.rendering] == anchor
        ]

    top: list[MindNode] = []
    pending: list[tuple[str, str, list[MindNode]]] = []  # (label, anchor, children) of a h2

    def note(anchor: str) -> str:
        return short_note(leads.get(anchor, ""))

    def close() -> None:
        if pending:
            label, anchor, children = pending.pop()
            kids = tuple(children + term_nodes(anchor))
            top.append(MindNode(label, anchor, kids, note=note(anchor)))

    for level, text, anchor, _line in headings:
        if level == 2:
            close()
            pending.append((text, anchor, []))
            continue
        leaf = MindNode(text, anchor, tuple(term_nodes(anchor)), note=note(anchor))
        if pending:
            pending[-1][2].append(leaf)
        else:
            top.append(leaf)
    close()
    root_note = short_note(section.summary) or note("")
    return MindNode(section.title, "", tuple(term_nodes("") + top), note=root_note)


@dataclass(frozen=True)
class VideoLinks:
    video: SourceVideo
    links: tuple[str, ...]


@dataclass(frozen=True)
class References:
    videos: tuple[SourceVideo, ...]
    # Links from the video descriptions, per video, without the repositories.
    links: tuple[VideoLinks, ...]
    repositories: tuple[str, ...]
    # Documentation the speakers name (from `docs` blocks), by section; not verified.
    documents: tuple[tuple[Section, Docs], ...] = ()

    def __bool__(self) -> bool:
        return bool(self.videos)


def references(book: Book) -> References:
    """The references page: the videos, their description links and repositories, and
    the documentation the speakers name. Only http(s) links are kept; they are shown as
    text and never followed, and the named documents' links are marked not verified."""
    repositories = tuple(
        dict.fromkeys(url for video in book.sources for url in video.repo_links if is_web_url(url))
    )
    links = []
    for video in book.sources:
        own = tuple(
            dict.fromkeys(url for url in video.links if is_web_url(url) and url not in repositories)
        )
        if own:
            links.append(VideoLinks(video, own))
    documents = []
    for section in book.sections:
        for raw in iter_learning_blocks(section.body):
            if raw.kind != "docs":
                continue
            block, problems = parse_block(raw.kind, raw.text)
            if isinstance(block, Docs) and not problems:
                documents.append((section, block))
    return References(book.sources, tuple(links), repositories, tuple(documents))


def corrections(book: Book) -> list[tuple[Section, Correction]]:
    """Every valid correction block, in reading order."""
    found = []
    for section in book.sections:
        for raw in iter_learning_blocks(section.body):
            if raw.kind != "correction":
                continue
            block, problems = parse_block(raw.kind, raw.text)
            if isinstance(block, Correction) and not problems:
                found.append((section, block))
    return found
