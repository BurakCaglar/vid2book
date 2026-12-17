"""Workspace and project directories.

Layout (see PROJECT_SPEC.md section 5)::

    <workspace>/
      .state.json                 # most recently used project
      <project>/
        project.yaml
        run-manifest.json
        videos/index.json
        videos/<video>/meta.json, transcript.json, units.json, media/
        synthesis/topics.json, outline.yaml, glossary.<language>.json, concept-map.json,
                  profile.json, gaps.<language>.json
        drafts/<language>/<section>.md, <section>.json   # writer's text, enrichment, checks
        drafts/<language>/<section>.check.json           # last validation (stage 12)
        sections/<language>/<section>.md
        reports/
        out/<format>/<language>/
        .cache/
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from vid2book.errors import WorkspaceError
from vid2book.schemas import (
    Acquisition,
    ConceptMap,
    GapsDocument,
    Glossary,
    LearningReport,
    Outline,
    ProjectConfig,
    QualityReport,
    RunManifest,
    SectionCheck,
    SectionExtras,
    SeriesProfile,
    TopicsDocument,
    Transcript,
    UnitsDocument,
    UsageReport,
    VideoIndex,
    VideoMeta,
    WriteReport,
)
from vid2book.workspace.io import atomic_write_text, read_json, read_yaml, write_json, write_yaml
from vid2book.workspace.paths import safe_join, video_dir_name

_STATE_FILE = ".state.json"
_PROJECT_FILE = "project.yaml"


class Project:
    """One document project inside a workspace."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.name = root.name

    # --- paths -----------------------------------------------------------------
    @property
    def config_path(self) -> Path:
        return self.root / _PROJECT_FILE

    @property
    def manifest_path(self) -> Path:
        return self.root / "run-manifest.json"

    @property
    def videos_dir(self) -> Path:
        return self.root / "videos"

    @property
    def index_path(self) -> Path:
        return self.videos_dir / "index.json"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"

    @property
    def cache_dir(self) -> Path:
        return self.root / ".cache"

    def video_dir(self, video_id: str) -> Path:
        return safe_join(self.videos_dir, video_dir_name(video_id))

    def media_dir(self, video_id: str) -> Path:
        return self.video_dir(video_id) / "media"

    def meta_path(self, video_id: str) -> Path:
        return self.video_dir(video_id) / "meta.json"

    def transcript_path(self, video_id: str) -> Path:
        return self.video_dir(video_id) / "transcript.json"

    def acquisition_path(self, video_id: str) -> Path:
        return self.media_dir(video_id) / "acquisition.json"

    def units_path(self, video_id: str) -> Path:
        return self.video_dir(video_id) / "units.json"

    @property
    def synthesis_dir(self) -> Path:
        return self.root / "synthesis"

    @property
    def outline_path(self) -> Path:
        return self.synthesis_dir / "outline.yaml"

    @property
    def topics_path(self) -> Path:
        return self.synthesis_dir / "topics.json"

    def glossary_path(self, language: str) -> Path:
        return safe_join(self.synthesis_dir, f"glossary.{language}.json")

    @property
    def concept_map_path(self) -> Path:
        return self.synthesis_dir / "concept-map.json"

    def sections_dir(self, language: str) -> Path:
        return safe_join(self.root / "sections", language)

    def section_path(self, language: str, section_id: str) -> Path:
        return safe_join(self.sections_dir(language), f"{section_id}.md")

    @property
    def profile_path(self) -> Path:
        return self.synthesis_dir / "profile.json"

    def gaps_path(self, language: str) -> Path:
        return safe_join(self.synthesis_dir, f"gaps.{language}.json")

    def drafts_dir(self, language: str) -> Path:
        return safe_join(self.root / "drafts", language)

    def draft_path(self, language: str, section_id: str) -> Path:
        """The writing stage's own text of a section, before enrichment and fact check."""
        return safe_join(self.drafts_dir(language), f"{section_id}.md")

    def extras_path(self, language: str, section_id: str) -> Path:
        return safe_join(self.drafts_dir(language), f"{section_id}.json")

    def check_path(self, language: str, section_id: str) -> Path:
        return safe_join(self.drafts_dir(language), f"{section_id}.check.json")

    def out_dir(self, output_format: str, language: str) -> Path:
        return safe_join(self.root / "out", output_format, language)

    # --- documents -------------------------------------------------------------
    def load_config(self) -> ProjectConfig:
        return read_yaml(self.config_path, ProjectConfig)

    def save_config(self, config: ProjectConfig) -> None:
        write_yaml(self.config_path, config)

    def load_index(self) -> VideoIndex:
        if not self.index_path.is_file():
            raise WorkspaceError(
                f"Project '{self.name}' has no resolved videos yet.",
                hint="Run `vid2book run resolve` or `vid2book build` first.",
            )
        return read_json(self.index_path, VideoIndex)

    def save_index(self, index: VideoIndex) -> None:
        write_json(self.index_path, index)

    def load_meta(self, video_id: str) -> VideoMeta:
        return read_json(self.meta_path(video_id), VideoMeta)

    def save_meta(self, meta: VideoMeta) -> None:
        write_json(self.meta_path(meta.video_id), meta)

    def load_acquisition(self, video_id: str) -> Acquisition | None:
        path = self.acquisition_path(video_id)
        return read_json(path, Acquisition) if path.is_file() else None

    def save_acquisition(self, acquisition: Acquisition) -> None:
        write_json(self.acquisition_path(acquisition.video_id), acquisition)

    def load_transcript(self, video_id: str) -> Transcript | None:
        path = self.transcript_path(video_id)
        return read_json(path, Transcript) if path.is_file() else None

    def save_transcript(self, transcript: Transcript) -> None:
        write_json(self.transcript_path(transcript.video_id), transcript)

    def load_units(self, video_id: str) -> UnitsDocument | None:
        path = self.units_path(video_id)
        return read_json(path, UnitsDocument) if path.is_file() else None

    def save_units(self, units: UnitsDocument) -> None:
        write_json(self.units_path(units.video_id), units)

    def load_outline(self) -> Outline | None:
        return read_yaml(self.outline_path, Outline) if self.outline_path.is_file() else None

    def save_outline(self, outline: Outline) -> None:
        write_yaml(self.outline_path, outline)

    def load_topics(self) -> TopicsDocument | None:
        path = self.topics_path
        return read_json(path, TopicsDocument) if path.is_file() else None

    def save_topics(self, topics: TopicsDocument) -> None:
        write_json(self.topics_path, topics)

    def load_glossary(self, language: str) -> Glossary | None:
        path = self.glossary_path(language)
        return read_json(path, Glossary) if path.is_file() else None

    def save_glossary(self, glossary: Glossary) -> None:
        write_json(self.glossary_path(glossary.language), glossary)

    def load_concept_map(self) -> ConceptMap | None:
        path = self.concept_map_path
        return read_json(path, ConceptMap) if path.is_file() else None

    def save_concept_map(self, concept_map: ConceptMap) -> None:
        write_json(self.concept_map_path, concept_map)

    def load_profile(self) -> SeriesProfile | None:
        path = self.profile_path
        return read_json(path, SeriesProfile) if path.is_file() else None

    def save_profile(self, profile: SeriesProfile) -> None:
        write_json(self.profile_path, profile)

    def load_gaps(self, language: str) -> GapsDocument | None:
        path = self.gaps_path(language)
        return read_json(path, GapsDocument) if path.is_file() else None

    def save_gaps(self, gaps: GapsDocument) -> None:
        write_json(self.gaps_path(gaps.language), gaps)

    def load_extras(self, language: str, section_id: str) -> SectionExtras | None:
        path = self.extras_path(language, section_id)
        return read_json(path, SectionExtras) if path.is_file() else None

    def save_extras(self, extras: SectionExtras) -> None:
        write_json(self.extras_path(extras.language, extras.section), extras)

    def load_check(self, language: str, section_id: str) -> SectionCheck | None:
        path = self.check_path(language, section_id)
        return read_json(path, SectionCheck) if path.is_file() else None

    def save_check(self, check: SectionCheck) -> None:
        write_json(self.check_path(check.language, check.section), check)

    def load_learning_report(self) -> LearningReport | None:
        path = self.reports_dir / "learning.json"
        return read_json(path, LearningReport) if path.is_file() else None

    def save_learning_report(self, report: LearningReport) -> None:
        write_json(self.reports_dir / "learning.json", report)

    def load_quality_report(self) -> QualityReport | None:
        path = self.reports_dir / "quality.json"
        return read_json(path, QualityReport) if path.is_file() else None

    def save_quality_report(self, report: QualityReport) -> None:
        write_json(self.reports_dir / "quality.json", report)

    def save_write_report(self, report: WriteReport) -> None:
        write_json(self.reports_dir / "write.json", report)

    def load_usage(self) -> UsageReport | None:
        path = self.reports_dir / "usage.json"
        return read_json(path, UsageReport) if path.is_file() else None

    def save_usage(self, report: UsageReport) -> None:
        write_json(self.reports_dir / "usage.json", report)

    def load_manifest(self) -> RunManifest | None:
        return read_json(self.manifest_path, RunManifest) if self.manifest_path.is_file() else None

    def save_manifest(self, manifest: RunManifest) -> None:
        write_json(self.manifest_path, manifest)

    # --- cleanup ---------------------------------------------------------------
    def remove_cache_and_media(self) -> list[Path]:
        """Delete the cache and downloaded media; keep metadata, transcripts and output."""
        removed: list[Path] = []
        targets = [self.cache_dir]
        if self.videos_dir.is_dir():
            targets.extend(sorted(self.videos_dir.glob("*/media")))
        for target in targets:
            if target.is_dir():
                shutil.rmtree(target)
                removed.append(target)
        return removed


class Workspace:
    """A directory that holds projects."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def project_names(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(
            child.name
            for child in self.root.iterdir()
            if child.is_dir() and (child / _PROJECT_FILE).is_file()
        )

    def exists(self, name: str) -> bool:
        return (self._project_root(name) / _PROJECT_FILE).is_file()

    def open(self, name: str) -> Project:
        if not self.exists(name):
            known = ", ".join(self.project_names()) or "none"
            raise WorkspaceError(
                f"No project named '{name}' in {self.root}.",
                hint=f"Existing projects: {known}.",
            )
        return Project(self._project_root(name))

    def create(self, config: ProjectConfig) -> Project:
        project = Project(self._project_root(config.name))
        project.root.mkdir(parents=True, exist_ok=True)
        project.save_config(config)
        return project

    def remove(self, name: str) -> None:
        shutil.rmtree(self.open(name).root)
        if self.last_project_name() == name:
            (self.root / _STATE_FILE).unlink(missing_ok=True)

    def resolve_project(self, name: str | None) -> Project:
        """Open the named project, or the most recently used one when no name is given."""
        if name:
            return self.open(name)
        last = self.last_project_name()
        if last and self.exists(last):
            return self.open(last)
        names = self.project_names()
        if len(names) == 1:
            return self.open(names[0])
        if not names:
            raise WorkspaceError(
                f"No projects in {self.root} yet.",
                hint="Create one with `vid2book build <url>`.",
            )
        raise WorkspaceError(
            "Several projects exist and none was used recently.",
            hint=f"Pick one with --project: {', '.join(names)}.",
        )

    def last_project_name(self) -> str | None:
        path = self.root / _STATE_FILE
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8")).get("last_project")
        except (json.JSONDecodeError, AttributeError):
            return None
        return value if isinstance(value, str) else None

    def remember(self, project: Project) -> None:
        atomic_write_text(
            self.root / _STATE_FILE, json.dumps({"last_project": project.name}) + "\n"
        )

    def _project_root(self, name: str) -> Path:
        if not name or name.startswith("."):
            raise WorkspaceError(f"Invalid project name {name!r}.")
        root = safe_join(self.root, name)
        if root.parent != self.root.resolve():
            raise WorkspaceError(
                f"Invalid project name {name!r}: it must be a single path segment."
            )
        return root
