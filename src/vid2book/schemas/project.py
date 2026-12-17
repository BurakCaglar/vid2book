"""Project-level documents: project.yaml, run-manifest.json and the resolve report."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from vid2book.schemas.base import Schema, VersionedDocument


class InputSpec(Schema):
    """One user-supplied input: a URL plus an optional context note."""

    raw: str
    context: str | None = None


class ProjectConfig(VersionedDocument):
    """``project.yaml``: what the user asked for. Safe to edit by hand."""

    name: str
    title: str
    created_at: datetime
    inputs: list[InputSpec]
    only: str | None = None
    exclude: str | None = None
    context: str | None = None
    instructions: str | None = None
    # Partial settings overrides; merged over user settings and defaults at run time.
    settings: dict[str, Any] = Field(default_factory=dict)


class SkipReason(StrEnum):
    DUPLICATE = "duplicate"
    EXCLUDED = "excluded_by_selection"
    PRIVATE = "private"
    UNAVAILABLE = "unavailable"
    AGE_RESTRICTED = "age_restricted"
    MEMBERS_ONLY = "members_only"
    REGION_BLOCKED = "region_blocked"
    LIVE = "live_not_finished"
    RATE_LIMITED = "rate_limited"
    NETWORK = "network"
    TOOL_OUTDATED = "extractor_outdated"
    UNSUPPORTED = "unsupported_input"
    UNKNOWN = "unknown"


# Reasons that describe the run environment rather than one video. They abort the run
# instead of silently skipping every remaining video.
FATAL_REASONS = frozenset({SkipReason.RATE_LIMITED, SkipReason.NETWORK, SkipReason.TOOL_OUTDATED})


class SkippedVideo(Schema):
    input: str
    video_id: str | None = None
    title: str | None = None
    reason: SkipReason
    message: str


class ResolveReport(VersionedDocument):
    """``reports/resolve.json``."""

    generated_at: datetime
    inputs: list[str]
    resolved: int
    skipped: list[SkippedVideo] = Field(default_factory=list)


class StageRun(Schema):
    stage: str
    started_at: datetime
    finished_at: datetime
    ok: bool
    detail: dict[str, Any] = Field(default_factory=dict)


class RunManifest(VersionedDocument):
    """``run-manifest.json``: which tool, model and prompt versions produced the project."""

    tool_version: str
    python: str
    platform: str
    engine: str
    tools: dict[str, str] = Field(default_factory=dict)
    models: dict[str, str] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)
    runs: list[StageRun] = Field(default_factory=list)
