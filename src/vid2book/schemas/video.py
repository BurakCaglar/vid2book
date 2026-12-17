"""Stage 0 output: per-video metadata and the ordered video index."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from vid2book.schemas.base import Schema, VersionedDocument, validate_video_id


class Chapter(Schema):
    start: float = Field(ge=0)
    end: float | None = Field(default=None, ge=0)
    title: str


class SubtitleTrackInfo(Schema):
    """A subtitle track a source offers, before it is downloaded."""

    language: str
    kind: Literal["manual", "auto"]
    # True when the track is in the language spoken in the video, False when it is a
    # translation, None when the source cannot tell.
    is_original: bool | None = None


class VideoMeta(VersionedDocument):
    """``videos/<video>/meta.json``. Only id, source, url and title are required."""

    video_id: str
    source: str
    url: str
    title: str
    description: str | None = None
    channel: str | None = None
    published_at: date | None = None
    duration: float | None = Field(default=None, ge=0)
    language: str | None = None
    license: str | None = None
    was_live: bool = False
    chapters: list[Chapter] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    repo_links: list[str] = Field(default_factory=list)
    subtitle_tracks: list[SubtitleTrackInfo] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    fetched_at: datetime

    _check_id = field_validator("video_id")(validate_video_id)


class VideoEntry(Schema):
    """One video of the project, in document order."""

    video_id: str
    position: int = Field(ge=1)
    title: str
    collection_title: str | None = None
    context: str | None = None

    _check_id = field_validator("video_id")(validate_video_id)


class VideoIndex(VersionedDocument):
    """``videos/index.json``: the ordered list of videos later stages iterate over."""

    entries: list[VideoEntry] = Field(default_factory=list)
