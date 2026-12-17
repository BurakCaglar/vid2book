"""Command-line behaviour and `doctor`."""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.conftest import MemoryKeyring
from tests.fakes import FakeSource, FakeVideo, fake_llm, segments
from vid2book import __version__, doctor
from vid2book.cli import app as cli
from vid2book.config import keys as key_store
from vid2book.config import load_user_config, resolve_settings
from vid2book.pipeline import Pipeline
from vid2book.sources import SourceRegistry
from vid2book.tools import JsRuntime

runner = CliRunner()


def invoke(*args: str, workspace: Path | None = None) -> Any:
    prefix = ["--workspace", str(workspace)] if workspace else []
    return runner.invoke(cli.app, [*prefix, *args])


@pytest.fixture
def fake_pipeline(monkeypatch: pytest.MonkeyPatch) -> FakeSource:
    """Make the CLI build against an in-memory source instead of YouTube."""
    source = FakeSource(
        {
            "a": FakeVideo("Lesson A", language="en", manual={"en": segments("hello world")}),
            "b": FakeVideo("Lesson B [asr]", language="en", auto={"en": segments("auto words")}),
        },
        {"Course": ["a", "b"]},
    )
    monkeypatch.setattr(
        cli,
        "Pipeline",
        functools.partial(
            Pipeline,
            registry_factory=lambda settings: SourceRegistry([source]),
            asr_factory=lambda settings: None,
            llm_factory=fake_llm(),
        ),
    )
    return source


def test_version_and_help() -> None:
    assert invoke("--version").output.strip() == f"vid2book {__version__}"
    listing = invoke("--help").output
    for command in ("init", "doctor", "estimate", "build", "resume", "status", "regen",
                    "add-lang", "export", "serve", "clean", "run"):  # fmt: skip
        assert command in listing


def test_init_saves_settings_and_never_the_key(isolated_environment: MemoryKeyring) -> None:
    result = invoke("init", "--provider", "anthropic", "--lang", "TR,en", "--format", "site,md")
    assert result.exit_code == 0, result.output
    assert "personal use" in result.output  # first-run notice
    assert "No API key stored" in result.output

    user = load_user_config()
    settings = resolve_settings(user.settings)
    assert settings.provider.name == "anthropic"
    assert settings.languages == ["tr", "en"]
    assert user.notice_shown is True

    key_store.store_api_key("anthropic", "sk-secret")
    again = invoke("init", "--provider", "anthropic")
    assert "already available in the keyring" in again.output
    assert "personal use" not in again.output  # shown only once
    assert "sk-secret" not in again.output


def test_init_rejects_bad_input() -> None:
    result = invoke("init", "--provider", "skynet")
    assert result.exit_code == 1
    assert "Unknown provider" in result.output
    assert invoke("init", "--provider", "openai-compatible").exit_code == 1
    assert invoke("init", "--provider", "openai", "--format", "papyrus").exit_code == 1
    assert load_user_config().settings == {}


def test_build_status_run_clean(tmp_path: Path, fake_pipeline: FakeSource) -> None:
    workspace = tmp_path / "ws"
    result = invoke("build", "fake://list/Course", "--lang", "tr", "--yes", workspace=workspace)
    assert result.exit_code == 0, result.output
    assert "Videos: 2" in result.output
    assert "1 manual_subtitle" in result.output and "1 auto_caption" in result.output
    assert "Knowledge units: 2" in result.output
    assert "Sections: 1 written, 0 reused (tr)" in result.output
    assert "Gaps: 3 found, 1 filled with a supplement box (gap_filling light)" in result.output
    assert "Validation: 1 passed, 0 fixed by a rewrite, 0 failed" in result.output
    output = " ".join(result.output.split())
    assert "Quality: coverage" in output and "consensus n/a; see reports/quality.json" in output
    assert "Open the site with `vid2book serve`" in result.output
    assert '"vid2book[asr]"' in " ".join(result.output.split())  # markup is not swallowed
    project = workspace / "course"
    assert (project / "videos" / "fake-a" / "transcript.json").is_file()
    assert (project / "out" / "site" / "tr" / "index.html").is_file()
    assert (project / "out" / "md" / "tr" / "README.md").is_file()
    assert (workspace / ".logs" / "vid2book.log.jsonl").is_file()

    status = invoke("status", workspace=workspace)
    assert status.exit_code == 0, status.output
    assert "Lesson A" in status.output and "manual_subtitle" in status.output
    assert "Outline: 1 section(s), 1 written (tr, book, approved)" in status.output
    assert "md/tr" in status.output and "site/tr" in status.output

    rerun = invoke("run", "transcript", workspace=workspace)
    assert rerun.exit_code == 0, rerun.output
    assert "Stage 'transcript' finished" in rerun.output

    checked = invoke("run", "validate", workspace=workspace)
    assert checked.exit_code == 0, checked.output
    assert "Stage 'validate' finished" in checked.output
    assert (project / "reports" / "quality.json").is_file()

    later = invoke("run", "frames", workspace=workspace)
    assert later.exit_code == 1
    assert "planned for phase 7" in later.output

    exported = invoke("export", "--format", "md", workspace=workspace)
    assert exported.exit_code == 0, exported.output
    assert "README.md" in " ".join(exported.output.split())

    assert invoke("clean", workspace=workspace).exit_code == 0
    assert not (project / "videos" / "fake-a" / "media").exists()
    assert (project / "videos" / "fake-a" / "transcript.json").is_file()

    assert (
        invoke(
            "clean",
            "--all",
            workspace=workspace,
        ).exit_code
        == 1
    )  # needs confirmation
    assert project.exists()
    assert invoke("clean", "--all", "--yes", workspace=workspace).exit_code == 0
    assert not project.exists()


def test_errors_are_messages_not_tracebacks(tmp_path: Path, fake_pipeline: FakeSource) -> None:
    result = invoke("build", "https://example.com/not-supported", workspace=tmp_path / "ws")
    assert result.exit_code == 1
    assert "No source understands this input" in result.output
    assert "Hint:" in result.output
    assert "Traceback" not in result.output

    empty = invoke("status", workspace=tmp_path / "ws")
    assert empty.exit_code == 1
    assert "No projects" in empty.output


@pytest.mark.parametrize(
    ("command", "phase"),
    [("estimate", 11), ("resume", 11), ("regen", 11), ("add-lang", 9)],
)
def test_later_commands_say_when_they_arrive(command: str, phase: int) -> None:
    result = invoke(command)
    assert result.exit_code == 1
    assert f"planned for phase {phase}" in result.output


def test_doctor_reports_and_exits_zero_when_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        doctor, "find_js_runtime", lambda: JsRuntime("deno", "/opt/deno", "bundled")
    )
    monkeypatch.setattr(doctor, "tool_version", lambda path, flag="-version": "1.0")
    monkeypatch.setattr(doctor, "find_executable", lambda name: None)
    result = invoke("doctor", workspace=tmp_path / "ws")
    assert result.exit_code == 0, result.output
    for label in ("yt-dlp", "JavaScript runtime", "ffmpeg", "Speech recognition", "Keyring",
                  "LLM provider", "Workspace", "Disk space"):  # fmt: skip
        assert label in result.output
    assert "Usable, with warnings" in result.output  # ffmpeg missing and no provider yet


def test_doctor_fails_without_a_javascript_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(doctor, "find_js_runtime", lambda: None)
    result = invoke("doctor", workspace=tmp_path / "ws")
    assert result.exit_code == 1
    assert "FAIL" in result.output


def test_doctor_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "ytdlp_age_days", lambda: 200)
    monkeypatch.setattr(doctor, "installed_backends", lambda: [])
    checks = {c.name: c for c in doctor.run_checks(resolve_settings(), tmp_path / "new" / "ws")}
    assert checks["yt-dlp"].status == "warn" and "Update yt-dlp" in (checks["yt-dlp"].hint or "")
    assert checks["Speech recognition"].status == "warn"
    assert "vid2book[asr]" in (checks["Speech recognition"].hint or "")
    assert checks["LLM provider"].status == "warn"
    assert checks["Workspace"].status == "ok"  # creatable under an existing parent

    key_store.store_api_key("openai", "k")
    configured = resolve_settings(
        {"provider": {"name": "openai"}, "transcript": {"asr_backend": "none"}}
    )
    checks = {c.name: c for c in doctor.run_checks(configured, tmp_path)}
    assert checks["LLM provider"].status == "ok"
    assert "keyring" in checks["LLM provider"].detail and checks["LLM provider"].detail != "k"
    assert checks["Speech recognition"].status == "ok"


def test_install_hints_are_specific_to_the_operating_system() -> None:
    assert "brew install ffmpeg" in doctor.ffmpeg_install_hint("Darwin")
    assert "winget" in doctor.ffmpeg_install_hint("Windows")
    assert "apt install ffmpeg" in doctor.ffmpeg_install_hint("Linux")
    assert "brew install deno" in doctor.js_runtime_install_hint("Darwin")
    assert "deno.com" in doctor.js_runtime_install_hint("Linux")


def test_build_stops_at_the_outline_without_a_terminal(
    tmp_path: Path, fake_pipeline: FakeSource
) -> None:
    workspace = tmp_path / "ws"
    result = invoke("build", "fake://list/Course", "--lang", "tr", workspace=workspace)
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert "The build stopped at the outline." in text and "--yes" in text
    assert "Sections:" not in text
    status = invoke("status", workspace=workspace)
    assert "waiting for review" in status.output
    again = invoke("build", "fake://list/Course", "--lang", "tr", "--yes", workspace=workspace)
    assert again.exit_code == 0, again.output
    assert "Sections: 1 written" in again.output
    assert "approved" in invoke("status", workspace=workspace).output
