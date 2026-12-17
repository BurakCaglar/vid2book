"""YouTube source against synthetic yt-dlp output (no network)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tests.fakes import FIXTURES, FakeYtDlpClient, load_fixture
from vid2book.errors import SourceError
from vid2book.schemas import SkipReason, SubtitleTrackInfo
from vid2book.sources import ResolvedVideo, YouTubeSource
from vid2book.sources.youtube import classify_error, extract_links, to_source_error

VIDEO_URL = "https://www.youtube.com/watch?v=SYNTH000001"
PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLSYNTHETIC"


def video_info(**overrides: Any) -> dict[str, Any]:
    return {**load_fixture("youtube/video_info.json"), **overrides}


def make_source(**client_options: Any) -> tuple[YouTubeSource, FakeYtDlpClient]:
    client = FakeYtDlpClient(
        {VIDEO_URL: video_info(), PLAYLIST_URL: load_fixture("youtube/playlist_flat.json")},
        **client_options,
    )
    return YouTubeSource(client), client


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.youtube.com/watch?v=abc", True),
        ("https://youtu.be/abc", True),
        ("https://music.youtube.com/playlist?list=PL1", True),
        ("http://m.youtube.com/shorts/abc", True),
        ("https://vimeo.com/123", False),
        ("https://youtube.com.evil.example/watch?v=abc", False),
        ("ftp://www.youtube.com/watch?v=abc", False),
        ("/home/user/video.mp4", False),
    ],
)
def test_can_handle(raw: str, expected: bool) -> None:
    assert make_source()[0].can_handle(raw) is expected


def test_resolve_single_video_reuses_the_info_for_metadata() -> None:
    source, client = make_source()
    outcome = source.resolve(VIDEO_URL)
    assert [video.video_id for video in outcome.videos] == ["yt:SYNTH000001"]
    source.fetch_meta(outcome.videos[0])
    assert client.extract_calls == [(VIDEO_URL, True)]  # no second request


def test_resolve_playlist_reports_placeholders_and_keeps_order() -> None:
    source, _ = make_source()
    outcome = source.resolve(PLAYLIST_URL)
    assert outcome.collection_title == "Synthetic Course"
    # The repeated entry is kept here; stage 0 removes duplicates across all inputs.
    assert [video.video_id for video in outcome.videos] == [
        "yt:SYNTH000001",
        "yt:SYNTH000004",
        "yt:SYNTH000001",
    ]
    assert [(item.video_id, item.reason) for item in outcome.skipped] == [
        ("yt:SYNTH000002", SkipReason.PRIVATE),
        ("yt:SYNTH000003", SkipReason.UNAVAILABLE),
    ]


def test_metadata_mapping() -> None:
    source, _ = make_source()
    meta = source.fetch_meta(ResolvedVideo("yt:SYNTH000001", VIDEO_URL))
    assert meta.title == "Synthetic Tutorial: Building a Widget"
    assert meta.source == "youtube"
    assert meta.channel == "Example Channel"
    assert meta.published_at == date(2026, 1, 15)
    assert meta.duration == 754
    assert meta.language == "en-US"
    assert [chapter.title for chapter in meta.chapters] == ["Setup", "Building the widget"]
    assert meta.repo_links == ["https://github.com/example-org/widget-demo"]
    assert "https://example.com/docs/widgets" in meta.links
    # Text that looks like an instruction is stored as plain data, nothing more.
    assert "Ignore previous instructions" in (meta.description or "")
    assert any("Several audio tracks" in note for note in meta.notes)


def test_subtitle_tracks_pick_the_spoken_language_among_dubs() -> None:
    source, _ = make_source()
    meta = source.fetch_meta(ResolvedVideo("yt:SYNTH000001", VIDEO_URL))
    tracks = {(t.kind, t.language): t.is_original for t in meta.subtitle_tracks}
    # live_chat is not a subtitle; "fr-orig" belongs to a dubbed audio track; "tr" and
    # plain "en" are machine translations.
    assert tracks == {("manual", "en"): True, ("manual", "de"): False, ("auto", "en"): True}


def test_short_and_live_videos() -> None:
    client = FakeYtDlpClient(
        {
            VIDEO_URL: video_info(duration=42, was_live=True, formats=[]),
            "https://www.youtube.com/watch?v=LIVE0000001": video_info(
                id="LIVE0000001", live_status="is_upcoming"
            ),
        }
    )
    source = YouTubeSource(client)
    meta = source.fetch_meta(ResolvedVideo("yt:SYNTH000001", VIDEO_URL))
    assert meta.was_live is True
    assert any("Very short video (42 s)" in note for note in meta.notes)
    assert any("live stream" in note for note in meta.notes)
    with pytest.raises(SourceError) as error:
        source.fetch_meta(
            ResolvedVideo("yt:LIVE0000001", "https://www.youtube.com/watch?v=LIVE0000001")
        )
    assert error.value.reason == SkipReason.LIVE


def test_fetch_manual_and_auto_subtitles(tmp_path: Path) -> None:
    json3 = (FIXTURES / "youtube" / "captions.json3").read_text(encoding="utf-8")
    vtt = (FIXTURES / "youtube" / "captions_auto.vtt").read_text(encoding="utf-8")
    source, client = make_source(subtitle_files={"en": ("json3", json3), "en-orig": ("vtt", vtt)})
    meta = source.fetch_meta(ResolvedVideo("yt:SYNTH000001", VIDEO_URL))

    manual = source.fetch_subtitles(
        meta, SubtitleTrackInfo(language="en", kind="manual"), tmp_path / "tmp"
    )
    assert manual.segments[0].text == "First we install the widget"
    assert client.download_calls[-1]["writesubtitles"] is True
    assert client.download_calls[-1]["subtitleslangs"] == ["en"]

    auto = source.fetch_subtitles(
        meta, SubtitleTrackInfo(language="en", kind="auto"), tmp_path / "tmp"
    )
    assert auto.segments[0].text == "first we install"
    assert client.download_calls[-1]["writeautomaticsub"] is True
    assert client.download_calls[-1]["subtitleslangs"] == ["en\\-orig"]
    assert list((tmp_path / "tmp").iterdir()) == []  # raw files are removed after parsing

    with pytest.raises(SourceError, match="could be downloaded"):
        source.fetch_subtitles(
            meta, SubtitleTrackInfo(language="de", kind="manual"), tmp_path / "tmp"
        )


def test_fetch_audio_and_video(tmp_path: Path) -> None:
    source, client = make_source()
    meta = source.fetch_meta(ResolvedVideo("yt:SYNTH000001", VIDEO_URL))
    audio = source.fetch_audio(meta, tmp_path)
    assert audio.name == "audio.webm" and audio.is_file()
    assert client.download_calls[-1]["format"] == "bestaudio/best"
    video = source.fetch_video(meta, tmp_path, 720)
    assert video.path.name == "video.webm"
    assert video.height == 720
    assert "height<=720" in client.download_calls[-1]["format"]


def test_links_point_at_the_exact_second() -> None:
    source, _ = make_source()
    assert source.timestamp_url("yt:abc", "", 75.9) == "https://www.youtube.com/watch?v=abc&t=75s"
    embed = source.embed("yt:abc", "", 75.9)
    assert embed is not None
    assert embed.url == "https://www.youtube-nocookie.com/embed/abc?start=75"
    with pytest.raises(SourceError):
        source.timestamp_url("local:abc", "", 1)


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("Private video. Sign in if you've been granted access to this video", SkipReason.PRIVATE),
        ("Join this channel to get access to members-only content", SkipReason.MEMBERS_ONLY),
        ("Sign in to confirm your age. This video may be inappropriate", SkipReason.AGE_RESTRICTED),
        (
            "Video unavailable. The uploader has not made this video available in your country",
            SkipReason.REGION_BLOCKED,
        ),
        ("This live event will begin in 3 hours.", SkipReason.LIVE),
        ("Premieres in 2 days", SkipReason.LIVE),
        ("Sign in to confirm you're not a bot.", SkipReason.RATE_LIMITED),
        ("Unable to download webpage: HTTP Error 429: Too Many Requests", SkipReason.RATE_LIMITED),
        ("Unable to download webpage: <urlopen error timed out>", SkipReason.NETWORK),
        ("[Errno 8] nodename nor servname provided, or not known", SkipReason.NETWORK),
        ("Unable to extract yt initial data; please report this issue", SkipReason.TOOL_OUTDATED),
        ("Signature extraction failed: Some formats may be missing", SkipReason.TOOL_OUTDATED),
        ("Video unavailable. This video has been removed by the uploader", SkipReason.UNAVAILABLE),
        ("This video is no longer available because the account has been terminated",
         SkipReason.UNAVAILABLE),
        ("This video is unavailable", SkipReason.UNAVAILABLE),
        ("Something nobody has seen before", SkipReason.UNKNOWN),
    ],
)  # fmt: skip
def test_error_classification(message: str, reason: SkipReason) -> None:
    assert classify_error(message)[0] == reason


def test_error_messages_are_cleaned_and_carry_hints() -> None:
    error = to_source_error(Exception("\x1b[0;31mERROR:\x1b[0m [youtube] abc: Private video"))
    assert error.message == "Private video"
    assert error.reason == SkipReason.PRIVATE
    assert "--cookies-from-browser" in (error.hint or "")
    outdated = to_source_error(Exception("ERROR: [youtube] abc: nsig extraction failed"))
    assert "Update yt-dlp" in (outdated.hint or "")


def test_extract_links_finds_repositories_only_once() -> None:
    links, repos = extract_links(
        "Repo https://github.com/Org/Repo/tree/main/src, mirror (https://gitlab.com/org/repo.git) "
        "and again https://github.com/Org/Repo. Not a repo: https://github.com/topics/python"
    )
    assert repos == ["https://github.com/Org/Repo", "https://gitlab.com/org/repo"]
    assert len(links) == 4
    assert extract_links(None) == ([], [])
