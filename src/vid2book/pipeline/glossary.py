"""Stage 8, after the outline: the series-wide glossary and the concept map.

The glossary is made from the definition and concept units the outline keeps. It does
not depend on the order of the sections, so editing the outline does not remake it;
which section introduces a term is worked out from the outline when it is needed.
The concept map is derived from the outline and the glossary without a model call.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from vid2book.document.terms import build_concept_map, term_key
from vid2book.errors import WorkspaceError
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import load_all_units, prompt_digest
from vid2book.pipeline.reporting import Reporter
from vid2book.prompts import RenderedPrompt, data_block, load_prompt
from vid2book.schemas import (
    Glossary,
    GlossaryEntry,
    KnowledgeUnit,
    Outline,
    Schema,
    UnitType,
)
from vid2book.workspace import Project

LABEL = "glossary"
# Units per glossary call; a long playlist is handled in several calls.
_CHUNK = 300
_SOURCE_TYPES = frozenset({UnitType.DEFINITION, UnitType.CONCEPT})


class WireEntry(Schema):
    term: str
    rendering: str
    definition: str
    units: list[int]


class WireGlossary(Schema):
    entries: list[WireEntry]


@dataclass
class GlossarySummary:
    reused: bool = False
    terms: int = 0
    calls: int = 0


def check_glossary(wire: WireGlossary, unit_count: int) -> list[str]:
    problems = []
    unknown = sorted({n for entry in wire.entries for n in entry.units if not 1 <= n <= unit_count})
    if unknown:
        problems.append(
            "These unit numbers do not exist: " + ", ".join(f"#{n}" for n in unknown[:20]) + "."
        )
    empty = [entry.term for entry in wire.entries if not entry.rendering.strip()]
    if any(not entry.term.strip() for entry in wire.entries):
        problems.append("Every entry needs a term.")
    if empty:
        problems.append(f"These entries have no rendering: {', '.join(empty[:10])}.")
    return problems


def _prompts(units: list[KnowledgeUnit], language: str) -> list[RenderedPrompt]:
    prompts = []
    for start in range(0, len(units), _CHUNK):
        chunk = units[start : start + _CHUNK]
        lines = [
            f"#{number} [{unit.type.value}] " + unit.content.replace("\n", "\n    ")
            for number, unit in enumerate(chunk, start=1)
        ]
        prompts.append(
            load_prompt("glossary").render(
                language=language_name(language), units=data_block("units", "\n".join(lines))
            )
        )
    return prompts


def build_glossary(
    project: Project,
    llm: LlmClient,
    reporter: Reporter,
    *,
    outline: Outline,
    force: bool = False,
) -> GlossarySummary:
    language = outline.language
    placed = {unit for section in outline.sections for unit in section.unit_ids()}
    candidates = [
        unit for unit in load_all_units(project) if unit.id in placed and unit.type in _SOURCE_TYPES
    ]
    prompts = _prompts(candidates, language)
    digest = prompt_digest(*prompts)
    existing = project.load_glossary(language)
    if existing is not None and existing.digest == digest and not force:
        return GlossarySummary(reused=True, terms=len(existing.entries))

    chunks = [
        (prompt, candidates[index * _CHUNK : (index + 1) * _CHUNK])
        for index, prompt in enumerate(prompts)
    ]

    def work(item: tuple[RenderedPrompt, list[KnowledgeUnit]]) -> list[GlossaryEntry]:
        prompt, chunk = item

        def ids(numbers: list[int]) -> list[str]:
            return list(dict.fromkeys(chunk[n - 1].id for n in numbers if 1 <= n <= len(chunk)))

        answer = llm.structured(
            "strong",
            prompt,
            WireGlossary,
            label=LABEL,
            check=lambda wire: check_glossary(wire, len(chunk)),
            effort="medium",
            max_output_tokens=16000,
        )
        return [
            GlossaryEntry(
                term=entry.term.strip(),
                rendering=entry.rendering.strip(),
                definition=entry.definition.strip(),
                units=list(
                    dict.fromkeys(chunk[n - 1].id for n in entry.units if 1 <= n <= len(chunk))
                ),
            )
            for entry in answer.value.entries
            if entry.term.strip() and entry.rendering.strip()
        ]

    results: list[list[GlossaryEntry]] = []
    if chunks:
        with reporter.progress("Compiling the glossary", len(chunks)) as advance:
            results = llm.map(work, chunks, on_done=lambda _item: advance("glossary"))
    merged: dict[str, GlossaryEntry] = {}
    for entries in results:
        for entry in entries:
            key = term_key(entry.term)
            if key in merged:
                # The first definition wins; the units of later ones are added.
                first = merged[key]
                first.units = list(dict.fromkeys([*first.units, *entry.units]))
            else:
                merged[key] = entry
    glossary = Glossary(
        language=language,
        digest=digest,
        entries=sorted(merged.values(), key=lambda entry: term_key(entry.rendering)),
        created_at=datetime.now(tz=UTC),
    )
    project.save_glossary(glossary)
    return GlossarySummary(terms=len(glossary.entries), calls=len(chunks))


def build_synthesis(
    project: Project,
    llm: LlmClient,
    reporter: Reporter,
    *,
    force: bool = False,
) -> GlossarySummary:
    """Glossary and concept map for the approved outline."""
    outline = project.load_outline()
    if outline is None:
        raise WorkspaceError(
            f"Project '{project.name}' has no outline yet.",
            hint="Run `vid2book run outline` first.",
        )
    summary = build_glossary(project, llm, reporter, outline=outline, force=force)
    units = {unit.id: unit for unit in load_all_units(project)}
    project.save_concept_map(
        build_concept_map(outline, project.load_glossary(outline.language), units)
    )
    return summary
