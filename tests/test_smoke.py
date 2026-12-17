"""End-to-end smoke test against a real public video. Needs network; run by hand:

    uv run pytest -m smoke

With ``ANTHROPIC_API_KEY`` set, the model stages run too and a document is built
(this costs a little). Without it, the test checks the transcript and is then skipped.

The video is a short Creative Commons (CC BY) programming lesson. Only its URL lives in
the repository; nothing downloaded from it is committed.
"""

from __future__ import annotations

import pytest

from tests.conftest import SESSION_KEYS
from vid2book.document import inspect_section, split_front_matter
from vid2book.errors import ConfigError
from vid2book.pipeline import BuildRequest, Pipeline
from vid2book.schemas import InputSpec, TranscriptSource, WriteReport
from vid2book.workspace import Project, Workspace
from vid2book.workspace.io import read_json

SMOKE_VIDEO = "https://www.youtube.com/watch?v=qJGSjAldocE"
KEY_VARIABLE = "ANTHROPIC_API_KEY"


def check_transcript(project: Project) -> None:
    video_id = project.load_index().entries[0].video_id
    meta = project.load_meta(video_id)
    assert meta.duration and meta.duration > 60
    assert "Creative Commons" in (meta.license or "")

    transcript = project.load_transcript(video_id)
    assert transcript is not None
    assert transcript.source in (TranscriptSource.MANUAL_SUBTITLE, TranscriptSource.AUTO_CAPTION)
    assert len(transcript.segments) > 20
    assert transcript.segments[-1].t_end <= meta.duration + 5
    assert transcript.has_speech


@pytest.mark.smoke
def test_real_video_becomes_a_document(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Speech recognition is switched off so the test does not download a model.
    settings = {
        "transcript": {"asr_backend": "none"},
        "provider": {"name": "anthropic"},
        "outline_pause": False,
    }
    pipeline = Pipeline(workspace, user_settings=settings)
    request = BuildRequest(inputs=[InputSpec(raw=SMOKE_VIDEO)], name="smoke")

    if KEY_VARIABLE not in SESSION_KEYS:
        with pytest.raises(ConfigError, match="No API key"):
            pipeline.build(request)
        check_transcript(workspace.open("smoke"))
        pytest.skip(f"Transcript stages passed; set {KEY_VARIABLE} to run the model stages.")

    monkeypatch.setenv(KEY_VARIABLE, SESSION_KEYS[KEY_VARIABLE])
    result = pipeline.build(request)
    project = result.project
    check_transcript(project)

    assert result.units.units >= 10
    # Most evidence quotes must be real; a few misses are tolerated on auto captions.
    assert result.units.unverified <= result.units.units // 4
    outline = project.load_outline()
    assert outline is not None and outline.sections
    for section in outline.sections:
        text = project.section_path(result.language, section.id).read_text(encoding="utf-8")
        _meta, body = split_front_matter(text)
        facts = inspect_section(body)
        assert facts.title == section.title
        assert facts.refs, f"section {section.id} cites nothing"
    report = read_json(project.reports_dir / "write.json", WriteReport)
    assert [item.id for item in report.sections if item.problems] == []
    assert result.export is not None
    assert result.export.outputs["site"].is_file() and result.export.outputs["md"].is_file()
