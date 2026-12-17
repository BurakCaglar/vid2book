"""Phase 5 files: the series profile, per-section learning extras and their report."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Literal

from pydantic import Field

from vid2book.schemas.base import Schema, VersionedDocument

ContentType = Literal["coding_tutorial", "conceptual_lecture", "talk", "non_software"]


class SeriesProfile(VersionedDocument):
    """``synthesis/profile.json``: what kind of series this is and which aids suit it.

    The user may edit it. ``content_digest`` is the digest of the editable fields as the
    model wrote them; when the file no longer matches it, the user has edited it and the
    pipeline never overwrites it.
    """

    language: str
    content_type: ContentType
    audience: str
    subject: str
    # Enrichment aids that suit the series (names from `config.settings.AID_NAMES`).
    aids: list[str] = Field(default_factory=list)
    notes: str = ""
    # Digest of the prompt the profile was made from.
    digest: str
    content_digest: str = ""
    generated_at: datetime

    def editable_digest(self) -> str:
        fields = self.model_dump(include={"content_type", "audience", "subject", "aids", "notes"})
        text = json.dumps(fields, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    @property
    def edited(self) -> bool:
        return bool(self.content_digest) and self.content_digest != self.editable_digest()


class Insertion(Schema):
    """A block the enrichment stage adds to a section, ready to insert."""

    kind: str
    # The heading it goes under, as written in the section ("" for the section start).
    heading: str
    # The block as it appears in the section (a fenced learning block or a `:::` block).
    text: str
    reason: str = ""


class FocusFinding(Schema):
    """A paragraph the focus check found off topic or repeating (report only)."""

    excerpt: str
    problem: Literal["off_topic", "repeats"]
    note: str = ""


class Verdict(Schema):
    """The independent check of one flagged correction."""

    # Digest of the flagged block's text.
    key: str
    confirmed: bool
    # The confirmed correction as a fenced block (empty when it was not confirmed).
    text: str = ""


class SectionExtras(VersionedDocument):
    """``drafts/<language>/<section>.json``: what the enrichment and fact-check calls
    added to the section draft. Each part is kept with the digest of its input."""

    section: str
    language: str
    enrich_digest: str = ""
    insertions: list[Insertion] = Field(default_factory=list)
    focus: list[FocusFinding] = Field(default_factory=list)
    # Aids the enrichment call proposed that did not pass the checks; left out.
    dropped: list[str] = Field(default_factory=list)
    verdicts: list[Verdict] = Field(default_factory=list)
    audit_digest: str = ""
    # Corrections the audit found, as fenced blocks with the heading they go under.
    audit: list[Insertion] = Field(default_factory=list)


class SectionLearning(Schema):
    id: str
    aids: dict[str, int] = Field(default_factory=dict)
    dropped: list[str] = Field(default_factory=list)
    focus: list[FocusFinding] = Field(default_factory=list)
    flags: int = 0
    confirmed: int = 0
    rejected: int = 0
    audit_findings: int = 0


class LearningReport(VersionedDocument):
    """``reports/learning.json``: aids, focus findings and corrections per section."""

    language: str
    pedagogy: str
    fact_check: str
    aids: list[str] = Field(default_factory=list)
    sections: list[SectionLearning] = Field(default_factory=list)
    generated_at: datetime


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
