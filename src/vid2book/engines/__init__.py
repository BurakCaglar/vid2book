"""Extraction engines (stages 2-7)."""

from vid2book.asr import AsrBackend
from vid2book.config.settings import Settings
from vid2book.engines.base import ExtractionEngine, VideoContext
from vid2book.engines.native import NativeEngine
from vid2book.errors import StageNotAvailableError


def make_engine(settings: Settings, asr: AsrBackend | None) -> ExtractionEngine:
    if settings.engine == "native":
        return NativeEngine(asr)
    raise StageNotAvailableError(
        f"The '{settings.engine}' extraction engine arrives in a later phase.",
        hint="Use the default engine: native.",
    )


__all__ = ["ExtractionEngine", "NativeEngine", "VideoContext", "make_engine"]
