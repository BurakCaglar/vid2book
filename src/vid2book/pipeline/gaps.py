"""Stage 9: gap analysis (spec section 5, phase 8).

One call per section, before it is written, finds what a reader would miss: unstated
prerequisites, concepts passed over quickly, unexplained code, missing error cases and
possibly outdated APIs. ``gap_filling`` decides which gaps get a supplement box:
``light`` fills high-severity gaps, ``thorough`` also medium ones, ``none`` skips the
stage. The same call writes the boxes, so every box the model adds is tied to a gap.
``outdated`` gaps are never filled here; they go to the writer, who flags them as
corrections for the independent fact check.

Gaps across sections and repository differences need the visual stages (phase 7).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from vid2book.config.settings import Settings
from vid2book.document.compose import normalize_heading, prose_block
from vid2book.document.format import iter_lines
from vid2book.errors import WorkspaceError
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import load_all_units, prompt_digest
from vid2book.pipeline.profile import profile_block
from vid2book.pipeline.reporting import Reporter
from vid2book.pipeline.sections import section_material
from vid2book.prompts import RenderedPrompt, data_block, load_prompt, load_text
from vid2book.schemas import (
    Gap,
    GapKind,
    GapsDocument,
    OutlineSection,
    Schema,
    SectionGaps,
    SeriesProfile,
    Severity,
)
from vid2book.workspace import Project

LABEL = "gaps"
MAX_GAPS = 5
# Severities that get a supplement box, per `gap_filling` setting.
FILLED: dict[str, tuple[Severity, ...]] = {"light": ("high",), "thorough": ("high", "medium")}


class WireGap(Schema):
    kind: GapKind
    severity: Severity
    heading: str
    question: str
    refs: list[str]
    title: str
    body: str


class WireGaps(Schema):
    gaps: list[WireGap]


@dataclass
class GapsSummary:
    analyzed: int = 0
    reused: int = 0
    found: int = 0
    filled: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    # Gaps the checks left out, as "<section>: <problem>".
    dropped: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Job:
    section: OutlineSection
    prompt: RenderedPrompt
    digest: str
    refs: frozenset[str]


def _fills(gap: WireGap, levels: Sequence[str]) -> bool:
    return gap.kind != "outdated" and gap.severity in levels


def _known_headings(section: OutlineSection) -> set[str]:
    return {normalize_heading(section.title)} | {
        normalize_heading(item.title) for item in section.subsections
    }


def _body_problems(body: str) -> list[str]:
    problems = []
    for line, is_code in iter_lines(body):
        text = line.strip()
        if is_code:
            continue
        if text.startswith("#"):
            problems.append("`body` has no headings.")
        elif text.startswith(":::"):
            problems.append("`body` has no `:::` blocks.")
        elif "{t}`" in text:
            problems.append("`body` has no timestamp references.")
    return list(dict.fromkeys(problems))


def gap_problems(
    gap: WireGap, section: OutlineSection, refs: frozenset[str], levels: Sequence[str]
) -> list[str]:
    problems = []
    if normalize_heading(gap.heading) not in _known_headings(section):
        problems.append(
            f"`heading` '{gap.heading}' is neither the section title nor a subsection title."
        )
    if not gap.question.strip():
        problems.append("`question` is empty.")
    problems += [
        f"Reference `{ref}` is not the `ref` of a unit of this section."
        for ref in sorted(set(gap.refs) - refs)
    ]
    if _fills(gap, levels):
        if not gap.title.strip() or not gap.body.strip():
            problems.append(f"A {gap.severity} gap needs the `title` and `body` of its box.")
        problems += _body_problems(gap.body)
    return problems


def check_gaps(
    wire: WireGaps, section: OutlineSection, refs: frozenset[str], levels: Sequence[str]
) -> list[str]:
    problems = []
    if len(wire.gaps) > MAX_GAPS:
        problems.append(f"Report at most {MAX_GAPS} gaps, the most important first.")
    for number, gap in enumerate(wire.gaps, start=1):
        issues = gap_problems(gap, section, refs, levels)
        problems += [f"gap {number}: {issue}" for issue in issues]
    return problems


def _jobs(
    project: Project,
    settings: Settings,
    language: str,
    profile: SeriesProfile | None,
) -> list[_Job]:
    outline = project.load_outline()
    if outline is None:
        raise WorkspaceError(
            f"Project '{project.name}' has no outline yet.",
            hint="Run `vid2book run outline` first.",
        )
    units = {unit.id: unit for unit in load_all_units(project)}
    levels = FILLED[settings.gap_filling]
    filled = " or ".join(f"`{level}`" for level in levels)
    jobs = []
    for section in outline.sections:
        material = section_material(project, outline, section, units, settings)
        prompt = load_prompt("gaps").render(
            filled=filled,
            style_guide=load_text("style_guide.md"),
            language=language_name(language),
            profile=profile_block(profile),
            book=material.book,
            audience=material.audience,
            section=material.section,
            videos=material.videos,
            units=material.units,
        )
        jobs.append(_Job(section, prompt, prompt_digest(prompt), material.refs))
    return jobs


def analyze_gaps(
    project: Project,
    llm: LlmClient,
    settings: Settings,
    reporter: Reporter,
    *,
    language: str,
    profile: SeriesProfile | None = None,
    force: bool = False,
) -> tuple[GapsDocument | None, GapsSummary]:
    """The gaps of every section; a section's gaps are reused while its input is
    unchanged. Returns no document when ``gap_filling`` is ``none``."""
    summary = GapsSummary()
    if settings.gap_filling == "none":
        return None, summary
    levels = FILLED[settings.gap_filling]
    jobs = _jobs(project, settings, language, profile)
    existing = project.load_gaps(language)
    previous = {item.id: item for item in existing.sections} if existing is not None else {}
    todo = [
        job
        for job in jobs
        if force or job.section.id not in previous or previous[job.section.id].digest != job.digest
    ]
    summary.reused = len(jobs) - len(todo)

    def work(job: _Job) -> SectionGaps:
        answer = llm.structured(
            "strong",
            job.prompt,
            WireGaps,
            label=LABEL,
            check=lambda wire: check_gaps(wire, job.section, job.refs, levels),
            effort="medium",
            max_output_tokens=8000,
        )
        gaps: list[Gap] = []
        for gap in answer.value.gaps[:MAX_GAPS]:
            problems = gap_problems(gap, job.section, job.refs, levels)
            if problems:
                summary.dropped.append(f"{job.section.id}: {problems[0]}")
                continue
            fills = _fills(gap, levels)
            gaps.append(
                Gap(
                    id=f"g{len(gaps) + 1}",
                    kind=gap.kind,
                    severity=gap.severity,
                    heading=gap.heading.strip(),
                    question=gap.question.strip(),
                    refs=list(dict.fromkeys(gap.refs)),
                    title=" ".join(gap.title.split()) if fills else "",
                    body=gap.body.strip() if fills else "",
                )
            )
        return SectionGaps(id=job.section.id, digest=job.digest, gaps=gaps)

    made: dict[str, SectionGaps] = {}
    if todo:
        with reporter.progress("Finding gaps", len(todo)) as advance:
            results = llm.map(work, todo, on_done=lambda job: advance(job.section.title))
        made = {item.id: item for item in results}
    sections = [made.get(job.section.id) or previous[job.section.id] for job in jobs]
    document = GapsDocument(
        language=language,
        gap_filling=settings.gap_filling,
        sections=sections,
        generated_at=datetime.now(tz=UTC),
    )
    if todo or existing is None or existing.sections != sections:
        project.save_gaps(document)
    summary.analyzed = len(todo)
    kinds: Counter[str] = Counter()
    for item in sections:
        for gap in item.gaps:
            kinds[gap.kind] += 1
            summary.found += 1
            summary.filled += gap.filled
    summary.by_kind = dict(sorted(kinds.items()))
    for problem in summary.dropped:
        reporter.warning(f"A gap was left out ({problem}).")
    return document, summary


def gaps_block(gaps: Sequence[Gap], *, outdated: bool) -> str:
    """The gaps a later prompt should know about: the filled ones (their boxes are
    added after the text) and, with ``outdated``, the points that may be out of date."""
    lines = []
    for gap in gaps:
        if gap.filled:
            lines.append(
                f"- {gap.id}, {gap.kind}, under '{gap.heading}': {gap.question} "
                f"A box titled '{gap.title}' answers it."
            )
        elif outdated and gap.kind == "outdated":
            refs = f" Units: {', '.join(gap.refs)}." if gap.refs else ""
            lines.append(f"- {gap.id}, outdated, under '{gap.heading}': {gap.question}{refs}")
    return data_block("gaps", "\n".join(lines) or "No gaps.")


def gap_boxes(gaps: Sequence[Gap]) -> list[tuple[str, str]]:
    """The supplement boxes of the filled gaps, with the heading each goes under."""
    return [
        (gap.heading, prose_block("supplement", gap.title, gap.body)) for gap in gaps if gap.filled
    ]
