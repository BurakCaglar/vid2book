"""Stage 8, first step: group the units of each video into topics.

The outline is synthesized from topics rather than from units, so a playlist of any
length fits in one synthesis call. Topics are made per video and kept with a digest of
their input: adding a video or changing one video's units redoes only that video.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from vid2book.config.settings import Settings
from vid2book.document.format import clock
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import prompt_digest, unit_notes
from vid2book.pipeline.reporting import Reporter
from vid2book.prompts import RenderedPrompt, data_block, load_prompt
from vid2book.schemas import (
    ExcludedUnit,
    KnowledgeUnit,
    Schema,
    Topic,
    TopicsDocument,
    VideoTopics,
)
from vid2book.workspace import Project
from vid2book.workspace.paths import video_dir_name

LABEL = "topics"
UNPLACED = "not placed by the outline stage"


class WireTopic(Schema):
    title: str
    summary: str
    units: list[int]


class WireExcluded(Schema):
    unit: int
    reason: str


class WireTopics(Schema):
    video_title: str
    video_summary: str
    topics: list[WireTopic]
    excluded: list[WireExcluded]


@dataclass
class TopicsSummary:
    videos: int = 0
    made: int = 0
    reused: int = 0
    topics: int = 0
    unplaced: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Job:
    video_id: str
    units: tuple[KnowledgeUnit, ...]
    prompt: RenderedPrompt
    digest: str


def check_topics(wire: WireTopics, unit_count: int) -> list[str]:
    problems = []
    if not wire.topics:
        problems.append("There are no topics.")
    mentioned = {item.unit for item in wire.excluded}
    for topic in wire.topics:
        mentioned.update(topic.units)
    valid = set(range(1, unit_count + 1))
    unknown = sorted(mentioned - valid)
    if unknown:
        listed = ", ".join(f"#{number}" for number in unknown[:20])
        problems.append(f"These unit numbers do not exist: {listed}.")
    missing = sorted(valid - mentioned)
    if missing:
        listed = ", ".join(f"#{number}" for number in missing[:40])
        more = f" and {len(missing) - 40} more" if len(missing) > 40 else ""
        problems.append(
            f"These units are neither in a topic nor excluded: {listed}{more}. "
            "Place each one or exclude it with a reason."
        )
    return problems


def to_video_topics(
    wire: WireTopics, video_id: str, units: tuple[KnowledgeUnit, ...], digest: str
) -> VideoTopics:
    """Numbers become unit ids; a unit the model left out is recorded as excluded."""

    def ids(numbers: list[int]) -> list[str]:
        return list(dict.fromkeys(units[n - 1].id for n in numbers if 1 <= n <= len(units)))

    prefix = video_dir_name(video_id)
    topics: list[Topic] = []
    for item in wire.topics:
        topic_units = ids(item.units)
        if topic_units:
            topics.append(
                Topic(
                    id=f"{prefix}-t{len(topics) + 1:02d}",
                    title=item.title.strip(),
                    summary=item.summary.strip(),
                    units=topic_units,
                )
            )
    placed = {unit for topic in topics for unit in topic.units}
    excluded = [
        ExcludedUnit(unit=units[item.unit - 1].id, reason=item.reason.strip())
        for item in wire.excluded
        if 1 <= item.unit <= len(units) and units[item.unit - 1].id not in placed
    ]
    excluded = list({item.unit: item for item in excluded}.values())
    accounted = placed | {item.unit for item in excluded}
    excluded += [
        ExcludedUnit(unit=unit.id, reason=UNPLACED) for unit in units if unit.id not in accounted
    ]
    return VideoTopics(
        video_id=video_id,
        title=wire.video_title.strip(),
        summary=wire.video_summary.strip(),
        digest=digest,
        topics=topics,
        excluded=excluded,
    )


def _job(
    project: Project, video_id: str, units: tuple[KnowledgeUnit, ...], language: str, level: str
) -> _Job:
    config = project.load_config()
    meta = project.load_meta(video_id)
    project_lines = [f"Series: {config.title}", f"Reader level: {level}"]
    if config.context:
        project_lines.append(f"Topic hint from the user: {config.context}")
    video_lines = [f"Title: {meta.title}"]
    if meta.chapters:
        video_lines.append(
            "Chapters: " + "; ".join(f"{clock(c.start)} {c.title}" for c in meta.chapters)
        )
    unit_lines = [
        f"#{number} [{unit.type.value}] ({clock(unit.t_start)}){unit_notes(unit)} "
        + unit.content.replace("\n", "\n    ")
        for number, unit in enumerate(units, start=1)
    ]
    prompt = load_prompt("topics").render(
        language=language_name(language),
        project=data_block("project", "\n".join(project_lines)),
        video=data_block("video", "\n".join(video_lines)),
        units=data_block("units", "\n".join(unit_lines)),
    )
    return _Job(video_id, units, prompt, prompt_digest(prompt))


def build_topics(
    project: Project,
    llm: LlmClient,
    settings: Settings,
    reporter: Reporter,
    *,
    language: str,
    force: bool = False,
) -> tuple[TopicsDocument, TopicsSummary]:
    """Topics for every video that has units; unchanged videos keep theirs."""
    existing = project.load_topics()
    previous = {}
    if existing is not None and existing.language == language and not force:
        previous = {video.video_id: video for video in existing.videos}
    summary = TopicsSummary()
    kept: dict[str, VideoTopics] = {}
    jobs: list[_Job] = []
    order: list[str] = []
    for entry in project.load_index().entries:
        unit_document = project.load_units(entry.video_id)
        if unit_document is None or not unit_document.units:
            continue
        order.append(entry.video_id)
        job = _job(project, entry.video_id, tuple(unit_document.units), language, settings.level)
        old = previous.get(entry.video_id)
        if old is not None and old.digest == job.digest:
            kept[entry.video_id] = old
            summary.reused += 1
        else:
            jobs.append(job)

    def work(job: _Job) -> VideoTopics:
        answer = llm.structured(
            "strong",
            job.prompt,
            WireTopics,
            label=LABEL,
            check=lambda wire: check_topics(wire, len(job.units)),
            effort="medium",
            max_output_tokens=16000,
        )
        return to_video_topics(answer.value, job.video_id, job.units, job.digest)

    if jobs:
        with reporter.progress("Grouping units into topics", len(jobs)) as advance:
            made = llm.map(work, jobs, on_done=lambda job: advance(job.video_id))
        kept.update({video.video_id: video for video in made})
        summary.made = len(made)
    document = TopicsDocument(
        language=language,
        videos=[kept[video_id] for video_id in order],
        updated_at=datetime.now(tz=UTC),
    )
    if jobs or existing is None or [v.video_id for v in existing.videos] != order:
        project.save_topics(document)
    summary.videos = len(order)
    summary.topics = sum(len(video.topics) for video in document.videos)
    summary.unplaced = [
        item.unit for video in document.videos for item in video.excluded if item.reason == UNPLACED
    ]
    return document, summary
