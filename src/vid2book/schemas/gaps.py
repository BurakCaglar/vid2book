"""Stage 9: what the videos leave out, per section (spec section 5, phase 8)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from vid2book.schemas.base import Schema, VersionedDocument

GapKind = Literal["prerequisite", "quick_concept", "unexplained_code", "missing_errors", "outdated"]
Severity = Literal["high", "medium", "low"]


class Gap(Schema):
    """One thing a reader of the section would miss.

    A filled gap carries the text of the supplement box that answers it (``title`` and
    ``body``); the box is placed at the end of the part named by ``heading``.
    """

    id: str
    kind: GapKind
    severity: Severity
    # The heading the gap belongs to: the section title or a subsection title.
    heading: str
    # The question a reader would ask at this point.
    question: str
    # Units the gap is about (their `ref`s).
    refs: list[str] = Field(default_factory=list)
    title: str = ""
    body: str = ""

    @property
    def filled(self) -> bool:
        return bool(self.body.strip())


class SectionGaps(Schema):
    id: str
    # Digest of the prompt the gaps were found with.
    digest: str
    gaps: list[Gap] = Field(default_factory=list)


class GapsDocument(VersionedDocument):
    """``synthesis/gaps.<language>.json``: the gaps of every section, with the
    supplement boxes that fill those the ``gap_filling`` setting asks for."""

    language: str
    gap_filling: Literal["light", "thorough"]
    sections: list[SectionGaps] = Field(default_factory=list)
    generated_at: datetime

    def for_section(self, section_id: str) -> list[Gap]:
        for item in self.sections:
            if item.id == section_id:
                return list(item.gaps)
        return []
