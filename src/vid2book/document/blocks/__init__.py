"""Learning blocks: one schema, validator and renderer set per kind (DECISIONS.md, D41).

To add a kind: write a ``Block`` subclass, add it to ``REGISTRY`` and its name to
``format.LEARNING_KINDS``, and give it interface strings in ``i18n``. Nothing in the
pipeline changes.
"""

from __future__ import annotations

from html import escape

import yaml
from pydantic import ValidationError

from vid2book.document.blocks.base import Block, HtmlContext, MarkdownContext, attr, quote
from vid2book.document.blocks.diagram import Diagram, DiagramSpec
from vid2book.document.blocks.mindmap import MapNode, MindMap
from vid2book.document.blocks.practice import Correction, Exercise, Stepper
from vid2book.document.blocks.quiz import Quiz
from vid2book.document.blocks.simple import Compare, Docs, NamedDoc, Objectives, Summary
from vid2book.document.format import LEARNING_KINDS

REGISTRY: dict[str, type[Block]] = {
    kind.kind: kind
    for kind in (
        Objectives,
        Summary,
        Quiz,
        Exercise,
        Compare,
        Diagram,
        Stepper,
        Correction,
        MindMap,
        Docs,
    )
}
assert tuple(REGISTRY) == LEARNING_KINDS, "format.LEARNING_KINDS and REGISTRY differ"

_MAX_ERRORS = 5


def _validation_messages(error: ValidationError) -> list[str]:
    messages = []
    for item in error.errors()[:_MAX_ERRORS]:
        where = ".".join(str(part) for part in item["loc"]) or "block"
        messages.append(f"`{where}`: {item['msg']}")
    if error.error_count() > _MAX_ERRORS:
        messages.append(f"... and {error.error_count() - _MAX_ERRORS} more.")
    return messages


def parse_block(kind: str, text: str) -> tuple[Block | None, list[str]]:
    """Parse and check one block. Returns the block (None when it cannot be built) and
    its problems; a block with problems is not published as it is."""
    model = REGISTRY.get(kind)
    if model is None:
        return None, [f"Unknown block kind `{kind}`."]
    try:
        # Anchors and aliases are refused: expanding nested aliases can exhaust memory.
        if any(
            isinstance(token, yaml.AliasToken) for token in yaml.scan(text, Loader=yaml.BaseLoader)
        ):
            return None, ["YAML anchors and aliases (`&name`, `*name`) are not allowed."]
        # BaseLoader keeps every scalar a string ("no", "1.10" and dates stay text);
        # the schema converts the few booleans and numbers.
        data = yaml.load(text, Loader=yaml.BaseLoader)  # noqa: S506 - BaseLoader is safe
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        return None, [f"The YAML body cannot be read{where}."]
    if not isinstance(data, dict):
        return None, ["The body must be a YAML mapping (`key: value` lines)."]
    try:
        block = model.model_validate(data)
    except ValidationError as error:
        return None, _validation_messages(error)
    return block, block.problems()


def block_html(block: Block, ctx: HtmlContext) -> str:
    """A block in the shared wrapper the site's styles and scripts build on."""
    strings = ctx.strings
    head = f'<span class="lb-label">{escape(strings.get(block.label_key(), block.kind))}</span>'
    if block.title:
        head += f'<span class="lb-title">{ctx.inline(block.title)}</span>'
    if block.origin == "model" and block.kind != "correction":
        head += f'<span class="lb-origin">{escape(strings.get("supplement", "supplement"))}</span>'
    refs = ""
    if block.show_refs and block.refs:
        refs = '<p class="lb-refs">' + " ".join(map(ctx.ref, block.refs)) + "</p>"
    variant = f' data-variant="{attr(block.variant())}"' if block.variant() else ""
    return (
        f'<section class="lb lb-{block.kind}" id="{attr(ctx.element_id)}" '
        f'data-kind="{block.kind}" data-origin="{block.origin}"{variant}>'
        f'<p class="lb-head">{head}</p>{block.body_html(ctx)}{refs}</section>\n'
    )


def invalid_html(kind: str, text: str, problems: list[str], ctx: HtmlContext) -> str:
    """A block that failed its checks: a visible warning and the raw text."""
    items = "".join(f"<li>{escape(problem)}</li>" for problem in problems)
    label = escape(ctx.strings.get("invalid_block", "This block could not be shown"))
    return (
        f'<aside class="lb lb-invalid" data-kind="{attr(kind)}"><p class="lb-head">'
        f'<span class="lb-label">{label}</span></p><ul>{items}</ul>'
        f"{ctx.code(text, 'yaml')}</aside>\n"
    )


def block_markdown(block: Block, ctx: MarkdownContext) -> str:
    """A block as a block quote headed by its label (CommonMark/GFM only)."""
    label = ctx.strings.get(block.label_key(), block.kind)
    if block.title:
        label = f"{label}: {ctx.inline(block.title)}"
    if block.origin == "model" and block.kind != "correction":
        label = f"{label} ({ctx.strings.get('supplement', 'supplement')})"
    body = block.body_markdown(ctx)
    if block.show_refs and block.refs:
        body += "\n\n" + " ".join(map(ctx.ref, block.refs))
    return quote(f"**{label}**\n\n{body}")


__all__ = [
    "REGISTRY",
    "Block",
    "Compare",
    "Correction",
    "Diagram",
    "DiagramSpec",
    "Docs",
    "Exercise",
    "HtmlContext",
    "MapNode",
    "MarkdownContext",
    "MindMap",
    "NamedDoc",
    "Objectives",
    "Quiz",
    "Stepper",
    "Summary",
    "block_html",
    "block_markdown",
    "invalid_html",
    "parse_block",
]
