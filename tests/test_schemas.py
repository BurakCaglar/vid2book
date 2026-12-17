"""Schema contract tests: what every stage file must accept and reject."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from vid2book.errors import SchemaError
from vid2book.schemas import (
    Acquisition,
    ProjectConfig,
    ResolveReport,
    RunManifest,
    Segment,
    Transcript,
    TranscriptSource,
    VideoIndex,
    VideoMeta,
    normalize_language,
)
from vid2book.workspace.io import read_json, read_yaml, write_json, write_yaml

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def minimal_meta(**overrides: object) -> VideoMeta:
    data: dict[str, object] = {
        "video_id": "local:lecture-01",
        "source": "local",
        "url": "file:///lecture-01.mp4",
        "title": "Lecture 1",
        "fetched_at": NOW,
    }
    return VideoMeta.model_validate({**data, **overrides})


def test_meta_needs_nothing_source_specific() -> None:
    meta = minimal_meta()
    assert meta.description is None
    assert meta.chapters == []
    assert meta.subtitle_tracks == []
    assert meta.published_at is None


@pytest.mark.parametrize("bad_id", ["abc", "YT:abc", "yt:", "yt:a b", "yt:a/b", ":abc"])
def test_video_id_requires_source_prefix(bad_id: str) -> None:
    with pytest.raises(ValidationError):
        minimal_meta(video_id=bad_id)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        minimal_meta(youtube_only_field=1)


def test_newer_schema_version_is_rejected() -> None:
    with pytest.raises(ValidationError, match="newer than this release"):
        minimal_meta(schema_version=VideoMeta.SCHEMA_VERSION + 1)


def test_segment_times_must_be_ordered() -> None:
    with pytest.raises(ValidationError):
        Segment(t_start=5, t_end=4, text="x")
    with pytest.raises(ValidationError):
        Segment(t_start=-1, t_end=4, text="x")


def test_documents_round_trip_through_disk(tmp_path: Path) -> None:
    transcript = Transcript(
        video_id="yt:abc",
        language="en",
        source=TranscriptSource.ASR,
        source_detail={"backend": "x"},
        confidence=0.8,
        segments=[Segment(t_start=0, t_end=1.5, text="héllo → 世界")],
        created_at=NOW,
    )
    path = tmp_path / "nested" / "transcript.json"
    write_json(path, transcript)
    assert read_json(path, Transcript) == transcript
    assert not list(path.parent.glob("*.tmp"))

    config = ProjectConfig.model_validate(
        {"name": "p", "title": "P", "created_at": NOW, "inputs": [{"raw": "u", "context": "c"}]}
    )
    write_yaml(tmp_path / "project.yaml", config)
    assert read_yaml(tmp_path / "project.yaml", ProjectConfig) == config


def test_every_document_has_a_version() -> None:
    for model in (VideoMeta, VideoIndex, Transcript, Acquisition, ProjectConfig, RunManifest):
        assert "schema_version" in model.model_fields
    assert "schema_version" in ResolveReport.model_fields


def test_invalid_file_gives_a_readable_error(tmp_path: Path) -> None:
    path = tmp_path / "meta.json"
    path.write_text('{"video_id": "yt:abc"}', encoding="utf-8")
    with pytest.raises(SchemaError, match="VideoMeta"):
        read_json(path, VideoMeta)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SchemaError, match="not valid JSON"):
        read_json(path, VideoMeta)


def test_language_normalization() -> None:
    assert normalize_language("EN") == "en"
    assert normalize_language("pt-BR") == "pt-BR"
    assert normalize_language(" zh-Hans ") == "zh-Hans"
    for bad in ("", "english", "e", "en_US"):
        with pytest.raises(ValueError, match="invalid language"):
            normalize_language(bad)
