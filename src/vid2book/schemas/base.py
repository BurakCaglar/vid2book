"""Base classes shared by every schema.

Every file a stage writes is a :class:`VersionedDocument`. The version is bumped when a
field changes meaning or a required field is added, so a stage can refuse files written
by a newer release instead of misreading them.
"""

from __future__ import annotations

import re
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, field_validator

# "<source prefix>:<source-local id>", e.g. "yt:dQw4w9WgXcQ". The prefix keeps ids from
# different sources apart; nothing downstream assumes a particular source.
VIDEO_ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*:[^\s:/\\]+$")

# Loose BCP 47 shape: "en", "pt-BR", "zh-Hans".
LANGUAGE_PATTERN = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class Schema(BaseModel):
    """Strict model: unknown fields are rejected so typos and stale files surface early."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class VersionedDocument(Schema):
    """A document persisted to disk with an explicit schema version."""

    SCHEMA_VERSION: ClassVar[int] = 1

    schema_version: int = 1

    @field_validator("schema_version")
    @classmethod
    def _supported_version(cls, value: int) -> int:
        if value > cls.SCHEMA_VERSION:
            raise ValueError(
                f"schema_version {value} is newer than this release supports "
                f"({cls.SCHEMA_VERSION}); upgrade vid2book"
            )
        if value < 1:
            raise ValueError("schema_version must be >= 1")
        return value


def validate_video_id(value: str) -> str:
    if not VIDEO_ID_PATTERN.match(value):
        raise ValueError(f"invalid video id {value!r}; expected '<source>:<id>'")
    return value


def normalize_language(value: str) -> str:
    """Validate a language tag and normalize its primary subtag to lower case."""
    value = value.strip()
    if not LANGUAGE_PATTERN.match(value):
        raise ValueError(f"invalid language code {value!r}; expected e.g. 'en' or 'pt-BR'")
    primary, _, rest = value.partition("-")
    return primary.lower() + (f"-{rest}" if rest else "")


def base_language(value: str) -> str:
    """Primary subtag of a language tag: 'en-US' -> 'en'."""
    return value.partition("-")[0].lower()
