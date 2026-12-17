"""YouTube source, built on yt-dlp's Python API.

Everything yt-dlp returns (titles, descriptions, subtitle text) is untrusted data. It
is stored and later quoted, never executed or followed as instructions.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, ClassVar, Protocol
from urllib.parse import urlparse

from vid2book.config.settings import AcquisitionSettings
from vid2book.errors import SourceError
from vid2book.schemas import (
    Chapter,
    SkippedVideo,
    SkipReason,
    SubtitleTrackInfo,
    VideoMeta,
    normalize_language,
)
from vid2book.sources.base import (
    EmbedInfo,
    ResolvedVideo,
    ResolveOutcome,
    Source,
    SubtitleTrack,
    VideoFile,
)
from vid2book.subtitles import parse_subtitles
from vid2book.tools import YTDLP_UPDATE_HINT, find_js_runtime, ytdlp_version

log = logging.getLogger(__name__)

_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}
_PLACEHOLDER_TITLES = {
    "[Private video]": SkipReason.PRIVATE,
    "[Deleted video]": SkipReason.UNAVAILABLE,
}
_SHORT_VIDEO_SECONDS = 60

_COOKIES_HINT = (
    "If your account can watch it, retry with --cookies-from-browser <browser> "
    "(for example chrome or firefox)."
)

# Checked in order; the first match wins. Messages come from yt-dlp and from YouTube's
# own playability text, so matching is deliberately loose.
_ERROR_PATTERNS: list[tuple[re.Pattern[str], SkipReason, str | None]] = [
    (re.compile(r"private video|video is private", re.I), SkipReason.PRIVATE, _COOKIES_HINT),
    (
        re.compile(r"members[- ]only|join this channel|channel's members", re.I),
        SkipReason.MEMBERS_ONLY,
        _COOKIES_HINT,
    ),
    (
        re.compile(r"confirm your age|age[- ]restricted|inappropriate for some users", re.I),
        SkipReason.AGE_RESTRICTED,
        _COOKIES_HINT,
    ),
    (
        re.compile(r"in your country|geo[- ]?restricted|from your location", re.I),
        SkipReason.REGION_BLOCKED,
        None,
    ),
    (
        re.compile(r"live event will begin|premieres in|will begin in|is not yet available", re.I),
        SkipReason.LIVE,
        "Wait until the stream or premiere has finished, then run the build again.",
    ),
    (
        re.compile(
            r"rate[- ]?limit|too many requests|HTTP Error 429|not a bot|try again later", re.I
        ),
        SkipReason.RATE_LIMITED,
        "Wait a while, raise acquisition.sleep_seconds, or use --cookies-from-browser.",
    ),
    (
        re.compile(
            r"timed out|name resolution|getaddrinfo|nodename nor servname|"
            r"connection (reset|refused|aborted)|network is unreachable|urlopen error|"
            r"transporterror|remote end closed",
            re.I,
        ),
        SkipReason.NETWORK,
        "Check the internet connection and run the build again; finished videos are kept.",
    ),
    (
        re.compile(
            r"unable to extract|signature extraction|nsig|n challenge|js runtime|"
            r"please report this issue|requested format is not available",
            re.I,
        ),
        SkipReason.TOOL_OUTDATED,
        YTDLP_UPDATE_HINT,
    ),
    (
        re.compile(
            r"video (is )?unavailable|has been removed|no longer available|been terminated|"
            r"does not exist|removed by the uploader",
            re.I,
        ),
        SkipReason.UNAVAILABLE,
        None,
    ),
]

_URL = re.compile(r"https?://[^\s<>\"'\]\)]+")
_REPO = re.compile(
    r"^https?://(?:www\.)?(github\.com|gitlab\.com|bitbucket\.org|codeberg\.org)"
    r"/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
    re.I,
)
_NOT_REPO_OWNERS = {"sponsors", "orgs", "topics", "features", "about", "marketplace", "settings"}


class YtDlpClient(Protocol):
    """The part of yt-dlp the source uses; replaced by a fake in tests."""

    def extract(self, url: str, *, flat: bool) -> dict[str, Any]:
        """Return the info dict; ``flat`` lists playlist entries without visiting them."""
        ...

    def download(self, url: str, options: Mapping[str, Any]) -> dict[str, Any]:
        """Run a download with extra yt-dlp options and return the resulting info dict."""
        ...


def classify_error(message: str) -> tuple[SkipReason, str | None]:
    for pattern, reason, hint in _ERROR_PATTERNS:
        if pattern.search(message):
            return reason, hint
    return SkipReason.UNKNOWN, YTDLP_UPDATE_HINT


def _clean_message(message: str) -> str:
    message = re.sub(r"\x1b\[[0-9;]*m", "", message)
    message = re.sub(r"^ERROR:\s*", "", message.strip())
    return re.sub(r"^\[[^\]]+\]\s+\S+:\s+", "", message)


def to_source_error(exc: BaseException) -> SourceError:
    message = _clean_message(str(exc))
    reason, hint = classify_error(message)
    return SourceError(message, reason=reason, hint=hint)


class _QuietLogger:
    """Routes yt-dlp's console output into our log instead of the terminal."""

    def debug(self, message: str) -> None:
        log.debug("yt-dlp: %s", message)

    def info(self, message: str) -> None:
        log.debug("yt-dlp: %s", message)

    def warning(self, message: str) -> None:
        log.warning("yt-dlp: %s", message)

    def error(self, message: str) -> None:
        log.debug("yt-dlp error: %s", message)


class RealYtDlpClient:
    """Calls yt-dlp in-process with retry, pacing and cookie options applied."""

    def __init__(self, settings: AcquisitionSettings) -> None:
        self._settings = settings

    def _base_options(self) -> dict[str, Any]:
        settings = self._settings
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            # A watch URL that also names a playlist means that one video.
            "noplaylist": True,
            "retries": settings.retries,
            "fragment_retries": settings.retries,
            "extractor_retries": max(settings.retries, 1),
            "socket_timeout": settings.socket_timeout,
            "sleep_interval_subtitles": settings.sleep_seconds,
            "logger": _QuietLogger(),
        }
        runtime = find_js_runtime()
        if runtime is not None:
            options["js_runtimes"] = {runtime.name: {"path": runtime.path}}
        if settings.cookies_from_browser:
            options["cookiesfrombrowser"] = (settings.cookies_from_browser,)
        return options

    def _run(self, url: str, options: Mapping[str, Any], *, download: bool) -> dict[str, Any]:
        import yt_dlp

        try:
            with yt_dlp.YoutubeDL({**self._base_options(), **options}) as ydl:
                info = ydl.extract_info(url, download=download)
                sanitized = ydl.sanitize_info(info)
        except yt_dlp.utils.DownloadError as exc:
            raise to_source_error(exc) from exc
        if not isinstance(sanitized, dict):
            raise SourceError(f"yt-dlp returned no information for {url}.", hint=YTDLP_UPDATE_HINT)
        return sanitized

    def extract(self, url: str, *, flat: bool) -> dict[str, Any]:
        options = {"extract_flat": "in_playlist"} if flat else {}
        return self._run(url, options, download=False)

    def download(self, url: str, options: Mapping[str, Any]) -> dict[str, Any]:
        return self._run(url, options, download=True)


def extract_links(description: str | None) -> tuple[list[str], list[str]]:
    """Return (all links, code repository links) found in a description."""
    links: list[str] = []
    repos: list[str] = []
    for raw in _URL.findall(description or ""):
        url = raw.rstrip(".,;:!?")
        if url not in links:
            links.append(url)
        match = _REPO.match(url)
        if match and match.group(2).lower() not in _NOT_REPO_OWNERS:
            repo_name = match.group(3).removesuffix(".git")
            repo = f"https://{match.group(1).lower()}/{match.group(2)}/{repo_name}"
            if repo not in repos:
                repos.append(repo)
    return links, repos


def _published(info: Mapping[str, Any]) -> date | None:
    raw = info.get("upload_date") or info.get("release_date")
    if isinstance(raw, str) and re.fullmatch(r"\d{8}", raw):
        try:
            return date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        except ValueError:
            return None
    timestamp = info.get("timestamp")
    if isinstance(timestamp, int | float):
        return datetime.fromtimestamp(timestamp, tz=UTC).date()
    return None


def _language(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return normalize_language(value)
    except ValueError:
        return None


def _subtitle_tracks(info: Mapping[str, Any]) -> tuple[list[SubtitleTrackInfo], dict[str, str]]:
    """List manual tracks and the original-language auto caption track.

    yt-dlp also lists machine translations of the auto captions into every language;
    those are ignored. Returns the tracks and, for auto tracks, the yt-dlp key to request.
    """
    tracks: list[SubtitleTrackInfo] = []
    auto_keys: dict[str, str] = {}
    video_language = _language(info.get("language"))
    for key in info.get("subtitles") or {}:
        language = _language(key)
        if language is None or key == "live_chat":
            continue
        is_original = (
            language.split("-")[0] == video_language.split("-")[0] if video_language else None
        )
        tracks.append(SubtitleTrackInfo(language=language, kind="manual", is_original=is_original))
    automatic = info.get("automatic_captions") or {}
    # Dubbed videos carry one "-orig" caption track per audio track, so "-orig" alone
    # does not identify the spoken language; match it against the video's language.
    originals = [(key.removesuffix("-orig"), key) for key in automatic if key.endswith("-orig")]
    if video_language:
        base = video_language.split("-")[0]
        candidates = [item for item in originals if item[0].split("-")[0].lower() == base]
        if not candidates and video_language in automatic:
            candidates = [(video_language, video_language)]
    else:
        candidates = originals if len(originals) == 1 else []
    candidates = candidates[:1]
    for raw_language, key in candidates:
        language = _language(raw_language)
        if language is not None:
            tracks.append(SubtitleTrackInfo(language=language, kind="auto", is_original=True))
            auto_keys[language] = key
    return tracks, auto_keys


def _audio_languages(info: Mapping[str, Any]) -> list[str]:
    languages: list[str] = []
    for fmt in info.get("formats") or []:
        if fmt.get("vcodec") not in (None, "none") or fmt.get("acodec") in (None, "none"):
            continue
        language = fmt.get("language")
        if isinstance(language, str) and language not in languages:
            languages.append(language)
    return languages


class YouTubeSource(Source):
    name: ClassVar[str] = "youtube"
    id_prefix: ClassVar[str] = "yt"

    def __init__(self, client: YtDlpClient) -> None:
        self._client = client
        self._info: dict[str, dict[str, Any]] = {}
        self._auto_keys: dict[tuple[str, str], str] = {}

    @classmethod
    def from_settings(cls, settings: AcquisitionSettings) -> YouTubeSource:
        return cls(RealYtDlpClient(settings))

    def can_handle(self, raw: str) -> bool:
        parsed = urlparse(raw.strip())
        return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in _HOSTS

    def _watch_url(self, local_id: str) -> str:
        return f"https://www.youtube.com/watch?v={local_id}"

    def resolve(self, raw: str) -> ResolveOutcome:
        info = self._client.extract(raw, flat=True)
        outcome = ResolveOutcome()
        if info.get("_type") != "playlist":
            local_id = str(info["id"])
            self._info[local_id] = info
            outcome.videos.append(
                ResolvedVideo(self.make_id(local_id), self._watch_url(local_id), info.get("title"))
            )
            return outcome
        outcome.collection_title = info.get("title")
        for entry in info.get("entries") or []:
            if not entry:
                continue
            title = entry.get("title")
            if entry.get("_type") == "playlist" or not entry.get("id"):
                outcome.skipped.append(
                    SkippedVideo(
                        input=raw,
                        title=title,
                        reason=SkipReason.UNSUPPORTED,
                        message="Nested collection; pass the playlist URL itself.",
                    )
                )
                continue
            local_id = str(entry["id"])
            video_id = self.make_id(local_id)
            if title in _PLACEHOLDER_TITLES:
                outcome.skipped.append(
                    SkippedVideo(
                        input=raw,
                        video_id=video_id,
                        title=title,
                        reason=_PLACEHOLDER_TITLES[title],
                        message=f"The playlist lists this entry as {title}.",
                    )
                )
                continue
            outcome.videos.append(
                ResolvedVideo(video_id, self._watch_url(local_id), title, outcome.collection_title)
            )
        return outcome

    def _full_info(self, video_id: str) -> dict[str, Any]:
        local_id = self.local_id(video_id)
        if local_id not in self._info:
            self._info[local_id] = self._client.extract(self._watch_url(local_id), flat=False)
        return self._info[local_id]

    def fetch_meta(self, video: ResolvedVideo) -> VideoMeta:
        info = self._full_info(video.video_id)
        live_status = info.get("live_status")
        if live_status in ("is_live", "is_upcoming"):
            raise SourceError(
                "The stream or premiere has not finished yet.",
                reason=SkipReason.LIVE,
                hint="Wait until it has finished, then run the build again.",
            )
        description = info.get("description") or None
        links, repo_links = extract_links(description)
        tracks, auto_keys = _subtitle_tracks(info)
        for language, key in auto_keys.items():
            self._auto_keys[(video.video_id, language)] = key
        duration = info.get("duration")
        was_live = bool(info.get("was_live")) or live_status in ("was_live", "post_live")
        notes: list[str] = []
        if isinstance(duration, int | float) and duration < _SHORT_VIDEO_SECONDS:
            notes.append(f"Very short video ({int(duration)} s); its section may be thin.")
        if was_live:
            notes.append("Recording of a live stream; expect off-topic passages.")
        audio_languages = _audio_languages(info)
        if len(audio_languages) > 1:
            notes.append(
                "Several audio tracks ("
                + ", ".join(audio_languages)
                + "); the original track is used."
            )
        chapters = [
            Chapter(
                start=float(chapter.get("start_time") or 0),
                end=float(chapter["end_time"]) if chapter.get("end_time") is not None else None,
                title=str(chapter.get("title") or ""),
            )
            for chapter in info.get("chapters") or []
        ]
        return VideoMeta(
            video_id=video.video_id,
            source=self.name,
            url=self._watch_url(self.local_id(video.video_id)),
            title=str(info.get("title") or video.title or video.video_id),
            description=description,
            channel=info.get("channel") or info.get("uploader"),
            published_at=_published(info),
            duration=float(duration) if isinstance(duration, int | float) else None,
            language=_language(info.get("language")),
            license=info.get("license"),
            was_live=was_live,
            chapters=chapters,
            links=links,
            repo_links=repo_links,
            subtitle_tracks=tracks,
            notes=notes,
            fetched_at=datetime.now(tz=UTC),
        )

    def fetch_subtitles(
        self, meta: VideoMeta, track: SubtitleTrackInfo, work_dir: Path
    ) -> SubtitleTrack:
        work_dir.mkdir(parents=True, exist_ok=True)
        if track.kind == "manual":
            keys = [re.escape(track.language)]
        else:
            known = self._auto_keys.get((meta.video_id, track.language))
            keys = (
                [re.escape(known)]
                if known
                else [
                    re.escape(f"{track.language}-orig"),
                    re.escape(track.language),
                ]
            )
        info = self._client.download(
            meta.url,
            {
                "skip_download": True,
                "ignore_no_formats_error": True,
                "writesubtitles": track.kind == "manual",
                "writeautomaticsub": track.kind == "auto",
                "subtitleslangs": keys,
                "subtitlesformat": "json3/vtt/best",
                "paths": {"home": str(work_dir)},
                "outtmpl": {"default": "subtitle.%(ext)s"},
            },
        )
        requested = info.get("requested_subtitles") or {}
        files = [
            Path(entry["filepath"])
            for key, entry in sorted(
                requested.items(), key=lambda item: not item[0].endswith("-orig")
            )
            if entry.get("filepath")
        ] or sorted(work_dir.glob("subtitle.*"))
        files = [path for path in files if path.is_file()]
        if not files:
            raise SourceError(
                f"No {track.kind} subtitle track '{track.language}' could be downloaded "
                f"for {meta.video_id}."
            )
        try:
            segments = parse_subtitles(files[0].read_bytes(), files[0].suffix)
        finally:
            for path in files:
                path.unlink(missing_ok=True)
        return SubtitleTrack(track, segments)

    def _downloaded_path(self, info: Mapping[str, Any], dest_dir: Path, stem: str) -> Path:
        for item in info.get("requested_downloads") or []:
            path = item.get("filepath")
            if path and Path(path).is_file():
                return Path(path)
        matches = [path for path in sorted(dest_dir.glob(f"{stem}.*")) if path.suffix != ".part"]
        if not matches:
            raise SourceError(
                "The download finished but no file was written.", hint=YTDLP_UPDATE_HINT
            )
        return matches[0]

    def fetch_audio(self, meta: VideoMeta, dest_dir: Path) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        # yt-dlp's default format sorting already prefers the original-language track.
        info = self._client.download(
            meta.url,
            {
                "format": "bestaudio/best",
                "paths": {"home": str(dest_dir)},
                "outtmpl": {"default": "audio.%(ext)s"},
                "overwrites": True,
            },
        )
        return self._downloaded_path(info, dest_dir, "audio")

    def fetch_video(self, meta: VideoMeta, dest_dir: Path, max_height: int) -> VideoFile:
        dest_dir.mkdir(parents=True, exist_ok=True)
        selector = f"bestvideo[height<={max_height}]/best[height<={max_height}]/worstvideo/worst"
        info = self._client.download(
            meta.url,
            {
                "format": selector,
                "paths": {"home": str(dest_dir)},
                "outtmpl": {"default": "video.%(ext)s"},
                "overwrites": True,
            },
        )
        height = info.get("height")
        return VideoFile(
            self._downloaded_path(info, dest_dir, "video"),
            int(height) if isinstance(height, int | float) else None,
        )

    def timestamp_url(self, video_id: str, url: str, seconds: float) -> str:
        return f"{self._watch_url(self.local_id(video_id))}&t={max(int(seconds), 0)}s"

    def embed(self, video_id: str, url: str, seconds: float) -> EmbedInfo | None:
        local_id = self.local_id(video_id)
        return EmbedInfo(
            provider=self.name,
            url=f"https://www.youtube-nocookie.com/embed/{local_id}?start={max(int(seconds), 0)}",
        )

    def tool_versions(self) -> dict[str, str]:
        return {"yt-dlp": ytdlp_version()}
