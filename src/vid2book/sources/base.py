"""The source interface.

The pipeline never talks to YouTube directly. Stages 0 and 1 go through a ``Source``,
which turns user input into videos, fetches metadata and media, and knows how to link
to a moment in a video. Adding a new kind of source (for example local files) means
writing one more subclass; no stage changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from vid2book.errors import SourceError
from vid2book.schemas import (
    Segment,
    SkippedVideo,
    SkipReason,
    SubtitleTrackInfo,
    VideoMeta,
)


@dataclass(frozen=True)
class ResolvedVideo:
    """A video found while resolving an input, before its metadata is fetched."""

    video_id: str
    url: str
    title: str | None = None
    collection_title: str | None = None


@dataclass
class ResolveOutcome:
    videos: list[ResolvedVideo] = field(default_factory=list)
    skipped: list[SkippedVideo] = field(default_factory=list)
    collection_title: str | None = None


@dataclass(frozen=True)
class SubtitleTrack:
    info: SubtitleTrackInfo
    segments: list[Segment]


@dataclass(frozen=True)
class EmbedInfo:
    """How an output format can embed a player that starts at a given second."""

    provider: str
    url: str


@dataclass(frozen=True)
class VideoFile:
    path: Path
    height: int | None = None


class Source(ABC):
    """A place videos come from."""

    name: ClassVar[str]
    # Prefix of the video ids this source produces: "<id_prefix>:<local id>".
    id_prefix: ClassVar[str]
    # Whether the pipeline should pause between requests (acquisition.sleep_seconds).
    throttled: ClassVar[bool] = True

    def make_id(self, local_id: str) -> str:
        return f"{self.id_prefix}:{local_id}"

    def local_id(self, video_id: str) -> str:
        prefix, _, local = video_id.partition(":")
        if prefix != self.id_prefix or not local:
            raise SourceError(f"Video id {video_id!r} does not belong to source '{self.name}'.")
        return local

    @abstractmethod
    def can_handle(self, raw: str) -> bool:
        """Whether ``raw`` (a URL or path the user typed) belongs to this source."""

    @abstractmethod
    def resolve(self, raw: str) -> ResolveOutcome:
        """Expand one input into its videos, in order."""

    @abstractmethod
    def fetch_meta(self, video: ResolvedVideo) -> VideoMeta:
        """Fetch metadata. Raises ``SourceError`` with a ``SkipReason`` when unavailable."""

    @abstractmethod
    def fetch_subtitles(
        self, meta: VideoMeta, track: SubtitleTrackInfo, work_dir: Path
    ) -> SubtitleTrack:
        """Download and parse one of the tracks listed in ``meta.subtitle_tracks``."""

    @abstractmethod
    def fetch_audio(self, meta: VideoMeta, dest_dir: Path) -> Path:
        """Download the original-language audio into ``dest_dir`` and return its path."""

    @abstractmethod
    def fetch_video(self, meta: VideoMeta, dest_dir: Path, max_height: int) -> VideoFile:
        """Download video no taller than ``max_height`` (the lowest resolution that fits)."""

    @abstractmethod
    def timestamp_url(self, video_id: str, url: str, seconds: float) -> str:
        """A clickable link that opens the video at ``seconds``; ``url`` is the address
        stored in the video's metadata."""

    def embed(self, video_id: str, url: str, seconds: float) -> EmbedInfo | None:
        """An embeddable player starting at ``seconds``; None when the source has none."""
        return None

    def tool_versions(self) -> dict[str, str]:
        """Versions of the tools this source used, recorded in the run manifest."""
        return {}


class SourceRegistry:
    """Maps user input and video ids to the source that owns them."""

    def __init__(self, sources: Iterable[Source]) -> None:
        self._sources = list(sources)
        prefixes = [source.id_prefix for source in self._sources]
        if len(set(prefixes)) != len(prefixes):
            raise ValueError("source id prefixes must be unique")

    @property
    def sources(self) -> list[Source]:
        return list(self._sources)

    def for_input(self, raw: str) -> Source:
        for source in self._sources:
            if source.can_handle(raw):
                return source
        raise SourceError(
            f"No source understands this input: {raw}",
            reason=SkipReason.UNSUPPORTED,
            hint="Pass a YouTube video or playlist URL, a local folder, or a video file.",
        )

    def for_video(self, video_id: str) -> Source:
        prefix = video_id.partition(":")[0]
        for source in self._sources:
            if source.id_prefix == prefix:
                return source
        raise SourceError(f"No source is registered for video id {video_id!r}.")
