"""Stage 13: turn the written sections into the requested output formats."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from vid2book.config.settings import Settings
from vid2book.document import InteractiveSiteBuilder, SiteBuilder, export_markdown, load_book
from vid2book.pipeline.frames import prepare_frames
from vid2book.pipeline.reporting import Reporter
from vid2book.sources import SourceRegistry
from vid2book.workspace import Project

# Formats this release can produce; the others arrive with the export phase.
AVAILABLE_FORMATS = ("site", "md")


@dataclass
class ExportSummary:
    language: str
    # Format -> the file to open.
    outputs: dict[str, Path] = field(default_factory=dict)
    unavailable: list[str] = field(default_factory=list)


def export_project(
    project: Project,
    registry: SourceRegistry,
    settings: Settings,
    reporter: Reporter,
    *,
    language: str,
    site_builder: SiteBuilder | None = None,
) -> ExportSummary:
    book = load_book(project, registry, language)
    frames = prepare_frames(
        project, registry, settings, (section.body for section in book.sections), reporter
    )
    if frames:
        book = replace(book, frames=frames)
    summary = ExportSummary(language=language)
    with reporter.progress("Exporting", len(settings.formats)) as advance:
        for output_format in settings.formats:
            if output_format == "md":
                summary.outputs["md"] = export_markdown(book, project.out_dir("md", language))
            elif output_format == "site":
                builder = site_builder or InteractiveSiteBuilder()
                summary.outputs["site"] = builder.build(book, project.out_dir("site", language))
            else:
                summary.unavailable.append(output_format)
            advance(output_format)
    if summary.unavailable:
        reporter.warning(
            f"Not available in this release: {', '.join(summary.unavailable)}. "
            f"Produced: {', '.join(summary.outputs) or 'nothing'}."
        )
    return summary
