"""Subtitle parsers. Each returns timed segments on the video's own timeline.

Subtitle text is untrusted data: it is only ever stored and quoted, never interpreted.
"""

from __future__ import annotations

import html
import json
import re

from vid2book.errors import SourceError
from vid2book.schemas import Segment

_TAG = re.compile(r"<[^>]+>")
_WHITESPACE = re.compile(r"\s+")
_SRT_TIME = re.compile(r"(\d{2}:\d{2}:\d{2}),(\d{3})")
_VTT_TIMING = re.compile(
    r"(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})\s+-->\s+(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})"
)


def _clean(text: str) -> str:
    return _WHITESPACE.sub(" ", html.unescape(_TAG.sub("", text))).strip()


def normalize_segments(segments: list[Segment]) -> list[Segment]:
    """Sort, drop empty segments and trim display overlap between consecutive cues."""
    ordered = sorted((seg for seg in segments if seg.text), key=lambda seg: seg.t_start)
    result: list[Segment] = []
    for index, seg in enumerate(ordered):
        end = seg.t_end
        if index + 1 < len(ordered):
            next_start = ordered[index + 1].t_start
            if seg.t_start < next_start < end:
                end = next_start
        result.append(seg.model_copy(update={"t_end": max(end, seg.t_start)}))
    return result


def parse_json3(raw: str | bytes) -> list[Segment]:
    """Parse YouTube's ``json3`` timed-text format."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SourceError(f"Subtitle file is not valid json3: {exc}") from exc
    segments: list[Segment] = []
    for event in data.get("events") or []:
        parts = event.get("segs")
        if not parts or "tStartMs" not in event:
            continue
        text = _clean("".join(str(part.get("utf8", "")) for part in parts))
        if not text:
            continue
        start = float(event["tStartMs"]) / 1000
        duration = float(event.get("dDurationMs") or 0) / 1000
        segments.append(Segment(t_start=start, t_end=start + duration, text=text))
    return normalize_segments(segments)


def _vtt_time(hours: str | None, minutes: str, seconds: str, millis: str) -> float:
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000


def _vtt_cues(text: str) -> list[tuple[float, float, list[str]]]:
    """Split WebVTT into (start, end, text lines).

    Works line by line rather than on blank-line blocks, because YouTube's auto captions
    put a whitespace-only line inside every cue.
    """
    cues: list[tuple[float, float, list[str]]] = []
    current: list[str] | None = None
    after_blank = True
    last_line_followed_blank = False
    in_note = False
    for line in text.splitlines():
        stripped = line.strip()
        match = _VTT_TIMING.search(line) if "-->" in line else None
        if match:
            # A single line between a blank line and this timing line is a cue identifier.
            if current and last_line_followed_blank and not after_blank:
                current.pop()
            current = []
            cues.append(
                (_vtt_time(*match.group(1, 2, 3, 4)), _vtt_time(*match.group(5, 6, 7, 8)), current)
            )
            in_note = False
        elif not stripped:
            after_blank = True
            in_note = False
            continue
        elif after_blank and stripped.startswith(("NOTE", "STYLE", "REGION")):
            in_note = True
        elif current is not None and not in_note:
            current.append(line)
            last_line_followed_blank = after_blank
        after_blank = False
    return cues


def parse_vtt(raw: str | bytes) -> list[Segment]:
    """Parse WebVTT, including the rolling cues of auto-generated captions.

    Auto captions repeat the previous line in every new cue; lines already seen in the
    previous cue are dropped so each phrase appears once.
    """
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    segments: list[Segment] = []
    previous_lines: list[str] = []
    for start, end, lines in _vtt_cues(text):
        cue_lines = [cleaned for line in lines if (cleaned := _clean(line))]
        fresh = [line for line in cue_lines if line not in previous_lines]
        if cue_lines:
            previous_lines = cue_lines
        if fresh:
            segments.append(Segment(t_start=start, t_end=max(end, start), text=" ".join(fresh)))
    return normalize_segments(segments)


def parse_subtitles(raw: str | bytes, extension: str) -> list[Segment]:
    extension = extension.lower().lstrip(".")
    if extension == "json3":
        return parse_json3(raw)
    if extension in ("vtt", "srt"):
        # SubRip differs from WebVTT only in its header and numeric cue identifiers,
        # which the cue reader already skips.
        return parse_vtt(raw)
    raise SourceError(f"Unsupported subtitle format '{extension}'.")


def to_webvtt(raw: str | bytes, extension: str) -> str:
    """A subtitle file as WebVTT, for a browser player. Cues are kept as they are;
    SubRip only needs the header and a dot before the milliseconds."""
    text = raw.decode("utf-8-sig", errors="replace") if isinstance(raw, bytes) else raw
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    extension = extension.lower().lstrip(".")
    if extension == "vtt":
        return text if text.startswith("WEBVTT") else "WEBVTT\n\n" + text
    if extension == "srt":
        return "WEBVTT\n\n" + _SRT_TIME.sub(r"\1.\2", text.strip()) + "\n"
    raise SourceError(f"Unsupported subtitle format '{extension}'.")
