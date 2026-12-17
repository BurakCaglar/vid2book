"""What the prompts about one section share: the book around it, the reader, the
section's plan, its units and the videos they come from (stages 9 and 10)."""

from __future__ import annotations

from dataclasses import dataclass

from vid2book.config.settings import Settings
from vid2book.document.format import make_ref
from vid2book.pipeline.common import unit_block
from vid2book.prompts import data_block
from vid2book.schemas import KnowledgeUnit, Outline, OutlineSection
from vid2book.workspace import Project

_LEVELS = {
    "beginner": "new to the subject; knows basic programming, nothing about this technology",
    "intermediate": "a working developer who is new to this particular technology",
    "advanced": "an experienced developer who wants the specifics, not the basics",
}
_DEPTHS = {
    "concise": "keep the essentials; detail the units give beyond them goes into deep-dive "
    "blocks or is left out when it adds nothing",
    "standard": "cover everything the units teach at an even pace",
    "deep": "keep every detail the units give, using deep-dive blocks for the finest points",
}


@dataclass(frozen=True)
class SectionMaterial:
    """Prompt data for one section; every text field is already a tagged block."""

    book: str
    audience: str
    section: str
    units: str
    videos: str
    # The units the section draws on, in prompt order, and their references.
    used: tuple[KnowledgeUnit, ...]
    refs: frozenset[str]


def section_material(
    project: Project,
    outline: Outline,
    section: OutlineSection,
    units: dict[str, KnowledgeUnit],
    settings: Settings,
) -> SectionMaterial:
    config = project.load_config()
    position = outline.sections.index(section)
    titles = {item.id: item.title for item in outline.sections}

    book = [f"Title: {outline.title}", "Sections:"]
    for index, item in enumerate(outline.sections):
        marker = " (this section)" if index == position else ""
        book.append(f"{index + 1}. {item.title}{marker}: {item.summary}")

    audience = [
        f"Reader level: {settings.level} ({_LEVELS[settings.level]})",
        f"Depth: {settings.depth} ({_DEPTHS[settings.depth]})",
    ]
    if config.instructions:
        audience.append(f"Instructions from the user: {config.instructions}")

    spec = [f"Title: {section.title}", f"Summary: {section.summary}"]
    prerequisites = [titles[item] for item in section.prerequisites if item in titles]
    spec.append("Prerequisites: " + ("; ".join(prerequisites) if prerequisites else "none"))
    if section.subsections:
        spec.append("Subsections, in order: " + "; ".join(s.title for s in section.subsections))

    used: list[KnowledgeUnit] = []

    def group(heading: str, ids: list[str]) -> str:
        found = [units[unit_id] for unit_id in ids if unit_id in units]
        used.extend(found)
        return f"{heading}\n" + "\n".join(unit_block(unit) for unit in found)

    groups = []
    if section.units:
        groups.append(group("Units for the section as a whole:", section.units))
    groups += [
        group(f"Units for the subsection '{s.title}':", s.units) for s in section.subsections
    ]

    videos = []
    for video_id in dict.fromkeys(unit.video_id for unit in used):
        meta = project.load_meta(video_id)
        line = f"{video_id}: {meta.title}"
        if meta.channel:
            line += f", {meta.channel}"
        if meta.published_at:
            line += f", published {meta.published_at.isoformat()}"
        videos.append(line)

    return SectionMaterial(
        book=data_block("book", "\n".join(book)),
        audience="<audience>\n" + "\n".join(audience) + "\n</audience>",
        section=data_block("section", "\n".join(spec)),
        units=data_block("units", "\n\n".join(groups)),
        videos=data_block("videos", "\n".join(videos)),
        used=tuple(used),
        refs=frozenset(make_ref(unit.video_id, unit.t_start) for unit in used),
    )
