"""The intermediate section format: Markdown plus a few blocks. See docs/format.md.

This module is the single definition of the syntax. The writing stage checks its
output with it, and every exporter reads sections through it.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

import yaml

FORMAT_VERSION = 2

# Prose blocks (`:::kind`). Not every kind is produced yet; see docs/format.md.
BLOCK_KINDS: tuple[str, ...] = ("prerequisites", "pitfall", "deep-dive", "supplement", "questions")
# Prose blocks the writing stage may use in this release.
WRITER_BLOCKS = frozenset({"prerequisites", "pitfall", "deep-dive"})
# Learning blocks: a fence whose info string is `{kind}` and whose body is YAML. Each
# kind has a schema and renderers in `document.blocks`.
LEARNING_KINDS: tuple[str, ...] = (
    "objectives",
    "summary",
    "quiz",
    "exercise",
    "compare",
    "diagram",
    "stepper",
    "correction",
    "mindmap",
    "docs",
)
# Learning blocks the writing stage may use (phase 5: the piggyback aids, spec section 3).
WRITER_LEARNING: frozenset[str] = frozenset(
    {"objectives", "summary", "quiz", "mindmap", "correction", "docs"}
)

TIMESTAMP_ROLE = "t"
_ROLE = re.compile(r"\{t\}`([^`\n]*)`")
_REF = re.compile(r"^(?P<video>[a-z][a-z0-9]*:[^\s:/\\@`]+)@(?P<seconds>\d+(?:\.\d+)?)$")
# A screenshot: ``![description](frame:<video id>@<seconds>)``. Other images are refused.
FRAME_PREFIX = "frame:"
_IMAGE = re.compile(r"!\[([^\]\n]*)\]\(([^)\s]*)\)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CONTAINER = re.compile(r"^ {0,3}:{3,}\s*([A-Za-z][\w-]*)?\s*(.*?)\s*$")
_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_LEARNING = re.compile(r"^\{([a-z][a-z0-9-]*)\}$")


@dataclass(frozen=True)
class TimestampRef:
    """A moment in a source video: ``<video id>@<seconds>``."""

    video_id: str
    seconds: float

    def __str__(self) -> str:
        return make_ref(self.video_id, self.seconds)


def make_ref(video_id: str, seconds: float) -> str:
    return f"{video_id}@{int(seconds)}"


def parse_ref(text: str) -> TimestampRef | None:
    match = _REF.match(text.strip())
    if match is None:
        return None
    return TimestampRef(match["video"], float(match["seconds"]))


def frame_target(src: str) -> TimestampRef | None:
    """The moment a screenshot shows, or None when ``src`` is not a frame address."""
    return parse_ref(src[len(FRAME_PREFIX) :]) if src.startswith(FRAME_PREFIX) else None


def has_frame(text: str) -> bool:
    """Whether ``text`` shows a screenshot (which cites the moment it shows)."""
    return any(frame_target(match[2]) is not None for match in _IMAGE.finditer(text))


def frame_key(ref: TimestampRef) -> str:
    """Screenshots are taken at whole seconds."""
    return f"{ref.video_id}@{int(ref.seconds)}"


def replace_images(line: str, render: Any) -> str:
    """Replace every image in a prose line with ``render(alt, src)``."""
    return _IMAGE.sub(lambda match: str(render(match[1], match[2])), line)


def clock(seconds: float) -> str:
    """Seconds as a reader sees them: 125 -> '2:05', 3725 -> '1:02:05'."""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def iter_lines(body: str) -> Iterator[tuple[str, bool]]:
    """Yield ``(line, is_code)``; fence lines and the lines inside them are code."""
    fence: str | None = None
    for line in body.splitlines():
        match = _FENCE.match(line)
        if fence is None:
            if match is not None:
                fence = match[1]
                yield line, True
            else:
                yield line, False
            continue
        yield line, True
        closes = match is not None and match[1][0] == fence[0] and len(match[1]) >= len(fence)
        if closes and match is not None and not match[2].strip():
            fence = None


def learning_kind(info: str) -> str | None:
    """The kind named by a fence info string such as ``{quiz}``, or None for code."""
    match = _LEARNING.match(info.strip())
    return match[1] if match else None


@dataclass(frozen=True)
class RawBlock:
    """A learning block as written: its kind, its YAML text, and the lines (1-based) of
    its opening and closing fences (``end`` is the last line when it is not closed)."""

    kind: str
    text: str
    line: int
    end: int


def iter_learning_blocks(body: str) -> Iterator[RawBlock]:
    """Every learning block of a section body, in order (fences follow ``iter_lines``)."""
    fence: str | None = None
    kind: str | None = None
    start = 0
    lines: list[str] = []
    for number, line in enumerate(body.splitlines(), start=1):
        match = _FENCE.match(line)
        if fence is None:
            if match is not None:
                fence, kind, start, lines = match[1], learning_kind(match[2]), number, []
            continue
        closes = match is not None and match[1][0] == fence[0] and len(match[1]) >= len(fence)
        if closes and match is not None and not match[2].strip():
            if kind:
                yield RawBlock(kind, "\n".join(lines), start, number)
            fence = None
            continue
        lines.append(line)
    if fence is not None and kind:
        yield RawBlock(kind, "\n".join(lines), start, len(body.splitlines()))


@dataclass(frozen=True)
class CodeBlock:
    """A fenced code block that is not a learning block: its info string (``csharp
    title=Program.cs``), its text and the line (1-based) of its opening fence."""

    info: str
    text: str
    line: int


def iter_code_blocks(body: str) -> Iterator[CodeBlock]:
    """Every code block of a section body, in order; unclosed blocks are left out."""
    fence: str | None = None
    info = ""
    start = 0
    lines: list[str] = []
    for number, line in enumerate(body.splitlines(), start=1):
        match = _FENCE.match(line)
        if fence is None:
            if match is not None:
                fence, info, start, lines = match[1], match[2].strip(), number, []
            continue
        closes = match is not None and match[1][0] == fence[0] and len(match[1]) >= len(fence)
        if closes and match is not None and not match[2].strip():
            if learning_kind(info) is None:
                yield CodeBlock(info, "\n".join(lines), start)
            fence = None
            continue
        lines.append(line)


def strip_learning_blocks(body: str, kinds: Collection[str]) -> str:
    """The body without the learning blocks of the given kinds (e.g. a section's
    mind map, which outputs place at the end of the section instead)."""
    drop: set[int] = set()
    for raw in iter_learning_blocks(body):
        if raw.kind in kinds:
            drop.update(range(raw.line, raw.end + 1))
    if not drop:
        return body
    lines = body.splitlines()
    kept = [line for number, line in enumerate(lines, start=1) if number not in drop]
    return "\n".join(kept) + ("\n" if body.endswith("\n") else "")


def block_refs(data: Any) -> Iterator[str]:
    """Timestamp references inside a parsed learning block: the values of ``ref`` and
    ``refs`` keys and ``{t}`` roles in any text."""
    if isinstance(data, dict):
        for key, value in data.items():
            if key == "ref" and isinstance(value, str):
                yield value
            elif key == "refs" and isinstance(value, list):
                yield from (item for item in value if isinstance(item, str))
            else:
                yield from block_refs(value)
    elif isinstance(data, list):
        for item in data:
            yield from block_refs(item)
    elif isinstance(data, str):
        yield from (match[1] for match in _ROLE.finditer(data))


def container_line(line: str) -> tuple[str | None, str] | None:
    """Parse a ``:::`` line: ``(kind, title)`` when it opens a block, ``(None, "")``
    when it closes one, None when the line is not a block marker."""
    match = _CONTAINER.match(line)
    if match is None:
        return None
    return (match[1], match[2]) if match[1] else (None, "")


def replace_refs(line: str, render: Any) -> str:
    """Replace every timestamp reference in a prose line with ``render(text)``."""
    return _ROLE.sub(lambda match: str(render(match[1])), line)


@dataclass
class SectionFacts:
    title: str | None = None
    headings: list[tuple[int, str]] = field(default_factory=list)
    refs: list[TimestampRef] = field(default_factory=list)
    bad_refs: list[str] = field(default_factory=list)
    frames: list[TimestampRef] = field(default_factory=list)
    bad_images: list[str] = field(default_factory=list)
    blocks: list[str] = field(default_factory=list)
    unclosed_blocks: int = 0
    learning: list[RawBlock] = field(default_factory=list)


def inspect_section(body: str) -> SectionFacts:
    facts = SectionFacts()
    depth = 0
    for line, is_code in iter_lines(body):
        if is_code:
            continue
        heading = _HEADING.match(line)
        if heading is not None:
            level, text = len(heading[1]), heading[2]
            facts.headings.append((level, text))
            if level == 1 and facts.title is None:
                facts.title = text
            continue
        marker = container_line(line)
        if marker is not None:
            kind, _title = marker
            if kind is not None:
                facts.blocks.append(kind)
                depth += 1
            elif depth:
                depth -= 1
            continue
        for match in _ROLE.finditer(line):
            ref = parse_ref(match[1])
            if ref is None:
                facts.bad_refs.append(match[1])
            else:
                facts.refs.append(ref)
        for match in _IMAGE.finditer(line):
            frame = frame_target(match[2])
            if frame is None:
                facts.bad_images.append(match[2])
            else:
                facts.frames.append(frame)
                facts.refs.append(frame)
    facts.unclosed_blocks = depth
    for raw in iter_learning_blocks(body):
        facts.learning.append(raw)
        try:
            data = yaml.load(raw.text, Loader=yaml.BaseLoader)  # noqa: S506 - safe loader
        except yaml.YAMLError:
            continue
        for text in block_refs(data):
            ref = parse_ref(text)
            if ref is None:
                facts.bad_refs.append(text)
            else:
                facts.refs.append(ref)
    return facts


def frame_refs(body: str) -> list[TimestampRef]:
    """The screenshots a section shows, in order."""
    return inspect_section(body).frames


def check_section(
    body: str,
    *,
    allowed_refs: Collection[str],
    allowed_blocks: Collection[str] = WRITER_BLOCKS,
    allowed_learning: Collection[str] = WRITER_LEARNING,
) -> list[str]:
    """Problems that make a section unfit to publish as it is. Empty when it is fine."""
    facts = inspect_section(body)
    problems = [f"Timestamp reference `{text}` is malformed." for text in facts.bad_refs]
    problems += [
        f"Image `{src}` is not allowed; show the screen with "
        "`![description](frame:<video id>@<seconds>)`."
        for src in facts.bad_images
    ]
    unknown = sorted({str(ref) for ref in facts.refs} - set(allowed_refs))
    problems += [
        f"Timestamp reference `{ref}` does not belong to a unit of this section; "
        "copy the `ref` of a unit exactly."
        for ref in unknown
    ]
    if allowed_refs and not facts.refs:
        problems.append("The section has no timestamp references; cite the units it rests on.")
    for kind in sorted(set(facts.blocks) - set(allowed_blocks)):
        problems.append(f"Block `:::{kind}` is not available; use only the listed blocks.")
    if facts.unclosed_blocks:
        problems.append("A `:::` block is not closed with a `:::` line.")
    # Imported here: the block schemas use the helpers of this module.
    from vid2book.document.blocks import parse_block

    parsed = []
    for raw in facts.learning:
        if raw.kind not in allowed_learning:
            problems.append(f"Block `{{{raw.kind}}}` is not available; use only the listed blocks.")
            continue
        block, issues = parse_block(raw.kind, raw.text)
        problems += [f"Block `{{{raw.kind}}}` on line {raw.line}: {issue}" for issue in issues]
        if block is not None:
            parsed.append(block)
    return problems + coverage_problems(parsed)


def coverage_problems(blocks: Sequence[Any]) -> list[str]:
    """Every learning objective is tested by at least one question (spec stage 12).

    The first ``objectives`` block counts; questions name the objective they test with
    ``objective`` (1-based). Pretest questions do not count.
    """
    from vid2book.document.blocks import Objectives, Quiz

    objectives = next((block for block in blocks if isinstance(block, Objectives)), None)
    questions = [
        question
        for block in blocks
        if isinstance(block, Quiz) and not block.pretest
        for question in block.questions
    ]
    if objectives is None:
        return []
    count = len(objectives.items)
    problems = []
    tested = {question.objective for question in questions if question.objective is not None}
    for number in sorted(n for n in tested if n > count):
        problems.append(
            f"A question tests objective {number}, but the objectives block has only {count}."
        )
    untested = [number for number in range(1, count + 1) if number not in tested]
    if untested:
        listed = ", ".join(str(number) for number in untested)
        problems.append(
            f"Objective(s) {listed} are not tested by any question; give each objective at "
            "least one quiz question with `objective` set to its number."
        )
    return problems


def tidy_section(text: str, title: str) -> str:
    """Normalize what a model returned: no wrapping fence, and the given title on top."""
    body = text.strip()
    lines = body.splitlines()
    if len(lines) >= 2 and _FENCE.match(lines[0]) and lines[-1].strip() in ("```", "~~~"):
        opener = _FENCE.match(lines[0])
        if opener is not None and opener[2].strip() in ("", "markdown", "md"):
            body = "\n".join(lines[1:-1]).strip()
    lines = body.splitlines()
    first = _HEADING.match(lines[0]) if lines else None
    if first is not None and len(first[1]) == 1:
        lines[0] = f"# {title}"
    else:
        lines = [f"# {title}", "", *lines]
    return "\n".join(lines).rstrip() + "\n"


def join_front_matter(meta: dict[str, Any], body: str) -> str:
    front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
    return f"---\n{front}\n---\n\n{body.strip()}\n"


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        return {}, text
    front, separator, body = text[4:].partition("\n---\n")
    if not separator:
        return {}, text
    try:
        meta = yaml.safe_load(front)
    except yaml.YAMLError:
        return {}, text
    return (meta if isinstance(meta, dict) else {}), body.lstrip("\n")
