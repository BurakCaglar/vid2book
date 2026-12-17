"""Stage 7: knowledge units for every video, through the extraction engine."""

from __future__ import annotations

from dataclasses import dataclass, field

from vid2book.engines import ExtractionEngine
from vid2book.errors import WorkspaceError
from vid2book.llm import LlmClient
from vid2book.pipeline.common import combined_hint, video_info_block
from vid2book.pipeline.reporting import Reporter
from vid2book.schemas import Transcript, UnitsDocument
from vid2book.schemas.video import VideoEntry
from vid2book.workspace import Project


@dataclass
class UnitsSummary:
    created: int = 0
    reused: int = 0
    units: int = 0
    unverified: int = 0
    without_units: list[str] = field(default_factory=list)


def extract_project_units(
    project: Project,
    engine: ExtractionEngine,
    llm: LlmClient,
    reporter: Reporter,
    *,
    force: bool = False,
) -> UnitsSummary:
    summary = UnitsSummary()
    config = project.load_config()
    documents: dict[str, UnitsDocument] = {}
    todo: list[tuple[VideoEntry, Transcript]] = []
    entries = project.load_index().entries
    for entry in entries:
        existing = None if force else project.load_units(entry.video_id)
        if existing is not None:
            documents[entry.video_id] = existing
            summary.reused += 1
            continue
        transcript = project.load_transcript(entry.video_id)
        if transcript is None:
            raise WorkspaceError(
                f"'{entry.title}' has no transcript yet.",
                hint="Run `vid2book run transcript` first.",
            )
        todo.append((entry, transcript))

    def work(item: tuple[VideoEntry, Transcript]) -> UnitsDocument:
        entry, transcript = item
        meta = project.load_meta(entry.video_id)
        info = video_info_block(meta, combined_hint(config.context, entry.context))
        document = engine.extract_units(meta, transcript, llm, info)
        project.save_units(document)  # saved per video, so an interrupted run resumes
        return document

    if todo:
        with reporter.progress("Extracting knowledge units", len(todo)) as advance:
            created = llm.map(work, todo, on_done=lambda item: advance(item[0].title))
        for document in created:
            documents[document.video_id] = document
            for warning in document.warnings:
                reporter.warning(f"{document.video_id}: {warning}")
        summary.created = len(created)

    for entry in entries:
        document = documents[entry.video_id]
        summary.units += len(document.units)
        summary.unverified += sum(1 for unit in document.units if not unit.evidence_verified)
        if not document.units:
            summary.without_units.append(entry.title)
    return summary
