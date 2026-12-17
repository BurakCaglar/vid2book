"""Sources: where videos come from (YouTube, local files)."""

from vid2book.config.settings import Settings
from vid2book.sources.base import (
    EmbedInfo,
    ResolvedVideo,
    ResolveOutcome,
    Source,
    SourceRegistry,
    SubtitleTrack,
    VideoFile,
)
from vid2book.sources.local import LocalSource
from vid2book.sources.youtube import YouTubeSource


def default_registry(settings: Settings) -> SourceRegistry:
    """The sources available in this release, configured from ``settings``."""
    return SourceRegistry(
        [
            YouTubeSource.from_settings(settings.acquisition),
            LocalSource.from_settings(settings.transcript),
        ]
    )


__all__ = [
    "EmbedInfo",
    "LocalSource",
    "ResolveOutcome",
    "ResolvedVideo",
    "Source",
    "SourceRegistry",
    "SubtitleTrack",
    "VideoFile",
    "YouTubeSource",
    "default_registry",
]
