"""Test doubles: a second source, a speech recognition backend, a yt-dlp client and
a model provider.

``FakeSource`` deliberately offers none of YouTube's optional fields (no description,
chapters, license or embed). Running the whole pipeline through it proves that no stage
depends on anything YouTube-specific.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from vid2book.asr import AsrResult
from vid2book.config.settings import Settings
from vid2book.errors import SourceError
from vid2book.llm import LlmClient, LlmRequest, LlmResult, ResponseCache, TokenUsage
from vid2book.schemas import Segment, SkipReason, SubtitleTrackInfo, VideoMeta
from vid2book.sources import ResolvedVideo, ResolveOutcome, Source, SubtitleTrack, VideoFile
from vid2book.workspace import Project

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def segments(*texts: str, step: float = 5.0) -> list[Segment]:
    return [
        Segment(t_start=index * step, t_end=(index + 1) * step, text=text)
        for index, text in enumerate(texts)
    ]


@dataclass
class FakeVideo:
    title: str
    duration: float | None = 300.0
    language: str | None = None
    manual: dict[str, list[Segment]] = field(default_factory=dict)
    auto: dict[str, list[Segment]] = field(default_factory=dict)
    has_audio: bool = True
    # When set, fetching metadata fails with this reason.
    unavailable: SkipReason | None = None


class FakeSource(Source):
    """An in-memory source addressed as ``fake://video/<id>`` and ``fake://list/<name>``."""

    name: ClassVar[str] = "fake"
    id_prefix: ClassVar[str] = "fake"

    def __init__(
        self, videos: Mapping[str, FakeVideo], lists: Mapping[str, list[str]] | None = None
    ) -> None:
        self.videos = dict(videos)
        self.lists = dict(lists or {})
        self.calls: list[str] = []

    def can_handle(self, raw: str) -> bool:
        return raw.startswith("fake://")

    def resolve(self, raw: str) -> ResolveOutcome:
        self.calls.append(f"resolve:{raw}")
        kind, _, name = raw.removeprefix("fake://").partition("/")
        if kind == "video":
            title = self.videos[name].title if name in self.videos else None
            return ResolveOutcome([ResolvedVideo(self.make_id(name), raw, title)])
        if kind == "list" and name in self.lists:
            return ResolveOutcome(
                [
                    ResolvedVideo(
                        self.make_id(local), f"fake://video/{local}", self.videos[local].title, name
                    )
                    for local in self.lists[name]
                ],
                collection_title=name,
            )
        raise SourceError(f"Unknown fake input {raw}", reason=SkipReason.UNAVAILABLE)

    def _video(self, video_id: str) -> FakeVideo:
        return self.videos[self.local_id(video_id)]

    def fetch_meta(self, video: ResolvedVideo) -> VideoMeta:
        self.calls.append(f"meta:{video.video_id}")
        fake = self._video(video.video_id)
        if fake.unavailable is not None:
            raise SourceError(f"{fake.title} is {fake.unavailable.value}", reason=fake.unavailable)
        tracks = [SubtitleTrackInfo(language=lang, kind="manual") for lang in fake.manual]
        tracks += [
            SubtitleTrackInfo(language=lang, kind="auto", is_original=True) for lang in fake.auto
        ]
        return VideoMeta(
            video_id=video.video_id,
            source=self.name,
            url=video.url,
            title=fake.title,
            duration=fake.duration,
            language=fake.language,
            subtitle_tracks=tracks,
            fetched_at=datetime.now(tz=UTC),
        )

    def fetch_subtitles(
        self, meta: VideoMeta, track: SubtitleTrackInfo, work_dir: Path
    ) -> SubtitleTrack:
        self.calls.append(f"subtitles:{meta.video_id}:{track.kind}:{track.language}")
        fake = self._video(meta.video_id)
        pool = fake.manual if track.kind == "manual" else fake.auto
        return SubtitleTrack(track, pool[track.language])

    def fetch_audio(self, meta: VideoMeta, dest_dir: Path) -> Path:
        self.calls.append(f"audio:{meta.video_id}")
        if not self._video(meta.video_id).has_audio:
            raise SourceError("No audio stream", reason=SkipReason.UNKNOWN)
        path = dest_dir / "audio.bin"
        path.write_bytes(b"not really audio")
        return path

    def fetch_video(self, meta: VideoMeta, dest_dir: Path, max_height: int) -> VideoFile:
        self.calls.append(f"video:{meta.video_id}")
        path = dest_dir / "video.bin"
        path.write_bytes(b"not really video")
        return VideoFile(path, max_height)

    def timestamp_url(self, video_id: str, url: str, seconds: float) -> str:
        return f"fake://video/{self.local_id(video_id)}#t={int(seconds)}"


class FakeAsr:
    """Speech recognition that returns canned segments and records what it was asked."""

    name = "fake-asr"

    def __init__(self, texts: tuple[str, ...] = ("recognized speech",), language: str = "en"):
        self.texts = texts
        self.language = language
        self.calls: list[tuple[str, str, str | None]] = []

    def transcribe(self, audio: Path, *, model: str, language: str | None) -> AsrResult:
        self.calls.append((audio.name, model, language))
        result = [
            Segment(t_start=i * 2.0, t_end=i * 2.0 + 2.0, text=text, confidence=0.9)
            for i, text in enumerate(self.texts)
        ]
        return AsrResult(result, self.language)


class FakeYtDlpClient:
    """Stands in for yt-dlp: serves info dicts and writes subtitle files on download."""

    def __init__(
        self,
        infos: Mapping[str, dict[str, Any]],
        *,
        errors: Mapping[str, SourceError] | None = None,
        subtitle_files: Mapping[str, tuple[str, str]] | None = None,
    ) -> None:
        self.infos = dict(infos)
        self.errors = dict(errors or {})
        # yt-dlp subtitle key -> (extension, file content)
        self.subtitle_files = dict(subtitle_files or {})
        self.extract_calls: list[tuple[str, bool]] = []
        self.download_calls: list[dict[str, Any]] = []

    def _lookup(self, url: str) -> dict[str, Any]:
        if url in self.errors:
            raise self.errors[url]
        return dict(self.infos[url])

    def extract(self, url: str, *, flat: bool) -> dict[str, Any]:
        self.extract_calls.append((url, flat))
        return self._lookup(url)

    def download(self, url: str, options: Mapping[str, Any]) -> dict[str, Any]:
        self.download_calls.append(dict(options))
        info = self._lookup(url)
        home = Path(options["paths"]["home"])
        home.mkdir(parents=True, exist_ok=True)
        if options.get("skip_download"):
            requested: dict[str, Any] = {}
            for pattern in options["subtitleslangs"]:
                key = pattern.replace("\\", "")
                if key in self.subtitle_files:
                    extension, content = self.subtitle_files[key]
                    path = home / f"subtitle.{key}.{extension}"
                    path.write_text(content, encoding="utf-8")
                    requested[key] = {"ext": extension, "filepath": str(path)}
            info["requested_subtitles"] = requested
            return info
        stem = "audio" if options["outtmpl"]["default"].startswith("audio") else "video"
        path = home / f"{stem}.webm"
        path.write_bytes(b"media")
        info["requested_downloads"] = [{"filepath": str(path)}]
        info["height"] = 720
        return info


def _block(tag: str, text: str) -> str:
    match = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", text, re.DOTALL)
    return match[1] if match else ""


CONTRADICTED = "What the units say."
# The paragraph the fake focus check flags; sections contain it only when a test adds it.
FOCUS_EXCERPT = "An aside about something else."


class FakeLlmProvider:
    """A model that answers every stage of the text pipeline from the prompt alone.

    It dispatches on the requested schema, so the same instance serves term correction,
    unit extraction, topics, the outline, the glossary and section writing. ``terms``
    maps misrecognized text to its fix. ``glossary`` maps a term to its rendering; a
    term becomes an entry when a unit mentions it. ``broken`` lists schema names (or
    "text") whose first answer is deliberately invalid, to exercise the retry path.
    ``contradict`` makes the validation check report the sentence "What the units say."
    as a contradiction; the rewrite replaces it, and drops the paragraph the fake focus
    check flags, unless ``stubborn`` is set.
    """

    name = "fake"

    def __init__(
        self,
        *,
        terms: Mapping[str, str] | None = None,
        broken: tuple[str, ...] = (),
        section: Callable[[str, list[str]], str] | None = None,
        glossary: Mapping[str, str] | None = None,
        profile_aids: tuple[str, ...] = (
            "diagram",
            "compare",
            "stepper",
            "exercise",
            "pretest",
            "deep",
            "focus",
        ),
        unreasoned: bool = False,
        contradict: bool = False,
        stubborn: bool = False,
    ) -> None:
        self.terms = dict(terms or {})
        self.glossary = dict(glossary if glossary is not None else {"tensor": "tensör"})
        self.broken = set(broken)
        self.section = section
        self.profile_aids = list(profile_aids)
        self.unreasoned = unreasoned
        self.contradict = contradict
        self.stubborn = stubborn
        self.requests: list[LlmRequest] = []

    def kinds(self) -> list[str]:
        return [request.schema.__name__ if request.schema else "text" for request in self.requests]

    def generate(self, request: LlmRequest) -> LlmResult:
        self.requests.append(request)
        kind = request.schema.__name__ if request.schema else "text"
        if kind in self.broken:
            self.broken.discard(kind)
            text = "{}" if request.schema else "# Broken\n\nNo references here."
        else:
            handler = getattr(self, f"_{kind}")
            text = (
                handler(request.user, request.system)
                if kind in ("WireOutline", "WireEnrichment")
                else handler(request.user)
            )
        usage = TokenUsage(input_tokens=len(request.user) // 4, output_tokens=len(text) // 4)
        return LlmResult(text, usage)

    def _TermFixes(self, user: str) -> str:
        fixes = []
        for line in _block("transcript", user).splitlines():
            index, _, text = line.partition("] ")
            for wrong, right in self.terms.items():
                if wrong in text:
                    fixes.append({"segment": int(index[1:]), "wrong": wrong, "right": right})
        return json.dumps({"fixes": fixes})

    def _WireUnits(self, user: str) -> str:
        units = []
        for line in _block("transcript", user).splitlines():
            start, _, text = line.partition("] ")
            units.append(
                {
                    "type": "concept",
                    "t_start": float(start[1:]),
                    "t_end": float(start[1:]) + 1,
                    "content": f"Fact: {text}",
                    "evidence": text,
                    "confidence": 0.9,
                    "depends_on": [],
                    "language": None,
                    "file_path": None,
                    "is_partial": False,
                    "supersedes": None,
                }
            )
        return json.dumps({"units": units})

    def _WireTopics(self, user: str) -> str:
        # One topic per unit keeps the unit order of the outline easy to predict.
        numbers = [int(n) for n in re.findall(r"^#(\d+) \[", _block("units", user), re.M)]
        title = re.search(r"^Title: (.*)$", _block("video", user), re.M)
        topics = [
            {"title": f"Topic {number}", "summary": f"Unit {number}.", "units": [number]}
            for number in numbers
        ]
        return json.dumps(
            {
                "video_title": f"About {title[1] if title else 'a video'}",
                "video_summary": "What the video teaches.",
                "topics": topics,
                "excluded": [],
            }
        )

    def _WireOutline(self, user: str, system: str) -> str:
        found = re.findall(r"^T(\d+) \(video (\d+),", _block("topics", user), re.M)
        topics = [(int(number), int(video)) for number, video in found]
        if "one section per video" in system:
            videos = list(dict.fromkeys(video for _number, video in topics))
            per_video = [
                {
                    "title": f"Video {video}",
                    "summary": f"What video {video} teaches.",
                    "topics": [],
                    "subsections": [
                        {"title": f"Part {number}", "topics": [number]}
                        for number, owner in topics
                        if owner == video
                    ],
                    "prerequisites": [position - 1] if position > 1 else [],
                }
                for position, video in enumerate(videos, start=1)
            ]
            return json.dumps({"title": "Fake Series", "sections": per_video})
        numbers = [number for number, _video in topics]
        half = (len(numbers) + 1) // 2 if len(numbers) >= 4 else len(numbers)
        sections = [
            {
                "title": "Basics",
                "summary": "The first ideas.",
                "topics": numbers[:1],
                "subsections": [{"title": "First steps", "topics": numbers[1:half]}],
                "prerequisites": [],
            }
        ]
        if numbers[half:]:
            sections.append(
                {
                    "title": "Going further",
                    "summary": "The rest.",
                    "topics": [],
                    "subsections": [{"title": "More", "topics": numbers[half:]}],
                    "prerequisites": [1],
                }
            )
        return json.dumps({"title": "Fake Book", "sections": sections})

    def _WireGlossary(self, user: str) -> str:
        lines = re.findall(r"^#(\d+) \[\w+\] (.*)$", _block("units", user), re.M)
        entries = []
        for term, rendering in self.glossary.items():
            numbers = [int(n) for n, text in lines if term in text.lower()]
            if numbers:
                entries.append(
                    {
                        "term": term,
                        "rendering": rendering,
                        "definition": f"What {rendering} means.",
                        "units": numbers,
                    }
                )
        return json.dumps({"entries": entries})

    def _WireProfile(self, user: str) -> str:
        return json.dumps(
            {
                "content_type": "coding_tutorial",
                "audience": "Developers new to the subject.",
                "subject": "What the series teaches.",
                "aids": self.profile_aids,
                "notes": "",
            }
        )

    def _WireEnrichment(self, user: str, system: str) -> str:
        """One aid of each allowed kind; aids the prompt does not allow are left out, as
        a model would."""
        listed = re.search(r"^Allowed aids: (.*)\.$", system, re.M)
        allowed = set(re.findall(r"`(\w+)`", listed[1])) if listed else set()
        section = _block("section", user)
        refs = re.findall(r"^- ref: (\S+)$", _block("units", user), re.M)
        heading = next(iter(re.findall(r"^## (.*)$", section, re.M)), "")
        title = next(iter(re.findall(r"^# (.*)$", section, re.M)), "")
        answer: dict[str, list[Any]] = {
            key: []
            for key in ("diagrams", "compares", "steppers", "exercises", "pretest", "deep", "focus")
        }
        if "compare" in allowed:
            answer["compares"].append(
                {
                    "heading": heading or title,
                    "title": "Side by side",
                    "origin": "source",
                    "because": "",
                    "refs": refs[:1],
                    "columns": ["Aspect", "A", "B"],
                    "rows": [["Speed", "fast", "slow"]],
                }
            )
        if "exercise" in allowed:
            answer["exercises"].append(
                {
                    "heading": title,
                    "title": "Try it",
                    "origin": "model",
                    "because": "" if self.unreasoned else "The videos give no practice.",
                    "refs": [],
                    "level": "easy",
                    "task": "Do the thing.",
                    "hints": ["Start small."],
                    "solution": "Done.",
                }
            )
        if "pretest" in allowed:
            answer["pretest"].append(
                {
                    "prompt": "Already known?",
                    "options": [
                        {"text": "Yes", "correct": True, "why": "Right."},
                        {"text": "No", "correct": False, "why": "Wrong."},
                    ],
                    "explanation": "",
                }
            )
        if "deep" in allowed:
            answer["deep"].append(
                {
                    "heading": title,
                    "title": "Under the hood",
                    "because": "Not in the video.",
                    "body": "More detail.",
                }
            )
        if "focus" in allowed:
            answer["focus"].append(
                {"excerpt": FOCUS_EXCERPT, "problem": "repeats", "note": "Said before."}
            )
        return json.dumps(answer)

    def _WireGaps(self, user: str) -> str:
        """A high, a medium and an outdated gap; the model writes boxes for both of the
        first two, and the stage keeps only those the setting asks for."""
        title = re.search(r"^Title: (.*)$", _block("section", user), re.M)
        refs = re.findall(r"^- ref: (\S+)$", _block("units", user), re.M)
        heading = title[1] if title else ""
        gaps = [
            {
                "kind": "prerequisite",
                "severity": "high",
                "heading": heading,
                "question": "What is a tensor?",
                "refs": [],
                "title": "Tensors in short",
                "body": "A tensor is an array with any number of dimensions.",
            },
            {
                "kind": "quick_concept",
                "severity": "medium",
                "heading": heading,
                "question": "Why does the order matter?",
                "refs": refs[:1],
                "title": "Order",
                "body": "The order decides the shape.",
            },
            {
                "kind": "outdated",
                "severity": "medium",
                "heading": heading,
                "question": "Is this API still current?",
                "refs": refs[:1],
                "title": "",
                "body": "",
            },
        ]
        return json.dumps({"gaps": gaps})

    def _WireVerdict(self, user: str) -> str:
        flag = _block("flag", user)
        confirmed = "CONFIRM" in flag
        return json.dumps(
            {
                "verdict": "confirmed" if confirmed else "rejected",
                "type": "outdated",
                "claim": "The video says X.",
                "correct": "Y is current.",
                "explanation": "X changed.",
                "confidence": "high",
                "as_of": "2026",
            }
        )

    def _WireAudit(self, user: str) -> str:
        refs = re.findall(r"^- ref: (\S+)$", _block("units", user), re.M)
        title = next(iter(_block("section", user).splitlines()), "")
        findings = [
            {
                "heading": title,
                "type": "caution",
                "claim": "Something risky.",
                "correct": "Do it safely.",
                "explanation": "It is risky.",
                "confidence": "medium",
                "as_of": "2026",
                "refs": refs[:1],
            }
        ]
        return json.dumps({"findings": findings})

    def _WireReview(self, user: str) -> str:
        section = _block("section", user)
        refs = re.findall(r"^- ref: (\S+)$", _block("units", user), re.M)
        issues = []
        if self.contradict and CONTRADICTED in section:
            issues.append(
                {
                    "kind": "contradiction",
                    "excerpt": CONTRADICTED,
                    "refs": refs[:1],
                    "explanation": "The units say otherwise.",
                }
            )
        return json.dumps({"issues": issues})

    def _WireJudgement(self, user: str) -> str:
        return json.dumps({"clarity": 4, "depth": 3, "accuracy": 5, "notes": "Fine."})

    def _revise(self, user: str) -> str:
        section = _block("section", user)
        if self.stubborn:
            return section
        return section.replace(CONTRADICTED, "The units agree.").replace(FOCUS_EXCERPT, "")

    def _text(self, user: str) -> str:
        if "<problems>" in user:
            return self._revise(user)
        title = re.search(r"^Title: (.*)$", _block("section", user), re.M)
        refs = re.findall(r"^- ref: (\S+)$", _block("units", user), re.M)
        name = title[1] if title else "Untitled"
        if self.section is not None:
            return self.section(name, refs)
        cited = " ".join(f"{{t}}`{ref}`" for ref in refs)
        return (
            f"# {name}\n\nWhat the units say. {cited}\n\n"
            ":::pitfall Watch out\nA common mistake.\n:::\n"
        )


def fake_llm(
    provider: FakeLlmProvider | None = None,
) -> Callable[[Settings, Project], LlmClient]:
    """An ``llm_factory`` for ``Pipeline``: the fake provider behind the real client."""
    shared = provider or FakeLlmProvider()

    def factory(settings: Settings, project: Project) -> LlmClient:
        return LlmClient(
            shared,
            {"cheap": "fake-small", "vision": "fake-vision", "strong": "fake-large"},
            cache=ResponseCache(project.cache_dir / "llm") if settings.llm.cache else None,
            concurrency=settings.llm.concurrency,
            schema_retries=settings.llm.schema_retries,
        )

    return factory
