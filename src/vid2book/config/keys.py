"""API key storage.

Keys are read from an environment variable or the operating system keyring. They are
never written to a config file, a log, the cache or any output, and nothing in this
module returns a key for display.
"""

from __future__ import annotations

import os
from typing import Literal

import keyring
from keyring.errors import KeyringError

from vid2book.config.settings import ProviderName
from vid2book.errors import ConfigError

KEYRING_SERVICE = "vid2book"

ENV_VARS: dict[ProviderName, tuple[str, ...]] = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai-compatible": ("VID2BOOK_OPENAI_COMPATIBLE_API_KEY",),
}

KeyLocation = Literal["environment", "keyring"]


def env_var_for(provider: ProviderName) -> str:
    return ENV_VARS[provider][0]


def get_api_key(provider: ProviderName) -> str | None:
    """Return the key for ``provider``; the environment wins over the keyring."""
    for name in ENV_VARS[provider]:
        value = os.environ.get(name)
        if value:
            return value
    try:
        return keyring.get_password(KEYRING_SERVICE, provider)
    except KeyringError:
        return None


def key_location(provider: ProviderName) -> KeyLocation | None:
    """Where a key for ``provider`` was found, without exposing the key itself."""
    if any(os.environ.get(name) for name in ENV_VARS[provider]):
        return "environment"
    try:
        return "keyring" if keyring.get_password(KEYRING_SERVICE, provider) else None
    except KeyringError:
        return None


def keyring_available() -> bool:
    try:
        backend = keyring.get_keyring()
    except KeyringError:
        return False
    # The "fail" backend is keyring's placeholder when no real backend exists.
    return getattr(backend, "priority", 0) > 0


def store_api_key(provider: ProviderName, key: str) -> None:
    """Store a key in the OS keyring, or explain how to use the environment instead."""
    try:
        keyring.set_password(KEYRING_SERVICE, provider, key)
    except KeyringError as exc:
        raise ConfigError(
            "No usable system keyring is available, so the key was not stored.",
            hint=f"Set the {env_var_for(provider)} environment variable instead.",
        ) from exc


def delete_api_key(provider: ProviderName) -> None:
    try:
        keyring.delete_password(KEYRING_SERVICE, provider)
    except KeyringError:
        return
