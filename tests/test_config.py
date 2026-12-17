"""Settings precedence, user config and API key handling."""

from __future__ import annotations

import keyring
import pytest

from tests.conftest import MemoryKeyring
from vid2book.config import (
    UserConfig,
    deep_merge,
    load_user_config,
    resolve_settings,
    save_user_config,
    split_csv,
    user_config_path,
)
from vid2book.config import keys as key_store
from vid2book.errors import ConfigError


def test_defaults_follow_the_spec() -> None:
    settings = resolve_settings()
    assert settings.mode == "book"
    assert settings.level == "intermediate"
    assert settings.depth == "standard"
    assert settings.gap_filling == "light"
    assert settings.formats == ["site", "md"]
    assert settings.languages == []
    assert settings.engine == "native"
    assert settings.reconcile_runs == 3
    assert settings.outline_pause is True
    assert settings.acquisition.video_max_height == 720
    assert settings.acquisition.delete_video_after_frames is True


def test_precedence_cli_over_project_over_user_over_default() -> None:
    user = {"languages": ["de"], "depth": "deep", "level": "advanced", "mode": "per-video"}
    project = {"languages": ["tr"], "depth": "concise", "level": "beginner"}
    cli = {"languages": ["en", "tr"], "depth": "standard"}
    settings = resolve_settings(user, project, cli)
    assert settings.languages == ["en", "tr"]  # command line
    assert settings.depth == "standard"  # command line
    assert settings.level == "beginner"  # project.yaml
    assert settings.mode == "per-video"  # user config
    assert settings.gap_filling == "light"  # default


def test_nested_settings_merge_key_by_key() -> None:
    user = {"acquisition": {"retries": 9, "sleep_seconds": 3.0}}
    cli = {"acquisition": {"cookies_from_browser": "firefox"}}
    settings = resolve_settings(user, cli)
    assert settings.acquisition.retries == 9
    assert settings.acquisition.cookies_from_browser == "firefox"
    assert deep_merge({"a": {"b": 1}, "c": 1}, {"a": {"d": 2}}) == {"a": {"b": 1, "d": 2}, "c": 1}


def test_invalid_settings_raise_a_config_error() -> None:
    with pytest.raises(ConfigError, match="depth"):
        resolve_settings({"depth": "enormous"})
    with pytest.raises(ConfigError, match="languages"):
        resolve_settings({"languages": ["not a language"]})
    with pytest.raises(ConfigError):
        resolve_settings({"no_such_setting": 1})


def test_languages_are_normalized_and_deduplicated() -> None:
    assert resolve_settings({"languages": ["TR", "en", "tr"]}).languages == ["tr", "en"]


def test_split_csv() -> None:
    assert split_csv(None) is None
    assert split_csv("tr, en,,de ") == ["tr", "en", "de"]
    assert split_csv("") == []


def test_user_config_round_trip() -> None:
    assert load_user_config() == UserConfig()
    config = UserConfig(settings={"languages": ["tr"]}, notice_shown=True, workspace="/tmp/ws")
    path = save_user_config(config)
    assert path == user_config_path()
    assert load_user_config() == config


def test_environment_key_wins_over_keyring(
    isolated_environment: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert key_store.get_api_key("anthropic") is None
    assert key_store.key_location("anthropic") is None

    key_store.store_api_key("anthropic", "from-keyring")
    assert key_store.get_api_key("anthropic") == "from-keyring"
    assert key_store.key_location("anthropic") == "keyring"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-env")
    assert key_store.get_api_key("anthropic") == "from-env"
    assert key_store.key_location("anthropic") == "environment"


def test_gemini_accepts_either_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "g")
    assert key_store.get_api_key("gemini") == "g"


def test_keys_never_reach_the_user_config_file(isolated_environment: MemoryKeyring) -> None:
    key_store.store_api_key("openai", "sk-test-secret-value")
    path = save_user_config(UserConfig(settings={"provider": {"name": "openai"}}))
    assert "sk-test-secret-value" not in path.read_text(encoding="utf-8")
    assert isolated_environment.store == {("vid2book", "openai"): "sk-test-secret-value"}


def test_missing_keyring_points_to_the_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from keyring.errors import NoKeyringError

    def fail(*_: object) -> None:
        raise NoKeyringError("no backend")

    monkeypatch.setattr(keyring, "set_password", fail)
    with pytest.raises(ConfigError) as error:
        key_store.store_api_key("anthropic", "value")
    assert "ANTHROPIC_API_KEY" in (error.value.hint or "")
