"""Stage 7 of the native engine: knowledge units from a transcript.

The transcript is cut into windows; each window is one model call. Afterwards every
unit's evidence quote is looked up in the transcript: a quote that is not there marks
the unit as unverified and lowers its confidence.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from vid2book.llm import LlmClient
from vid2book.prompts import data_block, load_prompt
from vid2book.schemas import (
    KnowledgeUnit,
    Schema,
    Segment,
    Transcript,
    UnitsDocument,
    UnitType,
    VideoMeta,
)
from vid2book.workspace.paths import video_dir_name

LABEL = "units"
# Target length of one transcript window, and how much of the previous window is
# shown for context.
WINDOW_SECONDS = 600.0
_CONTEXT_SECONDS = 60.0
# Tolerance when matching a unit's time span against its window.
_SLACK_SECONDS = 20.0
_UNVERIFIED_CONFIDENCE = 0.4
_CODE_TYPES = frozenset({UnitType.CODE, UnitType.COMMAND})
_NOT_WORD = re.compile(r"[^\w\s]", re.UNICODE)


class WireUnit(Schema):
    """A unit as the model returns it. No numeric limits: providers' schema subsets
    differ, so ranges are enforced in code."""

    type: UnitType
    t_start: float
    t_end: float
    content: str
    evidence: str
    confidence: float
    depends_on: list[int]
    language: str | None
    file_path: str | None
    is_partial: bool
    supersedes: int | None


class WireUnits(Schema):
    units: list[WireUnit]


def split_windows(segments: list[Segment], seconds: float = WINDOW_SECONDS) -> list[list[Segment]]:
    """Cut at segment boundaries into windows of roughly ``seconds``."""
    windows: list[list[Segment]] = []
    for segment in segments:
        if not windows or segment.t_start - windows[-1][0].t_start >= seconds:
            windows.append([])
        windows[-1].append(segment)
    return windows


def _normalize(text: str) -> str:
    return " ".join(_NOT_WORD.sub(" ", text.casefold()).split())


def evidence_found(evidence: str, segments: list[Segment]) -> bool:
    """Whether the quote appears in the given segments, ignoring case and punctuation."""
    needle = _normalize(evidence)
    if not needle:
        return False
    return needle in _normalize(" ".join(segment.text for segment in segments))


def _lines(segments: list[Segment]) -> str:
    return "\n".join(f"[{segment.t_start:.0f}] {segment.text}" for segment in segments)


def extract_units(
    meta: VideoMeta, transcript: Transcript, llm: LlmClient, info: str
) -> UnitsDocument:
    prompt = load_prompt("units")
    windows = split_windows(transcript.segments)
    warnings: list[str] = []

    def ask(position: int) -> list[WireUnit]:
        window = windows[position]
        previous = windows[position - 1] if position else []
        start = window[0].t_start
        context = [s for s in previous if s.t_start >= start - _CONTEXT_SECONDS]
        rendered = prompt.render(
            video_info=info,
            previous_context=data_block("previous_context", _lines(context) or "(none)"),
            transcript=data_block("transcript", _lines(window)),
        )
        answer = llm.structured(
            "strong", rendered, WireUnits, label=LABEL, effort="medium", max_output_tokens=32000
        )
        return answer.value.units

    prefix = video_dir_name(meta.video_id)
    units: list[KnowledgeUnit] = []
    unverified = dropped = 0
    for window, wire_units in zip(windows, llm.map(ask, range(len(windows))), strict=True):
        low, high = window[0].t_start, window[-1].t_end
        # Ids of the units kept from this answer, by their position in the answer.
        kept: dict[int, str] = {}
        for position, wire in enumerate(wire_units):
            if not wire.content.strip():
                dropped += 1
                continue
            t_start = min(max(wire.t_start, low), high)
            t_end = min(max(wire.t_end, t_start), high)
            if wire.t_start < low - _SLACK_SECONDS or wire.t_start > high + _SLACK_SECONDS:
                dropped += 1  # the model placed it outside the window it was given
                continue
            nearby = [
                s
                for s in window
                if s.t_end >= t_start - _SLACK_SECONDS and s.t_start <= t_end + _SLACK_SECONDS
            ]
            verified = evidence_found(wire.evidence, nearby)
            if not verified and evidence_found(wire.evidence, window):
                verified = True  # the quote is real, the times were a little off
            confidence = min(max(wire.confidence, 0.0), 1.0)
            if not verified:
                unverified += 1
                confidence = min(confidence, _UNVERIFIED_CONFIDENCE)
            is_code = wire.type in _CODE_TYPES
            unit_id = f"{prefix}-u{len(units) + 1:03d}"
            kept[position] = unit_id
            units.append(
                KnowledgeUnit(
                    id=unit_id,
                    video_id=meta.video_id,
                    t_start=t_start,
                    t_end=t_end,
                    type=wire.type,
                    content=wire.content.strip(),
                    evidence=wire.evidence.strip(),
                    evidence_verified=verified,
                    confidence=confidence,
                    depends_on=[kept[i] for i in wire.depends_on if i in kept and i < position],
                    language=wire.language if is_code else None,
                    file_path=wire.file_path if is_code else None,
                    is_partial=wire.is_partial if is_code else False,
                    supersedes=(
                        kept.get(wire.supersedes)
                        if is_code and wire.supersedes is not None and wire.supersedes < position
                        else None
                    ),
                )
            )
    if unverified:
        warnings.append(
            f"{unverified} unit(s) quote evidence that was not found in the transcript; "
            "their confidence was lowered."
        )
    if dropped:
        warnings.append(f"{dropped} unit(s) were empty or outside their window and were dropped.")
    return UnitsDocument(
        video_id=meta.video_id,
        language=transcript.language,
        units=units,
        warnings=warnings,
        created_at=datetime.now(tz=UTC),
    )
