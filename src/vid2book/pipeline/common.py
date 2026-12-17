"""Helpers shared by the stages that call a model."""

from __future__ import annotations

import hashlib
from collections import Counter

from vid2book.config.settings import Settings
from vid2book.document.format import make_ref
from vid2book.prompts import RenderedPrompt, data_block
from vid2book.schemas import KnowledgeUnit, VideoMeta
from vid2book.workspace import Project

# Longest excerpt of a video description that goes into a prompt.
_DESCRIPTION_LIMIT = 1500


def document_language(project: Project, settings: Settings) -> str:
    """The language the document is written in: the first requested language, else the
    language most of the transcripts are in, else English."""
    if settings.languages:
        return settings.languages[0]
    spoken: Counter[str] = Counter()
    for entry in project.load_index().entries:
        transcript = project.load_transcript(entry.video_id)
        if transcript is not None and transcript.language:
            spoken[transcript.language] += 1
    return spoken.most_common(1)[0][0] if spoken else "en"


def video_info_block(meta: VideoMeta, hint: str | None) -> str:
    """What a prompt may know about a video's page, wrapped as untrusted data."""
    lines = [f"Title: {meta.title}"]
    if meta.channel:
        lines.append(f"Channel: {meta.channel}")
    if meta.published_at:
        lines.append(f"Published: {meta.published_at.isoformat()}")
    if hint:
        lines.append(f"Topic hint from the user: {hint}")
    if meta.chapters:
        lines.append("Chapters: " + "; ".join(chapter.title for chapter in meta.chapters))
    if meta.description:
        lines.append("Description (excerpt): " + meta.description[:_DESCRIPTION_LIMIT])
    return data_block("video_info", "\n".join(lines))


def combined_hint(project_context: str | None, video_context: str | None) -> str | None:
    parts = [part for part in (project_context, video_context) if part]
    return "; ".join(parts) if parts else None


def load_all_units(project: Project) -> list[KnowledgeUnit]:
    """Every unit of the project, in document order."""
    units: list[KnowledgeUnit] = []
    for entry in project.load_index().entries:
        document = project.load_units(entry.video_id)
        if document is not None:
            units.extend(document.units)
    return units


def unit_notes(unit: KnowledgeUnit) -> str:
    """The code details of a unit as a short note, e.g. ' {python, file app.py}'."""
    notes = []
    if unit.language:
        notes.append(unit.language)
    if unit.file_path:
        notes.append(f"file {unit.file_path}")
    if unit.is_partial:
        notes.append("partial")
    return f" {{{', '.join(notes)}}}" if notes else ""


def prompt_digest(*prompts: RenderedPrompt) -> str:
    """A short digest of rendered prompts; output made from the same input is reused."""
    text = "\n".join(f"{p.name}\n{p.version}\n{p.system}\n{p.user}" for p in prompts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def unit_block(unit: KnowledgeUnit) -> str:
    """A unit as prompt data: its ref, type, code notes, content and evidence."""
    lines = [
        f"- ref: {make_ref(unit.video_id, unit.t_start)}",
        f"  type: {unit.type.value}; confidence: {unit.confidence:.2f}",
    ]
    code = [
        note
        for note in (
            f"language {unit.language}" if unit.language else "",
            f"file {unit.file_path}" if unit.file_path else "",
            "partial" if unit.is_partial else "",
        )
        if note
    ]
    if code:
        lines.append(f"  code: {', '.join(code)}")
    if not unit.evidence_verified:
        lines.append("  note: the evidence quote was not found in the transcript")
    lines.append("  content: " + unit.content.replace("\n", "\n    "))
    lines.append(f'  evidence: "{unit.evidence}"')
    return "\n".join(lines)
