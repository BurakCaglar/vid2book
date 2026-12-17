"""Local video and audio files: one file, or a folder of them (a downloaded course).

Files are read where they are. They are never copied, moved or deleted: media the
pipeline needs (audio for speech recognition, video for frames) is linked into the
workspace with a symbolic link. Subtitles come from sidecar files next to each video
(``Lesson.srt``, ``Lesson_en.srt``, ``Lesson.en.vtt``), or in a subtitle folder beside it
(``subs/Lesson.en.srt``).
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlsplit
from urllib.request import url2pathname

from vid2book.config.settings import TranscriptSettings
from vid2book.errors import SourceError
from vid2book.schemas import SkipReason, SubtitleTrackInfo, VideoMeta, normalize_language
from vid2book.schemas.base import LANGUAGE_PATTERN, base_language
from vid2book.sources.base import (
    EmbedInfo,
    ResolvedVideo,
    ResolveOutcome,
    Source,
    SubtitleTrack,
    VideoFile,
)
from vid2book.subtitles import parse_subtitles
from vid2book.tools import find_executable
from vid2book.workspace.paths import slugify

MEDIA_SUFFIXES = frozenset(
    {".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".mp3", ".m4a", ".wav", ".ogg", ".flac"}
)
SUBTITLE_SUFFIXES = frozenset({".srt", ".vtt"})
# Folders next to a video that downloaded courses keep its subtitle files in.
SUBTITLE_FOLDERS = frozenset({"sub", "subs", "subtitle", "subtitles", "caption", "captions"})

_DIGITS = re.compile(r"(\d+)")
_LEADING_NUMBER = re.compile(r"^\d+")
_NUMBER_PREFIX = re.compile(r"^\d+[\s._-]*")
_LANGUAGE_SEPARATORS = "._- "
_SOURCE_LANG_HINT = "Pass --source-lang with the language spoken in the videos, e.g. en."


def is_media_file(path: Path) -> bool:
    return path.suffix.lower() in MEDIA_SUFFIXES


def _natural_key(path: Path) -> list[tuple[int, str]]:
    key: list[tuple[int, str]] = []
    for part in path.parts:
        for index, token in enumerate(_DIGITS.split(part)):
            key.append((int(token), "") if index % 2 else (-1, token.casefold()))
    return key


def _is_hidden(name: str) -> bool:
    return name.startswith(".")


def _media_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for directory, subdirs, files in os.walk(root, followlinks=False):
        subdirs[:] = [name for name in subdirs if not _is_hidden(name)]
        for name in files:
            path = Path(directory, name)
            if _is_hidden(name) or not is_media_file(path):
                continue
            # A symbolic link may point anywhere; only follow it when it stays inside.
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                continue
            if path.is_file():
                found.append(path)
    return sorted(found, key=lambda path: _natural_key(path.relative_to(root)))


def _folder_token(name: str) -> str:
    number = _LEADING_NUMBER.match(name)
    return number.group(0) if number else slugify(name, max_length=24)


def _local_ids(files: list[Path], base: Path) -> list[str]:
    """Readable ids such as ``15-007-escaping-stale-closure``: folder numbers, then the
    file name. A clash gets a short hash of the relative path."""
    ids: list[str] = []
    used: set[str] = set()
    for path in files:
        relative = path.relative_to(base)
        tokens = [_folder_token(part) for part in relative.parts[:-1]]
        tokens.append(slugify(path.stem, max_length=60))
        local = "-".join(tokens)
        if local in used:
            digest = hashlib.sha256(relative.as_posix().encode()).hexdigest()[:6]
            local = f"{local}-{digest}"
        used.add(local)
        ids.append(local)
    return ids


def lesson_title(stem: str) -> str:
    """'007 Escaping stale closure' -> 'Escaping stale closure'."""
    return _NUMBER_PREFIX.sub("", stem).strip() or stem


def _sidecar_language(media: Path, candidate: Path) -> tuple[bool, str | None]:
    """Whether ``candidate`` is a subtitle file of ``media``, and the language its name
    gives (None when it names none)."""
    if candidate.suffix.lower() not in SUBTITLE_SUFFIXES or _is_hidden(candidate.name):
        return False, None
    if not candidate.stem.startswith(media.stem):
        return False, None
    rest = candidate.stem[len(media.stem) :]
    if not rest:
        return True, None
    # Locale-style codes such as "en_US" are common in downloaded courses.
    code = rest[1:].replace("_", "-")
    if rest[0] in _LANGUAGE_SEPARATORS and LANGUAGE_PATTERN.match(code):
        return True, normalize_language(code)
    return False, None


def _subtitle_candidates(media: Path) -> list[Path]:
    nested = sorted(
        child
        for child in media.parent.iterdir()
        if child.is_dir() and not child.is_symlink() and child.name.casefold() in SUBTITLE_FOLDERS
    )
    folders = [media.parent, *nested]
    return [
        path
        for folder in folders
        for path in sorted(folder.iterdir(), key=lambda path: path.name)
        if path.is_file()
    ]


def sidecar_subtitles(media: Path, spoken: str | None) -> tuple[dict[str, Path], list[str]]:
    """Subtitle files of ``media`` by language, and notes about the ones left out. They
    sit next to it or in a subtitle folder beside it; the one next to it wins. A file
    whose name gives no language is taken to be in ``spoken``."""
    found: dict[str, Path] = {}
    notes: list[str] = []
    for candidate in _subtitle_candidates(media):
        matches, language = _sidecar_language(media, candidate)
        if not matches:
            continue
        language = language or spoken
        if language is None:
            notes.append(
                f"The subtitle file {candidate.name} names no language and was not used. "
                + _SOURCE_LANG_HINT
            )
            continue
        found.setdefault(language, candidate)
    return found, notes


def _probe_duration(path: Path) -> float | None:
    ffprobe = find_executable("ffprobe")
    if ffprobe is None:
        return None
    command = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
        return float(result.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


class LocalSource(Source):
    """Video and audio files on this computer."""

    name = "local"
    id_prefix = "local"
    throttled: ClassVar[bool] = False

    def __init__(self, spoken_language: str | None = None) -> None:
        self._spoken = normalize_language(spoken_language) if spoken_language else None

    @classmethod
    def from_settings(cls, settings: TranscriptSettings) -> LocalSource:
        return cls(settings.source_language)

    def can_handle(self, raw: str) -> bool:
        if "://" in raw:
            return False
        path = Path(raw).expanduser()
        return path.is_dir() or (path.is_file() and is_media_file(path))

    def resolve(self, raw: str) -> ResolveOutcome:
        target = Path(raw).expanduser().resolve()
        if target.is_file():
            files, base, collection = [target], target.parent, None
        else:
            files, base, collection = _media_files(target), target, target.name
        if not files:
            raise SourceError(
                f"No video or audio files were found in {target}.",
                reason=SkipReason.UNAVAILABLE,
                hint="Supported files: " + ", ".join(sorted(MEDIA_SUFFIXES)) + ".",
            )
        videos = []
        for path, local in zip(files, _local_ids(files, base), strict=True):
            folder = path.parent.relative_to(base)
            group = " / ".join(folder.parts) if folder.parts else collection
            videos.append(
                ResolvedVideo(self.make_id(local), path.as_uri(), lesson_title(path.stem), group)
            )
        return ResolveOutcome(videos, collection_title=collection)

    def _path(self, url: str) -> Path:
        parts = urlsplit(url)
        if parts.scheme != "file":
            raise SourceError(f"Not a local file address: {url}")
        path = Path(url2pathname(parts.path))
        if not path.is_file():
            raise SourceError(
                f"The file {path} no longer exists.",
                reason=SkipReason.UNAVAILABLE,
                hint="Put it back, or run `vid2book run resolve` to scan the folder again.",
            )
        return path

    def fetch_meta(self, video: ResolvedVideo) -> VideoMeta:
        path = self._path(video.url)
        subtitles, notes = sidecar_subtitles(path, self._spoken)
        tracks = [
            SubtitleTrackInfo(
                language=language,
                kind="manual",
                is_original=(
                    base_language(language) == base_language(self._spoken) if self._spoken else None
                ),
            )
            for language in subtitles
        ]
        if self._spoken is None and len(subtitles) > 1:
            notes.append(
                "Subtitles in " + ", ".join(subtitles) + "; the spoken language is unknown, so "
                "none of them is taken as the original. " + _SOURCE_LANG_HINT
            )
        return VideoMeta(
            video_id=video.video_id,
            source=self.name,
            url=video.url,
            title=video.title or lesson_title(path.stem),
            duration=_probe_duration(path),
            language=self._spoken,
            subtitle_tracks=tracks,
            notes=notes,
            fetched_at=datetime.now(tz=UTC),
        )

    def fetch_subtitles(
        self, meta: VideoMeta, track: SubtitleTrackInfo, work_dir: Path
    ) -> SubtitleTrack:
        path = self._path(meta.url)
        subtitles, _notes = sidecar_subtitles(path, self._spoken)
        file = subtitles.get(track.language)
        if file is None:
            raise SourceError(f"No '{track.language}' subtitle file next to {path.name}.")
        try:
            segments = parse_subtitles(file.read_bytes(), file.suffix)
        except OSError as exc:
            raise SourceError(f"Cannot read {file}: {exc}") from exc
        if not segments:
            raise SourceError(f"The subtitle file {file.name} has no cues.")
        return SubtitleTrack(track, segments)

    def _link(self, target: Path, link: Path) -> Path:
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink() or link.exists():
            link.unlink()
        try:
            link.symlink_to(target)
        except OSError as exc:
            raise SourceError(
                f"Cannot link {target.name} into the workspace: {exc}",
                hint="The workspace must be on a filesystem that supports symbolic links.",
            ) from exc
        return link

    def fetch_audio(self, meta: VideoMeta, dest_dir: Path) -> Path:
        path = self._path(meta.url)
        return self._link(path, dest_dir / f"audio{path.suffix.lower()}")

    def fetch_video(self, meta: VideoMeta, dest_dir: Path, max_height: int) -> VideoFile:
        path = self._path(meta.url)
        return VideoFile(self._link(path, dest_dir / f"video{path.suffix.lower()}"))

    def timestamp_url(self, video_id: str, url: str, seconds: float) -> str:
        self.local_id(video_id)
        if urlsplit(url).scheme != "file":
            raise SourceError(f"Video {video_id} has no local file address.")
        return f"{url}#t={max(int(seconds), 0)}"

    def embed(self, video_id: str, url: str, seconds: float) -> EmbedInfo | None:
        return EmbedInfo(provider=self.name, url=self.timestamp_url(video_id, url, seconds))
