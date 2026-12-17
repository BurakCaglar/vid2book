"""OpenAI adapters (official ``openai`` SDK).

``OpenAIProvider`` talks to OpenAI itself through the Responses API.
``OpenAICompatibleProvider`` talks to local or self-hosted servers (Ollama, LM Studio,
vLLM, ...) through Chat Completions, the one surface they all implement.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import openai
from openai.types.responses import Response
from pydantic import ValidationError

from vid2book.errors import LlmError, LlmOutputError
from vid2book.llm.base import (
    FailureKind,
    ImageInput,
    LlmRequest,
    LlmResult,
    TokenUsage,
    failure,
)


def _data_uri(image: ImageInput) -> str:
    return f"data:{image.media_type};base64,{base64.standard_b64encode(image.data).decode('ascii')}"


def _translate(exc: openai.OpenAIError, label: str, model: str) -> LlmError:
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return failure(label, "auth")
    if isinstance(exc, openai.NotFoundError):
        return failure(label, "model", model=model)
    if isinstance(exc, openai.RateLimitError):
        return failure(label, "rate_limit")
    if isinstance(exc, openai.APITimeoutError):
        return failure(label, "timeout")
    if isinstance(exc, openai.APIConnectionError):
        return failure(label, "network")
    if isinstance(exc, openai.APIStatusError):
        kind: FailureKind = "server" if exc.status_code >= 500 else "request"
        return failure(label, kind, detail=exc.message)
    if isinstance(exc, openai.LengthFinishReasonError):
        return failure(label, "length")
    if isinstance(exc, openai.ContentFilterFinishReasonError):
        return failure(label, "refusal")
    return failure(label, "request", detail=str(exc))


class OpenAIProvider:
    name = "openai"
    _label = "OpenAI"

    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = 600.0,
        max_retries: int = 4,
        client: openai.OpenAI | None = None,
    ) -> None:
        self._client = client or openai.OpenAI(
            api_key=api_key, timeout=timeout, max_retries=max_retries
        )

    def generate(self, request: LlmRequest) -> LlmResult:
        content: list[dict[str, Any]] = [{"type": "input_text", "text": request.user}]
        content += [
            {"type": "input_image", "image_url": _data_uri(image), "detail": "auto"}
            for image in request.images
        ]
        # The SDK's input type is a deep union of TypedDicts; plain dicts are the
        # documented way to write it.
        payload: Any = [{"role": "user", "content": content}]
        response: Response
        try:
            if request.schema is not None:
                response = self._client.responses.parse(
                    model=request.model,
                    instructions=request.system,
                    input=payload,
                    text_format=request.schema,
                    max_output_tokens=request.max_output_tokens,
                )
            else:
                response = self._client.responses.create(
                    model=request.model,
                    instructions=request.system,
                    input=payload,
                    max_output_tokens=request.max_output_tokens,
                )
        except ValidationError as exc:
            # `responses.parse` validates while reading the answer.
            raise LlmOutputError(
                "OpenAI returned JSON that does not match the requested schema."
            ) from exc
        except openai.OpenAIError as exc:
            raise _translate(exc, self._label, request.model) from exc

        if response.status == "incomplete":
            reason = response.incomplete_details.reason if response.incomplete_details else None
            raise failure(self._label, "refusal" if reason == "content_filter" else "length")
        text = response.output_text
        if not text:
            raise failure(self._label, "refusal")
        usage = response.usage
        return LlmResult(
            text=text,
            usage=TokenUsage(
                input_tokens=usage.input_tokens if usage else 0,
                output_tokens=usage.output_tokens if usage else 0,
                cached_input_tokens=usage.input_tokens_details.cached_tokens if usage else 0,
            ),
        )


class OpenAICompatibleProvider:
    """Chat Completions against a server that speaks OpenAI's wire format."""

    name = "openai-compatible"
    _label = "The OpenAI-compatible server"

    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        *,
        timeout: float = 600.0,
        max_retries: int = 4,
        client: openai.OpenAI | None = None,
    ) -> None:
        # Local servers usually ignore the key, but the SDK insists on one.
        self._client = client or openai.OpenAI(
            base_url=base_url,
            api_key=api_key or "not-needed",
            timeout=timeout,
            max_retries=max_retries,
        )
        # Set once the server turns out not to support `json_schema` response formats.
        self._json_mode_only = False

    def generate(self, request: LlmRequest) -> LlmResult:
        try:
            if request.schema is not None and not self._json_mode_only:
                try:
                    return self._complete(request, strict=True)
                except openai.BadRequestError:
                    self._json_mode_only = True
                except openai.UnprocessableEntityError:
                    self._json_mode_only = True
            return self._complete(request, strict=False)
        except openai.OpenAIError as exc:
            raise _translate(exc, self._label, request.model) from exc

    def _complete(self, request: LlmRequest, *, strict: bool) -> LlmResult:
        system = request.system
        response_format: Any = openai.omit
        if request.schema is not None:
            schema = request.schema.model_json_schema()
            if strict:
                response_format = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": request.schema.__name__,
                        "schema": schema,
                        "strict": True,
                    },
                }
            else:
                response_format = {"type": "json_object"}
                system = (
                    f"{system}\n\nAnswer with one JSON object and nothing else. It must match "
                    f"this JSON schema:\n{json.dumps(schema, ensure_ascii=False)}"
                )
        user: Any = request.user
        if request.images:
            user = [{"type": "text", "text": request.user}] + [
                {"type": "image_url", "image_url": {"url": _data_uri(image)}}
                for image in request.images
            ]
        messages: Any = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        completion = self._client.chat.completions.create(
            model=request.model,
            messages=messages,
            max_tokens=request.max_output_tokens,
            response_format=response_format,
        )
        choice = completion.choices[0]
        if choice.finish_reason == "length":
            raise failure(self._label, "length")
        text = choice.message.content or ""
        if request.schema is not None:
            text = _json_part(text)
        usage = completion.usage
        details = usage.prompt_tokens_details if usage else None
        return LlmResult(
            text=text,
            usage=TokenUsage(
                input_tokens=usage.prompt_tokens if usage else 0,
                output_tokens=usage.completion_tokens if usage else 0,
                cached_input_tokens=(details.cached_tokens or 0) if details else 0,
            ),
        )


def _json_part(text: str) -> str:
    """Local models often wrap JSON in a code fence or a sentence; keep the object."""
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text
