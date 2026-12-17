"""Syntax check of code blocks, without running them (spec stage 12).

Python, JSON and YAML are checked with the standard library and PyYAML. C# needs the
optional ``syntax`` extra (tree-sitter with the C# grammar); without it, C# blocks are
counted as unchecked. Other languages are unchecked.

Tutorial code is often a fragment: a method without its class, an indented excerpt, a
line elided with ``...``. Fragments that a parser cannot take as they are get one more
try in a wrapper (a C# class body); a block that fails only where it elides code counts
as unchecked, not as an error.
"""

from __future__ import annotations

import ast
import json
import re
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from typing import Literal

import yaml

Status = Literal["ok", "error", "unchecked"]

# A line that only elides code: "...", "// ...", "# ...", "/* ... */", "<!-- ... -->".
_ELISION = re.compile(r"^\s*(?://|#|/\*|<!--)?\s*(?:\.\.\.|…)\s*(?:\*/|-->)?\s*$")
_ALIASES = {
    "py": "python",
    "python3": "python",
    "cs": "csharp",
    "c#": "csharp",
    "yml": "yaml",
    "jsonc": "json",
}


@dataclass(frozen=True)
class SyntaxResult:
    status: Status
    language: str
    # The parser's message for an error (first problem only).
    message: str = ""


def code_language(info: str) -> str:
    """The language named by a fence's info string (``csharp title=Program.cs``)."""
    word = info.strip().split(maxsplit=1)[0].lower() if info.strip() else ""
    return _ALIASES.get(word, word)


def _elides(code: str) -> bool:
    return any(_ELISION.match(line) for line in code.splitlines())


def _python(code: str) -> str | None:
    flags = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
    try:
        compile(textwrap.dedent(code), "<block>", "exec", flags=flags, dont_inherit=True)
    except SyntaxError as exc:
        return f"line {exc.lineno}: {exc.msg}"
    return None


_JSON_COMMENT = re.compile(r'("(?:[^"\\\n]|\\.)*")|//[^\n]*|/\*.*?\*/', re.S)


def _json(code: str) -> str | None:
    # Configuration files such as appsettings.json allow comments; a fragment may be a
    # single member (`"key": {...}`) of a larger object.
    text = _JSON_COMMENT.sub(lambda match: match[1] or "", code)
    first: json.JSONDecodeError | None = None
    for candidate in (text, "{" + text + "}"):
        try:
            json.loads(candidate)
        except json.JSONDecodeError as exc:
            first = first or exc
        else:
            return None
    assert first is not None
    return f"line {first.lineno}: {first.msg}"


def _yaml(code: str) -> str | None:
    try:
        # BaseLoader builds plain strings only; nothing is constructed from tags.
        list(yaml.load_all(code, Loader=yaml.BaseLoader))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"line {mark.line + 1}: " if mark is not None else ""
        return where + str(getattr(exc, "problem", None) or "invalid YAML")
    return None


@cache
def _csharp_parser() -> Callable[[str], bool] | None:
    """A function telling whether C# text parses cleanly, or None without the extra."""
    try:
        import tree_sitter_c_sharp
        from tree_sitter import Language, Parser
    except ImportError:
        return None
    parser = Parser(Language(tree_sitter_c_sharp.language()))

    def parses(text: str) -> bool:
        return not parser.parse(text.encode("utf-8")).root_node.has_error

    return parses


def csharp_available() -> bool:
    return _csharp_parser() is not None


def _csharp(code: str) -> str | None:
    parses = _csharp_parser()
    if parses is None:  # pragma: no cover - callers check availability first
        return None
    # As written (a file, or top-level statements), as members of a class, as attributes
    # waiting for their member, and as the tail of a method chain (`.AddJwtBearer(...)`).
    candidates = [
        code,
        f"class __Fragment__ {{\n{code}\n}}",
        f"class __Fragment__ {{\n{code}\nvoid __Member__() {{ }}\n}}",
    ]
    stripped = code.strip()
    if stripped.startswith("."):
        tail = "" if stripped.endswith(";") else ";"
        candidates.append(f"__receiver__\n{code}{tail}")
    if any(parses(text) for text in candidates):
        return None
    return "the C# parser found an error"


_CHECKERS: dict[str, Callable[[str], str | None]] = {
    "python": _python,
    "json": _json,
    "yaml": _yaml,
    "csharp": _csharp,
}


def checkable_languages() -> frozenset[str]:
    names = set(_CHECKERS)
    if not csharp_available():
        names.discard("csharp")
    return frozenset(names)


def check_code(info: str, code: str) -> SyntaxResult:
    """Check one code block; ``info`` is the fence's info string."""
    language = code_language(info)
    if language not in checkable_languages() or not code.strip():
        return SyntaxResult("unchecked", language)
    message = _CHECKERS[language](code)
    if message is None:
        return SyntaxResult("ok", language)
    if _elides(code):
        # An elided line ("...") breaks the parse on purpose; such a block is not judged.
        return SyntaxResult("unchecked", language)
    return SyntaxResult("error", language, message)
