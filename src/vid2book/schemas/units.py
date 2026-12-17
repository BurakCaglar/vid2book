"""Stage 7 output: knowledge units, the language-independent facts a video teaches."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import Field, field_validator, model_validator

from vid2book.schemas.base import Schema, VersionedDocument, validate_video_id


class UnitType(StrEnum):
    CONCEPT = "concept"
    DEFINITION = "definition"
    CODE = "code"
    COMMAND = "command"
    STEP = "step"
    PITFALL = "pitfall"
    EXAMPLE = "example"
    CLAIM = "claim"
    VISUAL = "visual"


class KnowledgeUnit(Schema):
    """One self-contained piece of knowledge with the place it came from."""

    id: str
    video_id: str
    t_start: float = Field(ge=0)
    t_end: float = Field(ge=0)
    type: UnitType
    content: str
    # A short quote in the source language (or, from phase 7 on, a frame reference).
    evidence: str
    # Whether the quote was found in the transcript near the stated time.
    evidence_verified: bool = False
    frame_refs: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    depends_on: list[str] = Field(default_factory=list)
    # Code and command units only.
    language: str | None = None
    file_path: str | None = None
    is_partial: bool = False
    supersedes: str | None = None

    _check_id = field_validator("video_id")(validate_video_id)

    @model_validator(mode="after")
    def _ordered(self) -> KnowledgeUnit:
        if self.t_end < self.t_start:
            raise ValueError("t_end must not be before t_start")
        return self


class UnitsDocument(VersionedDocument):
    """``videos/<video>/units.json``."""

    video_id: str
    # Language the unit contents are written in (the transcript's language).
    language: str | None = None
    units: list[KnowledgeUnit] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime

    _check_id = field_validator("video_id")(validate_video_id)
