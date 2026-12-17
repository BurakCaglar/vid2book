"""Stage 8 intermediate files: topics per video, the glossary and the concept map."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from vid2book.schemas.base import Schema, VersionedDocument, validate_video_id
from vid2book.schemas.outline import ExcludedUnit


class Topic(Schema):
    """A group of units of one video that teach one thing."""

    id: str
    title: str
    summary: str = ""
    units: list[str] = Field(default_factory=list)


class VideoTopics(Schema):
    video_id: str
    # What the video teaches, in the document language (a per-video page title).
    title: str
    summary: str = ""
    # Digest of the prompt the topics were made from; unchanged input is not redone.
    digest: str
    topics: list[Topic] = Field(default_factory=list)
    excluded: list[ExcludedUnit] = Field(default_factory=list)

    _check_id = field_validator("video_id")(validate_video_id)


class TopicsDocument(VersionedDocument):
    """``synthesis/topics.json``: the first, per-video step of the synthesis."""

    language: str
    videos: list[VideoTopics] = Field(default_factory=list)
    updated_at: datetime


class GlossaryEntry(Schema):
    # The term as the source uses it.
    term: str
    # How the document writes it, in the document language (often the same).
    rendering: str
    # One or two sentences in the document language.
    definition: str
    # Units the term is defined or explained in.
    units: list[str] = Field(default_factory=list)


class Glossary(VersionedDocument):
    """``synthesis/glossary.<language>.json``: the series-wide terms."""

    language: str
    digest: str
    entries: list[GlossaryEntry] = Field(default_factory=list)
    created_at: datetime


class ConceptNode(Schema):
    section: str
    title: str
    # Renderings of the glossary terms the section introduces.
    terms: list[str] = Field(default_factory=list)


class ConceptEdge(Schema):
    # The section that comes first: a prerequisite, or where a term is introduced.
    source: str
    target: str
    kind: Literal["prerequisite", "uses"]
    terms: list[str] = Field(default_factory=list)


class ConceptMap(VersionedDocument):
    """``synthesis/concept-map.json``: sections, the terms they introduce, and how they
    depend on each other. Derived from the outline and the glossary without a model."""

    language: str
    nodes: list[ConceptNode] = Field(default_factory=list)
    edges: list[ConceptEdge] = Field(default_factory=list)
    generated_at: datetime
