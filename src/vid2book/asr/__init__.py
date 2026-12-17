"""Local speech recognition (optional extra `vid2book[asr]`)."""

from __future__ import annotations

import importlib.util
import logging
import platform
import sys
from collections.abc import Callable
from pathlib import Path

from vid2book.asr.backends import FasterWhisperBackend, MlxWhisperBackend
from vid2book.asr.base import AsrBackend, AsrResult
from vid2book.asr.chunking import (
    detect_silences,
    extract_chunk,
    plan_chunks,
    probe_duration,
    shift_segments,
)
from vid2book.errors import ConfigError, ExternalToolError
from vid2book.schemas import Segment
from vid2book.tools import find_executable

log = logging.getLogger(__name__)

INSTALL_HINT = 'Install local speech recognition with `uv tool install "vid2book[asr]"`.'

_MODULES = {"mlx-whisper": "mlx_whisper", "faster-whisper": "faster_whisper"}


def is_apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def installed_backends() -> list[str]:
    """Backends whose package is importable, best first for this machine."""
    order = ["mlx-whisper", "faster-whisper"] if is_apple_silicon() else ["faster-whisper"]
    return [name for name in order if importlib.util.find_spec(_MODULES[name]) is not None]


def select_backend(preference: str) -> AsrBackend | None:
    """Return the backend for ``preference`` ('auto', a backend name or 'none')."""
    if preference == "none":
        return None
    installed = installed_backends()
    if preference == "auto":
        if not installed:
            return None
        preference = installed[0]
    elif preference not in installed:
        raise ConfigError(
            f"Speech recognition backend '{preference}' is not installed.", hint=INSTALL_HINT
        )
    return MlxWhisperBackend() if preference == "mlx-whisper" else FasterWhisperBackend()


def transcribe_audio(
    backend: AsrBackend,
    audio: Path,
    *,
    model: str,
    language: str | None,
    chunk_seconds: float,
    work_dir: Path,
    on_chunk: Callable[[int, int], None] | None = None,
) -> tuple[AsrResult, int]:
    """Transcribe ``audio``, splitting long files into chunks. Returns (result, chunks).

    Without ffmpeg the file is handed to the backend whole; chunking is an optimization
    for long videos, not a requirement of the backends.
    """
    if find_executable("ffmpeg") is None or find_executable("ffprobe") is None:
        log.warning("ffmpeg not found; transcribing %s without chunking", audio.name)
        return backend.transcribe(audio, model=model, language=language), 1
    duration = probe_duration(audio)
    try:
        silences = detect_silences(audio) if duration > chunk_seconds * 1.25 else []
    except ExternalToolError as exc:
        log.warning("silence detection failed (%s); cutting at fixed positions", exc.message)
        silences = []
    chunks = plan_chunks(duration, silences, target=chunk_seconds)
    if len(chunks) == 1:
        if on_chunk:
            on_chunk(1, 1)
        return backend.transcribe(audio, model=model, language=language), 1
    segments: list[Segment] = []
    detected = language
    for index, (start, end) in enumerate(chunks, start=1):
        chunk_path = work_dir / f"chunk-{index:03d}.wav"
        extract_chunk(audio, start, end, chunk_path)
        try:
            # Reuse the language detected in the first chunk so later chunks cannot drift.
            result = backend.transcribe(chunk_path, model=model, language=detected)
        finally:
            chunk_path.unlink(missing_ok=True)
        detected = detected or result.language
        segments.extend(shift_segments(result.segments, start, limit=end))
        if on_chunk:
            on_chunk(index, len(chunks))
    return AsrResult(segments, detected), len(chunks)


__all__ = [
    "INSTALL_HINT",
    "AsrBackend",
    "AsrResult",
    "FasterWhisperBackend",
    "MlxWhisperBackend",
    "installed_backends",
    "is_apple_silicon",
    "select_backend",
    "transcribe_audio",
]
