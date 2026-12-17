"""Stage 3: build one transcript per video through the extraction engine."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from vid2book.config.settings import Settings
from vid2book.engines import ExtractionEngine, VideoContext
from vid2book.errors import WorkspaceError
from vid2book.pipeline.reporting import Reporter
from vid2book.schemas import TranscriptSource
from vid2book.workspace import Project


@dataclass
class TranscriptSummary:
    created: int = 0
    reused: int = 0
    by_source: Counter[str] = field(default_factory=Counter)
    without_transcript: list[str] = field(default_factory=list)
    languages: Counter[str] = field(default_factory=Counter)


def transcribe_project(
    project: Project,
    engine: ExtractionEngine,
    settings: Settings,
    reporter: Reporter,
    *,
    force: bool = False,
) -> TranscriptSummary:
    summary = TranscriptSummary()
    entries = project.load_index().entries
    warned: dict[str, list[str]] = {}
    with reporter.progress("Transcribing", len(entries)) as advance:
        for entry in entries:
            transcript = None if force else project.load_transcript(entry.video_id)
            if transcript is not None:
                summary.reused += 1
            else:
                acquisition = project.load_acquisition(entry.video_id)
                if acquisition is None:
                    raise WorkspaceError(
                        f"Nothing has been acquired for '{entry.title}' yet.",
                        hint="Run `vid2book run acquire` first.",
                    )
                transcript = engine.transcribe(
                    VideoContext(
                        meta=project.load_meta(entry.video_id),
                        acquisition=acquisition,
                        media_dir=project.media_dir(entry.video_id),
                        work_dir=project.cache_dir / "asr" / project.video_dir(entry.video_id).name,
                        settings=settings,
                    )
                )
                project.save_transcript(transcript)
                summary.created += 1
                for warning in transcript.warnings:
                    warned.setdefault(warning, []).append(entry.title)
            summary.by_source[transcript.source.value] += 1
            if transcript.language:
                summary.languages[transcript.language] += 1
            if transcript.source is TranscriptSource.NONE:
                summary.without_transcript.append(entry.title)
            advance(entry.title)
    # The same warning often applies to every video of a playlist; say it once.
    for warning, titles in warned.items():
        subject = titles[0] if len(titles) == 1 else f"{len(titles)} videos"
        reporter.warning(f"{subject}: {warning}")
    return summary
