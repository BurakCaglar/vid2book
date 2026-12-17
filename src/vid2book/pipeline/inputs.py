"""Parsing of user inputs: URLs, local paths, URL list files and playlist selections."""

from __future__ import annotations

from pathlib import Path

from vid2book.errors import ConfigError
from vid2book.schemas import InputSpec
from vid2book.sources.local import is_media_file


def parse_input_line(line: str) -> InputSpec | None:
    """Parse ``<url> | optional context note``; blank lines and # comments give None."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    raw, _, note = line.partition("|")
    raw, note = raw.strip(), note.strip()
    return InputSpec(raw=raw, context=note or None) if raw else None


def parse_inputs(arguments: list[str]) -> list[InputSpec]:
    """Expand command-line arguments. A file that is not a video or audio file is read as
    a URL list."""
    inputs: list[InputSpec] = []
    for argument in arguments:
        path = Path(argument).expanduser()
        if "://" not in argument and path.is_file() and not is_media_file(path):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as exc:
                raise ConfigError(f"Cannot read the URL list {path}: {exc}") from exc
            parsed = [spec for line in lines if (spec := parse_input_line(line))]
            if not parsed:
                raise ConfigError(f"The URL list {path} contains no URLs.")
            inputs.extend(parsed)
        elif spec := parse_input_line(argument):
            inputs.append(spec)
    if not inputs:
        raise ConfigError(
            "No input given.", hint="Pass a video or playlist URL, a folder or a video file."
        )
    return inputs


def parse_selection(expression: str | None) -> set[int] | None:
    """Parse '1-5,8' into {1,2,3,4,5,8}. Positions are 1-based."""
    if expression is None or not expression.strip():
        return None
    positions: set[int] = set()
    for part in expression.split(","):
        part = part.strip()
        if not part:
            continue
        first, dash, last = part.partition("-")
        try:
            start = int(first)
            end = int(last) if dash else start
        except ValueError as exc:
            raise ConfigError(
                f"Invalid selection '{part}'.", hint="Use positions and ranges such as 1-5,8."
            ) from exc
        if start < 1 or end < start:
            raise ConfigError(
                f"Invalid selection '{part}'.", hint="Positions start at 1; ranges go upward."
            )
        positions.update(range(start, end + 1))
    return positions or None
