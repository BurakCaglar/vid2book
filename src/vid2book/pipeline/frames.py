"""Screenshots: extract the frames that written sections show, once per moment.

A section shows a screenshot with ``![description](frame:<video id>@<seconds>)``. The
frame is cut from the video with ffmpeg and kept in ``videos/<video>/frames/`` so later
exports reuse it. The video comes from the acquisition when there is one; a source
that is not throttled (local files) can hand it over directly. A YouTube video without
an acquired copy gets no frame until the visual stage downloads it.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterable
from pathlib import Path

from vid2book.config.settings import Settings
from vid2book.document.format import TimestampRef, frame_key, frame_refs
from vid2book.errors import SourceError
from vid2book.pipeline.reporting import Reporter
from vid2book.sources import SourceRegistry
from vid2book.tools import find_executable
from vid2book.workspace import Project

_MAX_WIDTH = 1280


def _video_file(
    project: Project, registry: SourceRegistry, settings: Settings, video_id: str
) -> Path | None:
    media = project.media_dir(video_id)
    acquisition = project.load_acquisition(video_id)
    if acquisition and acquisition.video and (media / acquisition.video).is_file():
        return media / acquisition.video
    source = registry.for_video(video_id)
    if source.throttled:
        return None
    try:
        meta = project.load_meta(video_id)
        return source.fetch_video(meta, media, settings.acquisition.video_max_height).path
    except SourceError:
        return None


def _extract(ffmpeg: str, video: Path, seconds: float, dest: Path) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(".part.jpg")
    command = [
        ffmpeg,
        "-v",
        "error",
        "-ss",
        str(int(seconds)),
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-vf",
        f"scale='min({_MAX_WIDTH},iw)':-2",
        "-q:v",
        "4",
        "-y",
        str(partial),
    ]
    try:
        subprocess.run(command, capture_output=True, timeout=120, check=True)
    except (OSError, subprocess.SubprocessError):
        partial.unlink(missing_ok=True)
        return False
    if not partial.is_file() or partial.stat().st_size == 0:
        partial.unlink(missing_ok=True)
        return False
    partial.replace(dest)
    return True


def prepare_frames(
    project: Project,
    registry: SourceRegistry,
    settings: Settings,
    bodies: Iterable[str],
    reporter: Reporter,
) -> dict[str, Path]:
    """The frame file of every screenshot in ``bodies``, by frame key."""
    wanted: dict[str, TimestampRef] = {}
    for body in bodies:
        for ref in frame_refs(body):
            wanted.setdefault(frame_key(ref), ref)
    if not wanted:
        return {}
    ffmpeg = find_executable("ffmpeg")
    frames: dict[str, Path] = {}
    videos: dict[str, Path | None] = {}
    missing: set[str] = set()
    for key, ref in wanted.items():
        dest = project.video_dir(ref.video_id) / "frames" / f"{int(ref.seconds)}.jpg"
        if not dest.is_file():
            if ffmpeg is None:
                missing.add(ref.video_id)
                continue
            if ref.video_id not in videos:
                videos[ref.video_id] = _video_file(project, registry, settings, ref.video_id)
            video = videos[ref.video_id]
            if video is None or not _extract(ffmpeg, video, ref.seconds, dest):
                missing.add(ref.video_id)
                continue
        frames[key] = dest
    if ffmpeg is None:
        reporter.warning("Screenshots were skipped: ffmpeg was not found on PATH.")
    elif missing:
        reporter.warning(
            f"{len(wanted) - len(frames)} screenshot(s) could not be made "
            f"({len(missing)} video(s)); they are shown as a description and a link."
        )
    return frames
