"""Runs the pipeline. Front ends (CLI, later a web UI) call this and nothing below it."""

from __future__ import annotations

import platform
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from vid2book import __version__
from vid2book.asr import AsrBackend, select_backend
from vid2book.config.settings import Settings, deep_merge, resolve_settings
from vid2book.engines import ExtractionEngine, make_engine
from vid2book.errors import ConfigError, WorkspaceError
from vid2book.llm import LlmClient, make_llm_client
from vid2book.pipeline.acquire import AcquireSummary, acquire_project
from vid2book.pipeline.common import document_language
from vid2book.pipeline.export import ExportSummary, export_project
from vid2book.pipeline.gaps import GapsSummary, analyze_gaps
from vid2book.pipeline.glossary import GlossarySummary, build_synthesis
from vid2book.pipeline.outline import OutlineSummary, build_outline, review_outline
from vid2book.pipeline.profile import ProfileSummary, build_profile
from vid2book.pipeline.quality import build_quality_report
from vid2book.pipeline.reporting import LogReporter, Reporter
from vid2book.pipeline.resolve import Resolution, resolve_inputs, write_resolution
from vid2book.pipeline.stages import StageInfo, get_stage, pending_stages
from vid2book.pipeline.term_correction import TermCorrectionSummary, correct_terms
from vid2book.pipeline.transcript import TranscriptSummary, transcribe_project
from vid2book.pipeline.units import UnitsSummary, extract_project_units
from vid2book.pipeline.validate import ValidateSummary, validate_sections
from vid2book.pipeline.write import WriteSummary, write_sections
from vid2book.schemas import (
    GapsDocument,
    InputSpec,
    Outline,
    ProjectConfig,
    QualityReport,
    RunManifest,
    SeriesProfile,
    SkippedVideo,
    StageRun,
    StageUsage,
    UsageReport,
)
from vid2book.sources import SourceRegistry, default_registry
from vid2book.workspace import Project, Workspace, slugify

RegistryFactory = Callable[[Settings], SourceRegistry]
AsrFactory = Callable[[Settings], AsrBackend | None]
LlmFactory = Callable[[Settings, Project], LlmClient]


class OutlineReview(Protocol):
    def __call__(self, project: Project, outline: Outline) -> bool:
        """Show the outline to the user, who may edit ``project.outline_path``.

        Return True to go on with the (possibly edited) outline, False to stop the
        build here. The pipeline checks the file again before it goes on.
        """
        ...


def _default_asr(settings: Settings) -> AsrBackend | None:
    return select_backend(settings.transcript.asr_backend)


def _default_llm(settings: Settings, project: Project) -> LlmClient:
    return make_llm_client(settings, project.cache_dir)


@dataclass
class BuildRequest:
    inputs: list[InputSpec]
    name: str | None = None
    only: str | None = None
    exclude: str | None = None
    context: str | None = None
    # Settings given on the command line; they are saved into project.yaml.
    overrides: dict[str, Any] = field(default_factory=dict)


@dataclass
class BuildResult:
    project: Project
    settings: Settings
    created: bool
    videos: int
    skipped: list[SkippedVideo]
    acquire: AcquireSummary
    transcript: TranscriptSummary
    language: str
    terms: TermCorrectionSummary
    units: UnitsSummary
    outline: OutlineSummary
    usage: dict[str, StageUsage]
    pending: list[StageInfo]
    # True when the build stopped at the outline pause; the stages after it did not run.
    paused: bool = False
    glossary: GlossarySummary | None = None
    profile: ProfileSummary | None = None
    gaps: GapsSummary | None = None
    write: WriteSummary | None = None
    validate: ValidateSummary | None = None
    quality: QualityReport | None = None
    export: ExportSummary | None = None


@dataclass
class StageResult:
    stage: StageInfo
    project: Project
    detail: dict[str, Any]


class Pipeline:
    def __init__(
        self,
        workspace: Workspace,
        *,
        user_settings: Mapping[str, Any] | None = None,
        reporter: Reporter | None = None,
        registry_factory: RegistryFactory = default_registry,
        asr_factory: AsrFactory = _default_asr,
        llm_factory: LlmFactory = _default_llm,
        outline_review: OutlineReview | None = None,
    ) -> None:
        self.workspace = workspace
        self._user_settings = dict(user_settings or {})
        self._reporter: Reporter = reporter or LogReporter()
        self._registry_factory = registry_factory
        self._asr_factory = asr_factory
        self._llm_factory = llm_factory
        self._outline_review = outline_review

    # --- settings --------------------------------------------------------------
    def settings_for(
        self, project: Project, overrides: Mapping[str, Any] | None = None
    ) -> Settings:
        return resolve_settings(
            self._user_settings, project.load_config().settings, overrides or {}
        )

    # --- build -----------------------------------------------------------------
    def build(self, request: BuildRequest) -> BuildResult:
        """Run every implemented stage for the given inputs, reusing finished work."""
        reporter = self._reporter
        preview = resolve_settings(self._user_settings, request.overrides)
        registry = self._registry_factory(preview)

        stage = get_stage("resolve")
        reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        resolution = resolve_inputs(
            request.inputs,
            registry,
            reporter,
            only=request.only,
            exclude=request.exclude,
            sleep_seconds=preview.acquisition.sleep_seconds,
        )
        project, created = self._open_or_create(request, resolution)
        settings = self.settings_for(project)
        registry = self._registry_factory(settings)
        write_resolution(project, request.inputs, resolution)
        self._record(
            project, settings, registry, None, stage, started, self._resolve_detail(resolution)
        )
        self.workspace.remember(project)

        asr = self._asr_factory(settings)
        engine = make_engine(settings, asr)
        acquire = self._acquire(project, settings, registry, engine, asr, force=False)
        try:
            llm: LlmClient | None = self._llm_factory(settings, project)
            problem: ConfigError | None = None
        except ConfigError as exc:
            llm, problem = None, exc
        transcript, terms = self._transcribe(project, settings, registry, engine, llm, force=False)
        if llm is None:
            if problem is None:  # pragma: no cover - a factory returns a client or raises
                raise ConfigError("No LLM provider is configured.")
            hint = "The transcripts are kept; run the same command again afterwards."
            raise ConfigError(problem.message, hint=f"{problem.hint or ''} {hint}".strip())

        language = document_language(project, settings)
        units = self._units(project, settings, registry, engine, llm, force=False)
        outline = self._outline(project, settings, registry, llm, language, force=False)
        result = BuildResult(
            project=project,
            settings=settings,
            created=created,
            videos=len(resolution.entries),
            skipped=resolution.skipped,
            acquire=acquire,
            transcript=transcript,
            language=language,
            terms=terms,
            units=units,
            outline=outline,
            usage={},
            pending=pending_stages(),
        )
        if settings.outline_pause and not self._approve_outline(project):
            result.paused = True
            result.usage = llm.usage()
            return result
        current = project.load_outline()
        if current is not None and not current.approved:
            # Building without the pause (--yes) accepts the outline as it is.
            current.approved = True
            project.save_outline(current)
        result.outline.approved = True
        result.glossary = self._synthesis(project, settings, registry, llm, force=False)
        profile, result.profile = self._profile(project, settings, registry, llm, language)
        gaps, result.gaps = self._gaps(
            project, settings, registry, llm, language, profile=profile, force=False
        )
        result.write = self._write(
            project, settings, registry, llm, language, profile=profile, gaps=gaps, force=False
        )
        result.validate, result.quality = self._validate(
            project, settings, registry, llm, language, force=False
        )
        result.export = self._export(project, settings, registry, language)
        result.usage = llm.usage()
        return result

    def _approve_outline(self, project: Project) -> bool:
        """The outline pause: True once the user has approved the outline."""
        outline = project.load_outline()
        if outline is None:  # pragma: no cover - the outline stage wrote it
            return False
        if outline.approved:
            return True
        if self._outline_review is None or not self._outline_review(project, outline):
            return False
        reviewed, problems, _unaccounted = review_outline(project)
        if reviewed is None or problems:
            raise WorkspaceError(
                f"{project.outline_path} cannot be used: " + " ".join(problems[:3]),
                hint="Fix the file and run the same command again.",
            )
        reviewed.approved = True
        project.save_outline(reviewed)
        self._reporter.info("Outline approved.")
        return True

    def _open_or_create(
        self, request: BuildRequest, resolution: Resolution
    ) -> tuple[Project, bool]:
        name = slugify(request.name) if request.name else slugify(resolution.title)
        if self.workspace.exists(name):
            project = self.workspace.open(name)
            config = project.load_config()
            if [spec.raw for spec in config.inputs] != [spec.raw for spec in request.inputs]:
                raise ConfigError(
                    f"A project named '{name}' already exists with different inputs.",
                    hint="Choose another name with --name, or remove the old project with "
                    f"`vid2book clean --project {name} --all`.",
                )
            config.inputs = request.inputs
            config.only, config.exclude = request.only, request.exclude
            if request.context is not None:
                config.context = request.context
            config.settings = deep_merge(config.settings, request.overrides)
            project.save_config(config)
            return project, False
        config = ProjectConfig(
            name=name,
            title=resolution.title,
            created_at=datetime.now(tz=UTC),
            inputs=request.inputs,
            only=request.only,
            exclude=request.exclude,
            context=request.context,
            settings=request.overrides,
        )
        return self.workspace.create(config), True

    # --- single stages ---------------------------------------------------------
    def run_stage(
        self, project: Project, stage_name: str, overrides: Mapping[str, Any] | None = None
    ) -> StageResult:
        """Re-run one stage of an existing project, replacing its previous output."""
        stage = get_stage(stage_name)
        settings = self.settings_for(project, overrides)
        registry = self._registry_factory(settings)
        self.workspace.remember(project)
        if stage.name == "resolve":
            self._reporter.stage(stage.name, stage.title)
            started = datetime.now(tz=UTC)
            config = project.load_config()
            resolution = resolve_inputs(
                config.inputs,
                registry,
                self._reporter,
                only=config.only,
                exclude=config.exclude,
                sleep_seconds=settings.acquisition.sleep_seconds,
            )
            write_resolution(project, config.inputs, resolution)
            detail = self._resolve_detail(resolution)
            self._record(project, settings, registry, None, stage, started, detail)
            return StageResult(stage, project, detail)
        if stage.name == "export":
            language = document_language(project, settings)
            exported = self._export(project, settings, registry, language)
            return StageResult(stage, project, self._export_detail(exported))
        asr = self._asr_factory(settings)
        engine = make_engine(settings, asr)
        if stage.name == "acquire":
            acquired = self._acquire(project, settings, registry, engine, asr, force=True)
            return StageResult(stage, project, vars(acquired))
        if stage.name == "transcript":
            try:
                llm: LlmClient | None = self._llm_factory(settings, project)
            except ConfigError:
                llm = None
            summary, terms = self._transcribe(project, settings, registry, engine, llm, force=True)
            detail = {"by_source": dict(summary.by_source), "term_fixes": terms.fixes}
            return StageResult(stage, project, detail)
        llm = self._llm_factory(settings, project)
        language = document_language(project, settings)
        if stage.name == "units":
            units = self._units(project, settings, registry, engine, llm, force=True)
            return StageResult(stage, project, vars(units))
        if stage.name == "outline":
            outline = self._outline(project, settings, registry, llm, language, force=True)
            detail = {k: v for k, v in vars(outline).items() if k != "topics"}
            if outline.approved:
                glossary = self._synthesis(project, settings, registry, llm, force=False)
                detail["glossary_terms"] = glossary.terms
            else:
                self._reporter.info("The new outline waits for review; `vid2book build` shows it.")
            return StageResult(stage, project, detail)
        self._synthesis(project, settings, registry, llm, force=False)
        profile, _profiled = self._profile(project, settings, registry, llm, language)
        gaps, found = self._gaps(
            project, settings, registry, llm, language, profile=profile, force=stage.name == "gaps"
        )
        if stage.name == "gaps":
            return StageResult(stage, project, vars(found))
        written = self._write(
            project,
            settings,
            registry,
            llm,
            language,
            profile=profile,
            gaps=gaps,
            force=stage.name == "write",
        )
        if stage.name == "write":
            return StageResult(stage, project, self._write_detail(written))
        checked, _report = self._validate(project, settings, registry, llm, language, force=True)
        return StageResult(stage, project, self._validate_detail(checked))

    def _acquire(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        engine: ExtractionEngine,
        asr: AsrBackend | None,
        *,
        force: bool,
    ) -> AcquireSummary:
        stage = get_stage("acquire")
        self._reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        summary = acquire_project(
            project, registry, settings, self._reporter, asr_available=asr is not None, force=force
        )
        self._record(project, settings, registry, engine, stage, started, vars(summary))
        return summary

    def _transcribe(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        engine: ExtractionEngine,
        llm: LlmClient | None,
        *,
        force: bool,
    ) -> tuple[TranscriptSummary, TermCorrectionSummary]:
        stage = get_stage("transcript")
        self._reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        summary = transcribe_project(project, engine, settings, self._reporter, force=force)
        if llm is None:
            terms = TermCorrectionSummary()
            self._reporter.warning(
                "Technical terms were not corrected: no LLM provider is configured yet."
            )
        else:
            terms = correct_terms(project, llm, self._reporter)
            if terms.fixes:
                self._reporter.info(
                    f"Corrected {terms.fixes} technical term(s) in {terms.corrected} transcript(s)."
                )
        detail = {
            "created": summary.created,
            "reused": summary.reused,
            "by_source": dict(summary.by_source),
            "term_fixes": terms.fixes,
            "term_fixes_rejected": terms.rejected,
        }
        self._record(project, settings, registry, engine, stage, started, detail, llm)
        return summary, terms

    def _units(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        engine: ExtractionEngine,
        llm: LlmClient,
        *,
        force: bool,
    ) -> UnitsSummary:
        stage = get_stage("units")
        self._reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        summary = extract_project_units(project, engine, llm, self._reporter, force=force)
        self._record(project, settings, registry, engine, stage, started, vars(summary), llm)
        return summary

    def _outline(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        llm: LlmClient,
        language: str,
        *,
        force: bool,
    ) -> OutlineSummary:
        stage = get_stage("outline")
        self._reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        summary = build_outline(
            project, llm, settings, self._reporter, language=language, force=force
        )
        if summary.reused:
            self._reporter.info(
                "Kept the existing outline; `vid2book run outline` builds a new one."
            )
        detail: dict[str, Any] = {k: v for k, v in vars(summary).items() if k != "topics"}
        detail["topics"] = summary.topics.topics
        self._record(project, settings, registry, None, stage, started, detail, llm)
        return summary

    def _synthesis(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        llm: LlmClient,
        *,
        force: bool,
    ) -> GlossarySummary:
        # Part of stage 8, recorded on its own because it runs after the outline pause.
        stage = StageInfo(8, "glossary", "Compile the glossary and concept map", 3)
        started = datetime.now(tz=UTC)
        summary = build_synthesis(project, llm, self._reporter, force=force)
        detail = {"glossary_terms": summary.terms, "glossary_reused": summary.reused}
        self._record(project, settings, registry, None, stage, started, detail, llm)
        return summary

    def _write(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        llm: LlmClient,
        language: str,
        *,
        profile: SeriesProfile | None,
        gaps: GapsDocument | None,
        force: bool,
    ) -> WriteSummary:
        stage = get_stage("write")
        self._reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        summary = write_sections(
            project,
            llm,
            settings,
            self._reporter,
            language=language,
            profile=profile,
            gaps=gaps,
            force=force,
        )
        detail = self._write_detail(summary)
        self._record(project, settings, registry, None, stage, started, detail, llm)
        return summary

    def _validate(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        llm: LlmClient,
        language: str,
        *,
        force: bool,
    ) -> tuple[ValidateSummary, QualityReport]:
        stage = get_stage("validate")
        self._reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        summary = validate_sections(
            project, llm, settings, self._reporter, language=language, force=force
        )
        detail = self._validate_detail(summary)
        self._record(project, settings, registry, None, stage, started, detail, llm)
        # After the record, so the report sees this run's token usage.
        return summary, build_quality_report(project, language, summary.checks)

    @staticmethod
    def _validate_detail(summary: ValidateSummary) -> dict[str, Any]:
        return {
            "checked": summary.checked,
            "reused": summary.reused,
            "passed": summary.passed,
            "fixed": summary.fixed,
            "failed": summary.failed,
            "edited": summary.edited,
        }

    def _gaps(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        llm: LlmClient,
        language: str,
        *,
        profile: SeriesProfile | None,
        force: bool,
    ) -> tuple[GapsDocument | None, GapsSummary]:
        stage = get_stage("gaps")
        started = datetime.now(tz=UTC)
        if settings.gap_filling == "none":
            self._reporter.info("Gap analysis is off (gap_filling: none).")
            return None, GapsSummary()
        self._reporter.stage(stage.name, stage.title)
        document, summary = analyze_gaps(
            project,
            llm,
            settings,
            self._reporter,
            language=language,
            profile=profile,
            force=force,
        )
        self._record(project, settings, registry, None, stage, started, vars(summary), llm)
        return document, summary

    def _profile(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        llm: LlmClient,
        language: str,
    ) -> tuple[SeriesProfile, ProfileSummary]:
        # The series profile (phase 5) is recorded on its own, like the glossary.
        stage = StageInfo(8, "profile", "Profile the series", 5)
        started = datetime.now(tz=UTC)
        profile, summary = build_profile(project, llm, self._reporter, language=language)
        self._record(project, settings, registry, None, stage, started, vars(summary), llm)
        return profile, summary

    @staticmethod
    def _write_detail(summary: WriteSummary) -> dict[str, Any]:
        detail: dict[str, Any] = {
            "written": summary.written,
            "reused": summary.reused,
            "with_problems": list(summary.with_problems),
        }
        learning = summary.learning
        if learning is not None:
            detail["pedagogy"] = learning.pedagogy
            detail["fact_check"] = learning.fact_check
            detail["aids"] = sum(sum(item.aids.values()) for item in learning.sections)
            detail["corrections_flagged"] = sum(item.flags for item in learning.sections)
            detail["corrections_confirmed"] = sum(item.confirmed for item in learning.sections)
            detail["focus_findings"] = sum(len(item.focus) for item in learning.sections)
        return detail

    def _export(
        self, project: Project, settings: Settings, registry: SourceRegistry, language: str
    ) -> ExportSummary:
        stage = get_stage("export")
        self._reporter.stage(stage.name, stage.title)
        started = datetime.now(tz=UTC)
        summary = export_project(project, registry, settings, self._reporter, language=language)
        self._record(
            project, settings, registry, None, stage, started, self._export_detail(summary)
        )
        return summary

    # --- manifest --------------------------------------------------------------
    @staticmethod
    def _resolve_detail(resolution: Resolution) -> dict[str, Any]:
        return {"videos": len(resolution.entries), "skipped": len(resolution.skipped)}

    @staticmethod
    def _export_detail(summary: ExportSummary) -> dict[str, Any]:
        return {
            "language": summary.language,
            "outputs": {name: str(path) for name, path in summary.outputs.items()},
            "unavailable": list(summary.unavailable),
        }

    def _record(
        self,
        project: Project,
        settings: Settings,
        registry: SourceRegistry,
        engine: ExtractionEngine | None,
        stage: StageInfo,
        started: datetime,
        detail: dict[str, Any],
        llm: LlmClient | None = None,
    ) -> None:
        manifest = project.load_manifest() or RunManifest(
            tool_version=__version__,
            python=platform.python_version(),
            platform=platform.platform(),
            engine=settings.engine,
        )
        manifest.tool_version = __version__
        manifest.python = platform.python_version()
        manifest.platform = platform.platform()
        manifest.engine = settings.engine
        tools = dict(manifest.tools)
        for source in registry.sources:
            tools.update(source.tool_versions())
        if engine is not None:
            tools.update(engine.describe())
            if engine.describe().get("asr_backend", "none") != "none":
                tools["asr_model"] = settings.transcript.asr_model
        manifest.tools = tools
        if llm is not None:
            manifest.models = {**manifest.models, **llm.models_used()}
            manifest.prompts = {**manifest.prompts, **llm.prompts_used()}
            self._save_usage(project, llm)
        manifest.runs = [
            *manifest.runs,
            StageRun(
                stage=stage.name,
                started_at=started,
                finished_at=datetime.now(tz=UTC),
                ok=True,
                detail=detail,
            ),
        ]
        project.save_manifest(manifest)

    @staticmethod
    def _save_usage(project: Project, llm: LlmClient) -> None:
        usage = llm.usage()
        if not usage:
            return
        report = project.load_usage() or UsageReport(updated_at=datetime.now(tz=UTC))
        report.provider = llm.provider_name
        report.models = {**report.models, **llm.models_used()}
        report.stages = {**report.stages, **usage}
        report.updated_at = datetime.now(tz=UTC)
        project.save_usage(report)
