"""The provider-neutral model interface.

A provider turns one request (system text, user text, optional images, optional JSON
schema) into text plus token counts. Everything else, such as roles, caching,
validation, retries on a bad answer and concurrency, lives in ``LlmClient`` so every
provider behaves the same.

There are no sampling parameters on purpose: current provider APIs reject them on
their newer models, and the pipeline does not need them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel

from vid2book.errors import LlmError

Role = Literal["cheap", "vision", "strong"]
ROLES: tuple[Role, ...] = ("cheap", "vision", "strong")

# How hard the model should work, where a provider offers such a control.
Effort = Literal["low", "medium", "high"]

FailureKind = Literal[
    "auth", "model", "rate_limit", "timeout", "network", "request", "server", "refusal", "length"
]


@dataclass(frozen=True)
class ImageInput:
    data: bytes
    media_type: str  # e.g. "image/png"


@dataclass(frozen=True)
class LlmRequest:
    model: str
    system: str
    user: str
    images: tuple[ImageInput, ...] = ()
    max_output_tokens: int = 16000
    effort: Effort | None = None
    # When set, the answer must be a JSON document matching this model's schema.
    schema: type[BaseModel] | None = None


@dataclass(frozen=True)
class TokenUsage:
    # All input tokens, including the ones served from the provider's prompt cache.
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0


@dataclass(frozen=True)
class LlmResult:
    text: str
    usage: TokenUsage


class Provider(Protocol):
    name: str

    def generate(self, request: LlmRequest) -> LlmResult:
        """Run one request. Raises ``LlmError`` with a user-facing message on failure."""
        ...


_MESSAGES: dict[FailureKind, tuple[str, str | None]] = {
    "auth": (
        "{provider} rejected the API key.",
        "Run `vid2book init` to store a valid key, or set the provider's environment variable.",
    ),
    "model": (
        "{provider} does not know the model '{model}'.",
        "Check the role-to-model mapping (`provider.roles`) in your settings.",
    ),
    "rate_limit": (
        "{provider} kept rate-limiting the requests.",
        "Wait a little and run the command again, or lower `llm.concurrency`.",
    ),
    "timeout": (
        "A request to {provider} timed out.",
        "Run the command again; finished work is reused. `llm.timeout_seconds` sets the limit.",
    ),
    "network": (
        "Could not reach {provider}.",
        "Check the network connection (and `provider.base_url` for a local server).",
    ),
    "request": ("{provider} rejected the request.", None),
    "server": (
        "{provider} failed with a server error.",
        "Run the command again later; finished work is reused.",
    ),
    "refusal": (
        "The model declined to answer.",
        "The provider's safety system stopped this request; the source material may be the cause.",
    ),
    "length": (
        "The model's answer was cut off at the output limit.",
        "This is usually a very long section or transcript window; please report it.",
    ),
}


def failure(provider: str, kind: FailureKind, *, model: str = "", detail: str = "") -> LlmError:
    """Build the user-facing error for a failed call. ``detail`` must never hold a key."""
    template, hint = _MESSAGES[kind]
    message = template.format(provider=provider, model=model)
    if detail:
        message = f"{message} ({detail.strip()[:300]})"
    return LlmError(message, hint=hint)
