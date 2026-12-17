"""Text measuring and wrapping for diagram labels (no font access, pure estimates)."""

from __future__ import annotations

import unicodedata

FONT = 13.0
DETAIL_FONT = 11.0
LINE_H = 17.0
DETAIL_LH = 14.0


def _wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F")


def text_width(text: str, size: float) -> float:
    """Approximate rendered width: 0.6 em per character, 1 em for wide East Asian ones."""
    return sum(1.0 if _wide(c) else 0.6 for c in text) * size


def _units(text: str) -> int:
    return sum(2 if _wide(c) else 1 for c in text)


def _take(word: str, limit: int) -> str:
    out = ""
    for ch in word:
        if out and _units(out + ch) > limit:
            break
        out += ch
    return out


def _ellipsize(line: str, limit: int) -> str:
    while line and _units(line) + 1 > limit:
        line = line[:-1]
    return line.rstrip() + "…"


def wrap(text: str, limit: int = 22, max_lines: int = 3) -> list[str]:
    """Wrap on word boundaries (long words are cut); keep at most ``max_lines`` lines."""
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = ""
    for word in words:
        while _units(word) > limit:
            if cur:
                lines.append(cur)
                cur = ""
            chunk = _take(word, limit)
            lines.append(chunk)
            word = word[len(chunk) :]
        if not word:
            continue
        cand = f"{cur} {word}" if cur else word
        if _units(cand) <= limit:
            cur = cand
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _ellipsize(lines[-1], limit)
    return lines


def short(text: str, limit: int) -> str:
    """One line of at most ``limit`` units, ellipsized."""
    flat = " ".join(text.split())
    return flat if _units(flat) <= limit else _ellipsize(flat, limit)
