"""Check sections written by hand or by an assistant with vid2book's own checks.

Usage: uv run python scripts/check_sections.py workspace/<project> [section-id ...]

No model is called. Exits with 1 when a section has an error. See
docs/writing-with-an-assistant.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

from vid2book.document import split_front_matter
from vid2book.document.checks import CheckContext, check_body
from vid2book.document.format import BLOCK_KINDS, LEARNING_KINDS, check_section
from vid2book.workspace import Project


def check(root: Path, wanted: set[str]) -> int:
    """Print the findings of each section; return the number of sections with errors."""
    project = Project(root)
    outline = project.load_outline()
    if outline is None:
        print(f"{project.outline_path} does not exist; write the outline first.")
        return 1
    unknown = wanted - {section.id for section in outline.sections}
    if unknown:
        print(f"Not in the outline: {', '.join(sorted(unknown))}")
        return 1
    durations = {
        entry.video_id: float(project.load_meta(entry.video_id).duration or 0)
        for entry in project.load_index().entries
    }
    allowed = frozenset(
        f"{video}@{second}"
        for video, length in durations.items()
        for second in range(int(length) + 1)
    )
    context = CheckContext(
        language=outline.language,
        allowed_refs=allowed,
        durations=durations,
        section_ids=frozenset(section.id for section in outline.sections),
    )
    failed = 0
    for section in outline.sections:
        if wanted and section.id not in wanted:
            continue
        path = project.section_path(outline.language, section.id)
        if not path.is_file():
            print(f"{section.id}: missing ({path})")
            failed += 1
            continue
        meta, body = split_front_matter(path.read_text(encoding="utf-8"))
        errors = check_section(
            body, allowed_refs=allowed, allowed_blocks=BLOCK_KINDS, allowed_learning=LEARNING_KINDS
        )
        warnings: list[str] = []
        if meta.get("id") != section.id:
            errors.append("the front matter id differs from the outline")
        findings, _stats = check_body(body, context)
        for finding in findings:
            text = f"[{finding.check}] {finding.message} {finding.excerpt or ''}".rstrip()
            if finding.level != "error":
                warnings.append(text)
            elif not any(finding.message in error for error in errors):
                errors.append(text)
        failed += bool(errors)
        print(f"{section.id}: {'problems' if errors else 'ok'}")
        for text in errors:
            print(f"  error: {text}")
        for text in warnings:
            print(f"  warning: {text}")
    return failed


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(1 if check(Path(sys.argv[1]).resolve(), set(sys.argv[2:])) else 0)
