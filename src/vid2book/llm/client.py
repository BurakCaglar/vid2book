"""The model client the pipeline uses.

It maps roles to models, caches answers, validates structured output against its
schema, asks again when an answer is invalid, counts tokens per stage and bounds how
many calls run at once.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from vid2book.errors import ConfigError, LlmOutputError
from vid2book.llm.base import Effort, ImageInput, LlmRequest, Provider, Role, TokenUsage
from vid2book.llm.cache import ResponseCache, cache_key
from vid2book.prompts import RenderedPrompt
from vid2book.schemas import StageUsage

# Upper bound for the threads one ``map`` call starts. The number of model calls in
# flight is bounded separately, by the client's semaphore.
_MAX_THREADS = 16


@dataclass(frozen=True)
class LlmAnswer[T]:
    value: T
    # Problems the caller's check still reported after the last attempt.
    problems: list[str] = field(default_factory=list)
    attempts: int = 1


class LlmClient:
    def __init__(
        self,
        provider: Provider,
        roles: Mapping[str, str],
        *,
        cache: ResponseCache | None = None,
        concurrency: int = 4,
        schema_retries: int = 2,
    ) -> None:
        self._provider = provider
        self._roles = dict(roles)
        self._cache = cache
        self._retries = schema_retries
        self._slots = threading.BoundedSemaphore(concurrency)
        self._lock = threading.Lock()
        self._usage: dict[str, StageUsage] = {}
        self._models_used: dict[str, str] = {}
        self._prompts_used: dict[str, str] = {}

    # --- bookkeeping -----------------------------------------------------------
    @property
    def provider_name(self) -> str:
        return self._provider.name

    def model_for(self, role: Role) -> str:
        model = self._roles.get(role)
        if not model:
            raise ConfigError(
                f"No model is set for the '{role}' role of provider '{self._provider.name}'.",
                hint=f"Set `provider.roles.{role}` in the user config or project.yaml.",
            )
        return model

    def models_used(self) -> dict[str, str]:
        with self._lock:
            return dict(self._models_used)

    def prompts_used(self) -> dict[str, str]:
        with self._lock:
            return dict(self._prompts_used)

    def usage(self) -> dict[str, StageUsage]:
        with self._lock:
            return {label: usage.model_copy() for label, usage in self._usage.items()}

    def _count(self, label: str, usage: TokenUsage | None) -> None:
        with self._lock:
            stage = self._usage.setdefault(label, StageUsage())
            stage.calls += 1
            if usage is None:
                stage.cached_calls += 1
                return
            stage.input_tokens += usage.input_tokens
            stage.output_tokens += usage.output_tokens
            stage.cached_input_tokens += usage.cached_input_tokens

    # --- calls -----------------------------------------------------------------
    def _call(self, request: LlmRequest, prompt: RenderedPrompt, label: str) -> str:
        key = cache_key(self._provider.name, prompt.name, prompt.version, request)
        if self._cache is not None:
            cached = self._cache.get(key)
            if cached is not None:
                self._count(label, None)
                return cached
        with self._slots:
            result = self._provider.generate(request)
        self._count(label, result.usage)
        if self._cache is not None:
            self._cache.put(key, prompt.name, prompt.version, request.model, result.text)
        return result.text

    def _attempts[T](
        self,
        role: Role,
        prompt: RenderedPrompt,
        *,
        label: str,
        parse: Callable[[str], T],
        check: Callable[[T], list[str]] | None,
        schema: type[BaseModel] | None,
        effort: Effort | None,
        max_output_tokens: int,
        images: Sequence[ImageInput],
    ) -> LlmAnswer[T]:
        model = self.model_for(role)
        with self._lock:
            self._models_used[role] = model
            self._prompts_used[prompt.name] = prompt.version
        feedback = ""
        last: T | None = None
        problems: list[str] = []
        for attempt in range(1, self._retries + 2):
            request = LlmRequest(
                model=model,
                system=prompt.system,
                user=prompt.user + feedback,
                images=tuple(images),
                max_output_tokens=max_output_tokens,
                effort=effort,
                schema=schema,
            )
            text = self._call(request, prompt, label)
            try:
                value = parse(text)
            except ValidationError as exc:
                problems = [
                    f"{'.'.join(str(part) for part in err['loc']) or 'answer'}: {err['msg']}"
                    for err in exc.errors()[:10]
                ]
                invalid = True
            else:
                last = value
                problems = check(value) if check is not None else []
                invalid = False
                if not problems:
                    return LlmAnswer(value, [], attempt)
            feedback = _feedback(text, problems)
            if attempt == self._retries + 1 and invalid and last is None:
                raise LlmOutputError(
                    f"The model's answer for '{prompt.name}' did not match the expected "
                    f"structure after {attempt} attempts: {'; '.join(problems[:3])}",
                    hint="Run the command again; if it keeps failing, try a stronger model "
                    "for this role (`provider.roles`).",
                )
        if last is None:  # pragma: no cover - the loop either returns or raises
            raise LlmOutputError(f"No usable answer for '{prompt.name}'.")
        return LlmAnswer(last, problems, self._retries + 1)

    def structured[T: BaseModel](
        self,
        role: Role,
        prompt: RenderedPrompt,
        schema: type[T],
        *,
        label: str,
        check: Callable[[T], list[str]] | None = None,
        effort: Effort | None = None,
        max_output_tokens: int = 16000,
        images: Sequence[ImageInput] = (),
    ) -> LlmAnswer[T]:
        """Ask for JSON matching ``schema``; the answer is validated before it is returned."""
        return self._attempts(
            role,
            prompt,
            label=label,
            parse=schema.model_validate_json,
            check=check,
            schema=schema,
            effort=effort,
            max_output_tokens=max_output_tokens,
            images=images,
        )

    def text(
        self,
        role: Role,
        prompt: RenderedPrompt,
        *,
        label: str,
        check: Callable[[str], list[str]] | None = None,
        effort: Effort | None = None,
        max_output_tokens: int = 16000,
        images: Sequence[ImageInput] = (),
    ) -> LlmAnswer[str]:
        return self._attempts(
            role,
            prompt,
            label=label,
            parse=str.strip,
            check=check,
            schema=None,
            effort=effort,
            max_output_tokens=max_output_tokens,
            images=images,
        )

    # --- fan-out ---------------------------------------------------------------
    def map[I, O](
        self,
        function: Callable[[I], O],
        items: Sequence[I],
        on_done: Callable[[I], None] | None = None,
    ) -> list[O]:
        """Run ``function`` over ``items`` in threads and return results in input order.

        Safe to nest: threads are cheap, and the calls actually in flight are limited
        by the client's semaphore, which is only held during a provider request.
        """
        if not items:
            return []

        def run(item: I) -> O:
            result = function(item)
            if on_done is not None:
                on_done(item)
            return result

        if len(items) == 1:
            return [run(items[0])]
        with ThreadPoolExecutor(max_workers=min(len(items), _MAX_THREADS)) as pool:
            return list(pool.map(run, items))


def _feedback(previous: str, problems: list[str]) -> str:
    listed = "\n".join(f"- {problem}" for problem in problems)
    return (
        "\n\n<previous_answer>\n"
        f"{previous}\n"
        "</previous_answer>\n\n"
        "The previous answer above has these problems:\n"
        f"{listed}\n"
        "Answer again in full with the problems fixed. Change nothing else."
    )
