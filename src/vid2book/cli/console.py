"""Terminal output for the CLI: the Rich reporter and shared print helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn

from vid2book.errors import Vid2BookError
from vid2book.pipeline.reporting import Advance
from vid2book.pipeline.reporting import log as report_log

console = Console()
error_console = Console(stderr=True)

NOTICE = (
    "Documents produced by vid2book are for personal use. Before publishing a document or "
    "screenshots derived from someone else's videos, check the content owner's permission "
    "and the applicable terms of use; that is your responsibility. Every output credits "
    "its source videos.\n"
    "Privacy: vid2book has no telemetry. Transcripts and frames are sent only to the LLM "
    "provider you choose."
)


def print_error(error: Vid2BookError) -> None:
    error_console.print(f"[bold red]Error:[/bold red] {error.message}", highlight=False)
    if error.hint:
        error_console.print(f"[yellow]Hint:[/yellow] {error.hint}", highlight=False)


class RichReporter:
    """Shows stages, messages and progress bars; mirrors everything into the log."""

    def __init__(self, output: Console | None = None) -> None:
        self._console = output or console
        self.warnings: list[str] = []

    def stage(self, name: str, title: str) -> None:
        report_log.info("stage %s: %s", name, title)
        self._console.print(f"[bold cyan]{title}[/bold cyan]", highlight=False)

    def info(self, message: str) -> None:
        report_log.info(message)
        self._console.print(f"  {message}", highlight=False, markup=False)

    def warning(self, message: str) -> None:
        report_log.warning(message)
        self.warnings.append(message)
        self._console.print(f"  [yellow]![/yellow] {escape(message)}", highlight=False)

    @contextmanager
    def progress(self, label: str, total: int) -> Iterator[Advance]:
        with Progress(
            TextColumn("  {task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=self._console,
            transient=True,
        ) as progress:
            task = progress.add_task(label, total=total)

            def advance(description: str) -> None:
                report_log.info("%s: %s", label, description)
                progress.update(task, advance=1, description=f"{label}: {description[:50]}")

            yield advance
