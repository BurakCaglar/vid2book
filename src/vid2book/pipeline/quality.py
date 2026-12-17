"""The quality report (spec sections 5 and 14): ``reports/quality.json``.

Built from the validation results of every section, the learning report (aids and
corrections) and the token usage. The consensus ratio needs the visual stages (phase
7) and cross-language equivalence needs localization (phase 9); both stay None.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime

from vid2book.document.checks import errors
from vid2book.document.format import make_ref
from vid2book.pipeline.common import load_all_units
from vid2book.pipeline.learning import ENRICH_LABEL
from vid2book.schemas import (
    QualityMetrics,
    QualityReport,
    SectionCheck,
    SectionQuality,
)
from vid2book.workspace import Project


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def quality_metrics(project: Project, checks: Sequence[SectionCheck]) -> QualityMetrics:
    metrics = QualityMetrics(sections=len(checks))
    cited: set[str] = set()
    paragraphs = unlinked = focus = 0
    failed: Counter[str] = Counter()
    for check in checks:
        stats = check.stats
        if check.status == "passed":
            metrics.passed += 1
        elif check.status == "fixed":
            metrics.fixed += 1
        else:
            metrics.failed += 1
        cited.update(stats.cited_refs)
        paragraphs += stats.paragraphs
        unlinked += stats.unlinked
        focus += check.focus_flagged
        metrics.code_ok += stats.code.ok
        metrics.code_errors += stats.code.error
        metrics.code_unchecked += stats.code.unchecked
        metrics.forbidden_patterns += stats.patterns
        metrics.objectives += stats.objectives
        metrics.objectives_tested += stats.objectives_tested
        metrics.unjustified_additions += stats.unjustified
        failed.update(finding.check for finding in errors(check.findings))

    units = load_all_units(project)
    metrics.units = len(units)
    metrics.units_cited = sum(make_ref(unit.video_id, unit.t_start) in cited for unit in units)
    left_out = _ratio(metrics.units - metrics.units_cited, metrics.units)
    metrics.units_left_out = left_out
    metrics.unlinked_ratio = _ratio(unlinked, paragraphs)
    focused = _ratio(max(paragraphs - focus, 0), paragraphs)
    metrics.focus_ratio = focused
    metrics.code_success = _ratio(metrics.code_ok, metrics.code_ok + metrics.code_errors)
    metrics.objective_coverage = _ratio(metrics.objectives_tested, metrics.objectives)
    metrics.failed_checks = dict(sorted(failed.items()))

    learning = project.load_learning_report()
    aids = 0
    if learning is not None:
        for item in learning.sections:
            aids += sum(item.aids.values())
            metrics.corrections_flagged += item.flags
            metrics.corrections_confirmed += item.confirmed
            metrics.corrections_rejected += item.rejected
            metrics.audit_findings += item.audit_findings
    usage = project.load_usage()
    if usage is not None:
        metrics.input_tokens = sum(stage.input_tokens for stage in usage.stages.values())
        metrics.output_tokens = sum(stage.output_tokens for stage in usage.stages.values())
        enrich = usage.stages.get(ENRICH_LABEL)
        if enrich is not None and aids:
            metrics.tokens_per_aid = round((enrich.input_tokens + enrich.output_tokens) / aids, 1)
    return metrics


def build_quality_report(
    project: Project, language: str, checks: Sequence[SectionCheck]
) -> QualityReport:
    sections = [
        SectionQuality(
            id=check.section,
            status=check.status,
            edited=check.edited,
            revised=check.revised,
            errors=errors(check.findings),
            warnings=[finding for finding in check.findings if finding.level == "warning"],
            fixed=len(check.fixed),
            focus_flagged=check.focus_flagged,
            stats=check.stats,
        )
        for check in checks
    ]
    report = QualityReport(
        language=language,
        metrics=quality_metrics(project, checks),
        sections=sections,
        generated_at=datetime.now(tz=UTC),
    )
    project.save_quality_report(report)
    return report
