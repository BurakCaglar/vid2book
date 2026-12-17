"""The evaluation set (spec section 14): an LLM judge grades each section, and the
quality metrics and grades of a run are stored so releases can be compared.

Not a pipeline stage: ``tests/test_evaluation.py`` runs it, on synthetic fixtures with
the fake provider in the unit tests and on real videos by hand (``pytest -m eval``).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from vid2book import __version__
from vid2book.config.settings import Settings
from vid2book.document.format import split_front_matter
from vid2book.errors import WorkspaceError
from vid2book.llm import LlmClient
from vid2book.pipeline.common import load_all_units
from vid2book.pipeline.sections import section_material
from vid2book.prompts import data_block, load_prompt
from vid2book.schemas import EvaluationRecord, Judgement, QualityReport, Schema
from vid2book.workspace import Project
from vid2book.workspace.io import write_json

LABEL = "judge"
CRITERIA = ("clarity", "depth", "accuracy")


class WireJudgement(Schema):
    clarity: int
    depth: int
    accuracy: int
    notes: str


def judgement_problems(wire: WireJudgement) -> list[str]:
    return [
        f"`{name}` must be a whole number from 1 to 5."
        for name in CRITERIA
        if not 1 <= getattr(wire, name) <= 5
    ]


def judge_sections(
    project: Project, llm: LlmClient, settings: Settings, language: str
) -> list[Judgement]:
    """Grade every published section with the rubric of ``prompts/judge.md``."""
    outline = project.load_outline()
    if outline is None:
        raise WorkspaceError(f"Project '{project.name}' has no outline yet.")
    units = {unit.id: unit for unit in load_all_units(project)}

    def grade(index: int) -> Judgement:
        section = outline.sections[index]
        material = section_material(project, outline, section, units, settings)
        text = project.section_path(language, section.id).read_text(encoding="utf-8")
        _meta, body = split_front_matter(text)
        prompt = load_prompt("judge").render(
            audience=material.audience,
            section=data_block("section", body),
            units=material.units,
        )
        answer = llm.structured(
            "strong",
            prompt,
            WireJudgement,
            label=LABEL,
            check=judgement_problems,
            effort="medium",
            max_output_tokens=2000,
        )
        wire = answer.value
        return Judgement(
            section=section.id,
            clarity=min(max(wire.clarity, 1), 5),
            depth=min(max(wire.depth, 1), 5),
            accuracy=min(max(wire.accuracy, 1), 5),
            notes=" ".join(wire.notes.split()),
        )

    return llm.map(grade, list(range(len(outline.sections))))


def average(judgements: Sequence[Judgement], criterion: str) -> float | None:
    if not judgements:
        return None
    total = sum(int(getattr(item, criterion)) for item in judgements)
    return round(total / len(judgements), 2)


def evaluation_record(
    name: str,
    report: QualityReport,
    judgements: Sequence[Judgement],
    llm: LlmClient,
) -> EvaluationRecord:
    return EvaluationRecord(
        name=name,
        tool_version=__version__,
        created_at=datetime.now(tz=UTC),
        models=llm.models_used(),
        prompts=llm.prompts_used(),
        metrics=report.metrics,
        judgements=list(judgements),
    )


def save_record(record: EvaluationRecord, directory: Path) -> Path:
    """Store a record as ``<name>-<version>-<date>.json`` in ``directory``."""
    stamp = record.created_at.strftime("%Y%m%d-%H%M%S")
    path = directory / f"{record.name}-{record.tool_version}-{stamp}.json"
    write_json(path, record)
    return path
