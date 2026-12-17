"""Blocks the reader works through: exercise, step-through and correction."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
from typing import ClassVar, Literal

from pydantic import Field

from vid2book.document.blocks.base import Block, HtmlContext, MarkdownContext, Part, attr
from vid2book.document.blocks.diagram import DiagramSpec, figure_html, mermaid_markdown


class Exercise(Block):
    """A task with hints and a solution. ``task`` and ``solution`` are Markdown."""

    kind: ClassVar[str] = "exercise"
    level: Literal["easy", "medium", "hard"] = "medium"
    task: str = Field(min_length=1)
    hints: list[str] = Field(default_factory=list)
    solution: str = Field(min_length=1)

    def variant(self) -> str:
        return self.level

    def body_html(self, ctx: HtmlContext) -> str:
        level = escape(ctx.strings.get(f"level_{self.level}", self.level))
        out = [
            f'<p class="lb-level">{level}</p>',
            f'<div class="lb-task">{ctx.markdown(self.task)}</div>',
        ]
        for number, hint in enumerate(self.hints, start=1):
            label = escape(ctx.strings.get("hint", "Hint {n}").format(n=number))
            out.append(
                f'<details class="lb-hint"><summary>{label}</summary>{ctx.inline(hint)}</details>'
            )
        label = escape(ctx.strings.get("solution", "Solution"))
        out.append(
            f'<details class="lb-solution"><summary>{label}</summary>'
            f"{ctx.markdown(self.solution)}</details>"
        )
        return "".join(out)

    def body_markdown(self, ctx: MarkdownContext) -> str:
        level = ctx.strings.get(f"level_{self.level}", self.level)
        lines = [f"*{level}*", "", ctx.inline(self.task.strip())]
        for number, hint in enumerate(self.hints, start=1):
            label = ctx.strings.get("hint", "Hint {n}").format(n=number)
            lines += ["", f"- {label}: {ctx.inline(hint)}"]
        heading = ctx.strings.get("solution", "Solution")
        if self.title:
            heading = f"{heading}: {ctx.inline(self.title)}"
        ctx.endnotes.append(f"**{heading}**\n\n{ctx.inline(self.solution.strip())}")
        return "\n".join(lines)


class Step(Part):
    title: str = Field(min_length=1)
    body: str = ""  # Markdown
    code: str = ""
    language: str = ""
    # Ids of diagram nodes to highlight during this step.
    focus: list[str] = Field(default_factory=list)
    refs: list[str] = Field(default_factory=list)


class Stepper(Block):
    """A process shown one step at a time, optionally over a diagram."""

    kind: ClassVar[str] = "stepper"
    steps: list[Step] = Field(min_length=2)
    diagram: DiagramSpec | None = None

    def problems(self) -> list[str]:
        problems = super().problems()
        known = {node.id for node in self.diagram.nodes} if self.diagram else set()
        if self.diagram is not None:
            problems += [f"Diagram: {issue}" for issue in self.diagram.spec_problems()]
        for number, step in enumerate(self.steps, start=1):
            if step.focus and self.diagram is None:
                problems.append(f"Step {number} has `focus` but the block has no `diagram`.")
            for node in step.focus:
                if self.diagram is not None and node not in known:
                    problems.append(f"Step {number}: `{node}` is not a diagram node.")
        return problems

    def body_html(self, ctx: HtmlContext) -> str:
        figure = figure_html(self.diagram, ctx) if self.diagram else ""
        total = len(self.steps)
        items = []
        for number, step in enumerate(self.steps, start=1):
            counter = escape(
                ctx.strings.get("step_of", "Step {n} of {total}").format(n=number, total=total)
            )
            parts = [
                f'<p class="lb-step-title"><span class="lb-step-n">{counter}</span> '
                f"{ctx.inline(step.title)}</p>"
            ]
            if step.body:
                parts.append(ctx.markdown(step.body))
            if step.code:
                parts.append(ctx.code(step.code, step.language))
            if step.refs:
                parts.append('<p class="lb-refs">' + " ".join(map(ctx.ref, step.refs)) + "</p>")
            items.append(
                f'<li class="lb-step" id="{ctx.element_id}-s{number}" '
                f'data-focus="{attr(" ".join(step.focus))}">{"".join(parts)}</li>'
            )
        return f'<div class="lb-stepper">{figure}<ol class="lb-steps">{"".join(items)}</ol></div>'

    def body_markdown(self, ctx: MarkdownContext) -> str:
        lines = [mermaid_markdown(self.diagram, ctx), ""] if self.diagram else []
        for number, step in enumerate(self.steps, start=1):
            lines.append(f"{number}. **{ctx.inline(step.title)}**")
            body = []
            if step.body:
                body.append(ctx.inline(step.body.strip()))
            if step.code:
                fence = "````" if "```" in step.code else "```"
                body.append(f"{fence}{step.language}\n{step.code.rstrip()}\n{fence}")
            if step.refs:
                body.append(" ".join(map(ctx.ref, step.refs)))
            for chunk in body:
                lines += [""] + ["   " + line if line else "" for line in chunk.splitlines()]
            lines.append("")
        return "\n".join(lines).rstrip()


class Correction(Block):
    """Something the source gets wrong or that is out of date (quality principle 8)."""

    kind: ClassVar[str] = "correction"
    show_refs: ClassVar[bool] = False
    origin: Literal["model"] = "model"
    type: Literal["error", "outdated", "caution", "conflict"]
    claim: str = Field(min_length=1)  # what the video says
    correct: str = Field(min_length=1)  # Markdown: the correct or current version
    explanation: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    # False: the independent check could not confirm it; shown as "not verified".
    verified: bool = True
    # The date or version the correction is current for (e.g. the model's knowledge date).
    as_of: str = ""

    def variant(self) -> str:
        return self.type

    def problems(self) -> list[str]:
        # The correction itself is the reason it was added; `because` is not needed.
        needed = 2 if self.type == "conflict" else 1
        if len(self.refs) < needed:
            return [f"A `{self.type}` correction cites at least {needed} timestamp reference(s)."]
        return []

    def _meta(self, strings: Mapping[str, str]) -> list[str]:
        get = strings.get
        level = get(f"confidence_{self.confidence}", self.confidence)
        meta = [get("confidence", "Confidence: {level}").format(level=level)]
        if not self.verified:
            meta.append(get("not_verified", "Not verified"))
        if self.as_of:
            meta.append(get("as_of", "As of {date}").format(date=self.as_of))
        return meta

    def body_html(self, ctx: HtmlContext) -> str:
        def label(key: str, default: str) -> str:
            return escape(ctx.strings.get(key, default))

        refs = " ".join(map(ctx.ref, self.refs))
        rows = [
            f"<dt>{label('correction_claim', 'The video says')}</dt>"
            f"<dd>{ctx.inline(self.claim)} {refs}</dd>",
            f"<dt>{label('correction_correct', 'Correct')}</dt>"
            f"<dd>{ctx.markdown(self.correct)}</dd>",
        ]
        if self.explanation:
            rows.append(
                f"<dt>{label('correction_why', 'Why')}</dt><dd>{ctx.inline(self.explanation)}</dd>"
            )
        kind = label(f"correction_{self.type}", self.type)
        meta = " · ".join(escape(item) for item in self._meta(ctx.strings))
        return (
            f'<p class="lb-variant">{kind}</p><dl class="lb-correction-body">{"".join(rows)}</dl>'
            f'<p class="lb-meta">{meta}</p>'
        )

    def body_markdown(self, ctx: MarkdownContext) -> str:
        get = ctx.strings.get
        refs = " ".join(map(ctx.ref, self.refs))
        lines = [
            f"*{get(f'correction_{self.type}', self.type)}*",
            "",
            f"**{get('correction_claim', 'The video says')}:** {ctx.inline(self.claim)} {refs}",
            "",
            f"**{get('correction_correct', 'Correct')}:**",
            "",
            ctx.inline(self.correct.strip()),
        ]
        if self.explanation:
            lines += ["", f"**{get('correction_why', 'Why')}:** {ctx.inline(self.explanation)}"]
        lines += ["", " · ".join(self._meta(ctx.strings))]
        return "\n".join(lines)
