"""Stage 8: the outline, synthesized from the topics of every video.

The model arranges topics, not units: each video's units were grouped into topics
first (``pipeline.topics``), so the call stays small for a playlist of any length.
The stored outline still lists unit ids, which keeps it editable by hand and is what
the writing stage reads.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from vid2book.config.settings import Settings
from vid2book.document.format import clock
from vid2book.errors import ConfigError, Vid2BookError
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import load_all_units
from vid2book.pipeline.reporting import Reporter
from vid2book.pipeline.topics import UNPLACED, TopicsSummary, build_topics
from vid2book.prompts import data_block, load_prompt
from vid2book.schemas import (
    ExcludedUnit,
    KnowledgeUnit,
    Outline,
    OutlineSection,
    OutlineSubsection,
    Schema,
    Topic,
    TopicsDocument,
)
from vid2book.workspace import Project, slugify

LABEL = "outline"
Mode = Literal["book", "per-video"]

# Mode-specific rules of the outline prompt; they are part of `prompts/outline.md`,
# so bump that file's version when they change.
_MODE_RULES: dict[str, str] = {
    "book": (
        "- Organize by concept, never by the order of the videos. When a subject starts "
        "in one video and is finished in another, its topics meet in one section. Topics "
        "of different videos that teach the same thing go into the same subsection.\n"
        "- A section normally combines 2 to 8 topics. Do not open a section for a single "
        "small topic; merge it where it fits best.\n"
        "- Video chapters are hints about where subjects change. They do not bind you."
    ),
    "per-video": (
        "- Make exactly one section per video, in the order of the videos: section 1 is "
        "video 1, section 2 is video 2, and so on. A section uses only topics of its own "
        "video, and every topic of the video goes into its section.\n"
        "- Title each section after what its video teaches. Prerequisites may point to "
        "any earlier video's section whose ideas the video relies on."
    ),
}


class WireSubsection(Schema):
    title: str
    topics: list[int]


class WireSection(Schema):
    title: str
    summary: str
    topics: list[int]
    subsections: list[WireSubsection]
    prerequisites: list[int]


class WireOutline(Schema):
    title: str
    sections: list[WireSection]


@dataclass
class OutlineSummary:
    reused: bool = False
    approved: bool = True
    sections: int = 0
    units: int = 0
    excluded: int = 0
    unplaced: int = 0
    topics: TopicsSummary = field(default_factory=TopicsSummary)


@dataclass(frozen=True)
class TopicRef:
    number: int
    video_id: str
    video_position: int
    topic: Topic


def _section_topics(section: WireSection) -> list[int]:
    return [*section.topics, *(n for sub in section.subsections for n in sub.topics)]


def check_outline(wire: WireOutline, topics: list[TopicRef], mode: Mode) -> list[str]:
    problems = []
    if not wire.sections:
        problems.append("The outline has no sections.")
    mentioned = {n for section in wire.sections for n in _section_topics(section)}
    valid = set(range(1, len(topics) + 1))
    unknown = sorted(mentioned - valid)
    if unknown:
        listed = ", ".join(f"T{number}" for number in unknown[:20])
        problems.append(f"These topic numbers do not exist: {listed}.")
    missing = sorted(valid - mentioned)
    if missing:
        listed = ", ".join(f"T{number}" for number in missing[:40])
        more = f" and {len(missing) - 40} more" if len(missing) > 40 else ""
        problems.append(f"These topics are not in any section: {listed}{more}. Place each one.")
    if mode == "per-video":
        videos = list(dict.fromkeys(ref.video_position for ref in topics))
        if len(wire.sections) != len(videos):
            problems.append(
                f"There must be exactly one section per video: {len(videos)} sections, "
                f"not {len(wire.sections)}."
            )
        for position, (section, video) in enumerate(zip(wire.sections, videos, strict=False), 1):
            foreign = sorted(
                f"T{n}"
                for n in set(_section_topics(section)) & valid
                if topics[n - 1].video_position != video
            )
            if foreign:
                problems.append(
                    f"Section {position} must use only topics of video {video}; "
                    f"remove {', '.join(foreign[:10])}."
                )
    return problems


def _topic_refs(project: Project, topics: TopicsDocument) -> list[TopicRef]:
    positions = {entry.video_id: entry.position for entry in project.load_index().entries}
    refs: list[TopicRef] = []
    for video in topics.videos:
        for topic in video.topics:
            refs.append(
                TopicRef(len(refs) + 1, video.video_id, positions.get(video.video_id, 0), topic)
            )
    return refs


def to_outline(
    wire: WireOutline,
    topics: list[TopicRef],
    document: TopicsDocument,
    units: list[KnowledgeUnit],
    *,
    language: str,
    mode: Mode,
    approved: bool,
) -> Outline:
    """Topic numbers become unit ids. Units of a topic the model left out, and units
    excluded while making topics, are recorded as excluded rather than lost."""

    def ids(numbers: list[int]) -> list[str]:
        found = [u for n in numbers if 1 <= n <= len(topics) for u in topics[n - 1].topic.units]
        return list(dict.fromkeys(found))

    videos = list(dict.fromkeys(ref.video_id for ref in topics))
    sections: list[OutlineSection] = []
    kept: dict[int, str] = {}
    for position, item in enumerate(wire.sections, start=1):
        subsections = [
            OutlineSubsection(title=sub.title.strip(), units=ids(sub.topics))
            for sub in item.subsections
        ]
        subsections = [sub for sub in subsections if sub.units]
        section_units = ids(item.topics)
        if not section_units and not subsections:
            continue  # nothing to write the section from
        section_id = (
            f"{len(sections) + 1:02d}-{slugify(item.title, max_length=40, fallback='section')}"
        )
        kept[position] = section_id
        video = None
        if mode == "per-video":
            owners = {
                topics[n - 1].video_id for n in _section_topics(item) if 1 <= n <= len(topics)
            }
            video = owners.pop() if len(owners) == 1 else None
            if video is None and position <= len(videos):
                video = videos[position - 1]
        sections.append(
            OutlineSection(
                id=section_id,
                title=item.title.strip(),
                summary=item.summary.strip(),
                units=section_units,
                subsections=subsections,
                prerequisites=[kept[n] for n in item.prerequisites if n in kept and n < position],
                video=video,
            )
        )
    placed = {unit_id for section in sections for unit_id in section.unit_ids()}
    excluded = [
        item for video in document.videos for item in video.excluded if item.unit not in placed
    ]
    accounted = placed | {item.unit for item in excluded}
    excluded += [
        ExcludedUnit(unit=unit.id, reason=UNPLACED) for unit in units if unit.id not in accounted
    ]
    return Outline(
        title=wire.title.strip(),
        language=language,
        mode=mode,
        approved=approved,
        sections=sections,
        excluded=excluded,
        created_at=datetime.now(tz=UTC),
    )


def outline_problems(outline: Outline, unit_ids: set[str]) -> list[str]:
    """What makes a hand-edited outline unusable for writing."""
    problems = []
    if not outline.sections:
        problems.append("The outline has no sections.")
    counts = Counter(section.id for section in outline.sections)
    for section_id, count in counts.items():
        if count > 1:
            problems.append(f"Section id '{section_id}' is used {count} times.")
    seen: set[str] = set()
    for section in outline.sections:
        if slugify(section.id, max_length=80, fallback="") != section.id:
            problems.append(
                f"Section id '{section.id}' must be lower case letters, digits and hyphens."
            )
        if not section.unit_ids():
            problems.append(f"Section '{section.id}' has no units.")
        unknown = [unit for unit in section.unit_ids() if unit not in unit_ids]
        if unknown:
            problems.append(
                f"Section '{section.id}' lists unknown units: {', '.join(unknown[:5])}."
            )
        for item in section.prerequisites:
            if item not in seen:
                problems.append(
                    f"Section '{section.id}' has prerequisite '{item}', which is not an "
                    "earlier section."
                )
        seen.add(section.id)
    return problems


def unaccounted_units(outline: Outline, unit_ids: set[str]) -> list[str]:
    """Units neither placed nor excluded, e.g. after a hand edit removed a section."""
    accounted = {u for s in outline.sections for u in s.unit_ids()}
    accounted |= {item.unit for item in outline.excluded}
    return sorted(unit_ids - accounted)


def _summary(outline: Outline, **extra: object) -> OutlineSummary:
    summary = OutlineSummary(
        approved=outline.approved,
        sections=len(outline.sections),
        units=len({unit for section in outline.sections for unit in section.unit_ids()}),
        excluded=len(outline.excluded),
    )
    for key, value in extra.items():
        setattr(summary, key, value)
    return summary


def build_outline(
    project: Project,
    llm: LlmClient,
    settings: Settings,
    reporter: Reporter,
    *,
    language: str,
    force: bool = False,
) -> OutlineSummary:
    existing = None if force else project.load_outline()
    if existing is not None:
        # An existing outline may carry the user's edits; only `run outline` replaces it.
        if existing.mode != settings.mode:
            raise ConfigError(
                f"The outline was made for the '{existing.mode}' mode, but the project is "
                f"now set to '{settings.mode}'.",
                hint="Run `vid2book run outline` to build a new outline (hand edits to "
                f"{project.outline_path.name} are replaced), or set the mode back.",
            )
        return _summary(existing, reused=True)
    units = load_all_units(project)
    if not units:
        raise Vid2BookError(
            "There are no knowledge units to build a document from.",
            hint="The videos may have no usable transcript; check `vid2book status`.",
        )
    topics_document, topics_summary = build_topics(
        project, llm, settings, reporter, language=language, force=False
    )
    refs = _topic_refs(project, topics_document)
    if not refs:
        raise Vid2BookError(
            "No topics could be formed from the knowledge units.",
            hint="Run `vid2book run outline` again; see reports and `vid2book status`.",
        )
    config = project.load_config()
    entries = project.load_index().entries
    by_video = {video.video_id: video for video in topics_document.videos}

    project_lines = [f"Working title: {config.title}", f"Reader level: {settings.level}"]
    if config.context:
        project_lines.append(f"Topic hint from the user: {config.context}")
    video_lines = []
    for entry in entries:
        if entry.video_id not in by_video:
            continue
        meta = project.load_meta(entry.video_id)
        line = f"Video {entry.position}: {meta.title} ({by_video[entry.video_id].title})"
        if meta.chapters:
            line += " | chapters: " + "; ".join(
                f"{clock(chapter.start)} {chapter.title}" for chapter in meta.chapters
            )
        video_lines.append(line)
    unit_index = {unit.id: unit for unit in units}
    topic_lines = []
    for ref in refs:
        members = [unit_index[u] for u in ref.topic.units if u in unit_index]
        start = min((u.t_start for u in members), default=0.0)
        end = max((u.t_end for u in members), default=0.0)
        types = Counter(u.type.value for u in members)
        kinds = ", ".join(f"{name} {count}" for name, count in types.most_common())
        topic_lines.append(
            f"T{ref.number} (video {ref.video_position}, {clock(start)}-{clock(end)}, "
            f"{len(members)} units: {kinds}) {ref.topic.title}: {ref.topic.summary}"
        )
    rendered = load_prompt("outline").render(
        language=language_name(language),
        mode_rules=_MODE_RULES[settings.mode],
        project=data_block("project", "\n".join(project_lines)),
        videos=data_block("videos", "\n".join(video_lines)),
        topics=data_block("topics", "\n".join(topic_lines)),
    )
    with reporter.progress("Synthesizing the outline", 1) as advance:
        answer = llm.structured(
            "strong",
            rendered,
            WireOutline,
            label=LABEL,
            check=lambda wire: check_outline(wire, refs, settings.mode),
            effort="high",
            max_output_tokens=32000,
        )
        advance(config.title)
    outline = to_outline(
        answer.value,
        refs,
        topics_document,
        units,
        language=language,
        mode=settings.mode,
        approved=not settings.outline_pause,
    )
    if not outline.sections:
        raise Vid2BookError(
            "The outline stage produced no usable section.",
            hint="Run `vid2book run outline` again.",
        )
    project.save_outline(outline)
    unplaced = sum(1 for item in outline.excluded if item.reason == UNPLACED)
    if unplaced:
        reporter.warning(
            f"{unplaced} unit(s) were not placed in any section; they are listed as excluded "
            f"in {project.outline_path.name}."
        )
    return _summary(outline, unplaced=unplaced, topics=topics_summary)


def review_outline(project: Project) -> tuple[Outline | None, list[str], list[str]]:
    """Read ``outline.yaml`` as the user left it: the outline (None if it cannot be
    read), the problems that block writing, and the units it no longer accounts for."""
    try:
        outline = project.load_outline()
    except Vid2BookError as exc:
        return None, [exc.message], []
    if outline is None:
        return None, [f"{project.outline_path} does not exist."], []
    unit_ids = {unit.id for unit in load_all_units(project)}
    return outline, outline_problems(outline, unit_ids), unaccounted_units(outline, unit_ids)
