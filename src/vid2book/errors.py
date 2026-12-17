"""Exception hierarchy. Every error carries a user-facing message and an optional hint."""

from __future__ import annotations


class Vid2BookError(Exception):
    """Base class for errors that should be shown to the user without a traceback."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class ConfigError(Vid2BookError):
    """Invalid settings, project file or command-line combination."""


class WorkspaceError(Vid2BookError):
    """Problems with the workspace directory or a path that would escape it."""


class SchemaError(Vid2BookError):
    """A pipeline file does not match its schema or has an unsupported version."""


class ExternalToolError(Vid2BookError):
    """A required external tool (ffmpeg, a JavaScript runtime) is missing or failed."""


class SourceError(Vid2BookError):
    """A source could not resolve or fetch something.

    ``reason`` is one of the ``SkipReason`` values so callers can decide whether to
    skip the video or abort the run.
    """

    def __init__(self, message: str, *, reason: str = "unknown", hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
        self.reason = reason


class LlmError(Vid2BookError):
    """A model call failed: bad key, unknown model, rate limit, network, refusal."""


class LlmOutputError(LlmError):
    """The model's answer did not match the requested schema, even after retries."""


class StageNotAvailableError(Vid2BookError):
    """The requested stage or command belongs to a later delivery phase."""
