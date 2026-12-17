"""Stages 0, 1 and 3 end to end (the text stages have their own module).

Most tests drive the pipeline through ``FakeSource`` only, which shows that no stage
needs anything YouTube-specific. One test mixes both sources in a single project.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.fakes import (
    FakeAsr,
    FakeSource,
    FakeVideo,
    FakeYtDlpClient,
    fake_llm,
    load_fixture,
    segments,
)
from vid2book import asr
from vid2book.config.settings import Settings
from vid2book.errors import ConfigError, SourceError, StageNotAvailableError, Vid2BookError
from vid2book.pipeline import BuildRequest, Pipeline, parse_inputs, parse_selection
from vid2book.schemas import (
    InputSpec,
    ResolveReport,
    SkipReason,
    TranscriptSource,
)
from vid2book.sources import SourceRegistry, YouTubeSource
from vid2book.workspace import Workspace
from vid2book.workspace.io import read_json


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake audio is not decodable; without ffmpeg it goes to the backend whole."""
    monkeypatch.setattr(asr, "find_executable", lambda name: None)


def course() -> FakeSource:
    videos = {
        "intro": FakeVideo("Intro", language="en", manual={"en": segments("manual words here")}),
        "dubbed": FakeVideo(
            "Dubbed",
            language="ja",
            manual={"en": segments("translated words")},
            auto={"ja": segments("auto words")},
        ),
        "auto-only": FakeVideo("Auto only", language="en", auto={"en": segments("auto words")}),
        "silent": FakeVideo("Silent", duration=600, auto={"en": segments("[Music]")}),
        "bare": FakeVideo("Bare", has_audio=False),
        "private": FakeVideo("Private", unavailable=SkipReason.PRIVATE),
    }
    lists = {"Course": ["intro", "dubbed", "private", "auto-only", "intro", "silent"]}
    return FakeSource(videos, lists)


def make_pipeline(
    workspace: Workspace,
    source: FakeSource,
    asr: FakeAsr | None,
    user_settings: dict[str, Any] | None = None,
) -> Pipeline:
    def registry(settings: Settings) -> SourceRegistry:
        return SourceRegistry([source])

    return Pipeline(
        workspace,
        user_settings={
            "acquisition": {"sleep_seconds": 0},
            "outline_pause": False,
            **(user_settings or {}),
        },
        registry_factory=registry,
        asr_factory=lambda settings: asr,
        llm_factory=fake_llm(),
    )


def request(*raws: str, **options: Any) -> BuildRequest:
    return BuildRequest(inputs=[InputSpec(raw=raw) for raw in raws], **options)


def test_build_playlist_through_a_non_youtube_source(workspace: Workspace) -> None:
    source = course()
    result = make_pipeline(workspace, source, FakeAsr()).build(request("fake://list/Course"))
    project = result.project

    assert result.created is True
    assert project.name == "course"
    assert project.load_config().title == "Course"
    assert [entry.title for entry in project.load_index().entries] == [
        "Intro",
        "Dubbed",
        "Auto only",
        "Silent",
    ]
    assert [entry.position for entry in project.load_index().entries] == [1, 2, 3, 4]

    reasons = {(item.title, item.reason) for item in result.skipped}
    assert reasons == {("Private", SkipReason.PRIVATE), ("Intro", SkipReason.DUPLICATE)}
    report = read_json(project.reports_dir / "resolve.json", ResolveReport)
    assert report.resolved == 4 and len(report.skipped) == 2

    def transcript(local: str) -> Any:
        loaded = project.load_transcript(f"fake:{local}")
        assert loaded is not None
        return loaded

    # Manual subtitles in the spoken language beat everything; no audio is fetched.
    assert transcript("intro").source is TranscriptSource.MANUAL_SUBTITLE
    assert transcript("intro").segments[0].text == "manual words here"
    assert "audio:fake:intro" not in source.calls
    # A translated manual track does not count: speech recognition runs instead.
    assert transcript("dubbed").source is TranscriptSource.ASR
    assert transcript("dubbed").source_detail["backend"] == "fake-asr"
    assert transcript("auto-only").source is TranscriptSource.ASR
    assert "video:fake:intro" not in source.calls  # video is not fetched before phase 4

    manifest = project.load_manifest()
    assert manifest is not None
    assert [run.stage for run in manifest.runs] == [
        "resolve",
        "acquire",
        "transcript",
        "units",
        "outline",
        "glossary",
        "profile",
        "gaps",
        "write",
        "validate",
        "export",
    ]
    assert manifest.tools["asr_backend"] == "fake-asr"
    assert workspace.last_project_name() == "course"
    assert [stage.name for stage in result.pending][:1] == ["preanalyze"]


def test_without_speech_recognition_auto_captions_are_used(workspace: Workspace) -> None:
    source = course()
    result = make_pipeline(workspace, source, None).build(
        request("fake://video/auto-only", "fake://video/dubbed", "fake://video/silent")
    )
    project = result.project
    auto = project.load_transcript("fake:auto-only")
    assert auto is not None and auto.source is TranscriptSource.AUTO_CAPTION
    assert auto.confidence == 0.6
    assert any("uv tool install" in warning for warning in auto.warnings)
    assert not any(call.startswith("audio:") for call in source.calls)

    dubbed = project.load_transcript("fake:dubbed")
    assert dubbed is not None and dubbed.source is TranscriptSource.AUTO_CAPTION
    assert dubbed.language == "ja"

    silent = project.load_transcript("fake:silent")
    assert silent is not None and silent.has_speech is False
    assert any("Little or no speech" in warning for warning in silent.warnings)
    assert project.load_config().title == "Auto only (+2)"


def test_translated_subtitles_are_a_last_resort(workspace: Workspace) -> None:
    source = FakeSource(
        {"v": FakeVideo("V", language="ja", manual={"en": segments("translated")}, has_audio=False)}
    )
    result = make_pipeline(workspace, source, None).build(request("fake://video/v"))
    transcript = result.project.load_transcript("fake:v")
    assert transcript is not None
    assert transcript.source is TranscriptSource.TRANSLATED_SUBTITLE
    assert any("translated subtitle track" in warning for warning in transcript.warnings)


def test_video_without_any_transcript_source_is_reported(workspace: Workspace) -> None:
    # Without a transcript there is nothing to write from; the build says so and
    # keeps what it has.
    with pytest.raises(Vid2BookError, match="no knowledge units"):
        make_pipeline(workspace, course(), None).build(request("fake://video/bare"))
    transcript = workspace.open("bare").load_transcript("fake:bare")
    assert transcript is not None
    assert transcript.source is TranscriptSource.NONE
    assert transcript.segments == [] and transcript.has_speech is False


def test_failed_audio_falls_back_to_auto_captions(workspace: Workspace) -> None:
    source = FakeSource(
        {"v": FakeVideo("V", language="en", auto={"en": segments("auto")}, has_audio=False)}
    )
    result = make_pipeline(workspace, source, FakeAsr()).build(request("fake://video/v"))
    transcript = result.project.load_transcript("fake:v")
    assert transcript is not None and transcript.source is TranscriptSource.AUTO_CAPTION
    assert any("Could not fetch audio" in warning for warning in transcript.warnings)


def test_selection_only_and_exclude(workspace: Workspace) -> None:
    result = make_pipeline(workspace, course(), None).build(
        request("fake://list/Course", only="1-4", exclude="2")
    )
    assert [entry.title for entry in result.project.load_index().entries] == ["Intro", "Auto only"]
    excluded = [item for item in result.skipped if item.reason is SkipReason.EXCLUDED]
    assert len(excluded) == 3  # positions 2, 5 and 6

    with pytest.raises(ConfigError, match="only 6 videos"):
        make_pipeline(workspace, course(), None).build(request("fake://list/Course", only="9"))


def test_rebuild_reuses_finished_work(workspace: Workspace) -> None:
    source = course()
    pipeline = make_pipeline(workspace, source, FakeAsr())
    pipeline.build(request("fake://list/Course"))
    source.calls.clear()

    again = pipeline.build(request("fake://list/Course"))

    assert again.created is False
    assert (again.acquire.acquired, again.acquire.reused) == (0, 4)
    assert (again.transcript.created, again.transcript.reused) == (0, 4)
    assert not any(call.startswith(("subtitles:", "audio:")) for call in source.calls)


def test_missing_media_is_fetched_again(workspace: Workspace) -> None:
    source = course()
    pipeline = make_pipeline(workspace, source, FakeAsr())
    project = pipeline.build(request("fake://video/auto-only")).project
    (project.media_dir("fake:auto-only") / "audio.bin").unlink()
    project.transcript_path("fake:auto-only").unlink()

    again = pipeline.build(request("fake://video/auto-only"))
    assert (again.acquire.acquired, again.transcript.created) == (1, 1)


def test_run_stage_replaces_previous_output(workspace: Workspace) -> None:
    source = course()
    pipeline = make_pipeline(workspace, source, None)
    project = pipeline.build(request("fake://video/auto-only")).project
    before = project.load_transcript("fake:auto-only")
    assert before is not None and before.source is TranscriptSource.AUTO_CAPTION

    with_asr = make_pipeline(workspace, source, FakeAsr())
    with_asr.run_stage(project, "acquire")
    result = with_asr.run_stage(project, "3")
    after = project.load_transcript("fake:auto-only")
    assert result.stage.name == "transcript"
    assert after is not None and after.source is TranscriptSource.ASR

    assert with_asr.run_stage(project, "resolve").detail == {"videos": 1, "skipped": 0}
    with pytest.raises(StageNotAvailableError, match="phase 7"):
        with_asr.run_stage(project, "frames")
    with pytest.raises(ConfigError, match="Unknown stage"):
        with_asr.run_stage(project, "nonsense")


def test_command_line_settings_are_saved_in_the_project(workspace: Workspace) -> None:
    pipeline = make_pipeline(workspace, course(), None, {"languages": ["de"], "depth": "deep"})
    result = pipeline.build(
        request(
            "fake://video/intro",
            name="My Book!",
            context="widgets",
            overrides={"languages": ["tr", "en"]},
        )
    )
    assert result.project.name == "my-book"
    config = result.project.load_config()
    assert config.settings == {"languages": ["tr", "en"]}
    assert config.context == "widgets"
    assert result.settings.languages == ["tr", "en"]  # command line
    assert result.settings.depth == "deep"  # user config shows through


def test_existing_project_with_other_inputs_is_not_overwritten(workspace: Workspace) -> None:
    pipeline = make_pipeline(workspace, course(), None)
    pipeline.build(request("fake://video/intro", name="book"))
    with pytest.raises(ConfigError, match="already exists with different inputs"):
        pipeline.build(request("fake://video/auto-only", name="book"))


def test_environment_problems_abort_instead_of_skipping_everything(workspace: Workspace) -> None:
    source = FakeSource(
        {
            "a": FakeVideo("A", unavailable=SkipReason.RATE_LIMITED),
            "b": FakeVideo("B", auto={"en": segments("x")}),
        }
    )
    with pytest.raises(SourceError) as error:
        make_pipeline(workspace, source, None).build(request("fake://video/a", "fake://video/b"))
    assert error.value.reason == SkipReason.RATE_LIMITED
    assert workspace.project_names() == []


def test_no_usable_video_is_an_error(workspace: Workspace) -> None:
    with pytest.raises(SourceError, match="None of the inputs produced a usable video"):
        make_pipeline(workspace, course(), None).build(request("fake://video/private"))
    with pytest.raises(SourceError, match="No source understands"):
        make_pipeline(workspace, course(), None).build(request("https://example.com/video"))


def test_two_sources_in_one_project(workspace: Workspace) -> None:
    url = "https://www.youtube.com/watch?v=SYNTH000001"
    json3 = (Path(__file__).parent / "fixtures/youtube/captions.json3").read_text(encoding="utf-8")
    youtube = YouTubeSource(
        FakeYtDlpClient(
            {url: load_fixture("youtube/video_info.json")}, subtitle_files={"en": ("json3", json3)}
        )
    )
    fake = course()
    pipeline = Pipeline(
        workspace,
        user_settings={"acquisition": {"sleep_seconds": 0}, "outline_pause": False},
        registry_factory=lambda settings: SourceRegistry([youtube, fake]),
        asr_factory=lambda settings: None,
        llm_factory=fake_llm(),
    )
    result = pipeline.build(request(url, "fake://video/intro", name="mixed"))
    project = result.project

    assert [entry.video_id for entry in project.load_index().entries] == [
        "yt:SYNTH000001",
        "fake:intro",
    ]
    assert sorted(path.name for path in project.videos_dir.iterdir() if path.is_dir()) == [
        "fake-intro",
        "yt-SYNTH000001",
    ]
    for video_id in ("yt:SYNTH000001", "fake:intro"):
        transcript = project.load_transcript(video_id)
        assert transcript is not None and transcript.source is TranscriptSource.MANUAL_SUBTITLE
    manifest = project.load_manifest()
    assert manifest is not None and "yt-dlp" in manifest.tools


def test_parse_inputs_reads_url_list_files(tmp_path: Path) -> None:
    listing = tmp_path / "urls.txt"
    listing.write_text(
        "# my course\n\nhttps://youtu.be/a | first lesson, React 19\nhttps://youtu.be/b\n  \n",
        encoding="utf-8",
    )
    assert parse_inputs([str(listing), "https://youtu.be/c | inline note"]) == [
        InputSpec(raw="https://youtu.be/a", context="first lesson, React 19"),
        InputSpec(raw="https://youtu.be/b"),
        InputSpec(raw="https://youtu.be/c", context="inline note"),
    ]
    empty = tmp_path / "empty.txt"
    empty.write_text("# nothing\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="contains no URLs"):
        parse_inputs([str(empty)])
    with pytest.raises(ConfigError, match="No input"):
        parse_inputs([])


def test_parse_selection() -> None:
    assert parse_selection(None) is None
    assert parse_selection(" ") is None
    assert parse_selection("1-3, 8,5-5") == {1, 2, 3, 5, 8}
    for bad in ("a", "3-1", "0", "1-", "-2"):
        with pytest.raises(ConfigError, match="Invalid selection"):
            parse_selection(bad)
