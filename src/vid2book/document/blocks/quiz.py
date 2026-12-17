"""The quiz block: questions with feedback.

Question types: ``mcq`` (multiple choice, an explanation per option), ``code`` (read a
code snippet, then choose), ``ordering``, ``matching``, ``cloze`` (fill the gaps
marked ``[[answer]]`` or ``[[answer|alternative]]``) and ``open`` (answer in your own
words, then compare with the model answer).

The site makes the questions interactive from the markup below; without scripts every
answer is still reachable behind a ``<details>`` element. The Markdown output lists the
answers after the section body.
"""

from __future__ import annotations

import re
from html import escape
from typing import Annotated, ClassVar, Literal

from pydantic import Field

from vid2book.document.blocks.base import (
    Block,
    HtmlContext,
    MarkdownContext,
    Part,
    attr,
    shuffled,
    unique,
)

_GAP = re.compile(r"\[\[([^\[\]]+)\]\]")


class Option(Part):
    text: str = Field(min_length=1)
    correct: bool = False
    why: str = Field(min_length=1)


class _Question(Part):
    prompt: str = Field(min_length=1)
    explanation: str = ""
    refs: list[str] = Field(default_factory=list)
    # 1-based number of the objective (in the section's objectives block) it tests.
    objective: int | None = Field(default=None, ge=1)

    def problems(self) -> list[str]:
        return []

    def body_html(self, ctx: HtmlContext) -> tuple[str, str]:
        """(question body, answer shown behind the "show answer" control)."""
        raise NotImplementedError

    def body_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        """(question body, answer for the end of the section)."""
        raise NotImplementedError


class _Choice(_Question):
    options: list[Option] = Field(min_length=2)

    def problems(self) -> list[str]:
        if not any(option.correct for option in self.options):
            return ["No option is marked `correct: true`."]
        return []

    def _options_html(self, ctx: HtmlContext) -> str:
        multi = sum(option.correct for option in self.options) > 1
        items = "".join(
            f'<li class="q-option" data-correct="{str(option.correct).lower()}">'
            f'<div class="q-text">{ctx.inline(option.text)}</div>'
            f'<div class="q-why">{ctx.inline(option.why)}</div></li>'
            for option in self.options
        )
        return f'<ul class="q-options" data-multi="{str(multi).lower()}">{items}</ul>'

    def _answer_html(self, ctx: HtmlContext) -> str:
        right = "".join(
            f"<li>{ctx.inline(option.text)}: {ctx.inline(option.why)}</li>"
            for option in self.options
            if option.correct
        )
        return f"<ul>{right}</ul>"

    def _options_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        letters = "abcdefghijklmnopqrstuvwxyz"
        lines = [f"   - {letters[i]}) {ctx.inline(o.text)}" for i, o in enumerate(self.options)]
        answer = "; ".join(
            f"{letters[i]}) {ctx.inline(o.text)}: {ctx.inline(o.why)}"
            for i, o in enumerate(self.options)
            if o.correct
        )
        return "\n".join(lines), answer


class Mcq(_Choice):
    type: Literal["mcq"]

    def body_html(self, ctx: HtmlContext) -> tuple[str, str]:
        return self._options_html(ctx), self._answer_html(ctx)

    def body_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        return self._options_markdown(ctx)


class CodeReading(_Choice):
    type: Literal["code"]
    code: str = Field(min_length=1)
    language: str = ""

    def body_html(self, ctx: HtmlContext) -> tuple[str, str]:
        return ctx.code(self.code, self.language) + self._options_html(ctx), self._answer_html(ctx)

    def body_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        options, answer = self._options_markdown(ctx)
        fence = "````" if "```" in self.code else "```"
        code = f"{fence}{self.language}\n{self.code.rstrip()}\n{fence}"
        return f"{code}\n\n{options}", answer


class Ordering(_Question):
    type: Literal["ordering"]
    # In the correct order; the reader sees them shuffled.
    items: list[str] = Field(min_length=2)

    def problems(self) -> list[str]:
        return [f"Item `{item}` appears twice." for item in unique(self.items)]

    def body_html(self, ctx: HtmlContext) -> tuple[str, str]:
        order = shuffled(self.items, self.prompt + "".join(self.items))
        items = "".join(
            f'<li class="q-item" data-position="{index}">{ctx.inline(self.items[index])}</li>'
            for index in order
        )
        answer = "".join(f"<li>{ctx.inline(item)}</li>" for item in self.items)
        return f'<ol class="q-items">{items}</ol>', f"<ol>{answer}</ol>"

    def body_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        order = shuffled(self.items, self.prompt + "".join(self.items))
        lines = [f"   - {ctx.inline(self.items[index])}" for index in order]
        return "\n".join(lines), " → ".join(ctx.inline(item) for item in self.items)


class Pair(Part):
    left: str = Field(min_length=1)
    right: str = Field(min_length=1)


class Matching(_Question):
    type: Literal["matching"]
    pairs: list[Pair] = Field(min_length=2)

    def problems(self) -> list[str]:
        doubles = unique([pair.left for pair in self.pairs]) + unique(
            [pair.right for pair in self.pairs]
        )
        return [f"`{text}` appears twice." for text in doubles]

    def _order(self) -> list[int]:
        return shuffled([pair.right for pair in self.pairs], self.prompt + "match")

    def body_html(self, ctx: HtmlContext) -> tuple[str, str]:
        left = "".join(
            f'<li data-key="{index}">{ctx.inline(pair.left)}</li>'
            for index, pair in enumerate(self.pairs)
        )
        right = "".join(
            f'<li data-key="{index}">{ctx.inline(self.pairs[index].right)}</li>'
            for index in self._order()
        )
        answer = "".join(
            f"<li>{ctx.inline(pair.left)} → {ctx.inline(pair.right)}</li>" for pair in self.pairs
        )
        return (
            f'<div class="q-match"><ul class="q-left">{left}</ul>'
            f'<ul class="q-right">{right}</ul></div>',
            f"<ul>{answer}</ul>",
        )

    def body_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        lines = [f"   - {ctx.inline(pair.left)}" for pair in self.pairs]
        lines.append("")
        lines += [f"   - {ctx.inline(self.pairs[index].right)}" for index in self._order()]
        answer = "; ".join(f"{ctx.inline(p.left)} → {ctx.inline(p.right)}" for p in self.pairs)
        return "\n".join(lines), answer


class Cloze(_Question):
    type: Literal["cloze"]
    # Text with gaps: `[[answer]]` or `[[answer|accepted alternative]]`.
    text: str = Field(min_length=1)

    def gaps(self) -> list[list[str]]:
        return [
            [part.strip() for part in match[1].split("|") if part.strip()]
            for match in _GAP.finditer(self.text)
        ]

    def problems(self) -> list[str]:
        gaps = self.gaps()
        if not gaps:
            return ["The text has no gap; mark each with `[[answer]]`."]
        if any(not answers for answers in gaps):
            return ["A gap has no answer."]
        return []

    def body_html(self, ctx: HtmlContext) -> tuple[str, str]:
        parts = _GAP.split(self.text)
        out = []
        number = 0
        for index, part in enumerate(parts):
            if index % 2 == 0:
                out.append(ctx.inline(part) if part.strip() else escape(part))
                continue
            number += 1
            answers = [item.strip() for item in part.split("|") if item.strip()]
            label = ctx.strings.get("gap", "Gap {n}").format(n=number)
            out.append(
                f'<span class="q-gap" data-answers="{attr(answers)}" '
                f'data-size="{max(len(a) for a in answers)}" aria-label="{attr(label)}">'
                "_____</span>"
            )
        answer = ", ".join(ctx.inline(answers[0]) for answers in self.gaps())
        return f'<p class="q-cloze">{"".join(out)}</p>', f"<p>{answer}</p>"

    def body_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        blank = _GAP.sub("\\_\\_\\_\\_\\_", self.text)
        answer = ", ".join(ctx.inline(answers[0]) for answers in self.gaps())
        return f"   {ctx.inline(blank)}", answer


class OpenQuestion(_Question):
    """A self-check question: the reader answers in their own words, then compares."""

    type: Literal["open"]
    answer: str = Field(min_length=1)  # Markdown: the model answer

    def body_html(self, ctx: HtmlContext) -> tuple[str, str]:
        return "", f'<div class="q-model-answer">{ctx.markdown(self.answer)}</div>'

    def body_markdown(self, ctx: MarkdownContext) -> tuple[str, str]:
        return "", ctx.inline(self.answer.strip())


Question = Annotated[
    Mcq | CodeReading | Ordering | Matching | Cloze | OpenQuestion, Field(discriminator="type")
]


class Quiz(Block):
    kind: ClassVar[str] = "quiz"
    questions: list[Question] = Field(min_length=1)
    # A "do I know this already?" check at the start of the section; it does not count
    # towards the objectives' coverage.
    pretest: bool = False

    def variant(self) -> str:
        return "pretest" if self.pretest else ""

    def label_key(self) -> str:
        return "pretest" if self.pretest else self.kind

    def problems(self) -> list[str]:
        problems = super().problems()
        for number, question in enumerate(self.questions, start=1):
            problems += [f"Question {number}: {issue}" for issue in question.problems()]
        return problems

    def body_html(self, ctx: HtmlContext) -> str:
        show = escape(ctx.strings.get("show_answer", "Show answer"))
        items = []
        for number, question in enumerate(self.questions, start=1):
            body, answer = question.body_html(ctx)
            if question.explanation:
                answer += f'<p class="q-explanation">{ctx.inline(question.explanation)}</p>'
            if question.refs:
                answer += '<p class="lb-refs">' + " ".join(map(ctx.ref, question.refs)) + "</p>"
            items.append(
                f'<li class="q" data-type="{question.type}" id="{ctx.element_id}-q{number}">'
                f'<div class="q-prompt">{ctx.inline(question.prompt)}</div>{body}'
                f'<details class="q-answer"><summary>{show}</summary>{answer}</details></li>'
            )
        return f'<ol class="lb-questions">{"".join(items)}</ol>'

    def body_markdown(self, ctx: MarkdownContext) -> str:
        lines = []
        for question in self.questions:
            number = len(ctx.endnotes) + 1
            body, answer = question.body_markdown(ctx)
            lines += [f"{number}. {ctx.inline(question.prompt)}", ""]
            if body:
                lines += [body, ""]
            # Continuation lines (a multi-line answer) stay inside the list item.
            note = f"{number}. " + answer.replace("\n", "\n   ")
            if question.explanation:
                note += f" {ctx.inline(question.explanation)}"
            if question.refs:
                note += " " + " ".join(map(ctx.ref, question.refs))
            ctx.endnotes.append("\n".join(line.rstrip() for line in note.splitlines()))
        return "\n".join(lines).rstrip()
