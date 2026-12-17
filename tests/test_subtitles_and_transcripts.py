"""Subtitle parsing, transcript source planning and audio chunking."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import pytest

from tests.fakes import FIXTURES, FakeAsr, segments
from vid2book import asr
from vid2book.asr.chunking import parse_silences, plan_chunks, shift_segments
from vid2book.errors import SourceError
from vid2book.schemas import Segment, SubtitleTrackInfo, VideoMeta
from vid2book.subtitles import normalize_segments, parse_json3, parse_subtitles, parse_vtt
from vid2book.transcripts import count_words, has_speech, plan_transcript


def test_json3_joins_parts_and_skips_layout_events() -> None:
    parsed = parse_json3((FIXTURES / "youtube" / "captions.json3").read_text(encoding="utf-8"))
    assert [segment.text for segment in parsed] == [
        "First we install the widget",
        "then we call render() & wait",
        "[Music]",
    ]
    # The first cue's display time overlaps the second; it is trimmed to the next start.
    assert (parsed[0].t_start, parsed[0].t_end) == (0.2, 2.6)
    assert (parsed[1].t_start, parsed[1].t_end) == (2.6, 5.6)


def test_vtt_drops_rolling_repeats_and_inline_tags() -> None:
    parsed = parse_vtt((FIXTURES / "youtube" / "captions_auto.vtt").read_bytes())
    assert [segment.text for segment in parsed] == ["first we install", "the widget", "then render"]
    assert parsed[0].t_start == pytest.approx(0.2)
    assert parsed[-1].t_end == pytest.approx(8.0)


def test_vtt_with_identifiers_notes_and_plain_cues() -> None:
    text = (
        "WEBVTT\n\nNOTE made by hand\nsecond note line\n\n"
        "1\n00:01.000 --> 00:03.000\nHello <i>there</i>\nsecond line\n\n"
        "intro-2\n00:00:03.000 --> 00:00:05.500\nGoodbye\n"
    )
    parsed = parse_vtt(text)
    assert [(s.t_start, s.t_end, s.text) for s in parsed] == [
        (1.0, 3.0, "Hello there second line"),
        (3.0, 5.5, "Goodbye"),
    ]


def test_unknown_or_broken_subtitles_raise() -> None:
    with pytest.raises(SourceError, match="Unsupported subtitle format"):
        parse_subtitles("x", ".ttml")
    with pytest.raises(SourceError, match="not valid json3"):
        parse_json3("{broken")


def test_normalize_sorts_and_drops_empty_segments() -> None:
    result = normalize_segments(
        [
            Segment(t_start=5, t_end=6, text="b"),
            Segment(t_start=0, t_end=9, text="a"),
            Segment(t_start=2, t_end=3, text=""),
        ]
    )
    assert [(s.text, s.t_start, s.t_end) for s in result] == [("a", 0, 5), ("b", 5, 6)]


def _meta(language: str | None, *tracks: SubtitleTrackInfo) -> VideoMeta:
    return VideoMeta(
        video_id="fake:v",
        source="fake",
        url="fake://video/v",
        title="V",
        language=language,
        subtitle_tracks=list(tracks),
        fetched_at=datetime.now(tz=UTC),
    )


def _track(language: str, kind: str, original: bool | None = None) -> SubtitleTrackInfo:
    return SubtitleTrackInfo.model_validate(
        {"language": language, "kind": kind, "is_original": original}
    )


def test_manual_subtitles_in_the_spoken_language_win() -> None:
    plan = plan_transcript(
        _meta("en-US", _track("de", "manual"), _track("en", "manual"), _track("en", "auto", True)),
        asr_available=True,
    )
    assert plan.manual is not None and plan.manual.language == "en"
    assert plan.use_asr is False
    assert plan.translated is None


def test_translated_manual_subtitles_do_not_block_speech_recognition() -> None:
    plan = plan_transcript(
        _meta("ja", _track("en", "manual"), _track("ja", "auto", True)), asr_available=True
    )
    assert plan.manual is None
    assert plan.use_asr is True
    assert plan.auto is not None and plan.auto.language == "ja"
    assert plan.translated is not None and plan.translated.language == "en"


def test_without_asr_auto_captions_are_planned() -> None:
    plan = plan_transcript(_meta("en", _track("en", "auto", True)), asr_available=False)
    assert (plan.manual, plan.use_asr) == (None, False)
    assert plan.auto is not None


def test_single_manual_track_is_trusted_when_the_language_is_unknown() -> None:
    plan = plan_transcript(_meta(None, _track("tr", "manual")), asr_available=True)
    assert plan.manual is not None and plan.manual.language == "tr"
    ambiguous = plan_transcript(
        _meta(None, _track("tr", "manual"), _track("en", "manual")), asr_available=True
    )
    assert ambiguous.manual is None
    assert ambiguous.use_asr is True


def test_speech_detection_ignores_sound_annotations() -> None:
    music = segments("[Music]", "(applause)", "[Müzik]")
    assert count_words(music) == 0
    assert has_speech(music, 600) is False
    assert has_speech([], 600) is False
    assert has_speech(segments("hello there"), 30) is True  # too short to judge by rate
    assert has_speech(segments("one two three"), 3600) is False  # 3 words in an hour
    assert has_speech(segments(*["word " * 20] * 10), 600) is True


def test_parse_silences() -> None:
    output = (
        "[silencedetect @ 0x1] silence_start: 12.5\n"
        "[silencedetect @ 0x1] silence_end: 13.75 | silence_duration: 1.25\n"
        "[silencedetect @ 0x1] silence_start: -0.01\n"
        "[silencedetect @ 0x1] silence_end: 40 | silence_duration: 2\n"
    )
    assert parse_silences(output) == [(12.5, 13.75), (0.0, 40.0)]


def test_chunks_cut_at_the_nearest_silence() -> None:
    assert plan_chunks(100, [], target=600) == [(0.0, 100)]
    assert plan_chunks(700, [], target=600) == [(0.0, 700)]  # within tolerance: no cut
    chunks = plan_chunks(1900, [(590, 600), (1000, 1010), (1230, 1240)], target=600)
    assert chunks == [(0.0, 595.0), (595.0, 1235.0), (1235.0, 1900)]
    # No silence near the target: cut exactly on it.
    assert plan_chunks(1500, [(100, 101)], target=600) == [
        (0.0, 600.0),
        (600.0, 1200.0),
        (1200.0, 1500),
    ]


def test_chunks_cover_the_whole_duration_without_gaps() -> None:
    chunks = plan_chunks(4000, [(i * 97.0, i * 97.0 + 1) for i in range(40)], target=600)
    assert chunks[0][0] == 0.0 and chunks[-1][1] == 4000
    assert all(left[1] == right[0] for left, right in pairwise(chunks))


def test_shift_segments_maps_back_to_the_original_timeline() -> None:
    shifted = shift_segments([Segment(t_start=1, t_end=4, text="x")], 600, limit=603)
    assert (shifted[0].t_start, shifted[0].t_end) == (601, 603)


def test_long_audio_is_transcribed_chunk_by_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extracted: list[tuple[float, float]] = []

    def fake_extract(audio: Path, start: float, end: float, dest: Path) -> None:
        extracted.append((start, end))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"wav")

    monkeypatch.setattr(asr, "find_executable", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(asr, "probe_duration", lambda audio: 1300.0)
    monkeypatch.setattr(asr, "detect_silences", lambda audio: [(595.0, 605.0)])
    monkeypatch.setattr(asr, "extract_chunk", fake_extract)
    backend = FakeAsr(texts=("a", "b"))
    progress: list[tuple[int, int]] = []

    result, chunks = asr.transcribe_audio(
        backend,
        tmp_path / "audio.webm",
        model="tiny",
        language=None,
        chunk_seconds=600,
        work_dir=tmp_path / "work",
        on_chunk=lambda done, total: progress.append((done, total)),
    )

    assert chunks == 2
    assert extracted == [(0.0, 600.0), (600.0, 1300.0)]
    assert [segment.t_start for segment in result.segments] == [0.0, 2.0, 600.0, 602.0]
    assert progress == [(1, 2), (2, 2)]
    # The language detected in the first chunk is pinned for the rest.
    assert [call[2] for call in backend.calls] == [None, "en"]
    assert not list((tmp_path / "work").glob("*.wav"))


def test_without_ffmpeg_the_file_is_transcribed_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(asr, "find_executable", lambda name: None)
    backend = FakeAsr()
    _, chunks = asr.transcribe_audio(
        backend,
        tmp_path / "audio.webm",
        model="tiny",
        language="tr",
        chunk_seconds=600,
        work_dir=tmp_path,
    )
    assert chunks == 1
    assert backend.calls == [("audio.webm", "tiny", "tr")]
