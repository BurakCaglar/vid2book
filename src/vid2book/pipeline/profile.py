"""The series profile (spec section 3): one cheap call per series that says what kind of
series it is and which aids suit it. The writing and enrichment stages read it.

The profile is made from the video metadata and the topics, so editing the outline does
not redo it. The user may edit ``synthesis/profile.json``; an edited profile is never
overwritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from vid2book.config.settings import AID_NAMES
from vid2book.i18n import language_name
from vid2book.llm import LlmClient
from vid2book.pipeline.common import prompt_digest
from vid2book.pipeline.reporting import Reporter
from vid2book.prompts import RenderedPrompt, data_block, load_prompt
from vid2book.schemas import ContentType, Schema, SeriesProfile
from vid2book.workspace import Project

LABEL = "profile"
# Enough of a description to tell what a video is about.
_DESCRIPTION_CHARS = 600
_MAX_TOPICS = 120

CONTENT_TYPES = ("coding_tutorial", "conceptual_lecture", "talk", "non_software")


class WireProfile(Schema):
    content_type: ContentType
    audience: str
    subject: str
    aids: list[str]
    notes: str


@dataclass
class ProfileSummary:
    made: bool = False
    reused: bool = False
    edited: bool = False
    content_type: str = ""
    aids: list[str] | None = None


def check_profile(wire: WireProfile) -> list[str]:
    unknown = sorted(set(wire.aids) - set(AID_NAMES))
    if unknown:
        return [f"Unknown aids: {', '.join(unknown)}. Choose from: {', '.join(AID_NAMES)}."]
    return []


def _prompt(project: Project, language: str) -> RenderedPrompt:
    config = project.load_config()
    series = [f"Title: {config.title}"]
    if config.context:
        series.append(f"Topic hint from the user: {config.context}")
    if config.instructions:
        series.append(f"Instructions from the user: {config.instructions}")
    videos = []
    for number, entry in enumerate(project.load_index().entries, start=1):
        meta = project.load_meta(entry.video_id)
        line = f"{number}. {meta.title}"
        if meta.channel:
            line += f" ({meta.channel})"
        if meta.published_at:
            line += f", published {meta.published_at.isoformat()}"
        if meta.chapters:
            line += "\n   Chapters: " + "; ".join(chapter.title for chapter in meta.chapters)
        if meta.description:
            text = " ".join(meta.description.split())[:_DESCRIPTION_CHARS]
            line += f"\n   Description: {text}"
        videos.append(line)
    topics = []
    document = project.load_topics()
    for video in document.videos if document is not None else []:
        topics += [f"- {topic.title}: {topic.summary}" for topic in video.topics]
    return load_prompt("profile").render(
        language=language_name(language),
        series=data_block("series", "\n".join(series)),
        videos=data_block("videos", "\n".join(videos) or "No videos."),
        topics=data_block("topics", "\n".join(topics[:_MAX_TOPICS]) or "No topics."),
    )


def build_profile(
    project: Project, llm: LlmClient, reporter: Reporter, *, language: str, force: bool = False
) -> tuple[SeriesProfile, ProfileSummary]:
    """The series profile; reused when its input is unchanged, kept when the user edited it."""
    summary = ProfileSummary()
    # A profile that cannot be read stops the run (it may hold the user's edits); the
    # error names the file. Deleting it makes a new one.
    existing = project.load_profile()
    prompt = _prompt(project, language)
    digest = prompt_digest(prompt)
    if existing is not None and existing.edited:
        summary.reused = summary.edited = True
        reporter.info("Kept the series profile you edited.")
    elif existing is not None and existing.digest == digest and not force:
        summary.reused = True
    else:
        answer = llm.structured(
            "cheap", prompt, WireProfile, label=LABEL, check=check_profile, max_output_tokens=2000
        )
        wire = answer.value
        existing = SeriesProfile(
            language=language,
            content_type=wire.content_type,
            audience=wire.audience.strip(),
            subject=wire.subject.strip(),
            aids=[name for name in AID_NAMES if name in wire.aids],
            notes=wire.notes.strip(),
            digest=digest,
            generated_at=datetime.now(tz=UTC),
        )
        existing.content_digest = existing.editable_digest()
        project.save_profile(existing)
        summary.made = True
    summary.content_type = existing.content_type
    summary.aids = list(existing.aids)
    return existing, summary


def profile_block(profile: SeriesProfile | None) -> str:
    """The profile as prompt data."""
    if profile is None:
        return data_block("profile", "No profile.")
    lines = [
        f"Content type: {profile.content_type}",
        f"Audience: {profile.audience}",
        f"Subject: {profile.subject}",
    ]
    if profile.notes:
        lines.append(f"Notes: {profile.notes}")
    return data_block("profile", "\n".join(lines))
