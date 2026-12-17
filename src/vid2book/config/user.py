"""Per-user configuration file. It never contains API keys (see ``config.keys``)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from platformdirs import user_config_dir
from pydantic import Field

from vid2book.schemas.base import VersionedDocument
from vid2book.workspace.io import read_yaml, write_yaml

CONFIG_DIR_ENV = "VID2BOOK_CONFIG_DIR"


class UserConfig(VersionedDocument):
    """``config.yaml`` in the user's configuration directory."""

    # Partial settings overrides, same shape as ``Settings``.
    settings: dict[str, Any] = Field(default_factory=dict)
    # Set once the personal-use notice has been shown (PROJECT_SPEC.md section 12).
    notice_shown: bool = False
    # Workspace root; None means ./workspace in the current directory.
    workspace: str | None = None


def user_config_path() -> Path:
    override = os.environ.get(CONFIG_DIR_ENV)
    base = Path(override) if override else Path(user_config_dir("vid2book", appauthor=False))
    return base / "config.yaml"


def load_user_config() -> UserConfig:
    path = user_config_path()
    return read_yaml(path, UserConfig) if path.is_file() else UserConfig()


def save_user_config(config: UserConfig) -> Path:
    path = user_config_path()
    write_yaml(path, config)
    return path
