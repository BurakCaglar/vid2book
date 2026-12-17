"""Edit a section body: write blocks, insert them under headings, replace or drop
learning blocks. Used by the enrichment and fact-check steps; no model calls."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import yaml

from vid2book.document.format import RawBlock, iter_learning_blocks, iter_lines

_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_CONTAINER_END = re.compile(r"^ {0,3}:{3,}\s*$")
_BACKTICKS = re.compile(r"`{3,}")
# Learning blocks the writer puts at the end of a section; inserted aids go above them.
END_KINDS = frozenset({"summary", "quiz", "mindmap", "docs"})


def fence(kind: str, data: dict[str, Any]) -> str:
    """A learning block with ``data`` as its YAML body. The fence is longer than any
    run of backticks inside, so code in the body cannot close it."""
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000).strip()
    longest = max((len(run) for run in _BACKTICKS.findall(body)), default=2)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}{{{kind}}}\n{body}\n{ticks}"


def prose_block(kind: str, title: str, body: str) -> str:
    """A ``:::`` block; ``:::`` lines inside the body are dropped so it stays closed."""
    lines = [line for line in body.strip().splitlines() if not _CONTAINER_END.match(line)]
    return "\n".join([f":::{kind} {' '.join(title.split())}".rstrip(), *lines, ":::"])


def normalize_heading(text: str) -> str:
    return " ".join(text.replace("*", "").replace("`", "").split()).casefold()


@dataclass(frozen=True)
class _Heading:
    index: int  # 0-based line index
    level: int
    text: str


def _headings(lines: list[str]) -> list[_Heading]:
    found = []
    for index, (line, is_code) in enumerate(iter_lines("\n".join(lines))):
        if is_code:
            continue
        match = _HEADING.match(line)
        if match is not None:
            found.append(_Heading(index, len(match[1]), match[2]))
    return found


def headings(body: str) -> list[str]:
    """The heading texts of a section (any level), in order."""
    return [item.text for item in _headings(body.splitlines())]


def _end_of_region(lines: list[str], start: int, stop: int, blocks: list[RawBlock]) -> int:
    """The index to insert at so a block lands at the end of ``lines[start:stop]``,
    above trailing blank lines and the section-end blocks (summary, quiz, ...)."""
    point = stop
    while True:
        while point > start + 1 and not lines[point - 1].strip():
            point -= 1
        last = point  # 1-based number of the last non-blank line
        block = next(
            (b for b in blocks if b.end == last and b.kind in END_KINDS and b.line - 1 > start),
            None,
        )
        if block is None or (block.kind == "quiz" and "pretest:" in block.text):
            return point
        point = block.line - 1


def _start_point(lines: list[str], blocks: list[RawBlock]) -> int:
    """After the title, the prerequisites box and the objectives (for a pretest)."""
    point = 1 if lines and _HEADING.match(lines[0]) else 0
    index = point
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if line.startswith(":::prerequisites"):
            end = next(
                (i for i in range(index + 1, len(lines)) if _CONTAINER_END.match(lines[i])),
                index,
            )
            point = index = end + 1
            continue
        objectives = next(
            (b for b in blocks if b.line - 1 == index and b.kind == "objectives"), None
        )
        if objectives is None:
            break
        point = index = objectives.end
    return point


def insert_blocks(
    body: str, insertions: Sequence[tuple[str, str]], *, at_start: Sequence[str] = ()
) -> tuple[str, list[str]]:
    """Insert ``(heading, text)`` pairs at the end of the part under each heading (the
    title or "" means the section introduction, before the first ``##``), and the
    ``at_start`` texts after the title, prerequisites and objectives. Returns the new
    body and the headings that were not found (those insertions are left out)."""
    lines = body.splitlines()
    found = _headings(lines)
    blocks = list(iter_learning_blocks(body))
    title = found[0] if found and found[0].level == 1 else None
    points: dict[int, list[str]] = {}
    missing: list[str] = []
    for heading, text in insertions:
        wanted = normalize_heading(heading)
        target = next((h for h in found if normalize_heading(h.text) == wanted), None)
        if wanted and target is None:
            missing.append(heading)
            continue
        if target is None or target is title:
            start = title.index if title is not None else -1
            stop = next((h.index for h in found if h.level == 2), len(lines))
        else:
            start = target.index
            stop = next(
                (h.index for h in found if h.index > target.index and h.level <= target.level),
                len(lines),
            )
        points.setdefault(_end_of_region(lines, start, stop, blocks), []).append(text)
    if at_start:
        points.setdefault(_start_point(lines, blocks), []).extend(at_start)
    out: list[str] = []
    for index in range(len(lines) + 1):
        for text in points.get(index, []):
            if out and out[-1].strip():
                out.append("")
            out += [*text.strip().splitlines(), ""]
        if index < len(lines):
            if out and not out[-1].strip() and not lines[index].strip():
                continue
            out.append(lines[index])
    return "\n".join(out).rstrip() + "\n", missing


def rewrite_blocks(body: str, kind: str, replace: Callable[[RawBlock], str | None]) -> str:
    """Replace each learning block of ``kind`` with ``replace(block)``; None drops it."""
    lines = body.splitlines()
    out: list[str] = []
    position = 0
    for raw in iter_learning_blocks(body):
        if raw.kind != kind:
            continue
        out += lines[position : raw.line - 1]
        position = raw.end
        new = replace(raw)
        if new is not None:
            out += new.strip().splitlines()
        elif out and not out[-1].strip() and position < len(lines) and not lines[position].strip():
            position += 1  # no double blank line where the block was
    out += lines[position:]
    return "\n".join(out).rstrip() + "\n"
