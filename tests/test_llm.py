"""The LLM layer: the client, the factory and the four provider adapters.

The adapters run against stand-ins for the SDK clients, so nothing here needs a key
or the network. What is checked is the shape of the request each adapter sends and how
it reads the answer.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import openai
import pytest
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel

from vid2book.config.settings import resolve_settings
from vid2book.errors import ConfigError, LlmError, LlmOutputError
from vid2book.llm import (
    ImageInput,
    LlmClient,
    LlmRequest,
    LlmResult,
    ResponseCache,
    TokenUsage,
    make_provider,
    provider_problem,
    resolve_roles,
)
from vid2book.llm.providers.anthropic import AnthropicProvider
from vid2book.llm.providers.gemini import GeminiProvider
from vid2book.llm.providers.openai import OpenAICompatibleProvider, OpenAIProvider
from vid2book.prompts import RenderedPrompt

PROMPT = RenderedPrompt(name="demo", version="1", system="be brief", user="question")
ROLES = {"cheap": "small", "strong": "large"}
PNG = ImageInput(data=b"\x89PNG", media_type="image/png")


class Answer(BaseModel):
    value: int


class Scripted:
    """A provider that returns canned answers in order."""

    name = "scripted"

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.requests: list[LlmRequest] = []

    def generate(self, request: LlmRequest) -> LlmResult:
        self.requests.append(request)
        return LlmResult(self.answers.pop(0), TokenUsage(input_tokens=10, output_tokens=5))


# --- client ------------------------------------------------------------------------


def test_structured_answer_is_validated_and_counted() -> None:
    provider = Scripted('{"value": 3}')
    client = LlmClient(provider, ROLES)
    answer = client.structured("strong", PROMPT, Answer, label="stage", effort="high")
    assert answer.value == Answer(value=3) and answer.attempts == 1
    request = provider.requests[0]
    assert (request.model, request.system, request.effort) == ("large", "be brief", "high")
    assert request.schema is Answer
    usage = client.usage()["stage"]
    assert (usage.calls, usage.input_tokens, usage.output_tokens) == (1, 10, 5)
    assert client.models_used() == {"strong": "large"}
    assert client.prompts_used() == {"demo": "1"}


def test_invalid_answer_is_retried_with_the_problems() -> None:
    provider = Scripted("not json", '{"value": "x"}', '{"value": 7}')
    client = LlmClient(provider, ROLES, schema_retries=2)
    answer = client.structured("strong", PROMPT, Answer, label="stage")
    assert answer.value.value == 7 and answer.attempts == 3
    retry = provider.requests[1].user
    assert retry.startswith("question") and "<previous_answer>\nnot json" in retry


def test_answer_that_never_validates_is_an_error() -> None:
    client = LlmClient(Scripted("no", "no"), ROLES, schema_retries=1)
    with pytest.raises(LlmOutputError, match="did not match the expected structure"):
        client.structured("strong", PROMPT, Answer, label="stage")


def test_failed_check_is_fed_back_and_reported_if_it_persists() -> None:
    provider = Scripted("first", "second")
    client = LlmClient(provider, ROLES, schema_retries=1)
    answer = client.text("strong", PROMPT, label="stage", check=lambda text: ["too short"])
    assert answer.value == "second" and answer.problems == ["too short"] and answer.attempts == 2
    assert "- too short" in provider.requests[1].user


def test_cache_serves_identical_calls_and_stores_no_prompt(tmp_path: Path) -> None:
    provider = Scripted('{"value": 1}', '{"value": 2}')
    client = LlmClient(provider, ROLES, cache=ResponseCache(tmp_path))
    first = client.structured("strong", PROMPT, Answer, label="stage")
    again = client.structured("strong", PROMPT, Answer, label="stage")
    assert first.value == again.value and len(provider.requests) == 1
    assert client.usage()["stage"].cached_calls == 1
    stored = "".join(path.read_text() for path in tmp_path.rglob("*.json"))
    assert "question" not in stored and "be brief" not in stored

    # A new prompt version is a different call.
    newer = RenderedPrompt("demo", "2", PROMPT.system, PROMPT.user)
    assert client.structured("strong", newer, Answer, label="stage").value.value == 2


def test_missing_role_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="'vision' role"):
        LlmClient(Scripted(), ROLES).text("vision", PROMPT, label="stage")


def test_map_keeps_input_order_and_reports_progress() -> None:
    done: list[int] = []
    client = LlmClient(Scripted(), ROLES, concurrency=2)
    assert client.map(lambda n: n * n, list(range(20)), on_done=done.append) == [
        n * n for n in range(20)
    ]
    assert sorted(done) == list(range(20))
    assert client.map(lambda n: n, []) == []


# --- factory -----------------------------------------------------------------------


def test_roles_come_from_packaged_defaults_and_settings_override_them() -> None:
    settings = resolve_settings({"provider": {"name": "anthropic", "roles": {"cheap": "mine"}}})
    roles = resolve_roles(settings.provider)
    assert roles["cheap"] == "mine"
    assert set(roles) == {"cheap", "vision", "strong"}
    local = resolve_settings({"provider": {"name": "openai-compatible", "base_url": "http://x"}})
    assert resolve_roles(local.provider) == {}


def test_provider_problems_are_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    nothing = provider_problem(resolve_settings())
    assert nothing is not None and "No LLM provider" in nothing.message

    settings = resolve_settings({"provider": {"name": "anthropic"}})
    no_key = provider_problem(settings)
    assert no_key is not None and "ANTHROPIC_API_KEY" in (no_key.hint or "")
    with pytest.raises(ConfigError, match="No API key"):
        make_provider(settings)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert provider_problem(settings) is None
    assert make_provider(settings).name == "anthropic"

    local = resolve_settings({"provider": {"name": "openai-compatible"}})
    assert provider_problem(local) is not None
    local = resolve_settings({"provider": {"name": "openai-compatible", "base_url": "http://x/v1"}})
    assert make_provider(local).name == "openai-compatible"  # no key needed


@pytest.mark.parametrize(
    ("name", "variable"), [("openai", "OPENAI_API_KEY"), ("gemini", "GEMINI_API_KEY")]
)
def test_every_provider_can_be_built(
    name: str, variable: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(variable, "test-key")
    assert make_provider(resolve_settings({"provider": {"name": name}})).name == name


# --- Anthropic ---------------------------------------------------------------------


class _Stream:
    def __init__(self, message: Any) -> None:
        self._message = message

    def __enter__(self) -> _Stream:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def get_final_message(self) -> Any:
        return self._message


def _anthropic_message(text: str, stop_reason: str = "end_turn") -> Any:
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=100,
            output_tokens=20,
            cache_read_input_tokens=30,
            cache_creation_input_tokens=None,
        ),
    )


def _anthropic(
    message: Any = None, error: Exception | None = None
) -> tuple[AnthropicProvider, list[Any]]:
    calls: list[Any] = []

    def stream(**kwargs: Any) -> _Stream:
        calls.append(kwargs)
        if error is not None:
            raise error
        return _Stream(message)

    client: Any = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    return AnthropicProvider("key", client=client), calls


def test_anthropic_sends_schema_effort_and_images() -> None:
    provider, calls = _anthropic(_anthropic_message('{"value": 1}'))
    result = provider.generate(
        LlmRequest("m", "sys", "ask", images=(PNG,), effort="low", schema=Answer)
    )
    assert result.text == '{"value": 1}'
    assert result.usage == TokenUsage(input_tokens=130, output_tokens=20, cached_input_tokens=30)
    sent = calls[0]
    assert sent["model"] == "m" and sent["system"] == "sys" and sent["max_tokens"] == 16000
    assert sent["output_config"]["effort"] == "low"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["format"]["schema"]["additionalProperties"] is False
    image, text = sent["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/png" and text == {"type": "text", "text": "ask"}
    # No sampling parameters: the current API version rejects them.
    assert not {"temperature", "top_p", "top_k"} & set(sent)


def test_anthropic_plain_text_sends_no_output_config() -> None:
    provider, calls = _anthropic(_anthropic_message("hello"))
    assert provider.generate(LlmRequest("m", "sys", "ask")).text == "hello"
    assert calls[0]["output_config"] is anthropic.omit


@pytest.mark.parametrize(
    ("stop_reason", "expected"), [("refusal", "declined"), ("max_tokens", "cut off")]
)
def test_anthropic_refusal_and_truncation_are_errors(stop_reason: str, expected: str) -> None:
    provider, _ = _anthropic(_anthropic_message("partial", stop_reason))
    with pytest.raises(LlmError, match=expected):
        provider.generate(LlmRequest("m", "sys", "ask"))


def _status_error(cls: Any, status: int) -> Any:
    request = httpx2.Request("POST", "https://api.example.test/v1")
    return cls("the-message", response=httpx2.Response(status, request=request), body=None)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_status_error(anthropic.AuthenticationError, 401), "rejected the API key"),
        (_status_error(anthropic.NotFoundError, 404), "does not know the model 'm'"),
        (_status_error(anthropic.RateLimitError, 429), "rate-limiting"),
        (_status_error(anthropic.BadRequestError, 400), "rejected the request. \\(the-message\\)"),
        (_status_error(anthropic.InternalServerError, 500), "server error"),
        (
            anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x.test")),
            "Could not reach",
        ),
    ],
)
def test_anthropic_errors_become_user_messages(error: Exception, expected: str) -> None:
    provider, _ = _anthropic(error=error)
    with pytest.raises(LlmError, match=expected) as caught:
        provider.generate(LlmRequest("m", "sys", "ask"))
    assert "key" not in caught.value.message.replace("API key", "")


# --- OpenAI ------------------------------------------------------------------------


def _openai_response(text: str, status: str = "completed", reason: str | None = None) -> Any:
    return SimpleNamespace(
        status=status,
        incomplete_details=SimpleNamespace(reason=reason) if reason else None,
        output_text=text,
        usage=SimpleNamespace(
            input_tokens=50, output_tokens=9, input_tokens_details=SimpleNamespace(cached_tokens=4)
        ),
    )


def _openai(response: Any) -> tuple[OpenAIProvider, dict[str, list[Any]]]:
    calls: dict[str, list[Any]] = {"parse": [], "create": []}

    def record(kind: str) -> Any:
        def call(**kwargs: Any) -> Any:
            calls[kind].append(kwargs)
            return response

        return call

    client: Any = SimpleNamespace(
        responses=SimpleNamespace(parse=record("parse"), create=record("create"))
    )
    return OpenAIProvider("key", client=client), calls


def test_openai_uses_responses_parse_for_schemas() -> None:
    provider, calls = _openai(_openai_response('{"value": 2}'))
    result = provider.generate(LlmRequest("m", "sys", "ask", images=(PNG,), schema=Answer))
    assert result.usage == TokenUsage(input_tokens=50, output_tokens=9, cached_input_tokens=4)
    sent = calls["parse"][0]
    assert sent["text_format"] is Answer and sent["instructions"] == "sys"
    text, image = sent["input"][0]["content"]
    assert text == {"type": "input_text", "text": "ask"}
    assert image["image_url"].startswith("data:image/png;base64,")
    assert not calls["create"]


def test_openai_plain_text_and_incomplete_answers() -> None:
    provider, calls = _openai(_openai_response("hi"))
    assert provider.generate(LlmRequest("m", "sys", "ask")).text == "hi"
    assert calls["create"] and not calls["parse"]

    truncated, _ = _openai(_openai_response("par", "incomplete", "max_output_tokens"))
    with pytest.raises(LlmError, match="cut off"):
        truncated.generate(LlmRequest("m", "sys", "ask"))
    filtered, _ = _openai(_openai_response("", "incomplete", "content_filter"))
    with pytest.raises(LlmError, match="declined"):
        filtered.generate(LlmRequest("m", "sys", "ask"))


# --- OpenAI-compatible -------------------------------------------------------------


def _completion(text: str, finish_reason: str = "stop", usage: Any = None) -> Any:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(finish_reason=finish_reason, message=SimpleNamespace(content=text))
        ],
        usage=usage,
    )


def _compatible(*, rejects_schema: bool, text: str) -> tuple[OpenAICompatibleProvider, list[Any]]:
    calls: list[Any] = []

    def create(**kwargs: Any) -> Any:
        calls.append(kwargs)
        response_format = kwargs["response_format"]
        if (
            rejects_schema
            and isinstance(response_format, dict)
            and response_format["type"] == "json_schema"
        ):
            raise _status_error(openai.BadRequestError, 400)
        return _completion(text)

    client: Any = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return OpenAICompatibleProvider("http://x/v1", None, client=client), calls


def test_compatible_server_gets_a_json_schema_first() -> None:
    provider, calls = _compatible(rejects_schema=False, text='{"value": 4}')
    result = provider.generate(LlmRequest("local", "sys", "ask", schema=Answer))
    assert result.text == '{"value": 4}' and result.usage == TokenUsage()
    sent = calls[0]
    assert sent["response_format"]["json_schema"]["name"] == "Answer"
    assert sent["messages"][0] == {"role": "system", "content": "sys"}
    assert sent["max_tokens"] == 16000


def test_compatible_server_falls_back_to_json_mode_and_remembers_it() -> None:
    provider, calls = _compatible(rejects_schema=True, text='Sure!\n```json\n{"value": 5}\n```')
    request = LlmRequest("local", "sys", "ask", schema=Answer)
    assert json.loads(provider.generate(request).text) == {"value": 5}
    assert [call["response_format"]["type"] for call in calls] == ["json_schema", "json_object"]
    assert '"value"' in calls[1]["messages"][0]["content"]  # the schema moved into the prompt
    provider.generate(request)
    assert len(calls) == 3  # no second attempt at json_schema


def test_compatible_server_plain_text_and_images() -> None:
    provider, calls = _compatible(rejects_schema=False, text="hello")
    assert provider.generate(LlmRequest("local", "sys", "ask", images=(PNG,))).text == "hello"
    assert calls[0]["response_format"] is openai.omit
    parts = calls[0]["messages"][1]["content"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


# --- Gemini ------------------------------------------------------------------------


def _gemini(
    response: Any = None, error: Exception | None = None
) -> tuple[GeminiProvider, list[Any]]:
    calls: list[Any] = []

    def generate_content(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if error is not None:
            raise error
        return response

    client: Any = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return GeminiProvider("key", client=client), calls


def _gemini_response(text: str | None, reason: Any = genai_types.FinishReason.STOP) -> Any:
    return SimpleNamespace(
        candidates=[SimpleNamespace(finish_reason=reason)],
        text=text,
        usage_metadata=SimpleNamespace(
            prompt_token_count=40,
            candidates_token_count=6,
            thoughts_token_count=3,
            cached_content_token_count=None,
        ),
    )


def test_gemini_sends_a_json_schema_and_reads_usage() -> None:
    provider, calls = _gemini(_gemini_response('{"value": 6}'))
    result = provider.generate(LlmRequest("g", "sys", "ask", images=(PNG,), schema=Answer))
    assert result.text == '{"value": 6}'
    assert result.usage == TokenUsage(input_tokens=40, output_tokens=9, cached_input_tokens=0)
    config = calls[0]["config"]
    assert config.system_instruction == "sys"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema["properties"]["value"]["type"] == "integer"
    assert len(calls[0]["contents"]) == 2


def test_gemini_truncation_empty_answers_and_errors() -> None:
    truncated, _ = _gemini(_gemini_response("par", genai_types.FinishReason.MAX_TOKENS))
    with pytest.raises(LlmError, match="cut off"):
        truncated.generate(LlmRequest("g", "sys", "ask"))
    blocked, _ = _gemini(_gemini_response(None, genai_types.FinishReason.SAFETY))
    with pytest.raises(LlmError, match="declined"):
        blocked.generate(LlmRequest("g", "sys", "ask"))
    limited, _ = _gemini(error=genai_errors.ClientError(429, {"error": {"message": "slow"}}))
    with pytest.raises(LlmError, match="rate-limiting"):
        limited.generate(LlmRequest("g", "sys", "ask"))
