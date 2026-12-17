"""Versioned prompt files.

Each prompt is a Markdown file in this package::

    ---
    version: 3
    ---
    ## system
    ...
    ## user
    ... {{placeholder}} ...

Bump ``version`` whenever the wording changes; the version is part of the cache key
and is recorded in the run manifest. Placeholders are filled in a single pass, so text
that arrives through a placeholder is never scanned for further placeholders.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from importlib import resources

import yaml

_PLACEHOLDER = re.compile(r"\{\{([a-z_]+)\}\}")
_SYSTEM_MARK = "## system"
_USER_MARK = "## user"
# Stands in for "<" when untrusted text contains a copy of a data tag.
_DEFUSED_BRACKET = "\u2039"


@dataclass(frozen=True)
class RenderedPrompt:
    name: str
    version: str
    system: str
    user: str


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    system: str
    user: str

    def render(self, **values: str) -> RenderedPrompt:
        def fill(template: str) -> str:
            def replace(match: re.Match[str]) -> str:
                key = match.group(1)
                if key not in values:
                    raise KeyError(f"prompt '{self.name}' needs a value for '{key}'")
                return values[key]

            return _PLACEHOLDER.sub(replace, template)

        return RenderedPrompt(self.name, self.version, fill(self.system), fill(self.user))


def parse_prompt(name: str, text: str) -> Prompt:
    if not text.startswith("---\n"):
        raise ValueError(f"prompt '{name}' has no front matter")
    front, _, body = text[4:].partition("\n---\n")
    meta = yaml.safe_load(front) or {}
    if "version" not in meta:
        raise ValueError(f"prompt '{name}' has no version")
    lines = body.splitlines()
    try:
        system_at = lines.index(_SYSTEM_MARK)
        user_at = lines.index(_USER_MARK)
    except ValueError as exc:
        raise ValueError(f"prompt '{name}' needs '{_SYSTEM_MARK}' and '{_USER_MARK}'") from exc
    system = "\n".join(lines[system_at + 1 : user_at]).strip()
    user = "\n".join(lines[user_at + 1 :]).strip()
    return Prompt(name=name, version=str(meta["version"]), system=system, user=user)


@cache
def load_prompt(name: str) -> Prompt:
    text = resources.files(__package__).joinpath(f"{name}.md").read_text(encoding="utf-8")
    return parse_prompt(name, text)


def load_text(name: str) -> str:
    """A plain packaged text file, e.g. the style guide that several prompts share."""
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8").strip()


def data_block(tag: str, text: str) -> str:
    """Wrap untrusted source text in ``<tag>`` so prompts can refer to it as data.

    Any copy of the tag inside the text is defused; otherwise a subtitle line could
    close the block early and smuggle in text that looks like instructions.
    """
    pattern = rf"<\s*(/?)\s*{re.escape(tag)}\b"
    defused = re.sub(pattern, _DEFUSED_BRACKET + r"\1" + tag, text, flags=re.IGNORECASE)
    return f"<{tag}>\n{defused.strip()}\n</{tag}>"
