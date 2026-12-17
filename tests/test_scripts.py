"""The helpers for books written by a coding assistant (docs/writing-with-an-assistant.md)."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.check_sections import check
from scripts.dump_transcripts import dump

from tests.test_local_source import SRT, touch
from vid2book import asr
from vid2book.errors import ConfigError
from vid2book.pipeline import BuildRequest, Pipeline
from vid2book.pipeline.inputs import parse_inputs
from vid2book.workspace import Workspace

OUTLINE = """schema_version: 1
title: State
language: en
created_at: "2026-01-01T10:00:00Z"
sections:
  - {id: 01-state, title: State}
"""
SECTION = """---
format: 2
id: 01-state
title: State
language: en
source: manual
---

# State

State lives in the component that owns it. {t}`VIDEO@SECOND`
"""


def test_a_book_is_written_without_a_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("vid2book.sources.local.find_executable", lambda name: None)
    monkeypatch.setattr(asr, "find_executable", lambda name: None)
    touch(tmp_path / "course" / "01 State.mp4")
    touch(tmp_path / "course" / "01 State.srt", SRT)
    workspace = Workspace(tmp_path / "workspace")
    pipeline = Pipeline(workspace)
    request = BuildRequest(
        inputs=parse_inputs([str(tmp_path / "course")]),
        name="book",
        overrides={"languages": ["en"], "transcript": {"source_language": "en"}},
    )
    with pytest.raises(ConfigError, match="provider"):
        pipeline.build(request)
    project = workspace.open("book")
    video = project.load_index().entries[0].video_id

    (path,) = dump(project.root)
    text = path.read_text(encoding="utf-8")
    assert f"id: {video}" in text
    assert "[0:01 | 1] State lives in the component" in text

    assert check(project.root, set()) == 1  # no outline yet
    touch(project.outline_path, OUTLINE)
    assert check(project.root, set()) == 1  # the section is missing
    section = project.section_path("en", "01-state")
    touch(section, SECTION.replace("VIDEO", video).replace("SECOND", "9999"))
    assert check(project.root, set()) == 1
    assert "error:" in capsys.readouterr().out
    touch(section, SECTION.replace("VIDEO", video).replace("SECOND", "0"))
    assert check(project.root, {"01-state"}) == 0

    pipeline.run_stage(project, "export", {"formats": ["site"]})
    assert (project.root / "out" / "site" / "en" / "index.html").is_file()
