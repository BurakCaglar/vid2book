"""Stage 1: fetch what later stages need, and nothing more.

Subtitles are always fetched. Audio is fetched only when speech recognition will run
(no manual subtitles in the spoken language and a backend is installed). Video is
fetched only when the visual stages are active.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from vid2book.config.settings import Settings
from vid2book.errors import SourceError
from vid2book.pipeline.reporting import Reporter
from vid2book.schemas import (
    FATAL_REASONS,
    AcquiredSubtitle,
    Acquisition,
    SkipReason,
    SubtitleDocument,
    SubtitleTrackInfo,
    VideoMeta,
)
from vid2book.sources import Source, SourceRegistry
from vid2book.transcripts import plan_transcript
from vid2book.workspace import Project
from vid2book.workspace.io import write_json


@dataclass
class AcquireSummary:
    acquired: int = 0
    reused: int = 0
    with_audio: int = 0
    with_video: int = 0


def _is_fatal(exc: SourceError) -> bool:
    try:
        return SkipReason(exc.reason) in FATAL_REASONS
    except ValueError:
        return False


def _is_complete(acquisition: Acquisition, media_dir: Path, *, need_video: bool) -> bool:
    paths = [item.path for item in acquisition.subtitles]
    if acquisition.audio:
        paths.append(acquisition.audio)
    if need_video and not acquisition.video:
        return False
    if need_video and acquisition.video:
        paths.append(acquisition.video)
    return all((media_dir / path).is_file() for path in paths)


def acquire_video(
    project: Project,
    source: Source,
    meta: VideoMeta,
    settings: Settings,
    reporter: Reporter,
    *,
    asr_available: bool,
    include_video: bool = False,
) -> Acquisition:
    media_dir = project.media_dir(meta.video_id)
    media_dir.mkdir(parents=True, exist_ok=True)
    plan = plan_transcript(meta, asr_available=asr_available)
    acquisition = Acquisition(video_id=meta.video_id, acquired_at=datetime.now(tz=UTC))
    warnings: list[str] = []

    def fetch_track(track: SubtitleTrackInfo, *, original: bool) -> bool:
        try:
            result = source.fetch_subtitles(meta, track, media_dir / "tmp")
        except SourceError as exc:
            if _is_fatal(exc):
                raise
            warnings.append(
                f"Could not fetch {track.kind} subtitles ({track.language}): {exc.message}"
            )
            return False
        name = f"subtitles.{track.kind}.{track.language}.json"
        document = SubtitleDocument(
            language=track.language, kind=track.kind, is_original=original, segments=result.segments
        )
        write_json(media_dir / name, document)
        acquisition.subtitles.append(
            AcquiredSubtitle(
                language=track.language, kind=track.kind, is_original=original, path=name
            )
        )
        return True

    have_manual = plan.manual is not None and fetch_track(plan.manual, original=True)
    if not have_manual:
        have_auto = plan.auto is not None and fetch_track(plan.auto, original=True)
        if asr_available:
            try:
                acquisition.audio = source.fetch_audio(meta, media_dir).name
            except SourceError as exc:
                if _is_fatal(exc):
                    raise
                warnings.append(f"Could not fetch audio: {exc.message}")
        if not have_auto and not acquisition.audio and plan.translated is not None:
            fetch_track(plan.translated, original=False)

    if include_video:
        try:
            video = source.fetch_video(meta, media_dir, settings.acquisition.video_max_height)
        except SourceError as exc:
            if _is_fatal(exc):
                raise
            warnings.append(f"Could not fetch video: {exc.message}")
        else:
            acquisition.video = video.path.name
            acquisition.video_height = video.height

    tmp_dir = media_dir / "tmp"
    if tmp_dir.is_dir() and not any(tmp_dir.iterdir()):
        tmp_dir.rmdir()
    acquisition.warnings = warnings
    for warning in warnings:
        reporter.warning(f"{meta.title}: {warning}")
    project.save_acquisition(acquisition)
    return acquisition


def acquire_project(
    project: Project,
    registry: SourceRegistry,
    settings: Settings,
    reporter: Reporter,
    *,
    asr_available: bool,
    include_video: bool = False,
    force: bool = False,
) -> AcquireSummary:
    summary = AcquireSummary()
    entries = project.load_index().entries
    fetched_any = False
    with reporter.progress("Acquiring", len(entries)) as advance:
        for entry in entries:
            existing = None if force else project.load_acquisition(entry.video_id)
            if existing and _is_complete(
                existing, project.media_dir(entry.video_id), need_video=include_video
            ):
                acquisition = existing
                summary.reused += 1
            else:
                source = registry.for_video(entry.video_id)
                if fetched_any and settings.acquisition.sleep_seconds and source.throttled:
                    time.sleep(settings.acquisition.sleep_seconds)
                acquisition = acquire_video(
                    project,
                    source,
                    project.load_meta(entry.video_id),
                    settings,
                    reporter,
                    asr_available=asr_available,
                    include_video=include_video,
                )
                fetched_any = True
                summary.acquired += 1
            summary.with_audio += bool(acquisition.audio)
            summary.with_video += bool(acquisition.video)
            advance(entry.title)
    return summary
