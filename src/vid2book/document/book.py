"""The document tree every exporter starts from: a book, its sections, its sources.

A section is its metadata plus its body in the intermediate format; the book also
carries the glossary and the concept map of the series. The exporters share one parser
and one syntax definition (``document.format``), so the content is the same in every
output format.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from vid2book import __version__
from vid2book.document.format import TimestampRef, inspect_section, split_front_matter
from vid2book.document.terms import introduced_in
from vid2book.errors import WorkspaceError
from vid2book.schemas import ConceptMap
from vid2book.sources import SourceRegistry
from vid2book.workspace import Project


@dataclass(frozen=True)
class SourceVideo:
    video_id: str
    title: str
    url: str
    channel: str | None = None
    published_at: date | None = None
    # From the description: links, and the code repositories among them.
    links: tuple[str, ...] = ()
    repo_links: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValidationNote:
    """A problem the validation stage could not fix (shown with the section)."""

    check: str
    excerpt: str = ""
    # The model's explanation, in the document language; empty for other checks.
    note: str = ""


def validation_notes(meta: dict[str, Any]) -> tuple[ValidationNote, ...]:
    """The unfixed problems recorded in a section's front matter, if it failed."""
    data = meta.get("validation")
    if not isinstance(data, dict) or data.get("status") != "failed":
        return ()
    notes = []
    for item in data.get("problems") or []:
        if isinstance(item, dict) and isinstance(item.get("check"), str):
            notes.append(
                ValidationNote(
                    check=item["check"],
                    excerpt=str(item.get("excerpt") or ""),
                    note=str(item.get("note") or ""),
                )
            )
    # A failed section always gets its warning, even with an unreadable problem list.
    return tuple(notes) or (ValidationNote(check="format"),)


@dataclass(frozen=True)
class Section:
    id: str
    number: int
    title: str
    summary: str
    body: str
    # Videos the section cites, in the order of the book's source list.
    cited: tuple[str, ...] = ()
    # In `per-video` mode: the video the section is the page of.
    video: SourceVideo | None = None
    # Problems validation could not fix; the section is shown with a warning.
    warnings: tuple[ValidationNote, ...] = ()


@dataclass(frozen=True)
class Term:
    rendering: str
    term: str
    definition: str
    # The section that introduces the term, if any.
    section_id: str | None = None
    section_title: str | None = None


@dataclass(frozen=True)
class Book:
    title: str
    language: str
    sections: tuple[Section, ...]
    sources: tuple[SourceVideo, ...]
    generated_at: datetime
    tool_version: str
    # Turns a timestamp reference into a link that opens the video at that moment.
    link: Callable[[TimestampRef], str]
    mode: str = "book"
    glossary: tuple[Term, ...] = ()
    concept_map: ConceptMap | None = None
    # An embeddable player URL that starts at the reference, if the source has one.
    embed: Callable[[TimestampRef], str | None] = lambda _ref: None
    # Screenshot files by frame key (``<video id>@<whole seconds>``), made by the export
    # stage; a screenshot without a file is shown as its description and link.
    frames: Mapping[str, Path] = field(default_factory=dict)


def load_book(project: Project, registry: SourceRegistry, language: str) -> Book:
    outline = project.load_outline()
    if outline is None:
        raise WorkspaceError(
            f"Project '{project.name}' has no outline yet.",
            hint="Run `vid2book build`, or `vid2book run outline` and `vid2book run write`.",
        )
    sources = []
    for entry in project.load_index().entries:
        meta = project.load_meta(entry.video_id)
        sources.append(
            SourceVideo(
                meta.video_id,
                meta.title,
                meta.url,
                meta.channel,
                meta.published_at,
                links=tuple(meta.links),
                repo_links=tuple(meta.repo_links),
            )
        )
    order = {source.video_id: index for index, source in enumerate(sources)}
    by_video = {source.video_id: source for source in sources}

    sections = []
    missing = []
    for number, item in enumerate(outline.sections, start=1):
        path = project.section_path(language, item.id)
        if not path.is_file():
            missing.append(item.title)
            continue
        front, body = split_front_matter(path.read_text(encoding="utf-8"))
        cited = {ref.video_id for ref in inspect_section(body).refs}
        sections.append(
            Section(
                id=item.id,
                number=number,
                title=item.title,
                summary=item.summary,
                body=body,
                cited=tuple(sorted(cited & order.keys(), key=order.__getitem__)),
                video=by_video.get(item.video) if item.video else None,
                warnings=validation_notes(front),
            )
        )
    if missing:
        raise WorkspaceError(
            f"{len(missing)} section(s) are not written yet in '{language}': "
            + ", ".join(missing[:3])
            + ("..." if len(missing) > 3 else ""),
            hint="Run `vid2book run write`.",
        )

    terms: list[Term] = []
    glossary = project.load_glossary(outline.language)
    if glossary is not None and glossary.entries:
        units = {
            unit.id: unit
            for video in project.load_index().entries
            if (document := project.load_units(video.video_id)) is not None
            for unit in document.units
        }
        for term_entry in glossary.entries:
            home = introduced_in(term_entry, outline, units)
            terms.append(
                Term(
                    rendering=term_entry.rendering,
                    term=term_entry.term,
                    definition=term_entry.definition,
                    section_id=home.id if home else None,
                    section_title=home.title if home else None,
                )
            )
    concept_map = project.load_concept_map()
    if concept_map is not None and concept_map.language != outline.language:
        concept_map = None

    def video_url(ref: TimestampRef) -> str:
        video = by_video.get(ref.video_id)
        return video.url if video is not None else ""

    def link(ref: TimestampRef) -> str:
        source = registry.for_video(ref.video_id)
        return source.timestamp_url(ref.video_id, video_url(ref), ref.seconds)

    def embed(ref: TimestampRef) -> str | None:
        info = registry.for_video(ref.video_id).embed(ref.video_id, video_url(ref), ref.seconds)
        return info.url if info is not None else None

    return Book(
        title=outline.title,
        language=language,
        sections=tuple(sections),
        sources=tuple(sources),
        generated_at=datetime.now(tz=UTC),
        tool_version=__version__,
        link=link,
        mode=outline.mode,
        glossary=tuple(terms),
        concept_map=concept_map,
        embed=embed,
    )
