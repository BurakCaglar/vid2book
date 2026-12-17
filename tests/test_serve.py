"""The local server: sites, local videos with byte ranges, sidecar subtitles, library."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from vid2book.schemas import InputSpec
from vid2book.schemas.outline import Outline, OutlineSection
from vid2book.schemas.project import ProjectConfig
from vid2book.serve import (
    MEDIA_PREFIX,
    LocalVideo,
    Mount,
    library_books,
    library_page,
    make_server,
    project_mount,
)
from vid2book.subtitles import to_webvtt
from vid2book.workspace import Workspace

VIDEO = urllib.parse.quote("local:001-lesson")


def touch(path: Path, content: str | bytes = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def fetch(url: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), b""


def running(server: ThreadingHTTPServer) -> Iterator[str]:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def course(tmp_path: Path) -> Path:
    folder = tmp_path / "course"
    touch(folder / "001 Lesson.mp4", bytes(range(256)) * 40)
    touch(folder / "001 Lesson.srt", "1\r\n00:00:01,000 --> 00:00:02,500\r\nHello\r\n")
    touch(folder / "001 Lesson.tr.vtt", "WEBVTT\n\n00:01.000 --> 00:02.500\nMerhaba\n")
    return folder


@pytest.fixture
def site_server(tmp_path: Path, course: Path) -> Iterator[str]:
    site = tmp_path / "site"
    touch(site / "en" / "index.html", "<p>site</p>")
    media: Mapping[str, LocalVideo] = {
        "local:001-lesson": LocalVideo(course / "001 Lesson.mp4", "en")
    }
    yield from running(make_server({"": Mount(site, media)}, port=0))


def test_serve_streams_local_videos_with_ranges(site_server: str, course: Path) -> None:
    data = (course / "001 Lesson.mp4").read_bytes()
    url = f"{site_server}{MEDIA_PREFIX}{VIDEO}"
    status, headers, body = fetch(url)
    assert status == 200 and body == data
    assert headers["Accept-Ranges"] == "bytes" and headers["Content-Type"] == "video/mp4"
    status, headers, body = fetch(url, {"Range": "bytes=100-199"})
    assert status == 206 and body == data[100:200]
    assert headers["Content-Range"] == f"bytes 100-199/{len(data)}"
    status, _headers, body = fetch(url, {"Range": "bytes=-10"})
    assert status == 206 and body == data[-10:]
    status, headers, _body = fetch(url, {"Range": f"bytes={len(data)}-"})
    assert status == 416 and headers["Content-Range"] == f"bytes */{len(data)}"
    # Only files the project names can be fetched; the site itself is served as usual.
    assert fetch(f"{site_server}{MEDIA_PREFIX}local%3Aother")[0] == 404
    assert fetch(f"{site_server}{MEDIA_PREFIX}..%2F..%2Fetc%2Fpasswd")[0] == 404
    assert fetch(f"{site_server}/en/index.html")[2] == b"<p>site</p>"
    assert fetch(f"{site_server}/en/")[2] == b"<p>site</p>"
    assert fetch(f"{site_server}/")[0] == 404  # no directory listings


def test_serve_reports_a_deleted_video_as_missing(site_server: str, course: Path) -> None:
    # The player asks with HEAD when a local video fails; 404 means the file is gone.
    url = f"{site_server}{MEDIA_PREFIX}{VIDEO}"
    head = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(head, timeout=5) as response:
        assert response.status == 200
    (course / "001 Lesson.mp4").unlink()
    with pytest.raises(urllib.error.HTTPError) as caught:
        urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=5)
    assert caught.value.code == 404


def test_serve_lists_and_converts_sidecar_subtitles(site_server: str, course: Path) -> None:
    base = f"{site_server}{MEDIA_PREFIX}{VIDEO}/subtitles"
    status, headers, body = fetch(base)
    assert status == 200 and headers["Content-Type"] == "application/json"
    # A file without a language in its name is in the spoken language.
    assert json.loads(body) == [
        {"language": "en", "original": True},
        {"language": "tr", "original": False},
    ]
    status, headers, body = fetch(f"{base}/en.vtt")
    assert status == 200 and headers["Content-Type"].startswith("text/vtt")
    assert body.decode() == "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.500\nHello\n"
    assert b"Merhaba" in fetch(f"{base}/tr.vtt")[2]
    assert fetch(f"{base}/de.vtt")[0] == 404
    assert fetch(f"{base}/en")[0] == 404
    # Files added after the server started are found: the lookup runs per request.
    touch(course / "001 Lesson_de.srt", "1\n00:00:01,000 --> 00:00:02,000\nHallo\n")
    assert b"Hallo" in fetch(f"{base}/de.vtt")[2]


def test_webvtt_conversion_keeps_cues() -> None:
    assert to_webvtt("﻿1\n00:00:01,000 --> 00:00:02,000\nA\n", ".srt").startswith(
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\nA"
    )
    assert to_webvtt(b"00:01.000 --> 00:02.000\nA\n", "vtt").startswith("WEBVTT\n\n00:01.000")


def _book(workspace: Workspace, name: str, title: str, *, site: bool = True) -> None:
    project = workspace.create(
        ProjectConfig(
            name=name, title=title, created_at=datetime.now(tz=UTC), inputs=[InputSpec(raw="u")]
        )
    )
    project.save_outline(
        Outline(
            title=title,
            language="tr",
            sections=[OutlineSection(id="01-a", title="A"), OutlineSection(id="02-b", title="B")],
            created_at=datetime.now(tz=UTC),
        )
    )
    if site:
        touch(project.root / "out" / "site" / "tr" / "index.html", f"<p>{name}</p>")


def test_library_lists_books_and_serves_each_under_its_name(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path / "workspace")
    _book(workspace, "web-perf", "Web Performansı")
    _book(workspace, "arch", "Ön Yüz <Mimarisi>")
    _book(workspace, "draft", "Taslak", site=False)
    touch(workspace.root / "notes.txt", "secret")
    books = library_books(workspace)
    assert [book.project for book in books] == ["web-perf", "arch"]
    assert books[0].sections == 2 and books[0].languages == ("tr",) and books[0].videos == 0
    page = library_page(books)
    assert '<html lang="tr"' in page and "Kitaplık" in page and "2 kitap" in page
    assert "Ön Yüz &lt;Mimarisi&gt;" in page and 'href="arch/tr/index.html"' in page

    mounts = {book.project: project_mount(workspace.open(book.project)) for book in books}
    server = make_server(mounts, port=0, library=lambda: page)
    for base in running(server):
        status, headers, body = fetch(f"{base}/")
        assert status == 200 and headers["Content-Type"].startswith("text/html")
        assert body.decode() == page
        assert fetch(f"{base}/arch/tr/index.html")[2] == b"<p>arch</p>"
        # Only a project's site folder is reachable.
        assert fetch(f"{base}/arch/project.yaml")[0] == 404
        assert fetch(f"{base}/arch/../web-perf/project.yaml")[0] == 404
        assert fetch(f"{base}/arch/%2E%2E/%2E%2E/notes.txt")[0] == 404
        assert fetch(f"{base}/draft/tr/index.html")[0] == 404
        assert fetch(f"{base}/arch/{MEDIA_PREFIX.strip('/')}/{VIDEO}")[0] == 404


def test_empty_library_explains_what_to_do() -> None:
    assert "vid2book serve --all" in library_page([])
