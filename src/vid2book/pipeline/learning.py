"""Stages 10b and the fact check of stage 12 (spec section 3, phase 5).

After the writing stage has made a section's draft:

- the enrichment call (only when ``pedagogy`` or the aid switches turn it on) adds the
  aids the series profile and the section call for: diagrams, tables, steppers,
  exercises, a pretest, deeper explanations, and a focus check for the report;
- the fact check handles the corrections the writer flagged, as ``fact_check`` says:
  ``off`` drops them, ``flag`` shows them as not verified, ``verify`` asks one
  independent call per flag and keeps only confirmed ones, ``audit`` also checks every
  unit of the section in one call.

Their results are kept in ``drafts/<language>/<section>.json`` with the digest of their
input, and the section file is composed from the draft and these results.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import yaml

from vid2book.config.settings import Settings, enabled_aids, forced_aids
from vid2book.document.blocks import parse_block
from vid2book.document.blocks.diagram import DiagramType
from vid2book.document.compose import (
    fence,
    headings,
    insert_blocks,
    normalize_heading,
    prose_block,
    rewrite_blocks,
)
from vid2book.document.format import RawBlock, block_refs, iter_learning_blocks, make_ref
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import prompt_digest, unit_block
from vid2book.pipeline.gaps import gap_boxes, gaps_block
from vid2book.pipeline.profile import profile_block
from vid2book.prompts import data_block, load_prompt
from vid2book.schemas import (
    FocusFinding,
    Gap,
    Insertion,
    KnowledgeUnit,
    Schema,
    SectionExtras,
    SectionLearning,
    SeriesProfile,
    Verdict,
    digest_text,
)
from vid2book.workspace import Project

ENRICH_LABEL = "enrich"
VERIFY_LABEL = "verify"
AUDIT_LABEL = "audit"

Origin = Literal["source", "model"]


# --- wire schemas (flat: every field required, no limits, no recursion) ----------------
class WireNode(Schema):
    id: str
    label: str
    detail: str
    shape: Literal["box", "round", "diamond"]
    parent: str
    group: str


class WireEdge(Schema):
    source: str
    target: str
    label: str
    reply: bool


class WireGroup(Schema):
    id: str
    label: str


class WireDiagram(Schema):
    heading: str
    title: str
    origin: Origin
    because: str
    refs: list[str]
    type: DiagramType
    direction: Literal["down", "right"]
    caption: str
    nodes: list[WireNode]
    edges: list[WireEdge]
    groups: list[WireGroup]


class WireCompare(Schema):
    heading: str
    title: str
    origin: Origin
    because: str
    refs: list[str]
    columns: list[str]
    rows: list[list[str]]


class WireStep(Schema):
    title: str
    body: str
    code: str
    language: str


class WireStepper(Schema):
    heading: str
    title: str
    origin: Origin
    because: str
    refs: list[str]
    steps: list[WireStep]


class WireExercise(Schema):
    heading: str
    title: str
    origin: Origin
    because: str
    refs: list[str]
    level: Literal["easy", "medium", "hard"]
    task: str
    hints: list[str]
    solution: str


class WireOption(Schema):
    text: str
    correct: bool
    why: str


class WireQuestion(Schema):
    prompt: str
    options: list[WireOption]
    explanation: str


class WireDeep(Schema):
    heading: str
    title: str
    because: str
    body: str


class WireFocus(Schema):
    excerpt: str
    problem: Literal["off_topic", "repeats"]
    note: str


class WireEnrichment(Schema):
    diagrams: list[WireDiagram]
    compares: list[WireCompare]
    steppers: list[WireStepper]
    exercises: list[WireExercise]
    pretest: list[WireQuestion]
    deep: list[WireDeep]
    focus: list[WireFocus]


CorrectionType = Literal["error", "outdated", "caution", "conflict"]
Confidence = Literal["high", "medium", "low"]


class WireVerdict(Schema):
    verdict: Literal["confirmed", "rejected", "unsure"]
    type: CorrectionType
    claim: str
    correct: str
    explanation: str
    confidence: Confidence
    as_of: str


class WireFinding(Schema):
    heading: str
    type: CorrectionType
    claim: str
    correct: str
    explanation: str
    confidence: Confidence
    as_of: str
    refs: list[str]


class WireAudit(Schema):
    findings: list[WireFinding]


# --- the section a step works on --------------------------------------------------------
@dataclass(frozen=True)
class SectionInput:
    id: str
    title: str
    draft: str
    units: tuple[KnowledgeUnit, ...]
    refs: frozenset[str]
    gaps: tuple[Gap, ...] = ()


def requested_aids(settings: Settings, profile: SeriesProfile | None) -> frozenset[str]:
    """Aids the enrichment call may produce: those the settings turn on that suit the
    series (profile), plus those the user switched on explicitly."""
    enabled = enabled_aids(settings)
    if profile is None:
        return enabled
    suitable = set(profile.aids) | {"focus"}
    return frozenset(name for name in enabled if name in suitable) | forced_aids(settings)


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Drop empty optional values so the stored YAML stays short."""
    return {key: value for key, value in data.items() if value not in ("", [], False, None)}


def _check_aid(
    kind: str, data: dict[str, Any], heading: str, section: SectionInput, known: set[str]
) -> list[str]:
    problems = []
    wanted = normalize_heading(heading)
    if wanted and wanted not in known:
        problems.append(f"`heading` '{heading}' is not a heading of the section.")
    if kind != "quiz" and data.get("origin") == "source" and not data.get("refs"):
        problems.append("An aid with `origin: source` cites the units in `refs`.")
    stray = sorted(set(block_refs(data)) - section.refs)
    problems += [f"Reference `{ref}` is not the `ref` of a unit of this section." for ref in stray]
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    _block, issues = parse_block(kind, text)
    return problems + issues


@dataclass(frozen=True)
class _Aid:
    name: str  # the aid (`AID_NAMES`)
    kind: str  # the block kind it becomes
    heading: str
    # A learning block's data, or the text of a prose block (a deeper explanation).
    data: dict[str, Any] | str
    reason: str


def _aids(wire: WireEnrichment, wanted: frozenset[str]) -> tuple[list[_Aid], list[FocusFinding]]:
    """Every aid of an allowed kind, and the focus findings."""
    found: list[_Aid] = []

    def common(item: WireDiagram | WireCompare | WireStepper | WireExercise) -> dict[str, Any]:
        data: dict[str, Any] = {"title": item.title.strip(), "origin": item.origin}
        if item.origin == "model":
            data["because"] = item.because.strip()
        data["refs"] = list(dict.fromkeys(item.refs))
        return data

    if "diagram" in wanted:
        for diagram in wire.diagrams:
            data = common(diagram) | {
                "type": diagram.type,
                "direction": diagram.direction,
                "caption": diagram.caption.strip(),
                "nodes": [
                    _clean(
                        {
                            "id": node.id,
                            "label": node.label,
                            "detail": node.detail,
                            "shape": "" if node.shape == "box" else node.shape,
                            "parent": node.parent,
                            "group": node.group,
                        }
                    )
                    for node in diagram.nodes
                ],
                "edges": [
                    _clean({"from": e.source, "to": e.target, "label": e.label, "reply": e.reply})
                    for e in diagram.edges
                ],
                "groups": [group.model_dump() for group in diagram.groups],
            }
            found.append(_Aid("diagram", "diagram", diagram.heading, _clean(data), diagram.because))
    if "compare" in wanted:
        for table in wire.compares:
            data = common(table) | {"columns": table.columns, "rows": table.rows}
            found.append(_Aid("compare", "compare", table.heading, _clean(data), table.because))
    if "stepper" in wanted:
        for stepper in wire.steppers:
            steps = [_clean(step.model_dump()) | {"title": step.title} for step in stepper.steps]
            data = common(stepper) | {"steps": steps}
            found.append(_Aid("stepper", "stepper", stepper.heading, _clean(data), stepper.because))
    if "exercise" in wanted:
        for exercise in wire.exercises:
            data = common(exercise) | {
                "level": exercise.level,
                "task": exercise.task.strip(),
                "hints": exercise.hints,
                "solution": exercise.solution.strip(),
            }
            found.append(
                _Aid("exercise", "exercise", exercise.heading, _clean(data), exercise.because)
            )
    if "pretest" in wanted and wire.pretest:
        questions = [
            _clean(
                {
                    "type": "mcq",
                    "prompt": question.prompt,
                    "options": [_clean(option.model_dump()) for option in question.options],
                    "explanation": question.explanation,
                }
            )
            for question in wire.pretest
        ]
        found.append(_Aid("pretest", "quiz", "", {"pretest": True, "questions": questions}, ""))
    if "deep" in wanted:
        for deep in wire.deep:
            text = prose_block("supplement", deep.title, deep.body)
            found.append(_Aid("deep", "supplement", deep.heading, text, deep.because))
    focus = []
    if "focus" in wanted:
        focus = [
            FocusFinding(excerpt=item.excerpt.strip(), problem=item.problem, note=item.note.strip())
            for item in wire.focus
        ]
    return found, focus


def _aid_problems(aid: _Aid, section: SectionInput, known: set[str]) -> list[str]:
    if isinstance(aid.data, str):  # a deeper explanation, as a supplement box
        problems = []
        wanted = normalize_heading(aid.heading)
        if wanted and wanted not in known:
            problems.append(f"`heading` '{aid.heading}' is not a heading of the section.")
        if not aid.reason.strip():
            problems.append("A deeper explanation needs `because`.")
        if len(aid.data.splitlines()) < 3:
            problems.append("A deeper explanation needs a `body`.")
        return problems
    return _check_aid(aid.kind, aid.data, aid.heading, section, known)


def _known_headings(section: SectionInput) -> set[str]:
    return {normalize_heading(text) for text in headings(section.draft)}


def check_enrichment(
    wire: WireEnrichment, section: SectionInput, wanted: frozenset[str]
) -> list[str]:
    known = _known_headings(section)
    aids, _focus = _aids(wire, wanted)
    counter: dict[str, int] = {}
    problems = []
    for aid in aids:
        counter[aid.name] = counter.get(aid.name, 0) + 1
        where = f"{aid.name} {counter[aid.name]}"
        problems += [f"{where}: {issue}" for issue in _aid_problems(aid, section, known)]
    return problems


def enrich(
    llm: LlmClient,
    section: SectionInput,
    extras: SectionExtras,
    *,
    profile: SeriesProfile | None,
    wanted: frozenset[str],
    language: str,
) -> None:
    """Run the enrichment call when its input changed; results go into ``extras``."""
    if not wanted:
        return
    order = ("diagram", "compare", "stepper", "exercise", "pretest", "deep", "focus")
    prompt = load_prompt("enrich").render(
        aids=", ".join(f"`{name}`" for name in order if name in wanted),
        language=language_name(language),
        profile=profile_block(profile),
        section=data_block("section", section.draft),
        units=data_block("units", "\n\n".join(unit_block(unit) for unit in section.units)),
        gaps=gaps_block(section.gaps, outdated=False),
    )
    digest = prompt_digest(prompt)
    if extras.enrich_digest == digest:
        return
    answer = llm.structured(
        "strong",
        prompt,
        WireEnrichment,
        label=ENRICH_LABEL,
        check=lambda wire: check_enrichment(wire, section, wanted),
        effort="medium",
        max_output_tokens=16000,
    )
    known = _known_headings(section)
    aids, focus = _aids(answer.value, wanted)
    extras.insertions, extras.dropped = [], []
    for aid in aids:
        problems = _aid_problems(aid, section, known)
        if problems:
            extras.dropped.append(f"{aid.name}: {problems[0]}")
            continue
        text = aid.data if isinstance(aid.data, str) else fence(aid.kind, aid.data)
        extras.insertions.append(
            Insertion(kind=aid.name, heading=aid.heading, text=text, reason=aid.reason)
        )
    extras.focus = focus
    extras.enrich_digest = digest


# --- fact check -------------------------------------------------------------------------
def _flag_refs(raw: RawBlock) -> list[str]:
    try:
        data = yaml.load(raw.text, Loader=yaml.BaseLoader)  # noqa: S506 - safe loader
    except yaml.YAMLError:
        return []
    return list(dict.fromkeys(block_refs(data)))


def _units_for(section: SectionInput, refs: Sequence[str]) -> list[KnowledgeUnit]:
    chosen = [u for u in section.units if make_ref(u.video_id, u.t_start) in set(refs)]
    return chosen or list(section.units)


def _videos(project: Project, units: Sequence[KnowledgeUnit]) -> str:
    lines = []
    for video_id in dict.fromkeys(unit.video_id for unit in units):
        meta = project.load_meta(video_id)
        published = meta.published_at.isoformat() if meta.published_at else "unknown"
        lines.append(f"{video_id}: {meta.title}, published {published}")
    return "\n".join(lines)


def verify_flags(
    project: Project, llm: LlmClient, section: SectionInput, extras: SectionExtras, language: str
) -> None:
    """One independent call per flag the writer raised; verdicts are kept by flag."""
    flags = [raw for raw in iter_learning_blocks(section.draft) if raw.kind == "correction"]
    known = {verdict.key: verdict for verdict in extras.verdicts}

    def check(raw: RawBlock) -> Verdict:
        key = digest_text(raw.text)
        if key in known:
            return known[key]
        refs = _flag_refs(raw)
        units = _units_for(section, refs)
        flag = raw.text + "\n\nVideos:\n" + _videos(project, units)
        prompt = load_prompt("verify").render(
            language=language_name(language),
            flag=data_block("flag", flag),
            units=data_block("units", "\n\n".join(unit_block(unit) for unit in units)),
        )
        wire = llm.structured(
            "strong", prompt, WireVerdict, label=VERIFY_LABEL, effort="medium"
        ).value
        if wire.verdict != "confirmed":
            return Verdict(key=key, confirmed=False)
        data = _clean(
            {
                "type": wire.type,
                "claim": wire.claim.strip(),
                "correct": wire.correct.strip(),
                "explanation": wire.explanation.strip(),
                "confidence": wire.confidence,
                "as_of": wire.as_of.strip(),
                "refs": refs,
            }
        )
        _block, problems = parse_block("correction", yaml.safe_dump(data, allow_unicode=True))
        if problems:
            return Verdict(key=key, confirmed=False)
        return Verdict(key=key, confirmed=True, text=fence("correction", data))

    extras.verdicts = llm.map(check, flags)


def _finding_data(finding: WireFinding) -> dict[str, Any]:
    return _clean(
        {
            "type": finding.type,
            "claim": finding.claim.strip(),
            "correct": finding.correct.strip(),
            "explanation": finding.explanation.strip(),
            "confidence": finding.confidence,
            "as_of": finding.as_of.strip(),
            "refs": list(dict.fromkeys(finding.refs)),
        }
    )


def check_audit(wire: WireAudit, section: SectionInput) -> list[str]:
    known = _known_headings(section)
    problems = []
    for number, finding in enumerate(wire.findings, start=1):
        issues = _check_aid("correction", _finding_data(finding), finding.heading, section, known)
        problems += [f"finding {number}: {issue}" for issue in issues]
    return problems


def audit(
    project: Project, llm: LlmClient, section: SectionInput, extras: SectionExtras, language: str
) -> None:
    """Check every unit of the section in one call (``fact_check: audit``)."""
    prompt = load_prompt("audit").render(
        language=language_name(language),
        section=data_block("section", "\n".join(headings(section.draft))),
        videos=data_block("videos", _videos(project, section.units)),
        units=data_block("units", "\n\n".join(unit_block(unit) for unit in section.units)),
    )
    digest = prompt_digest(prompt)
    if extras.audit_digest == digest:
        return
    answer = llm.structured(
        "strong",
        prompt,
        WireAudit,
        label=AUDIT_LABEL,
        check=lambda wire: check_audit(wire, section),
        effort="medium",
    )
    known = _known_headings(section)
    extras.audit = []
    for finding in answer.value.findings:
        data = _finding_data(finding)
        if not _check_aid("correction", data, finding.heading, section, known):
            extras.audit.append(
                Insertion(
                    kind="correction", heading=finding.heading, text=fence("correction", data)
                )
            )
    extras.audit_digest = digest


# --- composition ------------------------------------------------------------------------
_VERIFIED = re.compile(r"^(\s*)verified\s*:.*$", re.M)


def _as_flag(lines: list[str], raw: RawBlock) -> str:
    """The flagged block as written, marked not verified."""
    block = lines[raw.line - 1 : raw.end]
    inner = "\n".join(block[1:-1])
    if _VERIFIED.search(inner):
        inner = _VERIFIED.sub(r"\1verified: false", inner)
    else:
        inner += "\nverified: false"
    return "\n".join([block[0], inner, block[-1]])


def compose(
    draft: str,
    extras: SectionExtras | None,
    *,
    fact_check: str,
    aids: frozenset[str],
    gaps: Sequence[Gap] = (),
) -> tuple[str, list[str]]:
    """The section as published: the draft with the flags handled as ``fact_check``
    says, the boxes that fill its gaps, the audit's corrections and the enabled aids
    inserted. Also returns the headings that were not found (their blocks are left
    out)."""
    lines = draft.splitlines()
    verdicts = {verdict.key: verdict for verdict in extras.verdicts} if extras else {}

    def decide(raw: RawBlock) -> str | None:
        if fact_check == "off":
            return None
        if fact_check == "flag":
            return _as_flag(lines, raw)
        verdict = verdicts.get(digest_text(raw.text))
        return verdict.text if verdict is not None and verdict.confirmed else None

    body = rewrite_blocks(draft, "correction", decide)
    inserts = gap_boxes(gaps)
    if extras is None:
        return insert_blocks(body, inserts) if inserts else (body, [])
    if fact_check == "audit":
        inserts += [(item.heading, item.text) for item in extras.audit]
    chosen = [item for item in extras.insertions if item.kind in aids]
    inserts += [(item.heading, item.text) for item in chosen if item.kind != "pretest"]
    at_start = [item.text for item in chosen if item.kind == "pretest"]
    return insert_blocks(body, inserts, at_start=at_start)


def section_learning(
    section: SectionInput, extras: SectionExtras, aids: frozenset[str], fact_check: str
) -> SectionLearning:
    counts: dict[str, int] = {}
    for item in extras.insertions:
        if item.kind in aids:
            counts[item.kind] = counts.get(item.kind, 0) + 1
    report = SectionLearning(
        id=section.id,
        aids=counts,
        dropped=list(extras.dropped) if aids else [],
        focus=list(extras.focus) if "focus" in aids else [],
        flags=sum(1 for raw in iter_learning_blocks(section.draft) if raw.kind == "correction"),
    )
    if fact_check in ("verify", "audit"):
        report.confirmed = sum(1 for verdict in extras.verdicts if verdict.confirmed)
        report.rejected = len(extras.verdicts) - report.confirmed
    if fact_check == "audit":
        report.audit_findings = len(extras.audit)
    return report


def extras_digest(extras: SectionExtras) -> str:
    return digest_text(json.dumps(extras.model_dump(mode="json"), sort_keys=True))
