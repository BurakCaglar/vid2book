"""Stage 12: validation findings per section and the quality report (spec sections 5
and 14, phase 8)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from vid2book.schemas.base import Schema, VersionedDocument

CheckKind = Literal[
    # Deterministic checks.
    "format",  # references, block schemas, objectives tested by questions
    "link",  # internal links and mind-map anchors
    "timestamp",  # a reference past the end of its video
    "pattern",  # a forbidden phrase of the style guide
    "glossary",  # a term written differently from the glossary, or misrecognized
    "syntax",  # a code block that does not parse
    "unlinked",  # a paragraph tied to no unit
    # From the enrichment call (phase 5).
    "focus",  # a paragraph off topic or repeating
    # From the model check.
    "contradiction",  # the section contradicts its units
    "attribution",  # the section attributes to the video what no unit says
]
FindingLevel = Literal["error", "warning"]
SectionStatus = Literal["passed", "fixed", "failed"]


class Finding(Schema):
    """One problem a check found. Errors fail the section; warnings are reported."""

    check: CheckKind
    level: FindingLevel
    message: str
    # The text concerned, shortened (a paragraph, a phrase, a code block's first line).
    excerpt: str = ""


class CodeCounts(Schema):
    ok: int = 0
    error: int = 0
    unchecked: int = 0


class SectionStats(Schema):
    """What the metrics of the quality report are computed from, for one section."""

    paragraphs: int = 0
    unlinked: int = 0
    code: CodeCounts = Field(default_factory=CodeCounts)
    objectives: int = 0
    objectives_tested: int = 0
    patterns: int = 0
    # Blocks the model added (`origin: model`) without saying why (`because`).
    unjustified: int = 0
    # Units whose reference the section cites.
    cited_refs: list[str] = Field(default_factory=list)


class SectionCheck(VersionedDocument):
    """``drafts/<language>/<section>.check.json``: the last validation of a section.

    ``key`` is the digest of the checked text and of everything the checks depend on;
    while it is unchanged, the section is not checked again.
    """

    section: str
    language: str
    key: str
    status: SectionStatus
    # True when the text was edited by hand: it is checked but never rewritten.
    edited: bool = False
    # True when the automatic rewrite replaced the text.
    revised: bool = False
    findings: list[Finding] = Field(default_factory=list)
    # Errors of the first check that the rewrite removed.
    fixed: list[Finding] = Field(default_factory=list)
    # Paragraphs the focus check flagged in the text before the rewrite.
    focus_flagged: int = 0
    stats: SectionStats = Field(default_factory=SectionStats)
    checked_at: datetime


class SectionQuality(Schema):
    id: str
    status: SectionStatus
    edited: bool = False
    revised: bool = False
    errors: list[Finding] = Field(default_factory=list)
    warnings: list[Finding] = Field(default_factory=list)
    fixed: int = 0
    focus_flagged: int = 0
    stats: SectionStats = Field(default_factory=SectionStats)


class QualityMetrics(Schema):
    """Spec section 14. A ratio is None when there is nothing to measure it on or the
    phase that provides it is not built (consensus: phase 7; equivalence: phase 9)."""

    sections: int = 0
    passed: int = 0
    fixed: int = 0
    failed: int = 0
    # Coverage: units cited by the document, out of all units; `units_left_out` is the
    # share of units the document does not cite.
    units: int = 0
    units_cited: int = 0
    units_left_out: float | None = None
    # Paragraphs tied to no unit, out of all paragraphs.
    unlinked_ratio: float | None = None
    # Paragraphs the focus check did not flag, out of all paragraphs.
    focus_ratio: float | None = None
    code_ok: int = 0
    code_errors: int = 0
    code_unchecked: int = 0
    code_success: float | None = None
    forbidden_patterns: int = 0
    objectives: int = 0
    objectives_tested: int = 0
    objective_coverage: float | None = None
    unjustified_additions: int = 0
    corrections_flagged: int = 0
    corrections_confirmed: int = 0
    corrections_rejected: int = 0
    audit_findings: int = 0
    consensus_ratio: float | None = None
    equivalence: float | None = None
    # Failed checks of the final texts, by kind (errors only).
    failed_checks: dict[str, int] = Field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    # Tokens of the enrichment call per learning aid it added.
    tokens_per_aid: float | None = None


class QualityReport(VersionedDocument):
    """``reports/quality.json``: the validation results and the quality metrics."""

    language: str
    metrics: QualityMetrics
    sections: list[SectionQuality] = Field(default_factory=list)
    generated_at: datetime


class Judgement(Schema):
    """The LLM judge's grades for one section (evaluation only, spec section 14)."""

    section: str
    clarity: int = Field(ge=1, le=5)
    depth: int = Field(ge=1, le=5)
    accuracy: int = Field(ge=1, le=5)
    notes: str = ""


class EvaluationRecord(VersionedDocument):
    """One run of the evaluation set: the metrics of every project and the judge's
    grades, kept so releases can be compared (spec section 14)."""

    name: str
    tool_version: str
    created_at: datetime
    # Model per role and prompt versions of the run.
    models: dict[str, str] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)
    metrics: QualityMetrics
    judgements: list[Judgement] = Field(default_factory=list)
