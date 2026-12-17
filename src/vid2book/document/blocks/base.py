"""What every learning block shares: common fields, render contexts, error wording.

A learning block is a fence whose info string is ``{kind}`` and whose body is YAML (see
docs/format.md). Each kind is a Pydantic model with a validator (``problems``) and one
renderer per output format. Text fields hold inline Markdown and may cite the video
with ``{t}`` roles; fields documented as "Markdown" may hold whole paragraphs and code.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from html import escape
from types import NoneType, UnionType
from typing import Any, ClassVar, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Text to HTML (inline or block Markdown), or to portable Markdown.
Convert = Callable[[str], str]


@dataclass
class HtmlContext:
    strings: Mapping[str, str]
    inline: Convert  # inline Markdown -> HTML
    markdown: Convert  # block Markdown -> HTML
    code: Callable[[str, str], str]  # (code, language) -> highlighted <pre>
    ref: Convert  # timestamp reference text -> link
    element_id: str  # unique on the page; prefix for ids inside the block


@dataclass
class MarkdownContext:
    strings: Mapping[str, str]
    inline: Convert  # source text -> portable Markdown (references become links)
    ref: Convert
    # Collected at the end of the section, after the body (quiz answers).
    endnotes: list[str] = field(default_factory=list)


class Part(BaseModel):
    """A nested part of a block (an option, a step): strict like the blocks."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _null(cls, data: Any) -> Any:
        """YAML is read without type guessing, so ``null`` and ``~`` arrive as text; they
        mean "none" for the fields that accept None."""
        if not isinstance(data, dict):
            return data
        cleaned = dict(data)
        for name, value in data.items():
            field = cls.model_fields.get(name)
            if field is None or value not in ("null", "Null", "NULL", "~"):
                continue
            annotation = field.annotation
            if get_origin(annotation) in (Union, UnionType) and NoneType in get_args(annotation):
                cleaned[name] = None
        return cleaned


class Block(Part):
    kind: ClassVar[str]

    title: str = ""
    # `source`: the content comes from the video (cite it with `refs`).
    # `model`: the model added it; `because` names the gap, unstated prerequisite or
    # correction it answers (quality principle 9), and the reader sees it as a supplement.
    origin: Literal["source", "model"] = "source"
    because: str = ""
    refs: list[str] = Field(default_factory=list)

    def problems(self) -> list[str]:
        """Rules a schema cannot express. Empty when the block is fine."""
        if self.origin == "model" and not self.because.strip():
            return [
                "A block added by the model needs `because`: the gap, unstated "
                "prerequisite or correction it answers."
            ]
        return []

    # Whether the shared wrapper lists `refs` under the block (off when the body places
    # them itself).
    show_refs: ClassVar[bool] = True

    def variant(self) -> str:
        """A sub-type shown to styles and scripts as ``data-variant`` (may be empty)."""
        return ""

    def label_key(self) -> str:
        """The interface string that labels the block (usually its kind)."""
        return self.kind

    def body_html(self, ctx: HtmlContext) -> str:
        raise NotImplementedError

    def body_markdown(self, ctx: MarkdownContext) -> str:
        raise NotImplementedError


def attr(value: object) -> str:
    """A value for an HTML attribute: JSON for lists and dicts, escaped either way."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return escape(text, quote=True)


def shuffled(items: Sequence[str], seed: str) -> list[int]:
    """A fixed permutation of ``range(len(items))`` that differs from the identity when
    it can. The same content always gives the same order, so outputs are reproducible."""
    order = list(range(len(items)))
    rng = random.Random(hashlib.sha256(seed.encode("utf-8")).hexdigest())  # noqa: S311
    rng.shuffle(order)
    if len(order) > 1 and order == sorted(order):
        order = order[1:] + order[:1]
    return order


_MARKDOWN_SPECIAL = re.compile(r"[\\`*_\[\]<>]")


def escape_markdown(text: str) -> str:
    """Make a plain string (a video title, a caption) safe inside Markdown."""
    return _MARKDOWN_SPECIAL.sub(r"\\\g<0>", text)


def quote(markdown: str) -> str:
    """Prefix every line with ``> `` (blank lines become ``>``)."""
    return "\n".join(f"> {line}".rstrip() for line in markdown.strip().splitlines())


def unique(values: Sequence[str]) -> list[str]:
    """The values that occur more than once."""
    seen: set[str] = set()
    doubles: list[str] = []
    for value in values:
        if value in seen and value not in doubles:
            doubles.append(value)
        seen.add(value)
    return doubles
