"""Write a project's transcripts as plain text an assistant can read.

Usage: uv run python scripts/dump_transcripts.py workspace/<project>

One file per video goes to ``<project>/notes/raw/``, with a timestamp about every 30
seconds. See docs/writing-with-an-assistant.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

from vid2book.schemas import Transcript
from vid2book.workspace import Project

CHUNK_SECONDS = 30


def transcript_lines(transcript: Transcript) -> list[str]:
    """The transcript as ``[m:ss | seconds] text`` lines."""
    lines: list[str] = []
    texts: list[str] = []
    start = 0.0
    for segment in transcript.segments:
        if not texts:
            start = segment.t_start
        texts.append(segment.text.strip())
        if segment.t_end - start >= CHUNK_SECONDS:
            lines.append(_line(start, texts))
            texts = []
    if texts:
        lines.append(_line(start, texts))
    return lines


def _line(start: float, texts: list[str]) -> str:
    seconds = int(start)
    return f"[{seconds // 60}:{seconds % 60:02d} | {seconds}] {' '.join(texts)}"


def dump(root: Path) -> list[Path]:
    project = Project(root)
    target = root / "notes" / "raw"
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for entry in project.load_index().entries:
        transcript = project.load_transcript(entry.video_id)
        if transcript is None:
            print(f"{entry.position}. {entry.title}: no transcript, skipped")
            continue
        path = target / f"{entry.position:03d}.txt"
        head = f"title: {entry.title}\nid: {entry.video_id}\nlines: [m:ss | seconds] text\n\n"
        body = "\n".join(transcript_lines(transcript))
        path.write_text(f"{head}{body}\n", encoding="utf-8")
        written.append(path)
        print(path)
    return written


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    dump(Path(sys.argv[1]).resolve())
