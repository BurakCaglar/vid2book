"""Stage 0: turn user inputs into an ordered list of videos with metadata."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from vid2book.errors import ConfigError, SourceError
from vid2book.pipeline.inputs import parse_selection
from vid2book.pipeline.reporting import Reporter
from vid2book.schemas import (
    FATAL_REASONS,
    InputSpec,
    ResolveReport,
    SkippedVideo,
    SkipReason,
    VideoEntry,
    VideoIndex,
    VideoMeta,
)
from vid2book.sources import ResolvedVideo, SourceRegistry
from vid2book.workspace import Project
from vid2book.workspace.io import write_json


@dataclass
class Resolution:
    title: str
    entries: list[VideoEntry] = field(default_factory=list)
    metas: dict[str, VideoMeta] = field(default_factory=dict)
    skipped: list[SkippedVideo] = field(default_factory=list)


def _reason(exc: SourceError) -> SkipReason:
    try:
        return SkipReason(exc.reason)
    except ValueError:
        return SkipReason.UNKNOWN


def _raise_if_fatal(exc: SourceError) -> None:
    if _reason(exc) in FATAL_REASONS:
        raise exc


def resolve_inputs(
    inputs: list[InputSpec],
    registry: SourceRegistry,
    reporter: Reporter,
    *,
    only: str | None = None,
    exclude: str | None = None,
    sleep_seconds: float = 0.0,
) -> Resolution:
    """Resolve inputs, apply the selection, drop duplicates and fetch metadata.

    Videos that cannot be used are reported and skipped. Problems that affect the whole
    run (network down, rate limit, outdated extractor) abort instead.
    """
    skipped: list[SkippedVideo] = []
    candidates: list[tuple[ResolvedVideo, InputSpec]] = []
    collection_titles: list[str] = []

    for spec in inputs:
        source = registry.for_input(spec.raw)
        try:
            outcome = source.resolve(spec.raw)
        except SourceError as exc:
            _raise_if_fatal(exc)
            skipped.append(SkippedVideo(input=spec.raw, reason=_reason(exc), message=exc.message))
            reporter.warning(f"Skipped {spec.raw}: {exc.message}")
            continue
        skipped.extend(outcome.skipped)
        if outcome.collection_title:
            collection_titles.append(outcome.collection_title)
        candidates.extend((video, spec) for video in outcome.videos)

    only_set, exclude_set = parse_selection(only), parse_selection(exclude)
    for label, selection in (("--only", only_set), ("--exclude", exclude_set)):
        if selection and max(selection) > len(candidates):
            raise ConfigError(
                f"{label} refers to position {max(selection)} but only "
                f"{len(candidates)} videos were found."
            )

    selected: list[tuple[ResolvedVideo, InputSpec]] = []
    seen: set[str] = set()
    for position, (video, spec) in enumerate(candidates, start=1):
        if (only_set and position not in only_set) or (exclude_set and position in exclude_set):
            skipped.append(
                SkippedVideo(
                    input=spec.raw,
                    video_id=video.video_id,
                    title=video.title,
                    reason=SkipReason.EXCLUDED,
                    message=f"Position {position} was excluded by the selection.",
                )
            )
            continue
        if video.video_id in seen:
            skipped.append(
                SkippedVideo(
                    input=spec.raw,
                    video_id=video.video_id,
                    title=video.title,
                    reason=SkipReason.DUPLICATE,
                    message=f"Position {position} repeats a video that is already included.",
                )
            )
            continue
        seen.add(video.video_id)
        selected.append((video, spec))

    resolution = Resolution(title="", skipped=skipped)
    with reporter.progress("Fetching metadata", len(selected)) as advance:
        for index, (video, spec) in enumerate(selected):
            source = registry.for_video(video.video_id)
            if index and sleep_seconds and source.throttled:
                time.sleep(sleep_seconds)
            try:
                meta = source.fetch_meta(video)
            except SourceError as exc:
                _raise_if_fatal(exc)
                resolution.skipped.append(
                    SkippedVideo(
                        input=spec.raw,
                        video_id=video.video_id,
                        title=video.title,
                        reason=_reason(exc),
                        message=exc.message,
                    )
                )
                reporter.warning(f"Skipped {video.title or video.video_id}: {exc.message}")
                advance(video.title or video.video_id)
                continue
            resolution.metas[meta.video_id] = meta
            resolution.entries.append(
                VideoEntry(
                    video_id=meta.video_id,
                    position=len(resolution.entries) + 1,
                    title=meta.title,
                    collection_title=video.collection_title,
                    context=spec.context,
                )
            )
            for note in meta.notes:
                reporter.info(f"{meta.title}: {note}")
            advance(meta.title)

    if not resolution.entries:
        details = "; ".join(f"{item.reason.value}: {item.message}" for item in skipped[:3])
        raise SourceError(
            "None of the inputs produced a usable video." + (f" ({details})" if details else ""),
            hint="Check the URLs; private, deleted and unfinished live videos are skipped.",
        )

    first_title = resolution.entries[0].title
    if len(collection_titles) == 1 and len(inputs) == 1:
        resolution.title = collection_titles[0]
    elif len(resolution.entries) == 1:
        resolution.title = first_title
    else:
        resolution.title = f"{first_title} (+{len(resolution.entries) - 1})"
    return resolution


def write_resolution(project: Project, inputs: list[InputSpec], resolution: Resolution) -> None:
    for meta in resolution.metas.values():
        project.save_meta(meta)
    project.save_index(VideoIndex(entries=resolution.entries))
    report = ResolveReport(
        generated_at=datetime.now(tz=UTC),
        inputs=[spec.raw for spec in inputs],
        resolved=len(resolution.entries),
        skipped=resolution.skipped,
    )
    write_json(project.reports_dir / "resolve.json", report)
