"""The native extraction engine: vid2book's own pipeline. Works with every provider."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from vid2book.asr import INSTALL_HINT, AsrBackend, transcribe_audio
from vid2book.engines import native_units
from vid2book.engines.base import VideoContext
from vid2book.errors import Vid2BookError
from vid2book.llm import LlmClient
from vid2book.schemas import (
    AcquiredSubtitle,
    Segment,
    SubtitleDocument,
    Transcript,
    TranscriptSource,
    UnitsDocument,
    VideoMeta,
    normalize_language,
)
from vid2book.transcripts import (
    AUTO_CAPTION_CONFIDENCE,
    MANUAL_CONFIDENCE,
    TRANSLATED_CONFIDENCE,
    has_speech,
    mean_confidence,
)
from vid2book.workspace.io import read_json

log = logging.getLogger(__name__)


class NativeEngine:
    name = "native"

    def __init__(self, asr: AsrBackend | None) -> None:
        self._asr = asr

    def describe(self) -> dict[str, str]:
        return {"asr_backend": self._asr.name if self._asr else "none"}

    def transcribe(self, context: VideoContext) -> Transcript:
        acquisition = context.acquisition
        warnings = list(acquisition.warnings)

        manual = self._find(acquisition.subtitles, kind="manual", original=True)
        if manual is not None:
            document = self._load(context, manual)
            return self._finish(
                context,
                TranscriptSource.MANUAL_SUBTITLE,
                document.segments,
                language=document.language,
                detail={"track": document.language},
                confidence=MANUAL_CONFIDENCE,
                warnings=warnings,
            )

        if acquisition.audio and self._asr is not None:
            try:
                return self._transcribe_audio(context, warnings)
            except Vid2BookError as exc:
                warnings.append(f"Speech recognition failed: {exc.message}")
            except Exception as exc:  # backend libraries raise their own error types
                log.exception("speech recognition crashed for %s", context.meta.video_id)
                warnings.append(f"Speech recognition failed: {exc}")

        auto = self._find(acquisition.subtitles, kind="auto")
        if auto is not None:
            document = self._load(context, auto)
            if self._asr is None:
                warnings.append(
                    "Used auto captions; local speech recognition is disabled or not installed. "
                    + INSTALL_HINT
                )
            return self._finish(
                context,
                TranscriptSource.AUTO_CAPTION,
                document.segments,
                language=document.language,
                detail={"track": document.language},
                confidence=AUTO_CAPTION_CONFIDENCE,
                warnings=warnings,
            )

        translated = self._find(acquisition.subtitles, kind="manual", original=False)
        if translated is not None:
            document = self._load(context, translated)
            warnings.append(
                f"Only a translated subtitle track ({document.language}) was available; "
                "it may not match the spoken words."
            )
            return self._finish(
                context,
                TranscriptSource.TRANSLATED_SUBTITLE,
                document.segments,
                language=document.language,
                detail={"track": document.language},
                confidence=TRANSLATED_CONFIDENCE,
                warnings=warnings,
            )

        warnings.append("No subtitles and no speech recognition result. " + INSTALL_HINT)
        return self._finish(
            context,
            TranscriptSource.NONE,
            [],
            language=context.meta.language,
            detail={},
            confidence=None,
            warnings=warnings,
        )

    def extract_units(
        self, meta: VideoMeta, transcript: Transcript, llm: LlmClient, info: str
    ) -> UnitsDocument:
        return native_units.extract_units(meta, transcript, llm, info)

    def _transcribe_audio(self, context: VideoContext, warnings: list[str]) -> Transcript:
        if self._asr is None or context.acquisition.audio is None:
            raise Vid2BookError("No audio or speech recognition backend available.")
        settings = context.settings.transcript
        result, chunks = transcribe_audio(
            self._asr,
            context.media_dir / context.acquisition.audio,
            model=settings.asr_model,
            language=context.meta.language.split("-")[0] if context.meta.language else None,
            chunk_seconds=settings.chunk_minutes * 60,
            work_dir=context.work_dir,
            on_chunk=context.on_progress,
        )
        return self._finish(
            context,
            TranscriptSource.ASR,
            result.segments,
            language=result.language or context.meta.language,
            detail={"backend": self._asr.name, "model": settings.asr_model, "chunks": str(chunks)},
            confidence=mean_confidence(result.segments),
            warnings=warnings,
        )

    @staticmethod
    def _find(
        subtitles: list[AcquiredSubtitle], *, kind: str, original: bool | None = None
    ) -> AcquiredSubtitle | None:
        for subtitle in subtitles:
            if subtitle.kind != kind:
                continue
            if original is None or bool(subtitle.is_original) == original:
                return subtitle
        return None

    @staticmethod
    def _load(context: VideoContext, subtitle: AcquiredSubtitle) -> SubtitleDocument:
        return read_json(context.media_dir / subtitle.path, SubtitleDocument)

    @staticmethod
    def _finish(
        context: VideoContext,
        source: TranscriptSource,
        segments: list[Segment],
        *,
        language: str | None,
        detail: dict[str, str],
        confidence: float | None,
        warnings: list[str],
    ) -> Transcript:
        speech = has_speech(segments, context.meta.duration)
        if not speech and source is not TranscriptSource.NONE:
            warnings.append(
                "Little or no speech detected; the video may be music or a silent screen recording."
            )
        normalized: str | None = None
        if language:
            try:
                normalized = normalize_language(language)
            except ValueError:
                normalized = None
        return Transcript(
            video_id=context.meta.video_id,
            language=normalized,
            source=source,
            source_detail=detail,
            confidence=confidence,
            has_speech=speech,
            warnings=warnings,
            segments=segments,
            created_at=datetime.now(tz=UTC),
        )
