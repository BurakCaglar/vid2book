"""The local source: folders of video files with sidecar subtitles.

Every folder is built in a temporary directory; the "videos" are a few bytes each.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from tests.fakes import FakeLlmProvider, fake_llm
from vid2book import asr
from vid2book.config.settings import Settings
from vid2book.document.format import TimestampRef, check_section, frame_refs
from vid2book.errors import SourceError
from vid2book.pipeline import BuildRequest, Pipeline
from vid2book.pipeline.inputs import parse_inputs
from vid2book.schemas import InputSpec, SkipReason
from vid2book.serve import local_media
from vid2book.sources import LocalSource, SourceRegistry, default_registry
from vid2book.sources.base import ResolvedVideo
from vid2book.sources.local import lesson_title
from vid2book.transcripts import plan_transcript
from vid2book.workspace import Workspace

SRT = """﻿1
00:00:01,000 --> 00:00:04,500
State lives in the component

2
00:00:05,000 --> 00:00:09,000
that owns it, and re-renders
flow down the tree
"""


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vid2book.sources.local.find_executable", lambda name: None)
    monkeypatch.setattr(asr, "find_executable", lambda name: None)


def touch(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def course(tmp_path: Path) -> Path:
    root = tmp_path / "Advanced React"
    touch(root / "2 - Patterns" / "010 Wrap up.mp4")
    touch(root / "2 - Patterns" / "002 Layout.mp4")
    touch(root / "2 - Patterns" / "002 Layout_en.srt", SRT)
    touch(root / "2 - Patterns" / "002 Layout_tr.srt", SRT)
    touch(root / "2 - Patterns" / "002 code.zip")
    touch(root / "10 - Performance" / "001 Re-renders.mp4")
    touch(root / "10 - Performance" / "001 Re-renders.srt", SRT)
    touch(root / "1 - Intro" / "001 Welcome.mp4")
    touch(root / "1 - Intro" / ".DS_Store")
    touch(root / ".hidden" / "001 Secret.mp4")
    touch(root / "site.url")
    return root


def resolved(source: LocalSource, root: Path) -> dict[str, ResolvedVideo]:
    return {video.video_id: video for video in source.resolve(str(root)).videos}


# --- resolving ---------------------------------------------------------------------


def test_folder_resolves_in_natural_order(course: Path) -> None:
    outcome = LocalSource().resolve(str(course))
    assert outcome.collection_title == "Advanced React"
    assert [video.video_id for video in outcome.videos] == [
        "local:1-001-welcome",
        "local:2-002-layout",
        "local:2-010-wrap-up",
        "local:10-001-re-renders",
    ]
    assert [video.title for video in outcome.videos] == [
        "Welcome",
        "Layout",
        "Wrap up",
        "Re-renders",
    ]
    assert outcome.videos[1].collection_title == "2 - Patterns"
    assert outcome.videos[1].url.startswith("file://")
    assert outcome.videos[1].url.endswith("/002%20Layout.mp4")


def test_clashing_names_get_distinct_ids(tmp_path: Path) -> None:
    touch(tmp_path / "c" / "a b.mp4")
    touch(tmp_path / "c" / "a-b.mp4")
    ids = [video.video_id for video in LocalSource().resolve(str(tmp_path / "c")).videos]
    assert ids[0] == "local:a-b"
    assert ids[1].startswith("local:a-b-") and len(set(ids)) == 2


def test_links_leaving_the_folder_are_not_followed(tmp_path: Path) -> None:
    outside = touch(tmp_path / "elsewhere" / "private.mp4")
    root = tmp_path / "course"
    touch(root / "001 Lesson.mp4")
    (root / "linked.mp4").symlink_to(outside)
    titles = [video.title for video in LocalSource().resolve(str(root)).videos]
    assert titles == ["Lesson"]


def test_empty_folder_is_reported(tmp_path: Path) -> None:
    touch(tmp_path / "notes.txt")
    with pytest.raises(SourceError) as info:
        LocalSource().resolve(str(tmp_path))
    assert info.value.reason == SkipReason.UNAVAILABLE


def test_single_file_input(course: Path) -> None:
    file = course / "2 - Patterns" / "002 Layout.mp4"
    outcome = LocalSource().resolve(str(file))
    assert [video.video_id for video in outcome.videos] == ["local:002-layout"]
    assert outcome.collection_title is None


def test_inputs_recognise_paths(course: Path, tmp_path: Path) -> None:
    source = LocalSource()
    video = course / "1 - Intro" / "001 Welcome.mp4"
    assert source.can_handle(str(course))
    assert source.can_handle(str(video))
    assert not source.can_handle("https://www.youtube.com/watch?v=abc")
    assert not source.can_handle(str(course / "site.url"))
    # A video file is an input of its own, not a URL list to read.
    assert parse_inputs([str(video)]) == [InputSpec(raw=str(video))]
    registry = default_registry(Settings())
    assert registry.for_input(str(course)).name == "local"


def test_lesson_titles() -> None:
    assert lesson_title("007 Escaping stale closure") == "Escaping stale closure"
    assert lesson_title("12_intro") == "intro"
    assert lesson_title("2024") == "2024"


# --- metadata and subtitles --------------------------------------------------------


def test_spoken_language_marks_the_original_track(course: Path) -> None:
    source = LocalSource(spoken_language="EN")
    meta = source.fetch_meta(resolved(source, course)["local:2-002-layout"])
    assert meta.language == "en"
    assert meta.duration is None
    assert [(t.language, t.kind, t.is_original) for t in meta.subtitle_tracks] == [
        ("en", "manual", True),
        ("tr", "manual", False),
    ]
    assert meta.notes == []
    plan = plan_transcript(meta, asr_available=True)
    assert plan.manual is not None and plan.manual.language == "en"
    assert not plan.use_asr


def test_unknown_spoken_language_is_noted(course: Path) -> None:
    source = LocalSource()
    layout = source.fetch_meta(resolved(source, course)["local:2-002-layout"])
    assert {t.is_original for t in layout.subtitle_tracks} == {None}
    assert "--source-lang" in layout.notes[0]
    # A subtitle file that names no language needs the spoken language.
    rerenders = source.fetch_meta(resolved(source, course)["local:10-001-re-renders"])
    assert rerenders.subtitle_tracks == []
    assert "names no language" in rerenders.notes[0]


def test_subtitle_without_language_takes_the_spoken_one(course: Path) -> None:
    source = LocalSource(spoken_language="en")
    meta = source.fetch_meta(resolved(source, course)["local:10-001-re-renders"])
    assert [(t.language, t.is_original) for t in meta.subtitle_tracks] == [("en", True)]


def test_locale_style_subtitle_names(tmp_path: Path) -> None:
    touch(tmp_path / "c" / "1 -Problem.mp4")
    touch(tmp_path / "c" / "1 -Problem.en_US.vtt", "WEBVTT\n\n00:00.000 --> 00:01.000\nHi\n")
    touch(tmp_path / "c" / "1 -Problem.tr_TR.vtt", "WEBVTT\n\n00:00.000 --> 00:01.000\nMerhaba\n")
    source = LocalSource(spoken_language="en")
    video = source.resolve(str(tmp_path / "c")).videos[0]
    assert video.title == "Problem"
    meta = source.fetch_meta(video)
    assert [(t.language, t.is_original) for t in meta.subtitle_tracks] == [
        ("en-US", True),
        ("tr-TR", False),
    ]
    assert plan_transcript(meta, asr_available=False).manual == meta.subtitle_tracks[0]


def test_subtitles_in_a_subtitle_folder(tmp_path: Path) -> None:
    cue = "WEBVTT\n\n00:00.000 --> 00:01.000\n{}\n"
    touch(tmp_path / "c" / "01 Intro.mp4")
    touch(tmp_path / "c" / "01 Intro.en.vtt", cue.format("beside"))
    touch(tmp_path / "c" / "Subs" / "01 Intro.en.vtt", cue.format("folder"))
    touch(tmp_path / "c" / "Subs" / "01 Intro.tr.vtt", cue.format("Merhaba"))
    touch(tmp_path / "c" / "other" / "01 Intro.de.vtt", cue.format("ignored"))
    source = LocalSource(spoken_language="en")
    video = source.resolve(str(tmp_path / "c")).videos[0]
    meta = source.fetch_meta(video)
    assert [t.language for t in meta.subtitle_tracks] == ["en", "tr"]
    # The file next to the video wins over the one in the folder.
    track = source.fetch_subtitles(meta, meta.subtitle_tracks[0], tmp_path / "work")
    assert track.segments[0].text == "beside"


def test_srt_is_parsed(course: Path, tmp_path: Path) -> None:
    source = LocalSource(spoken_language="en")
    meta = source.fetch_meta(resolved(source, course)["local:2-002-layout"])
    track = source.fetch_subtitles(meta, meta.subtitle_tracks[0], tmp_path / "work")
    assert [(s.t_start, s.t_end, s.text) for s in track.segments] == [
        (1.0, 4.5, "State lives in the component"),
        (5.0, 9.0, "that owns it, and re-renders flow down the tree"),
    ]


def test_duration_comes_from_ffprobe(
    course: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    probe = tmp_path / "bin" / "ffprobe"
    touch(probe, "#!/bin/sh\necho 61.5\n").chmod(0o755)
    monkeypatch.setattr("vid2book.sources.local.find_executable", lambda name: str(probe))
    source = LocalSource()
    meta = source.fetch_meta(resolved(source, course)["local:1-001-welcome"])
    assert meta.duration == 61.5


def test_missing_file_is_unavailable(course: Path) -> None:
    source = LocalSource()
    video = resolved(source, course)["local:1-001-welcome"]
    (course / "1 - Intro" / "001 Welcome.mp4").unlink()
    with pytest.raises(SourceError) as info:
        source.fetch_meta(video)
    assert info.value.reason == SkipReason.UNAVAILABLE


# --- media and links ---------------------------------------------------------------


def test_media_is_linked_and_the_original_survives(course: Path, tmp_path: Path) -> None:
    source = LocalSource()
    original = course / "1 - Intro" / "001 Welcome.mp4"
    meta = source.fetch_meta(resolved(source, course)["local:1-001-welcome"])
    media = tmp_path / "workspace" / "media"
    audio = source.fetch_audio(meta, media)
    video = source.fetch_video(meta, media, 720)
    assert audio.name == "audio.mp4" and audio.is_symlink()
    assert video.path.name == "video.mp4" and video.path.resolve() == original.resolve()
    # Fetching again replaces the link; removing the workspace leaves the file alone.
    source.fetch_audio(meta, media)
    shutil.rmtree(media)
    assert original.read_text(encoding="utf-8") == "x"


def test_timestamp_links_point_into_the_file(course: Path) -> None:
    source = LocalSource()
    url = resolved(source, course)["local:1-001-welcome"].url
    assert source.timestamp_url("local:x", url, 75.9) == f"{url}#t=75"
    embed = source.embed("local:x", url, 3)
    assert embed is not None and embed.url == f"{url}#t=3"
    with pytest.raises(SourceError):
        source.timestamp_url("yt:abc", url, 1)
    with pytest.raises(SourceError):
        source.timestamp_url("local:x", "https://example.com/v.mp4", 1)


# --- end to end --------------------------------------------------------------------


def test_build_from_a_local_folder(
    course: Path, workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_sleep(seconds: float) -> None:
        raise AssertionError("local files are not throttled")

    monkeypatch.setattr(time, "sleep", no_sleep)
    source = LocalSource(spoken_language="en")
    pipeline = Pipeline(
        workspace,
        user_settings={"acquisition": {"sleep_seconds": 5}, "outline_pause": False},
        registry_factory=lambda _settings: SourceRegistry([source]),
        asr_factory=lambda _settings: None,
        llm_factory=fake_llm(FakeLlmProvider()),
    )
    result = pipeline.build(BuildRequest(inputs=[InputSpec(raw=str(course))]))
    project = result.project
    assert result.project.load_config().title == "Advanced React"
    entries = project.load_index().entries
    assert [entry.collection_title for entry in entries] == [
        "1 - Intro",
        "2 - Patterns",
        "2 - Patterns",
        "10 - Performance",
    ]
    transcript = project.load_transcript("local:2-002-layout")
    assert transcript is not None and transcript.language == "en"
    page = (project.root / "out" / "site" / "en" / "index.html").read_text("utf-8")
    # The player opens the local file at the cited moment.
    assert '"local:2-002-layout@1": "file://' in page
    assert "002%20Layout.mp4#t=1" in page
    assert (course / "2 - Patterns" / "002 Layout.mp4").is_file()


# --- serving -----------------------------------------------------------------------


def test_local_media_lists_project_files(
    course: Path, workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = LocalSource(spoken_language="en")
    pipeline = Pipeline(
        workspace,
        user_settings={"outline_pause": False},
        registry_factory=lambda _settings: SourceRegistry([source]),
        asr_factory=lambda _settings: None,
        llm_factory=fake_llm(FakeLlmProvider()),
    )
    project = pipeline.build(BuildRequest(inputs=[InputSpec(raw=str(course))])).project
    media = local_media(project)
    layout = media["local:2-002-layout"]
    assert layout.path == (course / "2 - Patterns" / "002 Layout.mp4").resolve()
    assert layout.language == "en"
    assert len(media) == 4


# --- screenshots -------------------------------------------------------------------


def test_only_frame_images_pass_the_section_check() -> None:
    body = (
        "# T\n\nText {t}`local:a@1`\n\n![Rapor](frame:local:a@12)\n\n"
        "![Logo](https://example.com/logo.png)\n"
    )
    assert frame_refs(body) == [TimestampRef("local:a", 12.0)]
    problems = check_section(body, allowed_refs={"local:a@1", "local:a@12"})
    assert problems == [
        "Image `https://example.com/logo.png` is not allowed; show the screen with "
        "`![description](frame:<video id>@<seconds>)`."
    ]
    assert any(
        "local:a@99" in p
        for p in check_section(body.replace("@12", "@99"), allowed_refs={"local:a@1"})
    )


def fake_ffmpeg(tmp_path: Path) -> Path:
    script = tmp_path / "bin" / "ffmpeg"
    touch(script, '#!/bin/sh\nfor last; do :; done\nprintf "JPEG" > "$last"\n').chmod(0o755)
    return script


def test_export_shows_screenshots(
    course: Path, workspace: Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = LocalSource(spoken_language="en")
    pipeline = Pipeline(
        workspace,
        user_settings={"outline_pause": False},
        registry_factory=lambda _settings: SourceRegistry([source]),
        asr_factory=lambda _settings: None,
        llm_factory=fake_llm(FakeLlmProvider()),
    )
    project = pipeline.build(BuildRequest(inputs=[InputSpec(raw=str(course))])).project
    section = next((project.root / "sections" / "en").glob("*.md"))
    section.write_text(
        section.read_text("utf-8") + "\n![The layout](frame:local:2-002-layout@5)\n", "utf-8"
    )
    ffmpeg = fake_ffmpeg(tmp_path)
    monkeypatch.setattr("vid2book.pipeline.frames.find_executable", lambda name: str(ffmpeg))
    pipeline.run_stage(project, "export")
    frame = project.root / "videos" / "local-2-002-layout" / "frames" / "5.jpg"
    assert frame.read_bytes() == b"JPEG"
    site = project.root / "out" / "site" / "en"
    assert (site / "frames" / "local-2-002-layout-5.jpg").read_bytes() == b"JPEG"
    page = (site / "index.html").read_text("utf-8")
    assert 'src="frames/local-2-002-layout-5.jpg" alt="The layout"' in page
    md = project.root / "out" / "md" / "en"
    assert (md / "frames" / "local-2-002-layout-5.jpg").is_file()
    assert "![The layout](frames/local-2-002-layout-5.jpg)" in (md / section.name).read_text()
    # Without ffmpeg the screenshot falls back to its description and link.
    frame.unlink()
    monkeypatch.setattr("vid2book.pipeline.frames.find_executable", lambda name: None)
    pipeline.run_stage(project, "export")
    page = (site / "index.html").read_text("utf-8")
    assert '<span class="shot-missing">The layout' in page
    assert not (site / "frames").exists()
