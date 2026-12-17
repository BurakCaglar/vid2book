"""Transcript source planning and speech statistics.

Priority (PROJECT_SPEC.md stage 3): manual subtitles in the spoken language, then local
speech recognition, then auto captions. A manual track in another language is a
translation and only used when nothing else exists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from vid2book.schemas import Segment, SubtitleTrackInfo, VideoMeta, base_language

# Heuristic confidence priors per source; ASR computes its own from token probabilities.
MANUAL_CONFIDENCE = 0.95
AUTO_CAPTION_CONFIDENCE = 0.6
TRANSLATED_CONFIDENCE = 0.5

# Sound annotations such as "[Music]" or "(applause)", including full-width parentheses.
_ANNOTATION = re.compile("[\\[(\uff08][^\\])\uff09]{0,40}[\\])\uff09]")
_WORD = re.compile(r"\w+", re.UNICODE)
_MIN_WORDS_PER_MINUTE = 8.0
_MIN_DURATION_FOR_SPEECH_CHECK = 60.0


@dataclass(frozen=True)
class TranscriptPlan:
    manual: SubtitleTrackInfo | None  # manual track in the spoken language
    auto: SubtitleTrackInfo | None  # auto captions in the spoken language
    translated: SubtitleTrackInfo | None  # manual track in another language (last resort)
    use_asr: bool


def plan_transcript(meta: VideoMeta, *, asr_available: bool) -> TranscriptPlan:
    manual_tracks = [track for track in meta.subtitle_tracks if track.kind == "manual"]
    auto_tracks = [track for track in meta.subtitle_tracks if track.kind == "auto"]
    auto = next((track for track in auto_tracks if track.is_original is not False), None)

    spoken = meta.language or (auto.language if auto else None)
    manual: SubtitleTrackInfo | None = None
    if spoken:
        manual = next(
            (t for t in manual_tracks if base_language(t.language) == base_language(spoken)), None
        )
    else:
        flagged = [track for track in manual_tracks if track.is_original]
        if flagged:
            manual = flagged[0]
        elif len(manual_tracks) == 1:
            # The only manual track of a video with no language information is almost
            # always the spoken language.
            manual = manual_tracks[0]
    translated = None
    if manual is None and manual_tracks:
        translated = next(
            (t for t in manual_tracks if base_language(t.language) == "en"), manual_tracks[0]
        )
    return TranscriptPlan(
        manual=manual,
        auto=auto,
        translated=translated,
        use_asr=manual is None and asr_available,
    )


def count_words(segments: list[Segment]) -> int:
    """Spoken words, ignoring sound annotations such as "[Music]"."""
    return sum(len(_WORD.findall(_ANNOTATION.sub(" ", segment.text))) for segment in segments)


def has_speech(segments: list[Segment], duration: float | None) -> bool:
    """False when a video is effectively silent (music or screen recording only)."""
    words = count_words(segments)
    if words == 0:
        return False
    if duration is None or duration < _MIN_DURATION_FOR_SPEECH_CHECK:
        return True
    return words / (duration / 60) >= _MIN_WORDS_PER_MINUTE


def mean_confidence(segments: list[Segment]) -> float | None:
    values = [segment.confidence for segment in segments if segment.confidence is not None]
    return round(sum(values) / len(values), 3) if values else None
