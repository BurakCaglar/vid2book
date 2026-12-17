"""Stage 8 output (the outline) and the reports of the writing stages."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from vid2book.schemas.base import Schema, VersionedDocument


class OutlineSubsection(Schema):
    title: str
    units: list[str] = Field(default_factory=list)


class OutlineSection(Schema):
    # Stable, file-name-safe id such as "02-state-and-effects".
    id: str
    title: str
    # One or two sentences; neighbouring sections see it while they are written.
    summary: str = ""
    # Units that belong to the section as a whole rather than to one subsection.
    units: list[str] = Field(default_factory=list)
    subsections: list[OutlineSubsection] = Field(default_factory=list)
    # Ids of sections the reader should know first.
    prerequisites: list[str] = Field(default_factory=list)
    # In `per-video` mode: the video this section is the page of.
    video: str | None = None

    def unit_ids(self) -> list[str]:
        """Every unit of the section, in reading order, without repeats."""
        ordered = [*self.units, *(unit for sub in self.subsections for unit in sub.units)]
        return list(dict.fromkeys(ordered))


class ExcludedUnit(Schema):
    unit: str
    reason: str


class Outline(VersionedDocument):
    """``synthesis/outline.yaml``: the concept-based structure. Safe to edit by hand."""

    title: str
    language: str
    mode: Literal["book", "per-video"] = "book"
    # False while the outline waits for the user's review (the outline pause).
    # Outlines written before the pause existed count as approved.
    approved: bool = True
    sections: list[OutlineSection] = Field(default_factory=list)
    excluded: list[ExcludedUnit] = Field(default_factory=list)
    created_at: datetime


class SectionReport(Schema):
    id: str
    attempts: int = 1
    # Problems the format check still found after the automatic retry.
    problems: list[str] = Field(default_factory=list)


class WriteReport(VersionedDocument):
    """``reports/write.json``."""

    language: str
    sections: list[SectionReport] = Field(default_factory=list)
    generated_at: datetime


class StageUsage(Schema):
    calls: int = 0
    cached_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0


class UsageReport(VersionedDocument):
    """``reports/usage.json``: tokens spent per stage, from the last run of each stage."""

    provider: str | None = None
    models: dict[str, str] = Field(default_factory=dict)
    stages: dict[str, StageUsage] = Field(default_factory=dict)
    updated_at: datetime
