"""Serve generated sites on this machine only.

Browsers do not let a page served over http open ``file:`` addresses, so the videos of
a local source are served too, under ``_media/<video id>`` next to the site's language
folders, with byte ranges for seeking. Their sidecar subtitle files are looked up on
each request and served as WebVTT (``_media/<video id>/subtitles/<language>.vtt``), so a
file added later shows up without exporting again. Only files the project's metadata
names, and subtitles next to them, can be requested.

One project is served at the root (``/<language>/index.html``). With several, each is
mounted under its name (``/<project>/<language>/index.html``) and ``/`` lists them.
Only a project's ``out/site`` folder is reachable; transcripts and notes are not.
"""

from __future__ import annotations

import functools
import json
import mimetypes
import os
import re
import webbrowser
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit
from urllib.request import url2pathname

from vid2book.errors import ConfigError, SourceError, WorkspaceError
from vid2book.i18n import load_strings, text_direction
from vid2book.schemas.base import base_language
from vid2book.sources.local import sidecar_subtitles
from vid2book.subtitles import to_webvtt
from vid2book.workspace import Project, Workspace

_HOST = "127.0.0.1"
MEDIA_PREFIX = "/_media/"
_SUBTITLES = "subtitles"
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class LocalVideo:
    """A video file on this computer and the language spoken in it."""

    path: Path
    language: str | None = None

    def subtitles(self) -> dict[str, Path]:
        found, _notes = sidecar_subtitles(self.path, self.language)
        return found


@dataclass(frozen=True)
class Mount:
    """One project's site folder (``out/site``) and the local videos its pages play."""

    site: Path
    media: Mapping[str, LocalVideo] = field(default_factory=dict)


@dataclass(frozen=True)
class LibraryBook:
    project: str
    title: str
    languages: tuple[str, ...]
    sections: int
    videos: int
    updated: datetime


class _SiteHandler(SimpleHTTPRequestHandler):
    def __init__(
        self,
        *args: Any,
        mounts: Mapping[str, Mount],
        library: Callable[[], str] | None,
        **kwargs: Any,
    ) -> None:
        self._mounts = mounts
        self._library = library
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: object) -> None:
        return  # the core never prints; the caller reports the address once

    def do_GET(self) -> None:
        self._dispatch(head=False)

    def do_HEAD(self) -> None:
        self._dispatch(head=True)

    def _route(self, path: str) -> tuple[Mount | None, str]:
        """The mount a request path falls in and the path inside it."""
        if "" in self._mounts:
            return self._mounts[""], path
        name, _, rest = path.lstrip("/").partition("/")
        return self._mounts.get(unquote(name)), "/" + rest

    def _dispatch(self, *, head: bool) -> None:
        path = urlsplit(self.path).path
        if self._library is not None and path in ("/", "/index.html"):
            self._send_text(self._library(), "text/html; charset=utf-8", head=head)
            return
        mount, rest = self._route(path)
        if mount is not None and rest.startswith(MEDIA_PREFIX):
            self._send_media(mount, rest[len(MEDIA_PREFIX) :], head=head)
        elif head:
            super().do_HEAD()
        else:
            super().do_GET()

    def translate_path(self, path: str) -> str:
        mount, rest = self._route(urlsplit(path).path)
        if mount is None:
            return ""  # nothing to open: a 404
        self.directory = str(mount.site)
        return super().translate_path(rest)

    def list_directory(self, path: str | os.PathLike[str]) -> None:
        self.send_error(HTTPStatus.NOT_FOUND)

    def _send_media(self, mount: Mount, rest: str, *, head: bool) -> None:
        video_id, _, extra = unquote(rest).partition("/")
        video = mount.media.get(video_id)
        if video is None or not video.path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
        elif not extra:
            self._send_file(video.path, head=head)
        elif extra == _SUBTITLES:
            listing = [
                {"language": language, "original": language == video.language}
                for language in video.subtitles()
            ]
            self._send_text(json.dumps(listing), "application/json", head=head)
        else:
            self._send_subtitle(video, extra, head=head)

    def _send_subtitle(self, video: LocalVideo, extra: str, *, head: bool) -> None:
        folder, _, name = extra.partition("/")
        language = name.removesuffix(".vtt")
        file = video.subtitles().get(language) if folder == _SUBTITLES else None
        if file is None or language == name:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            text = to_webvtt(file.read_bytes(), file.suffix)
        except (OSError, SourceError):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self._send_text(text, "text/vtt; charset=utf-8", head=head)

    def _send_text(self, text: str, content_type: str, *, head: bool) -> None:
        body = text.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _send_file(self, path: Path, *, head: bool) -> None:
        size = path.stat().st_size
        start, end = 0, size - 1
        status = HTTPStatus.OK
        requested = self.headers.get("Range")
        if requested:
            match = _RANGE.match(requested.strip())
            if match is None or match.groups() == ("", ""):
                self._refuse_range(size)
                return
            first, last = match.groups()
            if first:
                start, end = int(first), min(int(last), size - 1) if last else size - 1
            else:
                start = max(size - int(last), 0)
            if start > end or start >= size:
                self._refuse_range(size)
                return
            status = HTTPStatus.PARTIAL_CONTENT
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if head:
            return
        with path.open("rb") as stream:
            stream.seek(start)
            remaining = length
            try:
                while remaining > 0:
                    chunk = stream.read(min(_CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                return  # the player moved on (seek, close); nothing to report

    def _refuse_range(self, size: int) -> None:
        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Content-Length", "0")
        self.end_headers()


def site_languages(project: Project) -> list[str]:
    """The languages the project has a generated site in."""
    root = project.root / "out" / "site"
    if not root.is_dir():
        return []
    return sorted(child.name for child in root.iterdir() if (child / "index.html").is_file())


def site_root(project: Project, language: str | None) -> tuple[Path, str]:
    """The directory to serve and the language to open in it."""
    languages = site_languages(project)
    if not languages:
        raise WorkspaceError(
            f"Project '{project.name}' has no generated site yet.",
            hint="Run `vid2book build <url>` or `vid2book export --format site`.",
        )
    if language is None:
        return project.root / "out" / "site", languages[0]
    if language not in languages:
        raise ConfigError(
            f"There is no site in '{language}'.", hint=f"Available: {', '.join(languages)}."
        )
    return project.root / "out" / "site", language


def local_media(project: Project) -> dict[str, LocalVideo]:
    """The local files of the project's videos, by video id."""
    files: dict[str, LocalVideo] = {}
    if not project.index_path.is_file():
        return files
    for entry in project.load_index().entries:
        meta = project.load_meta(entry.video_id)
        parts = urlsplit(meta.url)
        if parts.scheme == "file":
            files[entry.video_id] = LocalVideo(Path(url2pathname(parts.path)), meta.language)
    return files


def project_mount(project: Project) -> Mount:
    return Mount(project.root / "out" / "site", local_media(project))


def library_books(workspace: Workspace) -> list[LibraryBook]:
    """The workspace's projects that have a generated site, by title."""
    books: list[LibraryBook] = []
    for name in workspace.project_names():
        project = workspace.open(name)
        languages = site_languages(project)
        if not languages:
            continue
        outline = project.load_outline()
        site = project.root / "out" / "site"
        books.append(
            LibraryBook(
                project=name,
                title=outline.title if outline is not None else name,
                languages=tuple(languages),
                sections=len(outline.sections) if outline is not None else 0,
                videos=len(project.load_index().entries) if project.index_path.is_file() else 0,
                updated=max(
                    datetime.fromtimestamp((site / lang / "index.html").stat().st_mtime)
                    for lang in languages
                ),
            )
        )
    return sorted(books, key=lambda book: book.title.casefold())


_LIBRARY_STYLE = """
:root{color-scheme:light dark;--bg:#f7f7f5;--card:#fff;--text:#1d1d1f;--muted:#6b6b70;
--line:#e2e2df;--accent:#2f6fde}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--card:#1f1f22;--text:#ececef;
--muted:#9a9aa1;--line:#2e2e33;--accent:#7aa7ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:880px;margin:0 auto;padding:48px 20px}
h1{font-size:1.9rem;margin:0 0 6px}.count{color:var(--muted);margin:0 0 28px}
ul{list-style:none;margin:0;padding:0;display:grid;gap:14px}
li{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px}
h2{font-size:1.15rem;margin:0 0 6px}h2 a{color:inherit;text-decoration:none}
h2 a:hover{color:var(--accent)}.meta{color:var(--muted);font-size:.9rem;margin:0}
.langs a{color:var(--accent);margin-left:8px;font-weight:600;text-decoration:none}
"""


def library_page(books: list[LibraryBook]) -> str:
    """The list of books, in the language most of them are written in."""
    counts = Counter(base_language(lang) for book in books for lang in book.languages)
    language = counts.most_common(1)[0][0] if counts else "en"
    strings = load_strings(language)
    items = []
    for book in books:
        links = [f"{quote(book.project)}/{quote(lang)}/index.html" for lang in book.languages]
        langs = "".join(
            f'<a href="{escape(link)}">{escape(lang)}</a>'
            for link, lang in zip(links, book.languages, strict=True)
        )
        facts = strings["library_facts"].format(
            sections=book.sections, videos=book.videos, date=book.updated.strftime("%Y-%m-%d")
        )
        items.append(
            f'<li><h2><a href="{escape(links[0])}">{escape(book.title)}</a></h2>'
            f'<p class="meta">{escape(facts)}<span class="langs">{langs}</span></p></li>'
        )
    body = (
        f"<ul>{''.join(items)}</ul>"
        if items
        else f'<p class="count">{escape(strings["library_empty"])}</p>'
    )
    title = escape(strings["library_title"])
    count = escape(strings["library_count"].format(count=len(books)))
    return (
        f'<!DOCTYPE html><html lang="{escape(language)}" dir="{text_direction(language)}">'
        f'<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
        f'initial-scale=1"><title>{title}</title><style>{_LIBRARY_STYLE}</style></head>'
        f'<body><main><h1>{title}</h1><p class="count">{count}</p>{body}</main></body></html>'
    )


def make_server(
    mounts: Mapping[str, Mount],
    *,
    port: int = 8000,
    library: Callable[[], str] | None = None,
) -> ThreadingHTTPServer:
    """A server on the loopback address (port 0 picks a free port). A mount named ``""``
    is served at the root; otherwise each is served under its name and ``library``
    renders ``/``."""
    handler = functools.partial(_SiteHandler, mounts=dict(mounts), library=library)
    try:
        return ThreadingHTTPServer((_HOST, port), handler)
    except OSError as exc:
        raise ConfigError(
            f"Could not start a server on port {port}: {exc.strerror or exc}.",
            hint="Pick another port with --port.",
        ) from exc


def serve(
    server: ThreadingHTTPServer,
    path: str,
    *,
    open_browser: bool = True,
    on_ready: Callable[[str], None] | None = None,
) -> None:
    """Run ``server`` until interrupted, after reporting the address of ``path``."""
    url = f"http://{_HOST}:{server.server_address[1]}/{path.lstrip('/')}"
    if on_ready is not None:
        on_ready(url)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
