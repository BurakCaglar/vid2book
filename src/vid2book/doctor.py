"""Environment checks behind `vid2book doctor`."""

from __future__ import annotations

import importlib.util
import platform
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from vid2book.asr import INSTALL_HINT, installed_backends, is_apple_silicon
from vid2book.config.keys import env_var_for, key_location, keyring_available
from vid2book.config.settings import Settings
from vid2book.document.syntax import csharp_available
from vid2book.llm import ROLES, resolve_roles
from vid2book.tools import (
    YTDLP_UPDATE_HINT,
    find_executable,
    find_js_runtime,
    tool_version,
    ytdlp_age_days,
    ytdlp_version,
)

Status = Literal["ok", "warn", "fail"]

_YTDLP_STALE_DAYS = 60
_MIN_FREE_GB = 2.0


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    detail: str
    hint: str | None = None


def ffmpeg_install_hint(system: str | None = None) -> str:
    system = system or platform.system()
    if system == "Darwin":
        return "Install it with `brew install ffmpeg`."
    if system == "Windows":
        return "Install it with `winget install --id Gyan.FFmpeg` and reopen the terminal."
    return (
        "Install it with your package manager, e.g. `sudo apt install ffmpeg`, "
        "`sudo dnf install ffmpeg` or `sudo pacman -S ffmpeg`."
    )


def js_runtime_install_hint(system: str | None = None) -> str:
    system = system or platform.system()
    command = "`brew install deno`" if system == "Darwin" else "the installer from https://deno.com"
    return f"Install Deno with {command}; Node.js 22 or newer also works."


def _check_python() -> Check:
    # The package cannot be installed on an interpreter older than requires-python.
    return Check("Python", "ok", platform.python_version())


def _check_ytdlp() -> Check:
    version = ytdlp_version()
    age = ytdlp_age_days()
    if age is not None and age > _YTDLP_STALE_DAYS:
        return Check("yt-dlp", "warn", f"{version} ({age} days old)", YTDLP_UPDATE_HINT)
    return Check("yt-dlp", "ok", version)


def _check_js_runtime() -> Check:
    runtime = find_js_runtime()
    if runtime is None:
        return Check(
            "JavaScript runtime",
            "fail",
            "none found; yt-dlp needs one for YouTube",
            js_runtime_install_hint(),
        )
    version = tool_version(runtime.path, "--version") or "unknown version"
    return Check("JavaScript runtime", "ok", f"{runtime.name} ({runtime.origin}): {version}")


def _check_ffmpeg() -> list[Check]:
    checks: list[Check] = []
    for tool in ("ffmpeg", "ffprobe"):
        path = find_executable(tool)
        if path is None:
            checks.append(
                Check(
                    tool,
                    "warn",
                    "not found; needed for speech recognition and for frame extraction",
                    ffmpeg_install_hint(),
                )
            )
        else:
            checks.append(Check(tool, "ok", tool_version(path) or path))
    return checks


def _check_asr(settings: Settings) -> Check:
    name = "Speech recognition"
    if settings.transcript.asr_backend == "none":
        return Check(name, "ok", "disabled in settings (transcript.asr_backend: none)")
    backends = installed_backends()
    if not backends:
        return Check(
            name,
            "warn",
            "not installed; videos without manual subtitles fall back to auto captions",
            INSTALL_HINT,
        )
    backend = backends[0]
    if backend == "mlx-whisper":
        accelerator = "Apple silicon GPU"
    else:
        accelerator = "CUDA GPU" if _cuda_available() else "CPU (no CUDA GPU found)"
    detail = f"{backend}, model {settings.transcript.asr_model}, {accelerator}"
    if is_apple_silicon() and backend != "mlx-whisper":
        return Check(name, "warn", detail, "On Apple silicon, mlx-whisper is much faster.")
    return Check(name, "ok", detail)


def _cuda_available() -> bool:
    if importlib.util.find_spec("ctranslate2") is None:
        return False
    try:
        import ctranslate2

        return bool(ctranslate2.get_cuda_device_count() > 0)
    except Exception:  # GPU probing must never break doctor
        return False


def _check_syntax() -> Check:
    name = "Code syntax check"
    checked = "Python, JSON, YAML"
    if csharp_available():
        return Check(name, "ok", f"{checked}, C# (tree-sitter)")
    return Check(
        name,
        "warn",
        f"{checked}; C# blocks are left unchecked",
        'Install the C# parser with `uv tool install "vid2book[syntax]"`.',
    )


def _check_keyring() -> Check:
    if keyring_available():
        return Check("Keyring", "ok", "system keyring available")
    return Check(
        "Keyring",
        "warn",
        "no system keyring backend",
        "Provide API keys through environment variables instead.",
    )


def _check_provider(settings: Settings) -> Check:
    provider = settings.provider.name
    if provider is None:
        return Check(
            "LLM provider",
            "warn",
            "not configured; needed from term correction on",
            "Run `vid2book init`.",
        )
    roles = resolve_roles(settings.provider)
    models = ", ".join(f"{role}: {roles[role]}" for role in ROLES if roles.get(role))
    missing = [role for role in ("cheap", "strong") if not roles.get(role)]
    if provider == "openai-compatible":
        if not settings.provider.base_url:
            return Check(
                "LLM provider",
                "warn",
                "openai-compatible: no endpoint set",
                "Run `vid2book init --provider openai-compatible --base-url <url>`.",
            )
        where = f"endpoint {settings.provider.base_url}"
    else:
        location = key_location(provider)
        if location is None:
            return Check(
                "LLM provider",
                "warn",
                f"{provider}: no API key found",
                f"Run `vid2book init` or set {env_var_for(provider)}.",
            )
        where = f"key found in the {location}"
    if missing:
        return Check(
            "LLM provider",
            "warn",
            f"{provider}: {where}; no model for: {', '.join(missing)}",
            "Set `provider.roles.<role>` in the user config (see docs/troubleshooting.md).",
        )
    return Check("LLM provider", "ok", f"{provider}: {where}; {models}")


def _check_workspace(root: Path) -> list[Check]:
    existing = root
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    try:
        with tempfile.TemporaryFile(dir=existing):
            pass
    except OSError as exc:
        return [Check("Workspace", "fail", f"{root} is not writable: {exc}")]
    checks = [Check("Workspace", "ok", str(root))]
    free_gb = shutil.disk_usage(existing).free / 1024**3
    if free_gb < _MIN_FREE_GB:
        checks.append(
            Check(
                "Disk space",
                "warn",
                f"{free_gb:.1f} GB free",
                "Downloaded audio and video need room; free up space or move the workspace.",
            )
        )
    else:
        checks.append(Check("Disk space", "ok", f"{free_gb:.0f} GB free"))
    return checks


def run_checks(settings: Settings, workspace_root: Path) -> list[Check]:
    return [
        _check_python(),
        _check_ytdlp(),
        _check_js_runtime(),
        *_check_ffmpeg(),
        _check_asr(settings),
        _check_syntax(),
        _check_keyring(),
        _check_provider(settings),
        *_check_workspace(workspace_root),
    ]


def has_failures(checks: list[Check]) -> bool:
    return any(check.status == "fail" for check in checks)
