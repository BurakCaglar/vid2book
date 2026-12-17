"""Deterministic checks of a published section (spec stage 12).

They need no model: the section format (references, block schemas, every objective
tested), internal links and mind-map anchors, timestamps within their video, forbidden
phrases, glossary consistency, the syntax of code blocks, and paragraphs tied to no
unit. ``check_body`` returns the findings and the counts the quality report is built
from. The model checks and the rewrite live in ``pipeline.validate``.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib import resources

import yaml

from vid2book.document.format import (
    BLOCK_KINDS,
    LEARNING_KINDS,
    check_section,
    container_line,
    has_frame,
    inspect_section,
    iter_code_blocks,
    iter_learning_blocks,
    iter_lines,
)
from vid2book.document.syntax import check_code
from vid2book.schemas import Finding, GlossaryEntry, SectionStats, base_language

EXCERPT = 100
# Seconds a reference may lie past the stated end of its video (rounding).
_SLACK = 1.0
_ROLE = re.compile(r"\{t\}`[^`\n]*`")
_INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
_HEADING = re.compile(r"^ {0,3}#{1,6}\s")
_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.I)
_MODEL_ORIGIN = re.compile(r"^origin:\s*['\"]?model['\"]?\s*$", re.M)
_BECAUSE = re.compile(r"^because:\s*(.*)$", re.M)


@dataclass(frozen=True)
class CheckContext:
    """What the checks of one section need to know about the book."""

    language: str
    # References of the units the section may cite.
    allowed_refs: frozenset[str]
    # Duration in seconds of each video, where it is known.
    durations: Mapping[str, float] = field(default_factory=dict)
    section_ids: frozenset[str] = frozenset()
    glossary: Sequence[GlossaryEntry] = ()
    # Misrecognized spellings the term-correction pass fixed: wrong -> right.
    misspellings: Mapping[str, str] = field(default_factory=dict)


def shorten(text: str, limit: int = EXCERPT) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _prose(line: str) -> str:
    """A prose line without timestamp references and inline code. The removed parts
    leave a mark, so a phrase never matches across them."""
    return _INLINE_CODE.sub(" ` ", _ROLE.sub(" ` ", line))


@dataclass(frozen=True)
class _Paragraph:
    text: str
    cited: bool


def _paragraphs(body: str) -> Iterator[_Paragraph]:
    """Top-level prose paragraphs: outside code, learning blocks and ``:::`` boxes,
    without headings. A list or a table counts as one paragraph; a paragraph that ends
    with a colon only introduces what follows and is left out."""
    depth = 0
    lines: list[str] = []

    def flush() -> Iterator[_Paragraph]:
        if lines:
            text = "\n".join(lines)
            if not text.rstrip().endswith(":"):
                yield _Paragraph(text, bool(_ROLE.search(text)) or has_frame(text))
            lines.clear()

    for line, is_code in iter_lines(body):
        if is_code:
            yield from flush()
            continue
        marker = container_line(line)
        if marker is not None:
            yield from flush()
            kind, _title = marker
            depth = depth + 1 if kind is not None else max(depth - 1, 0)
            continue
        if depth or not line.strip() or _HEADING.match(line):
            yield from flush()
            continue
        lines.append(line)
    yield from flush()


def _prose_lines(body: str) -> Iterator[str]:
    for line, is_code in iter_lines(body):
        if not is_code and container_line(line) is None:
            yield _prose(line)


@cache
def forbidden_patterns(language: str) -> tuple[re.Pattern[str], ...]:
    text = resources.files("vid2book.document").joinpath("forbidden.yaml").read_text("utf-8")
    table = yaml.safe_load(text) or {}
    phrases = table.get(base_language(language), [])
    compiled = []
    for phrase in phrases:
        open_end = phrase.endswith("*")
        words = r"\s+".join(re.escape(word) for word in phrase.rstrip("*").split())
        compiled.append(re.compile(rf"(?<!\w){words}" + ("" if open_end else r"(?!\w)"), re.I))
    return tuple(compiled)


def _word(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.I)


def _format(body: str, context: CheckContext) -> list[Finding]:
    problems = check_section(
        body,
        allowed_refs=context.allowed_refs,
        allowed_blocks=BLOCK_KINDS,
        allowed_learning=LEARNING_KINDS,
    )
    return [Finding(check="format", level="error", message=problem) for problem in problems]


def _anchors(body: str) -> set[str]:
    # Imported here: the renderer pulls in markdown-it, which the checks only need now.
    from vid2book.document.render import section_headings

    return {anchor for _level, _text, anchor, _line in section_headings(body)}


def _links(body: str, context: CheckContext) -> list[Finding]:
    from vid2book.document.blocks import MindMap, parse_block

    anchors = _anchors(body)
    findings = []
    for line in _prose_lines_raw(body):
        for match in _LINK.finditer(line):
            target = match[1]
            if _EXTERNAL.match(target):
                continue
            page, _, anchor = target.partition("#")
            if not page:
                ok = anchor in anchors
            elif page.endswith(".md"):
                ok = page[:-3] in context.section_ids
            else:
                ok = False
            if not ok:
                findings.append(
                    Finding(
                        check="link",
                        level="error",
                        message=f"The link target `{target}` does not exist in the book.",
                        excerpt=shorten(match[0]),
                    )
                )
    for raw in iter_learning_blocks(body):
        if raw.kind != "mindmap":
            continue
        block, _issues = parse_block(raw.kind, raw.text)
        if not isinstance(block, MindMap):
            continue
        for node in block.nodes:
            if node.anchor and node.anchor not in anchors:
                findings.append(
                    Finding(
                        check="link",
                        level="error",
                        message=f"Mind-map node `{node.id}` points at the heading "
                        f"`{node.anchor}`, which the section does not have.",
                        excerpt=node.label,
                    )
                )
    return findings


def _prose_lines_raw(body: str) -> Iterator[str]:
    """Prose lines with inline code removed but timestamp references kept."""
    for line, is_code in iter_lines(body):
        if not is_code and container_line(line) is None:
            yield _INLINE_CODE.sub(" ` ", line)


def _timestamps(body: str, context: CheckContext) -> list[Finding]:
    findings = []
    for ref in dict.fromkeys(inspect_section(body).refs):
        duration = context.durations.get(ref.video_id)
        if duration is not None and ref.seconds > duration + _SLACK:
            findings.append(
                Finding(
                    check="timestamp",
                    level="error",
                    message=f"Reference `{ref}` lies after the end of its video "
                    f"({int(duration)} s).",
                )
            )
    return findings


def _patterns(body: str, context: CheckContext) -> list[Finding]:
    patterns = forbidden_patterns(context.language)
    findings = []
    for line in _prose_lines(body):
        taken: list[tuple[int, int]] = []
        for pattern in patterns:
            for match in pattern.finditer(line):
                # One finding per phrase, even when several patterns match it.
                if any(match.start() < end and start < match.end() for start, end in taken):
                    continue
                taken.append(match.span())
                findings.append(
                    Finding(
                        check="pattern",
                        level="error",
                        message=f"Forbidden phrase '{match[0]}': state the knowledge itself, "
                        "without mentioning the video, the speaker or what the text does.",
                        excerpt=shorten(line),
                    )
                )
    return findings


def _glossary(body: str, context: CheckContext) -> list[Finding]:
    text = "\n".join(_prose_lines(body))
    findings = []
    for wrong, right in context.misspellings.items():
        if wrong.casefold() != right.casefold() and _word(wrong).search(text):
            findings.append(
                Finding(
                    check="glossary",
                    level="error",
                    message=f"'{wrong}' is a misrecognized spelling; write '{right}'.",
                    excerpt=wrong,
                )
            )
    for entry in context.glossary:
        term, rendering = entry.term.strip(), entry.rendering.strip()
        if not term or not rendering or term.casefold() == rendering.casefold():
            continue
        if _word(term).search(text) and not _word(rendering).search(text):
            findings.append(
                Finding(
                    check="glossary",
                    level="warning",
                    message=f"The glossary writes '{term}' as '{rendering}', which the "
                    "section never uses.",
                    excerpt=term,
                )
            )
    return findings


def _code(body: str, stats: SectionStats) -> list[Finding]:
    findings = []
    for block in iter_code_blocks(body):
        result = check_code(block.info, block.text)
        if result.status == "ok":
            stats.code.ok += 1
        elif result.status == "unchecked":
            stats.code.unchecked += 1
        else:
            stats.code.error += 1
            first = next((line for line in block.text.splitlines() if line.strip()), "")
            findings.append(
                Finding(
                    check="syntax",
                    level="warning",
                    message=f"The {result.language} block on line {block.line} does not "
                    f"parse ({result.message}).",
                    excerpt=shorten(first),
                )
            )
    return findings


def _objectives(body: str, stats: SectionStats) -> None:
    from vid2book.document.blocks import Objectives, Quiz, parse_block

    objectives: Objectives | None = None
    tested: set[int] = set()
    for raw in iter_learning_blocks(body):
        if raw.kind not in ("objectives", "quiz"):
            continue
        block, _issues = parse_block(raw.kind, raw.text)
        if isinstance(block, Objectives) and objectives is None:
            objectives = block
        elif isinstance(block, Quiz) and not block.pretest:
            tested.update(q.objective for q in block.questions if q.objective is not None)
    if objectives is not None:
        stats.objectives = len(objectives.items)
        stats.objectives_tested = len(tested & set(range(1, stats.objectives + 1)))


def _unjustified(body: str) -> int:
    count = 0
    for raw in iter_learning_blocks(body):
        if _MODEL_ORIGIN.search(raw.text):
            because = _BECAUSE.search(raw.text)
            value = because[1].strip().strip("'\"") if because else ""
            count += not value
    return count


def check_body(body: str, context: CheckContext) -> tuple[list[Finding], SectionStats]:
    """Every deterministic finding for a section body, and its counts."""
    stats = SectionStats()
    findings = _format(body, context)
    findings += _links(body, context)
    findings += _timestamps(body, context)
    patterns = _patterns(body, context)
    stats.patterns = len(patterns)
    findings += patterns
    findings += _glossary(body, context)
    findings += _code(body, stats)
    for paragraph in _paragraphs(body):
        stats.paragraphs += 1
        if not paragraph.cited:
            stats.unlinked += 1
            findings.append(
                Finding(
                    check="unlinked",
                    level="warning",
                    message="The paragraph cites no unit.",
                    excerpt=shorten(paragraph.text),
                )
            )
    _objectives(body, stats)
    stats.unjustified = _unjustified(body)
    stats.cited_refs = sorted({str(ref) for ref in inspect_section(body).refs})
    return findings, stats


def excerpt_in(excerpt: str, body: str) -> bool:
    """Whether a quoted excerpt still occurs in the body (whitespace-insensitive)."""
    needle = " ".join(excerpt.split()).casefold()
    return bool(needle) and needle in " ".join(body.split()).casefold()


def errors(findings: Collection[Finding]) -> list[Finding]:
    return [finding for finding in findings if finding.level == "error"]
