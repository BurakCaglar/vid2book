"""Exporters: the portable Markdown output and the static site.

The site generator is a replaceable layer (``SiteBuilder``); the built-in one is
``document.site.InteractiveSiteBuilder`` (DECISIONS.md, D18 and D46).
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from vid2book.document.blocks.base import escape_markdown
from vid2book.document.book import Book, Section, SourceVideo
from vid2book.document.derived import MindNode, corrections, mind_map, references
from vid2book.document.format import strip_learning_blocks
from vid2book.document.frames import copy_frames, frame_images
from vid2book.document.render import (
    block_to_markdown,
    to_portable_markdown,
)
from vid2book.document.terms import concept_map_mermaid
from vid2book.i18n import load_strings
from vid2book.workspace.io import atomic_write_text

GLOSSARY_PAGE = "glossary"
CONCEPT_MAP_PAGE = "concept-map"
REFERENCES_PAGE = "references"
# Learning blocks every output shows at the end of the section, not where they stand.
# Blocks the outputs show elsewhere: the mind map at the end of the section, named
# documents on the references page.
MOVED_KINDS = frozenset({"mindmap", "docs"})
CORRECTIONS_PAGE = "corrections"


@dataclass(frozen=True)
class ConceptRow:
    """One section of the concept map, ready for a page."""

    section: Section
    builds_on: tuple[Section, ...]
    introduces: tuple[str, ...]
    needed_for: tuple[Section, ...]


def concept_rows(book: Book) -> list[ConceptRow]:
    if book.concept_map is None:
        return []
    sections = {section.id: section for section in book.sections}
    rows = []
    for node in book.concept_map.nodes:
        if node.section not in sections:
            continue
        before = dict.fromkeys(
            edge.source for edge in book.concept_map.edges if edge.target == node.section
        )
        after = dict.fromkeys(
            edge.target for edge in book.concept_map.edges if edge.source == node.section
        )
        rows.append(
            ConceptRow(
                section=sections[node.section],
                builds_on=tuple(sections[i] for i in before if i in sections),
                introduces=tuple(node.terms),
                needed_for=tuple(sections[i] for i in after if i in sections),
            )
        )
    return rows


def _reset(directory: Path) -> None:
    """Start from an empty output directory so sections removed from the outline go."""
    if directory.is_dir():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)


def _source_line(source: SourceVideo, strings: Mapping[str, str]) -> str:
    parts = [f"[{escape_markdown(source.title)}]({source.url})"]
    if source.channel:
        parts.append(escape_markdown(source.channel))
    if source.published_at:
        parts.append(strings["published"].format(date=source.published_at.isoformat()))
    return ", ".join(parts)


def _footer(book: Book, strings: Mapping[str, str]) -> str:
    generated = strings["generated"].format(
        date=book.generated_at.date().isoformat(), version=book.tool_version
    )
    return f"{generated} {strings['auto_note']}"


def _with_warning(body: str, section: Section, strings: Mapping[str, str]) -> str:
    """The body with the notice of a failed validation under its title."""
    if not section.warnings:
        return body
    notice = [
        f"> **⚠ {strings['validation_failed']}.** {strings['validation_text']}",
        ">",
    ]
    for item in section.warnings:
        parts = [f"**{escape_markdown(strings.get(f'check_{item.check}', item.check))}**"]
        if item.excerpt:
            parts.append(f"“{escape_markdown(item.excerpt)}”")
        if item.note:
            parts.append(escape_markdown(item.note))
        notice.append(f"> - {' '.join(parts)}")
    head, _, rest = body.partition("\n")
    if head.startswith("# "):
        return "\n".join([head, "", *notice, "", rest.lstrip("\n")])
    return "\n".join([*notice, "", body])


def export_markdown(book: Book, out_dir: Path) -> Path:
    """One CommonMark/GFM file per section plus ``README.md`` as the table of contents."""
    strings = load_strings(book.language)
    _reset(out_dir)
    copy_frames(book, out_dir)
    image = frame_images(book)
    by_id = {source.video_id: source for source in book.sources}
    for section in book.sections:
        # The section's mind map is placed after the body (from its block, or derived).
        text = strip_learning_blocks(section.body, MOVED_KINDS)
        body = to_portable_markdown(text, link=book.link, strings=strings, image=image)
        lines = [_with_warning(body.rstrip(), section, strings), ""]
        tree = mind_map(section, book.glossary)
        if tree.children:
            lines += [f"**{strings['mind_map']}**", "", *_mind_map_lines(tree, 0), ""]
        lines += ["---", ""]
        if section.video is not None:
            lines += [f"**{strings['source_video']}:** {_source_line(section.video, strings)}", ""]
        if section.cited:
            lines.append(f"**{strings['sources']}**")
            lines.append("")
            lines += [f"- {_source_line(by_id[video], strings)}" for video in section.cited]
            lines.append("")
        lines.append(f"*{_footer(book, strings)}*")
        atomic_write_text(out_dir / f"{section.id}.md", "\n".join(lines) + "\n")

    index = [f"# {escape_markdown(book.title)}", "", f"## {strings['contents']}", ""]
    for section in book.sections:
        index.append(f"{section.number}. [{escape_markdown(section.title)}]({section.id}.md)")
        if section.summary:
            index.append(f"   {escape_markdown(section.summary)}")
    extras = _markdown_extras(book, out_dir, strings)
    if extras:
        index += [""] + [f"- [{escape_markdown(title)}]({name}.md)" for name, title in extras]
    index += ["", f"## {strings['sources']}", ""]
    index += [f"- {_source_line(source, strings)}" for source in book.sources]
    index += ["", f"*{_footer(book, strings)}*"]
    path = out_dir / "README.md"
    atomic_write_text(path, "\n".join(index) + "\n")
    return path


def _mind_map_lines(node: MindNode, depth: int) -> list[str]:
    label = escape_markdown(node.label)
    lines = [f"{'  ' * depth}- {f'*{label}*' if node.is_term else label}"]
    for child in node.children:
        lines += _mind_map_lines(child, depth + 1)
    return lines


def _autolink(url: str) -> str | None:
    """``<url>`` for a link from source data; None when it cannot be one safely."""
    if any(char.isspace() or char in "<>" for char in url):
        return None
    return f"<{url}>"


def _markdown_extras(
    book: Book, out_dir: Path, strings: Mapping[str, str]
) -> list[tuple[str, str]]:
    """Write the glossary and concept map pages; return (file stem, title) of each."""
    footer = f"*{_footer(book, strings)}*"
    written = []
    if book.glossary:
        lines = [f"# {escape_markdown(strings['glossary'])}", ""]
        for term in book.glossary:
            head = f"**{escape_markdown(term.rendering)}**"
            if term.term.casefold() != term.rendering.casefold():
                head += f" ({escape_markdown(term.term)})"
            entry = f"{head}: {escape_markdown(term.definition)}"
            if term.section_id and term.section_title:
                where = f"[{escape_markdown(term.section_title)}]({term.section_id}.md)"
                entry += f" {strings['introduced_in'].format(section=where)}"
            lines += [entry, ""]
        lines.append(footer)
        atomic_write_text(out_dir / f"{GLOSSARY_PAGE}.md", "\n".join(lines) + "\n")
        written.append((GLOSSARY_PAGE, strings["glossary"]))
    rows = concept_rows(book)
    if rows and book.concept_map is not None:
        lines = [
            f"# {escape_markdown(strings['concept_map'])}",
            "",
            strings["concept_map_intro"],
            "",
        ]
        lines += ["```mermaid", concept_map_mermaid(book.concept_map), "```", ""]

        def links(sections: tuple[Section, ...]) -> str:
            return ", ".join(f"[{escape_markdown(s.title)}]({s.id}.md)" for s in sections)

        for row in rows:
            lines += [f"## [{escape_markdown(row.section.title)}]({row.section.id}.md)", ""]
            if row.builds_on:
                lines.append(f"- {strings['builds_on']}: {links(row.builds_on)}")
            if row.introduces:
                terms = ", ".join(escape_markdown(term) for term in row.introduces)
                lines.append(f"- {strings['introduces']}: {terms}")
            if row.needed_for:
                lines.append(f"- {strings['needed_for']}: {links(row.needed_for)}")
            lines.append("")
        lines.append(footer)
        atomic_write_text(out_dir / f"{CONCEPT_MAP_PAGE}.md", "\n".join(lines) + "\n")
        written.append((CONCEPT_MAP_PAGE, strings["concept_map"]))
    found = corrections(book)
    if found:
        lines = [
            f"# {escape_markdown(strings['corrections'])}",
            "",
            strings["corrections_intro"],
            "",
        ]
        for section, block in found:
            lines += [f"## [{escape_markdown(section.title)}]({section.id}.md)", ""]
            lines += [block_to_markdown(block, link=book.link, strings=strings).rstrip(), ""]
        lines.append(footer)
        atomic_write_text(out_dir / f"{CORRECTIONS_PAGE}.md", "\n".join(lines) + "\n")
        written.append((CORRECTIONS_PAGE, strings["corrections"]))
    refs = references(book)
    if refs:
        lines = [f"# {escape_markdown(strings['references'])}", "", f"## {strings['sources']}", ""]
        lines += [f"- {_source_line(video, strings)}" for video in refs.videos]
        if refs.links:
            lines += ["", f"## {strings['description_links']}"]
            for group in refs.links:
                urls = [link for url in group.links if (link := _autolink(url))]
                lines += ["", f"### {escape_markdown(group.video.title)}", ""]
                lines += [f"- {url}" for url in urls]
        repositories = [link for url in refs.repositories if (link := _autolink(url))]
        if repositories:
            lines += ["", f"## {strings['repositories']}", ""]
            lines += [f"- {url}" for url in repositories]
        if refs.documents:
            lines += ["", f"## {strings['named_docs']}", "", strings["named_docs_intro"]]
            for section, docs in refs.documents:
                lines += ["", f"### [{escape_markdown(section.title)}]({section.id}.md)", ""]
                lines.append(block_to_markdown(docs, link=book.link, strings=strings).rstrip())
        lines += ["", footer]
        atomic_write_text(out_dir / f"{REFERENCES_PAGE}.md", "\n".join(lines) + "\n")
        written.append((REFERENCES_PAGE, strings["references"]))
    return written


class SiteBuilder(Protocol):
    name: str

    def build(self, book: Book, out_dir: Path) -> Path:
        """Write a static site for one language and return its entry page."""
        ...
