"""Stage 1 and 3 outputs: acquired media records, subtitle tracks and transcripts."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from vid2book.schemas.base import Schema, VersionedDocument, validate_video_id


class Segment(Schema):
    """A timed piece of speech. Times are seconds on the original video timeline."""

    t_start: float = Field(ge=0)
    t_end: float = Field(ge=0)
    text: str
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self) -> Segment:
        if self.t_end < self.t_start:
            raise ValueError("t_end must not be before t_start")
        return self


class SubtitleDocument(VersionedDocument):
    """A downloaded subtitle track, normalized to segments."""

    language: str
    kind: Literal["manual", "auto"]
    is_original: bool | None = None
    segments: list[Segment] = Field(default_factory=list)


class AcquiredSubtitle(Schema):
    language: str
    kind: Literal["manual", "auto"]
    is_original: bool | None = None
    path: str  # relative to the video's media directory


class Acquisition(VersionedDocument):
    """``videos/<video>/media/acquisition.json``: what stage 1 fetched for a video."""

    video_id: str
    subtitles: list[AcquiredSubtitle] = Field(default_factory=list)
    audio: str | None = None
    video: str | None = None
    video_height: int | None = None
    warnings: list[str] = Field(default_factory=list)
    acquired_at: datetime

    _check_id = field_validator("video_id")(validate_video_id)


class TranscriptSource(StrEnum):
    """Where a transcript came from, in the order the pipeline prefers them."""

    MANUAL_SUBTITLE = "manual_subtitle"
    ASR = "asr"
    AUTO_CAPTION = "auto_caption"
    TRANSLATED_SUBTITLE = "translated_subtitle"
    NONE = "none"


class TermCorrection(Schema):
    """One spelling fix the term-correction pass applied to a segment."""

    segment: int = Field(ge=0)
    wrong: str
    right: str


class Transcript(VersionedDocument):
    """``videos/<video>/transcript.json``."""

    video_id: str
    language: str | None = None
    source: TranscriptSource
    # Free-form provenance: subtitle track language, ASR backend and model, chunk count.
    source_detail: dict[str, str] = Field(default_factory=dict)
    # Heuristic overall confidence in [0, 1]; see docs/architecture.md.
    confidence: float | None = Field(default=None, ge=0, le=1)
    has_speech: bool = True
    term_corrected: bool = False
    # What the term-correction pass changed, so the recognized text stays recoverable.
    corrections: list[TermCorrection] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    segments: list[Segment] = Field(default_factory=list)
    created_at: datetime

    _check_id = field_validator("video_id")(validate_video_id)
