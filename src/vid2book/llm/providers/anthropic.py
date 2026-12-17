"""Anthropic adapter (official ``anthropic`` SDK, Messages API)."""

from __future__ import annotations

import base64

import anthropic
from anthropic.types import (
    ImageBlockParam,
    JSONOutputFormatParam,
    MessageParam,
    OutputConfigParam,
    TextBlockParam,
)

from vid2book.errors import LlmError
from vid2book.llm.base import FailureKind, LlmRequest, LlmResult, TokenUsage, failure

_LABEL = "Anthropic"


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = 600.0,
        max_retries: int = 4,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self._client = client or anthropic.Anthropic(
            api_key=api_key, timeout=timeout, max_retries=max_retries
        )

    def generate(self, request: LlmRequest) -> LlmResult:
        content: list[ImageBlockParam | TextBlockParam] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    # The API accepts a fixed set of image types and reports others itself.
                    "media_type": image.media_type,  # type: ignore[typeddict-item]
                    "data": base64.standard_b64encode(image.data).decode("ascii"),
                },
            }
            for image in request.images
        ]
        content.append({"type": "text", "text": request.user})
        messages: list[MessageParam] = [{"role": "user", "content": content}]

        output_config: OutputConfigParam = {}
        if request.effort is not None:
            output_config["effort"] = request.effort
        if request.schema is not None:
            # The schema goes on the wire ourselves instead of through `messages.parse`,
            # so a refusal or a cut-off answer is reported as such before validation.
            schema = anthropic.transform_schema(request.schema)
            output_config["format"] = JSONOutputFormatParam(type="json_schema", schema=schema)

        try:
            # Streaming keeps long answers clear of HTTP timeouts.
            with self._client.messages.stream(
                model=request.model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                messages=messages,
                output_config=output_config if output_config else anthropic.omit,
            ) as stream:
                message = stream.get_final_message()
        except anthropic.APIError as exc:
            raise _translate(exc, request.model) from exc

        if message.stop_reason == "refusal":
            raise failure(_LABEL, "refusal")
        if message.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise failure(_LABEL, "length")
        text = "".join(block.text for block in message.content if block.type == "text")
        usage = message.usage
        cache_read = usage.cache_read_input_tokens or 0
        cache_write = usage.cache_creation_input_tokens or 0
        return LlmResult(
            text=text,
            usage=TokenUsage(
                input_tokens=usage.input_tokens + cache_read + cache_write,
                output_tokens=usage.output_tokens,
                cached_input_tokens=cache_read,
            ),
        )


def _translate(exc: anthropic.APIError, model: str) -> LlmError:
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return failure(_LABEL, "auth")
    if isinstance(exc, anthropic.NotFoundError):
        return failure(_LABEL, "model", model=model)
    if isinstance(exc, anthropic.RateLimitError):
        return failure(_LABEL, "rate_limit")
    if isinstance(exc, anthropic.APITimeoutError):
        return failure(_LABEL, "timeout")
    if isinstance(exc, anthropic.APIConnectionError):
        return failure(_LABEL, "network")
    if isinstance(exc, anthropic.APIStatusError):
        kind: FailureKind = "server" if exc.status_code >= 500 else "request"
        return failure(_LABEL, kind, detail=exc.message)
    return failure(_LABEL, "request", detail=str(exc))
