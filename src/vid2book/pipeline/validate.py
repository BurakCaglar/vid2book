"""Stage 12: validation (spec section 5, phase 8).

Every published section goes through the deterministic checks (``document.checks``),
the focus findings of the enrichment call, and one model call that compares it with
its units (contradictions, and content attributed to the videos that no unit has).
A section with errors is rewritten once (``revise`` prompt) and checked again; if it
still has errors it is published with a visible warning (``validation`` in its front
matter) and listed in the quality report.

A section edited by hand is checked but never rewritten. A section is checked again
only when its text or anything the checks depend on changes.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from vid2book.config.settings import Settings
from vid2book.document.checks import CheckContext, check_body, errors, excerpt_in, shorten
from vid2book.document.format import (
    BLOCK_KINDS,
    LEARNING_KINDS,
    check_section,
    join_front_matter,
    split_front_matter,
    tidy_section,
)
from vid2book.errors import WorkspaceError
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import load_all_units, prompt_digest
from vid2book.pipeline.reporting import Reporter
from vid2book.pipeline.sections import SectionMaterial, section_material
from vid2book.prompts import RenderedPrompt, data_block, load_prompt, load_text
from vid2book.schemas import (
    Finding,
    FocusFinding,
    Outline,
    OutlineSection,
    Schema,
    SectionCheck,
    SectionStats,
    SectionStatus,
    digest_text,
)
from vid2book.workspace import Project
from vid2book.workspace.io import atomic_write_text

LABEL = "validate"
REVISE_LABEL = "revise"
MAX_ISSUES = 8
# Bump when the deterministic checks change, so stored results are not reused.
CHECKS_VERSION = "1"
# A rewrite shorter than this share of the text it replaces is refused.
_MIN_LENGTH = 0.6


class WireIssue(Schema):
    kind: Literal["contradiction", "attribution"]
    excerpt: str
    refs: list[str]
    explanation: str


class WireReview(Schema):
    issues: list[WireIssue]


@dataclass
class ValidateSummary:
    checked: int = 0
    reused: int = 0
    passed: int = 0
    fixed: int = 0
    failed: int = 0
    # Sections edited by hand: checked, not rewritten.
    edited: int = 0
    checks: list[SectionCheck] = field(default_factory=list)


@dataclass(frozen=True)
class _Job:
    section: OutlineSection
    path: Path
    meta: dict[str, Any]
    body: str
    material: SectionMaterial
    context: CheckContext
    focus: tuple[FocusFinding, ...]
    edited: bool


def _digests(body: str) -> set[str]:
    # The composed text's digest is taken before the front matter is joined, which
    # strips the text; accept either form.
    return {digest_text(body), digest_text(body.strip()), digest_text(body.strip() + "\n")}


def is_generated(meta: dict[str, Any], body: str) -> bool:
    """Whether the body is the pipeline's own text (composed, or rewritten here)."""
    known = {str(meta.get("composed", "")), str(meta.get("revised", ""))} - {""}
    return bool(known & _digests(body))


def _context(project: Project, outline: Outline, language: str) -> dict[str, Any]:
    durations = {}
    misspellings: dict[str, str] = {}
    for entry in project.load_index().entries:
        duration = project.load_meta(entry.video_id).duration
        if duration:
            durations[entry.video_id] = duration
        transcript = project.load_transcript(entry.video_id)
        if transcript is not None:
            for fix in transcript.corrections:
                misspellings.setdefault(fix.wrong, fix.right)
    glossary = project.load_glossary(outline.language)
    return {
        "language": language,
        "durations": durations,
        "section_ids": frozenset(item.id for item in outline.sections),
        "glossary": tuple(glossary.entries) if glossary is not None else (),
        "misspellings": misspellings,
    }


def _review_prompt(job: _Job, body: str, language: str) -> RenderedPrompt:
    return load_prompt("validate").render(
        language=language_name(language),
        section=data_block("section", body),
        videos=job.material.videos,
        units=job.material.units,
    )


def _key(job: _Job, body: str, language: str) -> str:
    context = job.context
    parts = {
        "checks": CHECKS_VERSION,
        "review": prompt_digest(_review_prompt(job, body, language)),
        "durations": dict(sorted(context.durations.items())),
        "sections": sorted(context.section_ids),
        "glossary": [[entry.term, entry.rendering] for entry in context.glossary],
        "misspellings": dict(sorted(context.misspellings.items())),
        "focus": [item.excerpt for item in job.focus],
        "edited": job.edited,
    }
    return digest_text(json.dumps(parts, ensure_ascii=False, sort_keys=True))


def review_problems(wire: WireReview, body: str, refs: frozenset[str]) -> list[str]:
    problems = []
    if len(wire.issues) > MAX_ISSUES:
        problems.append(f"Report at most {MAX_ISSUES} issues, the most important first.")
    for number, issue in enumerate(wire.issues, start=1):
        problems += [f"issue {number}: {text}" for text in _issue_problems(issue, body, refs)]
    return problems


def _issue_problems(issue: WireIssue, body: str, refs: frozenset[str]) -> list[str]:
    problems = []
    if not excerpt_in(issue.excerpt, body):
        problems.append("`excerpt` must be copied exactly from the section.")
    problems += [
        f"Reference `{ref}` is not the `ref` of a unit of this section."
        for ref in sorted(set(issue.refs) - refs)
    ]
    if issue.kind == "contradiction" and not issue.refs:
        problems.append("A contradiction names the unit it contradicts in `refs`.")
    if not issue.explanation.strip():
        problems.append("`explanation` is empty.")
    return problems


def _review(llm: LlmClient, job: _Job, body: str, language: str) -> list[Finding]:
    """The model check; skipped for a section without units (nothing to compare)."""
    if not job.material.used:
        return []
    refs = job.material.refs
    answer = llm.structured(
        "strong",
        _review_prompt(job, body, language),
        WireReview,
        label=LABEL,
        check=lambda wire: review_problems(wire, body, refs),
        effort="medium",
        max_output_tokens=8000,
    )
    return [
        Finding(
            check=issue.kind,
            level="error",
            message=" ".join(issue.explanation.split()),
            excerpt=shorten(issue.excerpt),
        )
        for issue in answer.value.issues[:MAX_ISSUES]
        if not _issue_problems(issue, body, refs)
    ]


def _focus(job: _Job, body: str) -> list[Finding]:
    """Focus findings of the enrichment call whose paragraph is still in the text."""
    labels = {"off_topic": "is off the section's topic", "repeats": "repeats earlier text"}
    return [
        Finding(
            check="focus",
            level="error",
            message=f"The paragraph {labels[item.problem]}."
            + (f" {item.note}" if item.note else ""),
            excerpt=shorten(item.excerpt),
        )
        for item in job.focus
        if excerpt_in(item.excerpt, body)
    ]


def _check(
    llm: LlmClient, job: _Job, body: str, language: str
) -> tuple[list[Finding], SectionStats]:
    findings, stats = check_body(body, job.context)
    findings += _focus(job, body)
    findings += _review(llm, job, body, language)
    return findings, stats


def _problems_block(findings: Sequence[Finding]) -> str:
    lines = []
    for number, finding in enumerate(findings, start=1):
        line = f"{number}. {finding.check}: {finding.message}"
        if finding.excerpt:
            line += f' Text: "{finding.excerpt}"'
        lines.append(line)
    return data_block("problems", "\n".join(lines))


def _revision_problems(text: str, job: _Job, original: str) -> list[str]:
    problems = check_section(
        text,
        allowed_refs=job.material.refs,
        allowed_blocks=BLOCK_KINDS,
        allowed_learning=LEARNING_KINDS,
    )
    if len(text) < _MIN_LENGTH * len(original):
        problems.append(
            "The corrected section is much shorter than the original; fix only the listed "
            "problems and keep everything else."
        )
    return problems


def _revise(
    llm: LlmClient, job: _Job, body: str, found: Sequence[Finding], language: str
) -> str | None:
    """One rewrite that fixes the errors; None when the answer is still unusable."""
    title = job.section.title
    prompt = load_prompt("revise").render(
        style_guide=load_text("style_guide.md"),
        language=language_name(language),
        problems=_problems_block(found),
        section=data_block("section", body),
        videos=job.material.videos,
        units=job.material.units,
    )
    answer = llm.text(
        "strong",
        prompt,
        label=REVISE_LABEL,
        check=lambda text: _revision_problems(tidy_section(text, title), job, body),
        effort="high",
        max_output_tokens=32000,
    )
    if answer.problems:
        return None
    return tidy_section(answer.value, title)


def _same(finding: Finding) -> tuple[str, str, str]:
    return finding.check, finding.message, finding.excerpt


def _publish(job: _Job, body: str, check: SectionCheck) -> None:
    """Write the section with its validation result in the front matter."""
    meta = dict(job.meta)
    if check.revised:
        meta["revised"] = digest_text(body.strip())
    if check.status == "failed":
        meta["validation"] = {
            "status": "failed",
            "problems": [
                {
                    "check": finding.check,
                    "excerpt": finding.excerpt,
                    # Only the model's explanations are in the document language.
                    "note": finding.message
                    if finding.check in ("contradiction", "attribution")
                    else "",
                }
                for finding in errors(check.findings)
            ],
        }
    else:
        meta.pop("validation", None)
    if meta != job.meta or body.strip() != job.body.strip():
        atomic_write_text(job.path, join_front_matter(meta, body))


def _validate(llm: LlmClient, job: _Job, language: str) -> SectionCheck:
    findings, stats = _check(llm, job, job.body, language)
    focus_flagged = sum(finding.check == "focus" for finding in findings)
    body = job.body
    status: SectionStatus = "passed"
    revised = False
    fixed: list[Finding] = []
    first = errors(findings)
    if first:
        status = "failed"
        rewritten = None if job.edited else _revise(llm, job, body, first, language)
        if rewritten is not None:
            body, revised = rewritten, True
            findings, stats = _check(llm, job, body, language)
            remaining = {_same(finding) for finding in errors(findings)}
            fixed = [finding for finding in first if _same(finding) not in remaining]
            if not errors(findings):
                status = "fixed"
    check = SectionCheck(
        section=job.section.id,
        language=language,
        key=_key(job, body, language),
        status=status,
        edited=job.edited,
        revised=revised,
        findings=findings,
        fixed=fixed,
        focus_flagged=focus_flagged,
        stats=stats,
        checked_at=datetime.now(tz=UTC),
    )
    _publish(job, body, check)
    return check


def _jobs(project: Project, settings: Settings, language: str) -> list[_Job]:
    outline = project.load_outline()
    if outline is None:
        raise WorkspaceError(
            f"Project '{project.name}' has no outline yet.",
            hint="Run `vid2book run outline` first.",
        )
    units = {unit.id: unit for unit in load_all_units(project)}
    shared = _context(project, outline, language)
    jobs = []
    missing = []
    for section in outline.sections:
        path = project.section_path(language, section.id)
        if not path.is_file():
            missing.append(section.title)
            continue
        meta, body = split_front_matter(path.read_text(encoding="utf-8"))
        material = section_material(project, outline, section, units, settings)
        extras = project.load_extras(language, section.id)
        context = CheckContext(allowed_refs=material.refs, **shared)
        jobs.append(
            _Job(
                section=section,
                path=path,
                meta=meta,
                body=body,
                material=material,
                context=context,
                focus=tuple(extras.focus) if extras is not None else (),
                edited=not is_generated(meta, body),
            )
        )
    if missing:
        raise WorkspaceError(
            f"{len(missing)} section(s) are not written yet in '{language}': "
            + ", ".join(missing[:3])
            + ("..." if len(missing) > 3 else ""),
            hint="Run `vid2book run write`.",
        )
    return jobs


def validate_sections(
    project: Project,
    llm: LlmClient,
    settings: Settings,
    reporter: Reporter,
    *,
    language: str,
    force: bool = False,
) -> ValidateSummary:
    """Validate every published section; unchanged sections keep their last result."""
    summary = ValidateSummary()
    jobs = _jobs(project, settings, language)
    stored: dict[str, SectionCheck] = {}
    todo = []
    for job in jobs:
        previous = project.load_check(language, job.section.id)
        if not force and previous is not None and previous.key == _key(job, job.body, language):
            stored[job.section.id] = previous
        else:
            todo.append(job)
    summary.reused = len(stored)
    made: dict[str, SectionCheck] = {}
    if todo:
        with reporter.progress("Validating sections", len(todo)) as advance:
            results = llm.map(
                lambda job: _validate(llm, job, language),
                todo,
                on_done=lambda job: advance(job.section.title),
            )
        for result in results:
            project.save_check(result)
            made[result.section] = result
    summary.checked = len(made)
    summary.checks = [made.get(job.section.id) or stored[job.section.id] for job in jobs]
    for check in summary.checks:
        if check.status == "passed":
            summary.passed += 1
        elif check.status == "fixed":
            summary.fixed += 1
        else:
            summary.failed += 1
            count = len(errors(check.findings))
            reporter.warning(
                f"Section '{check.section}' failed validation ({count} problem(s)); it is "
                "published with a warning."
            )
        summary.edited += check.edited
    return summary
