"""Speech recognition backend interface."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from vid2book.schemas import Segment


@dataclass(frozen=True)
class AsrResult:
    segments: list[Segment]
    language: str | None


class AsrBackend(Protocol):
    """Transcribes one audio file. Implementations load their model lazily."""

    name: str

    def transcribe(self, audio: Path, *, model: str, language: str | None) -> AsrResult:
        """Return timed segments; ``language=None`` asks the backend to detect it."""
        ...


def confidence_from_logprob(avg_logprob: float | None) -> float | None:
    """Map Whisper's average token log-probability to a [0, 1] confidence."""
    if avg_logprob is None:
        return None
    return round(min(1.0, max(0.0, math.exp(avg_logprob))), 3)
