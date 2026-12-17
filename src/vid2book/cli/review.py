"""The outline pause in the terminal: show the outline, let the user edit it, go on."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import click
import typer
from rich.markup import escape
from rich.tree import Tree

from vid2book.cli.console import console
from vid2book.pipeline.outline import review_outline
from vid2book.schemas import Outline
from vid2book.workspace import Project


def _open_editor(path: Path) -> None:
    click.edit(filename=str(path))


def outline_tree(outline: Outline) -> Tree:
    tree = Tree(f"[bold]{escape(outline.title)}[/bold]  [dim]({outline.mode})[/dim]")
    titles = {section.id: section.title for section in outline.sections}
    for number, section in enumerate(outline.sections, start=1):
        label = (
            f"{number}. [bold]{escape(section.title)}[/bold]  "
            f"[dim]{escape(section.id)}, {len(section.unit_ids())} unit(s)[/dim]"
        )
        branch = tree.add(label)
        if section.prerequisites:
            needs = "; ".join(escape(titles.get(item, item)) for item in section.prerequisites)
            branch.add(f"[dim]needs: {needs}[/dim]")
        for sub in section.subsections:
            branch.add(f"{escape(sub.title)}  [dim]{len(sub.units)} unit(s)[/dim]")
    return tree


class CliOutlineReview:
    """``OutlineReview`` for the terminal. Without an interactive terminal it stops the
    build so a script never waits for input."""

    def __init__(
        self,
        *,
        interactive: Callable[[], bool] = lambda: sys.stdin.isatty(),
        editor: Callable[[Path], None] = _open_editor,
    ) -> None:
        self._interactive = interactive
        self._editor = editor

    def __call__(self, project: Project, outline: Outline) -> bool:
        path = project.outline_path
        console.print()
        console.print(outline_tree(outline))
        console.print(
            f"[dim]{len(outline.excluded)} unit(s) left out; the reasons are in {path}.[/dim]"
        )
        if not self._interactive():
            return False
        while True:
            _outline, problems, unaccounted = review_outline(project)
            for problem in problems:
                console.print(f"[red]Problem:[/red] {escape(problem)}")
            if unaccounted:
                console.print(
                    f"[yellow]{len(unaccounted)} unit(s) are neither in a section nor "
                    "excluded; they will not reach the document.[/yellow]"
                )
            choice = (
                typer.prompt(
                    "Continue with this outline, edit it, or stop here? [c/e/s]",
                    default="c",
                )
                .strip()
                .lower()[:1]
            )
            if choice == "c":
                if problems:
                    console.print("Fix the problems first (e), or stop (s).")
                    continue
                return True
            if choice == "s":
                return False
            if choice == "e":
                self._editor(path)
                edited, _problems, _unaccounted = review_outline(project)
                if edited is not None:
                    console.print(outline_tree(edited))
