"""The extraction engine interface.

Stages 2-7 (pre-analysis, transcript, frames, frame understanding, code reconstruction,
knowledge units) sit behind an engine so an alternative implementation can replace
ours. Whatever the engine, its output is always our own schemas. The interface grows
one method per stage as the phases land: the transcript (phase 1) and knowledge units
(phase 2) so far.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from vid2book.config.settings import Settings
from vid2book.llm import LlmClient
from vid2book.schemas import Acquisition, Transcript, UnitsDocument, VideoMeta


@dataclass(frozen=True)
class VideoContext:
    """Everything an engine may read for one video."""

    meta: VideoMeta
    acquisition: Acquisition
    media_dir: Path
    work_dir: Path
    settings: Settings
    # Optional progress callback: (finished units, total units).
    on_progress: Callable[[int, int], None] | None = None


class ExtractionEngine(Protocol):
    name: str

    def transcribe(self, context: VideoContext) -> Transcript:
        """Stage 3: produce the transcript of one video from its acquired media."""
        ...

    def extract_units(
        self, meta: VideoMeta, transcript: Transcript, llm: LlmClient, info: str
    ) -> UnitsDocument:
        """Stage 7: the knowledge units of one video. ``info`` is the prompt block that
        describes the video's page."""
        ...

    def describe(self) -> dict[str, str]:
        """Tools and models the engine uses, recorded in the run manifest."""
        ...
