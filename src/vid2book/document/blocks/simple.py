"""Small learning blocks: objectives, summary, comparison table and named documents."""

from __future__ import annotations

from html import escape
from typing import ClassVar
from urllib.parse import urlsplit

from pydantic import Field

from vid2book.document.blocks.base import Block, HtmlContext, MarkdownContext, Part

MAX_SUMMARY_POINTS = 6


class Objectives(Block):
    """What the reader can do after the section; each one is tested by a question."""

    kind: ClassVar[str] = "objectives"
    items: list[str] = Field(min_length=1)

    def body_html(self, ctx: HtmlContext) -> str:
        items = "".join(f"<li>{ctx.inline(item)}</li>" for item in self.items)
        return f'<ul class="lb-items">{items}</ul>'

    def body_markdown(self, ctx: MarkdownContext) -> str:
        return "\n".join(f"- {ctx.inline(item)}" for item in self.items)


class Summary(Block):
    """A few lines at the end of a section; also the section's cheat-sheet entry."""

    kind: ClassVar[str] = "summary"
    points: list[str] = Field(min_length=1)

    def problems(self) -> list[str]:
        problems = super().problems()
        if len(self.points) > MAX_SUMMARY_POINTS:
            problems.append(
                f"A summary has at most {MAX_SUMMARY_POINTS} points; it has {len(self.points)}."
            )
        return problems

    def body_html(self, ctx: HtmlContext) -> str:
        items = "".join(f"<li>{ctx.inline(point)}</li>" for point in self.points)
        return f'<ul class="lb-items">{items}</ul>'

    def body_markdown(self, ctx: MarkdownContext) -> str:
        return "\n".join(f"- {ctx.inline(point)}" for point in self.points)


class Compare(Block):
    """A comparison table. The first column names what is compared in each row."""

    kind: ClassVar[str] = "compare"
    columns: list[str] = Field(min_length=2)
    rows: list[list[str]] = Field(min_length=1)

    def problems(self) -> list[str]:
        problems = super().problems()
        width = len(self.columns)
        for number, row in enumerate(self.rows, start=1):
            if len(row) != width:
                problems.append(f"Row {number} has {len(row)} cells; the table has {width}.")
        return problems

    def body_html(self, ctx: HtmlContext) -> str:
        head = "".join(f'<th scope="col">{ctx.inline(cell)}</th>' for cell in self.columns)
        rows = []
        for row in self.rows:
            first, *rest = row
            cells = "".join(f"<td>{ctx.inline(cell)}</td>" for cell in rest)
            rows.append(f'<tr><th scope="row">{ctx.inline(first)}</th>{cells}</tr>')
        return (
            '<div class="table-wrap"><table class="lb-table">'
            f"<thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
        )

    def body_markdown(self, ctx: MarkdownContext) -> str:
        def line(cells: list[str]) -> str:
            return "| " + " | ".join(ctx.inline(cell).replace("|", "\\|") for cell in cells) + " |"

        lines = [line(self.columns), "|" + "---|" * len(self.columns)]
        lines += [line(row) for row in self.rows]
        return "\n".join(lines)


class NamedDoc(Part):
    name: str = Field(min_length=1)
    # An http(s) link the model gives for it; never opened, so shown as not verified.
    url: str = ""
    note: str = ""


def is_web_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


class Docs(Block):
    """Documentation the speaker names (spec section 3). Outputs list it on the
    references page, not where the block stands, and mark the links as not verified."""

    kind: ClassVar[str] = "docs"
    items: list[NamedDoc] = Field(min_length=1)

    def problems(self) -> list[str]:
        problems = super().problems()
        if not self.refs:
            problems.append("A `docs` block cites where the speaker names the documents (`refs`).")
        for number, item in enumerate(self.items, start=1):
            if item.url and not is_web_url(item.url):
                problems.append(f"Item {number}: `url` must be an http(s) link or empty.")
        return problems

    def body_html(self, ctx: HtmlContext) -> str:
        unverified = escape(ctx.strings.get("not_verified", "Not verified"))
        items = []
        for item in self.items:
            name = ctx.inline(item.name)
            if item.url:
                link = escape(item.url, quote=True)
                name = (
                    f'{name} <a href="{link}" rel="noopener nofollow noreferrer">'
                    f'{escape(item.url)}</a> <span class="lb-meta">({unverified})</span>'
                )
            note = f" — {ctx.inline(item.note)}" if item.note else ""
            items.append(f"<li>{name}{note}</li>")
        return f'<ul class="lb-items">{"".join(items)}</ul>'

    def body_markdown(self, ctx: MarkdownContext) -> str:
        unverified = ctx.strings.get("not_verified", "Not verified")
        lines = []
        for item in self.items:
            line = f"- {ctx.inline(item.name)}"
            if item.url:
                line += f" <{item.url}> ({unverified})"
            if item.note:
                line += f" — {ctx.inline(item.note)}"
            lines.append(line)
        return "\n".join(lines)
