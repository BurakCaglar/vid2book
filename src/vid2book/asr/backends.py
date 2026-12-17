"""The two local Whisper backends. Both are optional (`vid2book[asr]`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vid2book.asr.base import AsrResult, confidence_from_logprob
from vid2book.schemas import Segment

# Short model names -> MLX conversions on the Hugging Face hub. A name containing "/"
# is passed through, so any other converted model can be configured.
_MLX_REPOS = {
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "base": "mlx-community/whisper-base-mlx",
    "tiny": "mlx-community/whisper-tiny",
}


def _segment(start: float, end: float, text: str, avg_logprob: float | None) -> Segment | None:
    text = text.strip()
    if not text:
        return None
    start = max(float(start), 0.0)
    return Segment(
        t_start=start,
        t_end=max(float(end), start),
        text=text,
        confidence=confidence_from_logprob(avg_logprob),
    )


class MlxWhisperBackend:
    """Whisper on Apple silicon through MLX (uses the GPU)."""

    name = "mlx-whisper"

    def transcribe(self, audio: Path, *, model: str, language: str | None) -> AsrResult:
        import mlx_whisper

        repo = model if "/" in model else _MLX_REPOS.get(model, f"mlx-community/whisper-{model}")
        options: dict[str, Any] = {"path_or_hf_repo": repo, "verbose": None}
        if language:
            options["language"] = language
        result = mlx_whisper.transcribe(str(audio), **options)
        segments = [
            segment
            for item in result.get("segments") or []
            if (
                segment := _segment(
                    item["start"], item["end"], item.get("text", ""), item.get("avg_logprob")
                )
            )
        ]
        return AsrResult(segments, result.get("language"))


class FasterWhisperBackend:
    """Whisper through CTranslate2: CUDA when available, otherwise CPU."""

    name = "faster-whisper"

    def __init__(self) -> None:
        self._models: dict[str, Any] = {}

    def transcribe(self, audio: Path, *, model: str, language: str | None) -> AsrResult:
        from faster_whisper import WhisperModel

        if model not in self._models:
            self._models[model] = WhisperModel(model, device="auto", compute_type="default")
        raw_segments, info = self._models[model].transcribe(
            str(audio), language=language, vad_filter=True
        )
        segments = [
            segment
            for item in raw_segments
            if (segment := _segment(item.start, item.end, item.text, item.avg_logprob))
        ]
        return AsrResult(segments, info.language)
