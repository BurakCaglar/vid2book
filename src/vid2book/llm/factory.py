"""Builds the model client from settings. Provider SDKs are imported only when used."""

from __future__ import annotations

from functools import cache
from importlib import resources
from pathlib import Path

import yaml

from vid2book.config.keys import env_var_for, get_api_key
from vid2book.config.settings import ProviderSettings, Settings
from vid2book.errors import ConfigError
from vid2book.llm.base import Provider
from vid2book.llm.cache import ResponseCache
from vid2book.llm.client import LlmClient


@cache
def _defaults() -> dict[str, dict[str, str]]:
    text = resources.files(__package__).joinpath("defaults.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    return {str(name): dict(roles or {}) for name, roles in data.items()}


def resolve_roles(provider: ProviderSettings) -> dict[str, str]:
    """Role -> model: the packaged defaults for the provider, overridden by settings."""
    if provider.name is None:
        return dict(provider.roles)
    return {**_defaults().get(provider.name, {}), **provider.roles}


def provider_problem(settings: Settings) -> ConfigError | None:
    """Why no model call can be made with these settings, or None when all is set."""
    name = settings.provider.name
    if name is None:
        return ConfigError(
            "No LLM provider is configured.",
            hint="Run `vid2book init` to choose a provider and store its API key.",
        )
    if name == "openai-compatible":
        if not settings.provider.base_url:
            return ConfigError(
                "The OpenAI-compatible provider has no endpoint.",
                hint="Run `vid2book init --provider openai-compatible --base-url <url>`.",
            )
        return None
    if get_api_key(name) is None:
        return ConfigError(
            f"No API key found for {name}.",
            hint=f"Run `vid2book init`, or set the {env_var_for(name)} environment variable.",
        )
    return None


def make_provider(settings: Settings) -> Provider:
    problem = provider_problem(settings)
    if problem is not None:
        raise problem
    name = settings.provider.name
    timeout, retries = settings.llm.timeout_seconds, settings.llm.max_retries
    if name == "anthropic":
        from vid2book.llm.providers.anthropic import AnthropicProvider

        return AnthropicProvider(get_api_key(name) or "", timeout=timeout, max_retries=retries)
    if name == "openai":
        from vid2book.llm.providers.openai import OpenAIProvider

        return OpenAIProvider(get_api_key(name) or "", timeout=timeout, max_retries=retries)
    if name == "gemini":
        from vid2book.llm.providers.gemini import GeminiProvider

        return GeminiProvider(get_api_key(name) or "", timeout=timeout, max_retries=retries)
    if name == "openai-compatible":
        from vid2book.llm.providers.openai import OpenAICompatibleProvider

        return OpenAICompatibleProvider(
            settings.provider.base_url or "",
            get_api_key(name),
            timeout=timeout,
            max_retries=retries,
        )
    raise ConfigError(f"Unknown provider '{name}'.")


def make_llm_client(settings: Settings, cache_dir: Path) -> LlmClient:
    """The default client factory: a real provider plus the project's answer cache."""
    return LlmClient(
        make_provider(settings),
        resolve_roles(settings.provider),
        cache=ResponseCache(cache_dir / "llm") if settings.llm.cache else None,
        concurrency=settings.llm.concurrency,
        schema_retries=settings.llm.schema_retries,
    )
