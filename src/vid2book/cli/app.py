"""The `vid2book` command line. A thin layer: every command calls into the core library."""

from __future__ import annotations

import functools
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, cast

import typer
from rich.markup import escape
from rich.table import Table

from vid2book import __version__
from vid2book.cli.console import NOTICE, RichReporter, console, print_error
from vid2book.cli.review import CliOutlineReview
from vid2book.config import (
    OUTPUT_FORMATS,
    PROVIDERS,
    ProviderName,
    UserConfig,
    deep_merge,
    load_user_config,
    resolve_settings,
    save_user_config,
    split_csv,
)
from vid2book.config.keys import env_var_for, key_location, store_api_key
from vid2book.doctor import has_failures, run_checks
from vid2book.errors import ConfigError, StageNotAvailableError, Vid2BookError
from vid2book.llm import ROLES
from vid2book.logging_setup import configure_logging
from vid2book.pipeline import (
    STAGES,
    BuildRequest,
    Pipeline,
    implemented,
    parse_inputs,
)
from vid2book.schemas import QualityReport, SkipReason
from vid2book.serve import (
    library_books,
    library_page,
    make_server,
    project_mount,
    serve,
    site_root,
)
from vid2book.workspace import Workspace

WORKSPACE_ENV = "VID2BOOK_WORKSPACE"

app = typer.Typer(
    name="vid2book",
    help="Turn YouTube videos and playlists into multilingual, interactive technical books.",
    no_args_is_help=True,
    add_completion=False,
)


@dataclass
class AppState:
    workspace_option: Path | None = None
    verbose: bool = False


_state = AppState()


def handle_errors[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """Show expected errors as a message and a hint instead of a traceback."""

    @functools.wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return function(*args, **kwargs)
        except Vid2BookError as error:
            print_error(error)
            raise typer.Exit(code=1) from error
        except KeyboardInterrupt:
            console.print(
                "\nInterrupted. Finished videos are kept; run the command again to continue."
            )
            raise typer.Exit(code=130) from None

    return wrapper


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"vid2book {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    workspace: Annotated[
        Path | None,
        typer.Option(
            "--workspace",
            envvar=WORKSPACE_ENV,
            help="Workspace directory (default: ./workspace, or the one in the user config).",
        ),
    ] = None,
    verbose: Annotated[bool, typer.Option("--verbose", help="Print debug output.")] = False,
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version_callback, is_eager=True, help="Show the version."
        ),
    ] = False,
) -> None:
    _state.workspace_option = workspace
    _state.verbose = verbose
    configure_logging(verbose=verbose)


def _workspace(user: UserConfig) -> Workspace:
    root = _state.workspace_option or (
        Path(user.workspace) if user.workspace else Path("workspace")
    )
    return Workspace(root.expanduser().resolve())


def _enable_file_log(workspace: Workspace) -> None:
    configure_logging(
        verbose=_state.verbose, log_file=workspace.root / ".logs" / "vid2book.log.jsonl"
    )


def _show_notice_once(user: UserConfig) -> None:
    if user.notice_shown:
        return
    console.print(f"[dim]{NOTICE}[/dim]\n", highlight=False)
    user.notice_shown = True
    save_user_config(user)


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _validated_choice(value: str, choices: tuple[str, ...], label: str) -> str:
    if value not in choices:
        raise ConfigError(
            f"Unknown {label} '{value}'.", hint=f"Choose one of: {', '.join(choices)}."
        )
    return value


# --- init --------------------------------------------------------------------------


@app.command()
@handle_errors
def init(
    provider: Annotated[
        str | None, typer.Option("--provider", help=f"LLM provider: {', '.join(PROVIDERS)}.")
    ] = None,
    base_url: Annotated[
        str | None, typer.Option("--base-url", help="Endpoint of an OpenAI-compatible server.")
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            "--model", help="Model name on an OpenAI-compatible server (used for every role)."
        ),
    ] = None,
    lang: Annotated[
        str | None,
        typer.Option(
            "--lang", help="Default output languages, e.g. tr,en. Empty: the video's language."
        ),
    ] = None,
    formats: Annotated[
        str | None, typer.Option("--format", help="Default output formats, e.g. site,md.")
    ] = None,
    skip_key: Annotated[
        bool, typer.Option("--skip-key", help="Do not ask for an API key.")
    ] = False,
) -> None:
    """Choose the provider, store the API key, and set default languages and formats."""
    user = load_user_config()
    _show_notice_once(user)
    current = resolve_settings(user.settings)
    ask = _interactive()

    if provider is None and ask:
        provider = typer.prompt(
            f"LLM provider ({', '.join(PROVIDERS)})", default=current.provider.name or "anthropic"
        )
    provider = provider or current.provider.name
    if provider is None:
        raise ConfigError("No provider given.", hint="Pass --provider, e.g. --provider anthropic.")
    provider_name = cast(ProviderName, _validated_choice(provider, PROVIDERS, "provider"))

    if provider_name == "openai-compatible":
        if base_url is None and ask:
            base_url = typer.prompt(
                "Server endpoint", default=current.provider.base_url or "http://localhost:11434/v1"
            )
        base_url = base_url or current.provider.base_url
        if base_url is None:
            raise ConfigError("An OpenAI-compatible provider needs --base-url.")
        if model is None and ask:
            model = typer.prompt(
                "Model name on the server", default=current.provider.roles.get("strong", "")
            )

    if lang is None and ask:
        lang = typer.prompt(
            "Default output languages (comma-separated; empty = same as the video)",
            default=",".join(current.languages),
            show_default=bool(current.languages),
        )
    if formats is None and ask:
        formats = typer.prompt(
            f"Default output formats ({', '.join(OUTPUT_FORMATS)})",
            default=",".join(current.formats),
        )

    update: dict[str, Any] = {"provider": {"name": provider_name, "base_url": base_url}}
    if provider_name == "openai-compatible" and model:
        # A local server has no default models; one model serves every role.
        update["provider"]["roles"] = dict.fromkeys(ROLES, model.strip())
    if lang is not None:
        update["languages"] = split_csv(lang) or []
    if formats is not None:
        update["formats"] = split_csv(formats) or []
    merged = deep_merge(user.settings, update)
    resolve_settings(merged)  # validate before saving

    location = key_location(provider_name)
    if location:
        console.print(f"An API key for {provider_name} is already available in the {location}.")
    elif not skip_key and ask:
        key = typer.prompt(
            f"API key for {provider_name} (stored in the system keyring; empty to skip)",
            default="",
            hide_input=True,
            show_default=False,
        )
        if key.strip():
            store_api_key(provider_name, key.strip())
            console.print("API key stored in the system keyring.")
    if not key_location(provider_name):
        console.print(
            f"No API key stored. Set {env_var_for(provider_name)} or run `vid2book init` again "
            "before the writing stages.",
            highlight=False,
        )

    user.settings = merged
    path = save_user_config(user)
    console.print(f"Saved settings to {path}", highlight=False)
    console.print("Next: `vid2book doctor`, then `vid2book build <video or playlist URL>`.")


# --- doctor ------------------------------------------------------------------------


@app.command()
@handle_errors
def doctor() -> None:
    """Check the environment: tools, speech recognition, keys and the workspace."""
    user = load_user_config()
    checks = run_checks(resolve_settings(user.settings), _workspace(user).root)
    marks = {"ok": "[green]ok[/green]", "warn": "[yellow]warn[/yellow]", "fail": "[red]FAIL[/red]"}
    table = Table(show_header=True, header_style="bold", box=None, pad_edge=False)
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Details", overflow="fold")
    for check in checks:
        detail = escape(check.detail)
        if check.hint:
            detail += f"\n[dim]{escape(check.hint)}[/dim]"
        table.add_row(check.name, marks[check.status], detail)
    console.print(table)
    if has_failures(checks):
        console.print("\n[red]Some required checks failed.[/red]")
        raise typer.Exit(code=1)
    console.print(
        "\nReady." if all(c.status == "ok" for c in checks) else "\nUsable, with warnings."
    )


# --- build / run -------------------------------------------------------------------


def _cli_overrides(
    *,
    lang: str | None,
    formats: str | None,
    mode: str | None,
    level: str | None,
    depth: str | None,
    gaps: str | None,
    pedagogy: str | None,
    fact_check: str | None,
    quick: bool | None,
    yes: bool | None,
    cookies_from_browser: str | None,
    source_lang: str | None = None,
) -> dict[str, Any]:
    """Collect only the options the user actually passed, so lower layers show through."""
    overrides: dict[str, Any] = {}
    if lang is not None:
        overrides["languages"] = split_csv(lang) or []
    if formats is not None:
        overrides["formats"] = split_csv(formats) or []
    for key, value in (
        ("mode", mode),
        ("level", level),
        ("depth", depth),
        ("gap_filling", gaps),
        ("pedagogy", pedagogy),
        ("fact_check", fact_check),
    ):
        if value is not None:
            overrides[key] = value
    if quick:
        overrides["quick"] = True
    if yes:
        overrides["outline_pause"] = False
    if cookies_from_browser is not None:
        overrides["acquisition"] = {"cookies_from_browser": cookies_from_browser}
    if source_lang is not None:
        overrides["transcript"] = {"source_language": source_lang}
    return overrides


@app.command()
@handle_errors
def build(
    inputs: Annotated[
        list[str],
        typer.Argument(
            help="Video or playlist URLs, local folders or video files, "
            "or a text file with one input per line."
        ),
    ],
    lang: Annotated[
        str | None, typer.Option("--lang", help="Output languages, e.g. tr,en.")
    ] = None,
    formats: Annotated[
        str | None, typer.Option("--format", help="Output formats, e.g. site,pdf,md.")
    ] = None,
    name: Annotated[str | None, typer.Option("--name", help="Project name.")] = None,
    only: Annotated[
        str | None, typer.Option("--only", help="Keep only these positions, e.g. 1-5,8.")
    ] = None,
    exclude: Annotated[
        str | None, typer.Option("--exclude", help="Leave out these positions, e.g. 3.")
    ] = None,
    context: Annotated[
        str | None, typer.Option("--context", help='Topic hint, e.g. "Form handling in React 19".')
    ] = None,
    mode: Annotated[str | None, typer.Option("--mode", help="book or per-video.")] = None,
    level: Annotated[
        str | None, typer.Option("--level", help="beginner, intermediate or advanced.")
    ] = None,
    depth: Annotated[str | None, typer.Option("--depth", help="concise, standard or deep.")] = None,
    gaps: Annotated[
        str | None, typer.Option("--gap-filling", help="none, light or thorough.")
    ] = None,
    pedagogy: Annotated[
        str | None,
        typer.Option("--pedagogy", help="lean, standard or full (learning aids per section)."),
    ] = None,
    fact_check: Annotated[
        str | None, typer.Option("--fact-check", help="off, flag, verify or audit.")
    ] = None,
    quick: Annotated[bool, typer.Option("--quick", help="Faster, cheaper run.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not pause at the outline.")] = False,
    cookies_from_browser: Annotated[
        str | None,
        typer.Option("--cookies-from-browser", help="Use this browser's cookies (e.g. chrome)."),
    ] = None,
    source_lang: Annotated[
        str | None,
        typer.Option("--source-lang", help="Language spoken in local videos, e.g. en."),
    ] = None,
) -> None:
    """Build a document from videos. Finished videos are reused when you run it again."""
    user = load_user_config()
    _show_notice_once(user)
    workspace = _workspace(user)
    _enable_file_log(workspace)
    reporter = RichReporter()
    request = BuildRequest(
        inputs=parse_inputs(inputs),
        name=name,
        only=only,
        exclude=exclude,
        context=context,
        overrides=_cli_overrides(
            lang=lang,
            formats=formats,
            mode=mode,
            level=level,
            depth=depth,
            gaps=gaps,
            pedagogy=pedagogy,
            fact_check=fact_check,
            quick=quick,
            yes=yes,
            cookies_from_browser=cookies_from_browser,
            source_lang=source_lang,
        ),
    )
    pipeline = Pipeline(
        workspace,
        user_settings=user.settings,
        reporter=reporter,
        outline_review=CliOutlineReview(),
    )
    result = pipeline.build(request)

    console.print()
    console.print(f"[bold]Project:[/bold] {escape(result.project.name)}  ({result.project.root})")
    sources = ", ".join(
        f"{count} {source}" for source, count in result.transcript.by_source.items()
    )
    console.print(f"[bold]Videos:[/bold] {result.videos}    [bold]Transcripts:[/bold] {sources}")
    if result.transcript.languages:
        languages = ", ".join(result.transcript.languages)
        console.print(f"[bold]Source language:[/bold] {languages}")
    excluded = [item for item in result.skipped if item.reason is SkipReason.EXCLUDED]
    skipped = [item for item in result.skipped if item.reason is not SkipReason.EXCLUDED]
    if excluded:
        console.print(f"[bold]Left out by --only/--exclude:[/bold] {len(excluded)}")
    if skipped:
        console.print(f"[bold]Skipped:[/bold] {len(skipped)}")
        for item in skipped:
            label = item.title or item.video_id or item.input
            console.print(
                f"  - {escape(label)}: {item.reason.value} ({escape(item.message)})",
                highlight=False,
            )
    if result.transcript.without_transcript:
        console.print(
            f"[yellow]{len(result.transcript.without_transcript)} video(s) "
            "have no transcript.[/yellow]"
        )
    if result.terms.fixes:
        console.print(f"[bold]Corrected terms:[/bold] {result.terms.fixes}")
    console.print(
        f"[bold]Knowledge units:[/bold] {result.units.units}"
        + (
            f" ({result.units.unverified} with unverified evidence)"
            if result.units.unverified
            else ""
        )
    )
    console.print(
        f"[bold]Outline:[/bold] {result.outline.sections} section(s), "
        f"{result.outline.excluded} unit(s) left out"
        + (
            f", from {result.outline.topics.topics} topic(s)"
            if result.outline.topics.topics
            else ""
        )
    )
    if result.paused or result.write is None or result.export is None:
        console.print()
        console.print(
            f"[bold]The build stopped at the outline.[/bold] Review or edit "
            f"{result.project.outline_path}, then run the same command again to write the "
            "document. Add --yes to skip this pause.",
            highlight=False,
        )
        return
    if result.glossary is not None:
        console.print(f"[bold]Glossary:[/bold] {result.glossary.terms} term(s)")
    if result.gaps is not None and result.settings.gap_filling != "none":
        console.print(
            f"[bold]Gaps:[/bold] {result.gaps.found} found, {result.gaps.filled} filled "
            f"with a supplement box (gap_filling {result.settings.gap_filling})"
        )
    console.print(
        f"[bold]Sections:[/bold] {result.write.written} written, {result.write.reused} reused "
        f"({escape(result.language)})"
    )
    if result.write.with_problems:
        console.print(
            f"[yellow]{len(result.write.with_problems)} section(s) have format problems; "
            "see reports/write.json.[/yellow]"
        )
    learning = result.write.learning
    if learning is not None:
        aids = sum(sum(item.aids.values()) for item in learning.sections)
        flagged = sum(item.flags for item in learning.sections)
        confirmed = sum(item.confirmed for item in learning.sections)
        focus = sum(len(item.focus) for item in learning.sections)
        line = f"[bold]Learning aids:[/bold] {aids} added (pedagogy {learning.pedagogy})"
        line += f"; corrections: {flagged} flagged"
        if learning.fact_check in ("verify", "audit"):
            line += f", {confirmed} confirmed"
        if focus:
            line += f"; {focus} focus finding(s)"
        console.print(line + "; see reports/learning.json.", highlight=False)
    if result.quality is not None:
        _print_quality(result.quality)
    calls = sum(stage.calls for stage in result.usage.values())
    if calls:
        tokens_in = sum(stage.input_tokens for stage in result.usage.values())
        tokens_out = sum(stage.output_tokens for stage in result.usage.values())
        cached = sum(stage.cached_calls for stage in result.usage.values())
        console.print(
            f"[bold]Model calls:[/bold] {calls} ({cached} from the cache), "
            f"{tokens_in:,} input and {tokens_out:,} output tokens"
        )
    console.print()
    for name, path in result.export.outputs.items():
        console.print(f"[bold]{name}:[/bold] {path}", highlight=False)
    if "site" in result.export.outputs:
        console.print("Open the site with `vid2book serve`.")


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _print_quality(report: QualityReport) -> None:
    """The quality summary at the end of a build (spec section 5)."""
    m = report.metrics
    console.print(
        f"[bold]Validation:[/bold] {m.passed} passed, {m.fixed} fixed by a rewrite, "
        f"{m.failed} failed"
    )
    covered = None if m.units_left_out is None else 1 - m.units_left_out
    parts = [
        f"coverage {_percent(covered)} of {m.units} unit(s)",
        f"unlinked paragraphs {_percent(m.unlinked_ratio)}",
        f"focus {_percent(m.focus_ratio)}",
        f"code {m.code_ok}/{m.code_ok + m.code_errors} parse ({m.code_unchecked} unchecked)",
        f"objectives tested {m.objectives_tested}/{m.objectives}",
        f"forbidden phrases {m.forbidden_patterns}",
        "consensus n/a",
    ]
    console.print("[bold]Quality:[/bold] " + ", ".join(parts) + "; see reports/quality.json.")
    if m.failed:
        checks = ", ".join(f"{name} {count}" for name, count in m.failed_checks.items())
        console.print(
            f"[yellow]{m.failed} section(s) are published with a warning ({checks}).[/yellow]"
        )


@app.command()
@handle_errors
def run(
    stage: Annotated[str, typer.Argument(help="Stage name or number, e.g. transcript.")],
    project: Annotated[str | None, typer.Option("--project", help="Project name.")] = None,
) -> None:
    """Re-run a single stage of an existing project."""
    user = load_user_config()
    workspace = _workspace(user)
    _enable_file_log(workspace)
    pipeline = Pipeline(workspace, user_settings=user.settings, reporter=RichReporter())
    result = pipeline.run_stage(workspace.resolve_project(project), stage)
    details = ", ".join(f"{key}: {value}" for key, value in result.detail.items())
    console.print(
        f"Stage '{result.stage.name}' finished for {escape(result.project.name)}. {details}"
    )


# --- status / clean ----------------------------------------------------------------


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


@app.command()
@handle_errors
def status(
    project: Annotated[str | None, typer.Option("--project", help="Project name.")] = None,
) -> None:
    """Show a project's videos and how far the pipeline has come."""
    user = load_user_config()
    workspace = _workspace(user)
    current = workspace.resolve_project(project)
    config = current.load_config()
    console.print(f"[bold]{escape(config.title)}[/bold]  ({escape(current.name)})")
    console.print(f"{current.root}", highlight=False)
    others = [name for name in workspace.project_names() if name != current.name]
    if others:
        console.print(f"[dim]Other projects: {escape(', '.join(others))}[/dim]")

    table = Table(show_header=True, header_style="bold", box=None, pad_edge=False)
    for column in ("#", "Video", "Length", "Transcript", "Lang", "Segments", "Units", "Warnings"):
        table.add_column(column)
    for entry in current.load_index().entries:
        meta = current.load_meta(entry.video_id)
        transcript = current.load_transcript(entry.video_id)
        units = current.load_units(entry.video_id)
        table.add_row(
            str(entry.position),
            escape(entry.title[:60]),
            _duration(meta.duration),
            transcript.source.value if transcript else "[dim]pending[/dim]",
            (transcript.language or "-") if transcript else "-",
            str(len(transcript.segments)) if transcript else "-",
            str(len(units.units)) if units else "-",
            str(len(transcript.warnings)) if transcript else "-",
        )
    console.print(table)
    outline = current.load_outline()
    if outline is not None:
        written = sum(
            1
            for item in outline.sections
            if current.section_path(outline.language, item.id).is_file()
        )
        state = "approved" if outline.approved else "[yellow]waiting for review[/yellow]"
        console.print(
            f"\n[bold]Outline:[/bold] {len(outline.sections)} section(s), {written} written "
            f"({escape(outline.language)}, {outline.mode}, {state})"
        )
        glossary = current.load_glossary(outline.language)
        if glossary is not None:
            console.print(f"[bold]Glossary:[/bold] {len(glossary.entries)} term(s)")
    out_root = current.root / "out"
    if out_root.is_dir():
        outputs = sorted(f"{path.parent.name}/{path.name}" for path in out_root.glob("*/*"))
        if outputs:
            console.print(f"[bold]Output:[/bold] {', '.join(outputs)}", highlight=False)
    done = [stage.name for stage in STAGES if implemented(stage)]
    console.print(f"\n[dim]Stages available in this release: {', '.join(done)}.[/dim]")


@app.command()
@handle_errors
def clean(
    project: Annotated[str | None, typer.Option("--project", help="Project name.")] = None,
    everything: Annotated[
        bool, typer.Option("--all", help="Delete the whole project, including its output.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
) -> None:
    """Delete downloaded media and caches (or, with --all, the whole project)."""
    user = load_user_config()
    workspace = _workspace(user)
    current = workspace.resolve_project(project)
    if everything:
        if not yes and not typer.confirm(f"Delete project '{current.name}' and all its output?"):
            raise typer.Exit(code=1)
        workspace.remove(current.name)
        console.print(f"Deleted project {escape(current.name)}.")
        return
    removed = current.remove_cache_and_media()
    console.print(
        f"Removed {len(removed)} cache and media folder(s) from {escape(current.name)}. "
        "Metadata and transcripts are kept."
    )


# --- commands of later phases ------------------------------------------------------


def _later(command: str, phase: int) -> None:
    raise StageNotAvailableError(
        f"`vid2book {command}` is not implemented yet (planned for phase {phase}).",
        hint="See CHANGELOG.md for what this release covers.",
    )


@app.command()
@handle_errors
def estimate() -> None:
    """Estimate tokens and cost per stage, language and format. (Later release.)"""
    _later("estimate", 11)


@app.command()
@handle_errors
def resume() -> None:
    """Continue an interrupted build. (Later release; `build` already reuses finished videos.)"""
    _later("resume", 11)


@app.command()
@handle_errors
def regen() -> None:
    """Regenerate one section with a note. (Later release.)"""
    _later("regen", 11)


@app.command(name="add-lang")
@handle_errors
def add_lang() -> None:
    """Add an output language to an existing project. (Later release.)"""
    _later("add-lang", 9)


@app.command()
@handle_errors
def export(
    project: Annotated[str | None, typer.Option("--project", help="Project name.")] = None,
    formats: Annotated[
        str | None, typer.Option("--format", help="Output formats, e.g. site,md.")
    ] = None,
) -> None:
    """Produce the output formats again from the written sections."""
    user = load_user_config()
    workspace = _workspace(user)
    _enable_file_log(workspace)
    pipeline = Pipeline(workspace, user_settings=user.settings, reporter=RichReporter())
    overrides = {"formats": split_csv(formats) or []} if formats is not None else {}
    result = pipeline.run_stage(workspace.resolve_project(project), "export", overrides)
    for name, path in result.detail["outputs"].items():
        console.print(f"[bold]{name}:[/bold] {path}", highlight=False)


@app.command("serve")
@handle_errors
def serve_command(
    project: Annotated[str | None, typer.Option("--project", help="Project name.")] = None,
    lang: Annotated[str | None, typer.Option("--lang", help="Language to open.")] = None,
    all_projects: Annotated[
        bool, typer.Option("--all", help="Serve every book in the workspace with a library page.")
    ] = False,
    port: Annotated[int, typer.Option("--port", help="Port to listen on.")] = 8000,
    no_open: Annotated[
        bool, typer.Option("--no-open", help="Do not open a browser window.")
    ] = False,
) -> None:
    """Serve the generated site on this machine and open it in the browser."""
    user = load_user_config()
    workspace = _workspace(user)
    if all_projects:
        if project or lang:
            raise ConfigError(
                "--all serves every project; it does not take --project or --lang.",
                hint="Drop --project/--lang, or drop --all to serve one book.",
            )
        books = library_books(workspace)
        mounts = {book.project: project_mount(workspace.open(book.project)) for book in books}
        page = library_page(books)
        server = make_server(mounts, port=port, library=lambda: page)
        path = "/"
    else:
        resolved = workspace.resolve_project(project)
        _root, language = site_root(resolved, lang)
        server = make_server({"": project_mount(resolved)}, port=port)
        path = f"/{language}/index.html"
    serve(
        server,
        path,
        open_browser=not no_open,
        on_ready=lambda url: console.print(f"Serving {url}  (Ctrl+C to stop)", highlight=False),
    )


def main() -> None:
    # Rich honours NO_COLOR itself; this keeps Typer's own help output consistent with it.
    if os.environ.get("NO_COLOR"):
        os.environ.setdefault("TERM", "dumb")
    app()
