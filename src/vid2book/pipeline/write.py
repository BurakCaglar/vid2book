"""Stage 10: write each section, in the document language, from its own units.

The writer's text is kept as a draft (``drafts/<language>/``); the published section
adds what the enrichment and fact-check steps produce (``pipeline.learning``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from vid2book.config.settings import Settings
from vid2book.document.format import (
    FORMAT_VERSION,
    check_section,
    iter_learning_blocks,
    join_front_matter,
    split_front_matter,
    tidy_section,
)
from vid2book.document.terms import introduced_in, mentions
from vid2book.errors import WorkspaceError
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import load_all_units, prompt_digest
from vid2book.pipeline.gaps import gaps_block
from vid2book.pipeline.learning import (
    SectionInput,
    audit,
    compose,
    enrich,
    extras_digest,
    requested_aids,
    section_learning,
    verify_flags,
)
from vid2book.pipeline.profile import profile_block
from vid2book.pipeline.reporting import Reporter
from vid2book.pipeline.sections import section_material
from vid2book.prompts import RenderedPrompt, data_block, load_prompt, load_text
from vid2book.schemas import (
    Gap,
    GapsDocument,
    Glossary,
    KnowledgeUnit,
    LearningReport,
    Outline,
    OutlineSection,
    SectionExtras,
    SectionLearning,
    SectionReport,
    SeriesProfile,
    WriteReport,
    digest_text,
)
from vid2book.workspace import Project
from vid2book.workspace.io import atomic_write_text

LABEL = "write"


@dataclass
class WriteSummary:
    written: int = 0
    reused: int = 0
    with_problems: list[str] = field(default_factory=list)
    learning: LearningReport | None = None


@dataclass(frozen=True)
class _Job:
    section: OutlineSection
    prompt: RenderedPrompt
    refs: frozenset[str]
    digest: str
    units: tuple[KnowledgeUnit, ...]
    gaps: tuple[Gap, ...]


def _job(
    project: Project,
    outline: Outline,
    section: OutlineSection,
    units: dict[str, KnowledgeUnit],
    settings: Settings,
    language: str,
    glossary: Glossary | None,
    profile: SeriesProfile | None,
    gaps: tuple[Gap, ...],
) -> _Job:
    material = section_material(project, outline, section, units, settings)
    terms = []
    texts = [unit.content for unit in material.used]
    own = {unit.id for unit in material.used}
    for entry in glossary.entries if glossary is not None else []:
        if not (own & set(entry.units)) and not any(mentions(text, entry) for text in texts):
            continue
        home = introduced_in(entry, outline, units)
        if home is None or home.id == section.id:
            where = "introduced here"
        else:
            where = f"introduced in the section '{home.title}'"
        terms.append(
            f"- term: {entry.term}; write as: {entry.rendering}; {where}; "
            f"meaning: {entry.definition}"
        )

    prompt = load_prompt("write").render(
        style_guide=load_text("style_guide.md"),
        profile=profile_block(profile),
        language=language_name(language),
        book=material.book,
        audience=material.audience,
        section=material.section,
        glossary=data_block("glossary", "\n".join(terms) or "No glossary terms."),
        videos=material.videos,
        units=material.units,
        gaps=gaps_block(gaps, outdated=True),
    )
    digest = prompt_digest(prompt)
    return _Job(section, prompt, material.refs, digest, material.used, gaps)


def write_sections(
    project: Project,
    llm: LlmClient,
    settings: Settings,
    reporter: Reporter,
    *,
    language: str,
    profile: SeriesProfile | None = None,
    gaps: GapsDocument | None = None,
    force: bool = False,
) -> WriteSummary:
    """Write each section's draft (reused when its input is unchanged), then enrich it,
    check its corrections and compose the published section."""
    outline = project.load_outline()
    if outline is None:
        raise WorkspaceError(
            f"Project '{project.name}' has no outline yet.",
            hint="Run `vid2book run outline` first.",
        )
    units = {unit.id: unit for unit in load_all_units(project)}
    glossary = project.load_glossary(outline.language)
    summary = WriteSummary()
    all_jobs: list[_Job] = []
    jobs: list[_Job] = []
    for section in outline.sections:
        own_gaps = tuple(gaps.for_section(section.id)) if gaps is not None else ()
        job = _job(
            project, outline, section, units, settings, language, glossary, profile, own_gaps
        )
        all_jobs.append(job)
        path = project.draft_path(language, section.id)
        if not force and path.is_file():
            meta, _body = split_front_matter(path.read_text(encoding="utf-8"))
            # Reuse a draft only if it was written from exactly the same input.
            if meta.get("source") == job.digest:
                summary.reused += 1
                continue
        jobs.append(job)

    def work(job: _Job) -> SectionReport:
        title = job.section.title
        answer = llm.text(
            "strong",
            job.prompt,
            label=LABEL,
            check=lambda text: check_section(tidy_section(text, title), allowed_refs=job.refs),
            effort="high",
            max_output_tokens=32000,
        )
        body = tidy_section(answer.value, title)
        meta = {
            "format": FORMAT_VERSION,
            "id": job.section.id,
            "title": title,
            "language": language,
            "source": job.digest,
        }
        atomic_write_text(
            project.draft_path(language, job.section.id), join_front_matter(meta, body)
        )
        return SectionReport(id=job.section.id, attempts=answer.attempts, problems=answer.problems)

    reports: list[SectionReport] = []
    if jobs:
        with reporter.progress("Writing sections", len(jobs)) as advance:
            reports = llm.map(work, jobs, on_done=lambda job: advance(job.section.title))
    summary.written = len(reports)
    for report in reports:
        if report.problems:
            summary.with_problems.append(report.id)
            reporter.warning(
                f"Section '{report.id}' still has format problems after a retry: "
                + " ".join(report.problems[:2])
            )
    project.save_write_report(
        WriteReport(language=language, sections=reports, generated_at=datetime.now(tz=UTC))
    )
    summary.learning = _learn(project, llm, settings, reporter, all_jobs, language, profile)
    return summary


def _learn(
    project: Project,
    llm: LlmClient,
    settings: Settings,
    reporter: Reporter,
    jobs: list[_Job],
    language: str,
    profile: SeriesProfile | None,
) -> LearningReport:
    """Enrichment and fact check for every section, then the published section files."""
    aids = requested_aids(settings, profile)
    fact_check = settings.fact_check
    inputs = []
    for job in jobs:
        _meta, draft = split_front_matter(
            project.draft_path(language, job.section.id).read_text(encoding="utf-8")
        )
        inputs.append(
            SectionInput(job.section.id, job.section.title, draft, job.units, job.refs, job.gaps)
        )

    def work(section: SectionInput) -> SectionLearning:
        extras = project.load_extras(language, section.id) or SectionExtras(
            section=section.id, language=language
        )
        before = extras_digest(extras)
        enrich(llm, section, extras, profile=profile, wanted=aids, language=language)
        if fact_check in ("verify", "audit"):
            verify_flags(project, llm, section, extras, language)
        if fact_check == "audit":
            audit(project, llm, section, extras, language)
        if extras_digest(extras) != before:
            project.save_extras(extras)
        body, missing = compose(
            section.draft, extras, fact_check=fact_check, aids=aids, gaps=section.gaps
        )
        for heading in missing:  # pragma: no cover - the checks only keep known headings
            reporter.warning(f"Section '{section.id}': no heading '{heading}' for an aid.")
        _publish(project, language, section, body)
        return section_learning(section, extras, aids, fact_check)

    # A progress bar only when a model may be asked: aids, an audit, or flags to verify.
    flagged = any(
        raw.kind == "correction" for item in inputs for raw in iter_learning_blocks(item.draft)
    )
    steps = bool(aids) or fact_check == "audit" or (fact_check == "verify" and flagged)
    if steps and inputs:
        with reporter.progress("Enriching and checking sections", len(inputs)) as advance:
            sections = llm.map(work, inputs, on_done=lambda section: advance(section.title))
    else:
        sections = [work(section) for section in inputs]
    report = LearningReport(
        language=language,
        pedagogy=settings.pedagogy,
        fact_check=fact_check,
        aids=sorted(aids),
        sections=sections,
        generated_at=datetime.now(tz=UTC),
    )
    project.save_learning_report(report)
    for item in sections:
        for dropped in item.dropped:
            reporter.warning(f"Section '{item.id}': an aid was left out ({dropped}).")
    return report


def _publish(project: Project, language: str, section: SectionInput, body: str) -> None:
    """Write the section file unless it already holds this exact result. A section the
    user edited by hand is therefore only replaced when its draft or extras change."""
    path = project.section_path(language, section.id)
    composed = digest_text(body)
    draft_meta, _draft = split_front_matter(
        project.draft_path(language, section.id).read_text(encoding="utf-8")
    )
    if path.is_file():
        meta, _old = split_front_matter(path.read_text(encoding="utf-8"))
        if meta.get("composed") == composed and meta.get("source") == draft_meta.get("source"):
            return
    meta = {
        "format": FORMAT_VERSION,
        "id": section.id,
        "title": section.title,
        "language": language,
        "source": draft_meta.get("source", ""),
        "composed": composed,
    }
    atomic_write_text(path, join_front_matter(meta, body))
