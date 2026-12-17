"""Discovery of the external tools vid2book relies on.

``ffmpeg`` is an external program. ``yt-dlp`` is a Python dependency. A JavaScript
runtime is needed by yt-dlp for YouTube; the ``deno`` PyPI package bundles one, and a
system Deno or Node.js is used when that package has no build for the platform.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import date
from typing import Literal

# yt-dlp needs at least these versions (see its EJS documentation).
_MIN_NODE_MAJOR = 22


@dataclass(frozen=True)
class JsRuntime:
    name: Literal["deno", "node"]
    path: str
    origin: Literal["bundled", "system"]


def find_executable(name: str) -> str | None:
    return shutil.which(name)


def tool_version(executable: str, flag: str = "-version") -> str | None:
    """First line of a tool's version output, or None when it cannot be run."""
    try:
        result = subprocess.run(
            [executable, flag], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (result.stdout or result.stderr).strip().splitlines()
    return lines[0].strip() if lines else None


def _bundled_deno() -> str | None:
    try:
        from deno import find_deno_bin
    except ImportError:
        return None
    try:
        return str(find_deno_bin())
    except (FileNotFoundError, OSError):
        return None


def _node_is_recent_enough(path: str) -> bool:
    match = re.match(r"v?(\d+)\.", tool_version(path, "--version") or "")
    return match is not None and int(match.group(1)) >= _MIN_NODE_MAJOR


def find_js_runtime() -> JsRuntime | None:
    """Pick the JavaScript runtime yt-dlp should use: bundled Deno, system Deno, Node."""
    bundled = _bundled_deno()
    if bundled:
        return JsRuntime("deno", bundled, "bundled")
    system_deno = find_executable("deno")
    if system_deno:
        return JsRuntime("deno", system_deno, "system")
    node = find_executable("node")
    if node and _node_is_recent_enough(node):
        return JsRuntime("node", node, "system")
    return None


def ytdlp_version() -> str:
    from yt_dlp.version import __version__

    return str(__version__)


def ytdlp_age_days(today: date | None = None) -> int | None:
    """Days since the installed yt-dlp was released (its version is a date)."""
    match = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", ytdlp_version())
    if not match:
        return None
    try:
        released = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None
    return ((today or date.today()) - released).days


YTDLP_UPDATE_HINT = (
    "Update yt-dlp: run `uv tool upgrade vid2book` (or `uv sync --upgrade-package yt-dlp` "
    "in a source checkout). Sites change often and old extractors stop working."
)
