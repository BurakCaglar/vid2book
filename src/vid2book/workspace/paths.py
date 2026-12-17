"""Path sanitization. Titles and ids come from untrusted sources; nothing derived from
them may escape the workspace or produce a name an operating system rejects."""

from __future__ import annotations

import unicodedata
from pathlib import Path

from vid2book.errors import WorkspaceError

_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}  # fmt: skip

# Letters NFKD cannot decompose into an ASCII base letter (written as escapes so they
# cannot be confused with their ASCII look-alikes).
_FOLD = str.maketrans(
    {
        "\u0131": "i",  # dotless i
        "\u0130": "i",  # capital I with dot
        "\u00f8": "o",
        "\u00d8": "o",
        "\u00df": "ss",
        "\u00e6": "ae",
        "\u00c6": "ae",
        "\u0111": "d",
        "\u0142": "l",
    }
)


def slugify(text: str, *, max_length: int = 60, fallback: str = "untitled") -> str:
    """Turn arbitrary text into a safe, readable directory name.

    Latin letters are folded to ASCII; letters of other scripts are kept, because a
    transliteration would be lossy and modern filesystems store them fine.
    """
    folded = unicodedata.normalize("NFKD", text.translate(_FOLD))
    chars: list[str] = []
    for char in folded:
        if unicodedata.combining(char):
            continue
        chars.append(char.lower() if char.isalnum() else "-")
    slug = "-".join(part for part in "".join(chars).split("-") if part)
    slug = slug[:max_length].rstrip("-")
    if not slug:
        return fallback
    if slug in _WINDOWS_RESERVED:
        slug = f"{slug}-project"
    return slug


def video_dir_name(video_id: str) -> str:
    """Directory name for a video id: 'yt:abc' -> 'yt-abc' (':' is invalid on Windows)."""
    prefix, _, local = video_id.partition(":")
    safe_local = "".join(char if char.isalnum() or char in "-_" else "_" for char in local)
    if not prefix or not safe_local:
        raise WorkspaceError(f"Cannot derive a directory name from video id {video_id!r}.")
    return f"{prefix}-{safe_local}"


def safe_join(root: Path, *parts: str) -> Path:
    """Join ``parts`` under ``root`` and refuse results that escape it."""
    root_resolved = root.resolve()
    candidate = root_resolved.joinpath(*parts).resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise WorkspaceError(f"Refusing to use a path outside the workspace: {candidate}")
    return candidate
