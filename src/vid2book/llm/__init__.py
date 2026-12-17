"""The LLM layer: one interface over the provider SDKs (PROJECT_SPEC.md section 9)."""

from vid2book.llm.base import (
    ROLES,
    Effort,
    ImageInput,
    LlmRequest,
    LlmResult,
    Provider,
    Role,
    TokenUsage,
)
from vid2book.llm.cache import ResponseCache
from vid2book.llm.client import LlmAnswer, LlmClient
from vid2book.llm.factory import make_llm_client, make_provider, provider_problem, resolve_roles

__all__ = [
    "ROLES",
    "Effort",
    "ImageInput",
    "LlmAnswer",
    "LlmClient",
    "LlmRequest",
    "LlmResult",
    "Provider",
    "ResponseCache",
    "Role",
    "TokenUsage",
    "make_llm_client",
    "make_provider",
    "provider_problem",
    "resolve_roles",
]
