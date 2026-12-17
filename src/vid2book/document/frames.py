"""Screenshots in outputs: the frame files a book uses, copied next to an output."""

from __future__ import annotations

import shutil
from pathlib import Path

from vid2book.document.book import Book
from vid2book.document.format import TimestampRef, frame_key
from vid2book.document.render import Image
from vid2book.workspace.paths import video_dir_name

FRAMES_DIR = "frames"


def _published(book: Book) -> dict[str, tuple[Path, str]]:
    """Frame key -> (file, address relative to the output directory)."""
    found: dict[str, tuple[Path, str]] = {}
    for key, path in sorted(book.frames.items()):
        if path.is_file():
            video, _, seconds = key.rpartition("@")
            name = f"{video_dir_name(video)}-{int(float(seconds))}.jpg"
            found[key] = (path, f"{FRAMES_DIR}/{name}")
    return found


def frame_images(book: Book) -> Image:
    """The address of each screenshot in an output, None when it has no file."""
    addresses = {key: address for key, (_path, address) in _published(book).items()}

    def image(ref: TimestampRef) -> str | None:
        return addresses.get(frame_key(ref))

    return image


def copy_frames(book: Book, out_dir: Path) -> None:
    """Put the book's frame files in ``out_dir/frames`` (run after the output directory
    has been emptied)."""
    for path, address in _published(book).values():
        target = out_dir / address
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
