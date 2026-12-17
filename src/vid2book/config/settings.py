"""Settings model and layered resolution.

Precedence, highest first: command line > project.yaml > user config > defaults.
Each layer is a partial mapping; layers are deep-merged and validated once.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field, ValidationError, field_validator

from vid2book.errors import ConfigError
from vid2book.schemas.base import Schema, normalize_language

ProviderName = Literal["anthropic", "openai", "gemini", "openai-compatible"]
OutputFormat = Literal["site", "md", "pdf", "obsidian", "html-single", "epub", "docx"]

PROVIDERS: tuple[ProviderName, ...] = ("anthropic", "openai", "gemini", "openai-compatible")
OUTPUT_FORMATS: tuple[OutputFormat, ...] = (
    "site",
    "md",
    "pdf",
    "obsidian",
    "html-single",
    "epub",
    "docx",
)


def _default_formats() -> list[OutputFormat]:
    return ["site", "md"]


class ProviderSettings(Schema):
    name: ProviderName | None = None
    # Only for "openai-compatible": the endpoint of a local or self-hosted server.
    base_url: str | None = None
    # Role -> model id ("cheap", "vision", "strong"). Model ids never live in code.
    roles: dict[str, str] = Field(default_factory=dict)


class AcquisitionSettings(Schema):
    video_max_height: int = Field(default=720, ge=144)
    delete_video_after_frames: bool = True
    cookies_from_browser: str | None = None
    retries: int = Field(default=5, ge=0)
    # Pause between videos and before subtitle downloads; keeps playlists under
    # the source's rate limits.
    sleep_seconds: float = Field(default=1.0, ge=0)
    socket_timeout: float = Field(default=30.0, gt=0)


class TranscriptSettings(Schema):
    asr_backend: Literal["auto", "mlx-whisper", "faster-whisper", "none"] = "auto"
    asr_model: str = "large-v3-turbo"
    # Audio longer than this is split at silences and transcribed piece by piece.
    chunk_minutes: float = Field(default=20.0, gt=0)
    # Language spoken in the videos, for sources that cannot tell (local files).
    source_language: str | None = None

    @field_validator("source_language")
    @classmethod
    def _normalize_source_language(cls, value: str | None) -> str | None:
        return normalize_language(value) if value else None


class LlmSettings(Schema):
    # Model calls in flight at the same time.
    concurrency: int = Field(default=4, ge=1)
    timeout_seconds: float = Field(default=600.0, gt=0)
    # Retries the provider SDK makes on rate limits, server errors and dropped connections.
    max_retries: int = Field(default=4, ge=0)
    # Extra attempts when an answer fails schema validation or a stage's own checks.
    schema_retries: int = Field(default=2, ge=0)
    # Reuse answers to identical calls (same prompt version, model and input).
    cache: bool = True


Pedagogy = Literal["lean", "standard", "full"]
FactCheck = Literal["off", "flag", "verify", "audit"]

# Aids of the enrichment call (stage 10b), in the order the prompt lists them. `deep` is
# the model's deep-dive layer, `focus` the focus check (spec section 3).
AID_NAMES: tuple[str, ...] = (
    "diagram",
    "compare",
    "stepper",
    "exercise",
    "pretest",
    "deep",
    "focus",
)
_PEDAGOGY_AIDS: dict[str, frozenset[str]] = {
    "lean": frozenset(),
    "standard": frozenset({"diagram", "compare", "stepper", "exercise"}),
    "full": frozenset(AID_NAMES),
}


class AidSettings(Schema):
    """Per-aid switches; an unset switch follows the `pedagogy` default."""

    diagram: bool | None = None
    compare: bool | None = None
    stepper: bool | None = None
    exercise: bool | None = None
    pretest: bool | None = None
    deep: bool | None = None
    focus: bool | None = None


class Settings(Schema):
    """Fully resolved settings. Defaults follow PROJECT_SPEC.md section 18."""

    languages: list[str] = Field(default_factory=list)  # empty: use the source language
    formats: list[OutputFormat] = Field(default_factory=_default_formats)
    mode: Literal["book", "per-video"] = "book"
    level: Literal["beginner", "intermediate", "advanced"] = "intermediate"
    depth: Literal["concise", "standard", "deep"] = "standard"
    gap_filling: Literal["none", "light", "thorough"] = "light"
    engine: Literal["native", "vidistill"] = "native"
    quick: bool = False
    reconcile_runs: int = Field(default=3, ge=1)
    outline_pause: bool = True
    translate_comments: bool = True
    # lean: no enrichment call; standard and full turn it on (DECISIONS.md, D44, D50).
    pedagogy: Pedagogy = "lean"
    aids: AidSettings = Field(default_factory=AidSettings)
    fact_check: FactCheck = "verify"
    provider: ProviderSettings = Field(default_factory=ProviderSettings)
    llm: LlmSettings = Field(default_factory=LlmSettings)
    acquisition: AcquisitionSettings = Field(default_factory=AcquisitionSettings)
    transcript: TranscriptSettings = Field(default_factory=TranscriptSettings)

    @field_validator("languages")
    @classmethod
    def _normalize_languages(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for item in value:
            code = normalize_language(item)
            if code not in seen:
                seen.append(code)
        return seen

    @field_validator("formats")
    @classmethod
    def _unique_formats(cls, value: list[OutputFormat]) -> list[OutputFormat]:
        if not value:
            raise ValueError("at least one output format is required")
        return list(dict.fromkeys(value))


def enabled_aids(settings: Settings) -> frozenset[str]:
    """The enrichment aids the settings turn on: the pedagogy default, then the switches."""
    enabled = set(_PEDAGOGY_AIDS[settings.pedagogy])
    for name in AID_NAMES:
        switch = getattr(settings.aids, name)
        if switch is True:
            enabled.add(name)
        elif switch is False:
            enabled.discard(name)
    return frozenset(enabled)


def forced_aids(settings: Settings) -> frozenset[str]:
    """Aids the user switched on explicitly; the series profile cannot turn them off."""
    return frozenset(name for name in AID_NAMES if getattr(settings.aids, name) is True)


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Return ``base`` updated with ``override``; nested mappings merge, other values replace."""
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, Mapping) and isinstance(value, Mapping):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def resolve_settings(*layers: Mapping[str, Any]) -> Settings:
    """Merge partial layers (lowest precedence first) over the defaults and validate."""
    merged: dict[str, Any] = {}
    for layer in layers:
        merged = deep_merge(merged, layer)
    try:
        return Settings.model_validate(merged)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise ConfigError(
            f"Invalid settings: {problems}",
            hint="Check the command-line options, project.yaml and the user config file.",
        ) from exc


def split_csv(value: str | None) -> list[str] | None:
    """Parse a comma-separated option ('tr,en'); None stays None so the layer is skipped."""
    if value is None:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]
