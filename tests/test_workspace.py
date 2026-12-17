"""Path sanitization and workspace behaviour."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from vid2book.errors import WorkspaceError
from vid2book.schemas import InputSpec, ProjectConfig
from vid2book.workspace import Workspace, safe_join, slugify, video_dir_name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("React 19 ile Form Yönetimi", "react-19-ile-form-yonetimi"),
        (
            "I\u015f\u0131k & G\u00f6lge: \u011e\u00dc\u015e\u0130\u00d6\u00c7",
            "isik-golge-gusioc",
        ),  # Turkish letters
        ("  --Hello,   World!--  ", "hello-world"),
        ("../../etc/passwd", "etc-passwd"),
        ("C:\\Windows\\System32", "c-windows-system32"),
        ("CON", "con-project"),
        ("Rust 入門 講座", "rust-入門-講座"),
        ("???", "untitled"),
        ("", "untitled"),
    ],
)
def test_slugify(text: str, expected: str) -> None:
    assert slugify(text) == expected


def test_slugify_limits_length_without_trailing_hyphen() -> None:
    slug = slugify("word " * 40, max_length=22)
    assert len(slug) <= 22
    assert not slug.endswith("-")


def test_video_dir_name_is_safe_on_every_platform() -> None:
    assert video_dir_name("yt:dQw4w9WgXcQ") == "yt-dQw4w9WgXcQ"
    assert video_dir_name("yt:-a_B") == "yt--a_B"
    assert video_dir_name("local:../../x") == "local-______x"
    with pytest.raises(WorkspaceError):
        video_dir_name("nocolon")


def test_safe_join_refuses_to_leave_the_root(tmp_path: Path) -> None:
    assert safe_join(tmp_path, "a", "b") == tmp_path.resolve() / "a" / "b"
    for parts in (("..", "x"), ("a", "..", "..", "x"), (str(tmp_path.parent / "x"),)):
        with pytest.raises(WorkspaceError):
            safe_join(tmp_path, *parts)


def _config(name: str) -> ProjectConfig:
    return ProjectConfig(
        name=name, title=name.title(), created_at=datetime.now(tz=UTC), inputs=[InputSpec(raw="u")]
    )


def test_project_names_must_be_a_single_segment(workspace: Workspace) -> None:
    for bad in ("", ".hidden", "../outside", "a/b"):
        with pytest.raises(WorkspaceError):
            workspace.create(_config(bad))


def test_most_recent_project_is_the_default(workspace: Workspace) -> None:
    with pytest.raises(WorkspaceError, match="No projects"):
        workspace.resolve_project(None)

    first = workspace.create(_config("first"))
    assert workspace.resolve_project(None).name == "first"  # the only project

    workspace.create(_config("second"))
    with pytest.raises(WorkspaceError, match="Several projects"):
        workspace.resolve_project(None)

    workspace.remember(first)
    assert workspace.resolve_project(None).name == "first"
    assert workspace.resolve_project("second").name == "second"
    assert workspace.project_names() == ["first", "second"]

    workspace.remove("first")
    assert workspace.last_project_name() is None
    with pytest.raises(WorkspaceError, match="No project named"):
        workspace.open("first")


def test_clean_keeps_metadata_and_transcripts(workspace: Workspace) -> None:
    project = workspace.create(_config("demo"))
    media = project.media_dir("yt:abc")
    media.mkdir(parents=True)
    (media / "audio.webm").write_bytes(b"x")
    (project.video_dir("yt:abc") / "transcript.json").write_text("{}", encoding="utf-8")
    project.cache_dir.mkdir()

    removed = project.remove_cache_and_media()

    assert len(removed) == 2
    assert not media.exists()
    assert not project.cache_dir.exists()
    assert (project.video_dir("yt:abc") / "transcript.json").is_file()
