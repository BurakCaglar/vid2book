"""Split long audio at silences so it can be transcribed piece by piece.

Chunk boundaries are placed in the silence nearest to each target length; segment
times are shifted back onto the original timeline afterwards.
"""

from __future__ import annotations

import re
import subprocess
from itertools import pairwise
from pathlib import Path

from vid2book.errors import ExternalToolError
from vid2book.schemas import Segment
from vid2book.tools import find_executable

_SILENCE_START = re.compile(r"silence_start:\s*(-?[0-9.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*(-?[0-9.]+)")
_FFMPEG_HINT = "Install ffmpeg; `vid2book doctor` shows the command for your system."


def _require(tool: str) -> str:
    path = find_executable(tool)
    if path is None:
        raise ExternalToolError(f"{tool} was not found on PATH.", hint=_FFMPEG_HINT)
    return path


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or "").strip().splitlines()[-1:] or ["no error output"]
        raise ExternalToolError(f"{Path(command[0]).name} failed: {tail[0]}") from exc
    except OSError as exc:
        raise ExternalToolError(f"Could not run {command[0]}: {exc}", hint=_FFMPEG_HINT) from exc


def probe_duration(audio: Path) -> float:
    result = _run(
        [
            _require("ffprobe"),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio),
        ]
    )
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise ExternalToolError(f"ffprobe reported no duration for {audio.name}.") from exc


def parse_silences(ffmpeg_output: str) -> list[tuple[float, float]]:
    """Parse ``silencedetect`` log lines into (start, end) pairs."""
    starts = [max(float(value), 0.0) for value in _SILENCE_START.findall(ffmpeg_output)]
    ends = [float(value) for value in _SILENCE_END.findall(ffmpeg_output)]
    return list(zip(starts, ends, strict=False))


def detect_silences(
    audio: Path, *, noise_db: int = -35, min_silence: float = 0.4
) -> list[tuple[float, float]]:
    result = _run(
        [
            _require("ffmpeg"),
            "-hide_banner",
            "-nostats",
            "-i",
            str(audio),
            "-vn",
            "-af",
            f"silencedetect=noise={noise_db}dB:d={min_silence}",
            "-f",
            "null",
            "-",
        ]
    )
    return parse_silences(result.stderr)


def plan_chunks(
    duration: float,
    silences: list[tuple[float, float]],
    *,
    target: float,
    window: float = 60.0,
) -> list[tuple[float, float]]:
    """Cut ``duration`` into chunks of about ``target`` seconds.

    Each cut moves to the middle of the nearest silence within ``window`` seconds of the
    target; without one it falls exactly on the target.
    """
    if duration <= target * 1.25:
        return [(0.0, duration)]
    midpoints = [(start + end) / 2 for start, end in silences]
    cuts: list[float] = []
    position = 0.0
    while duration - position > target * 1.25:
        goal = position + target
        nearby = [point for point in midpoints if abs(point - goal) <= window and point > position]
        cut = min(nearby, key=lambda point: abs(point - goal)) if nearby else goal
        cuts.append(cut)
        position = cut
    bounds = [0.0, *cuts, duration]
    return list(pairwise(bounds))


def extract_chunk(audio: Path, start: float, end: float, dest: Path) -> None:
    """Write [start, end) of ``audio`` as 16 kHz mono WAV, the format Whisper expects."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            _require("ffmpeg"),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-to",
            f"{end:.3f}",
            "-i",
            str(audio),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(dest),
        ]
    )


def shift_segments(
    segments: list[Segment], offset: float, limit: float | None = None
) -> list[Segment]:
    """Move chunk-local segments onto the original timeline."""
    shifted: list[Segment] = []
    for segment in segments:
        start = segment.t_start + offset
        end = segment.t_end + offset
        if limit is not None:
            start, end = min(start, limit), min(end, limit)
        shifted.append(segment.model_copy(update={"t_start": start, "t_end": max(end, start)}))
    return shifted
