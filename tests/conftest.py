"""Shared fixtures. Unit tests never touch the network, an LLM or the real keyring."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend

from vid2book.config.keys import ENV_VARS
from vid2book.config.user import CONFIG_DIR_ENV
from vid2book.workspace import Workspace

# Keys present when the test session started. Unit tests never see them (the fixture
# below clears the environment); only the hand-run smoke test puts one back.
SESSION_KEYS = {
    name: os.environ[name] for names in ENV_VARS.values() for name in names if os.environ.get(name)
}


class MemoryKeyring(KeyringBackend):
    """An in-memory keyring so tests never read or write real credentials."""

    priority = 1.0

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.store.pop((service, username), None)


@pytest.fixture(autouse=True)
def isolated_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[MemoryKeyring]:
    """Point user config at a temp dir, clear key variables and swap in a fake keyring."""
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "user-config"))
    monkeypatch.delenv("VID2BOOK_WORKSPACE", raising=False)
    for names in ENV_VARS.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    previous = keyring.get_keyring()
    memory = MemoryKeyring()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(previous)


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "workspace")
