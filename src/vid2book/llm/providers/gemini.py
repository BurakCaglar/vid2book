"""Google Gemini adapter (official ``google-genai`` SDK, Gemini Developer API)."""

from __future__ import annotations

from google import genai
from google.genai import errors, types

from vid2book.errors import LlmError
from vid2book.llm.base import LlmRequest, LlmResult, TokenUsage, failure

_LABEL = "Gemini"


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = 600.0,
        max_retries: int = 4,
        client: genai.Client | None = None,
    ) -> None:
        # This SDK takes the timeout in milliseconds and retries only when told to.
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=int(timeout * 1000),
                retry_options=types.HttpRetryOptions(attempts=max_retries + 1),
            ),
        )

    def generate(self, request: LlmRequest) -> LlmResult:
        contents: list[types.Part] = [
            types.Part.from_bytes(data=image.data, mime_type=image.media_type)
            for image in request.images
        ]
        contents.append(types.Part.from_text(text=request.user))
        config = types.GenerateContentConfig(
            system_instruction=request.system,
            max_output_tokens=request.max_output_tokens,
        )
        if request.schema is not None:
            # `response.parsed` is only filled for `response_schema`; with a plain JSON
            # schema the client validates the text itself, like for every provider.
            config.response_mime_type = "application/json"
            config.response_json_schema = request.schema.model_json_schema()
        try:
            response = self._client.models.generate_content(
                model=request.model, contents=contents, config=config
            )
        except errors.APIError as exc:
            raise _translate(exc, request.model) from exc

        candidate = response.candidates[0] if response.candidates else None
        reason = candidate.finish_reason if candidate else None
        if reason == types.FinishReason.MAX_TOKENS:
            raise failure(_LABEL, "length")
        text = response.text
        if not text:
            raise failure(_LABEL, "refusal", detail=reason.name if reason else "")
        usage = response.usage_metadata
        return LlmResult(
            text=text,
            usage=TokenUsage(
                input_tokens=(usage.prompt_token_count or 0) if usage else 0,
                output_tokens=(
                    (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
                    if usage
                    else 0
                ),
                cached_input_tokens=(usage.cached_content_token_count or 0) if usage else 0,
            ),
        )


def _translate(exc: errors.APIError, model: str) -> LlmError:
    code = exc.code
    if code in (401, 403):
        return failure(_LABEL, "auth")
    if code == 404:
        return failure(_LABEL, "model", model=model)
    if code == 429:
        return failure(_LABEL, "rate_limit")
    if code in (408, 504):
        return failure(_LABEL, "timeout")
    detail = exc.message or ""
    return failure(_LABEL, "server" if code >= 500 else "request", detail=detail)
