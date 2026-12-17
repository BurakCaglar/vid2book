"""The document layer: the intermediate section format and the exporters built on it."""

from vid2book.document.book import Book, Section, SourceVideo, load_book
from vid2book.document.exporters import SiteBuilder, export_markdown
from vid2book.document.format import (
    BLOCK_KINDS,
    FORMAT_VERSION,
    LEARNING_KINDS,
    WRITER_BLOCKS,
    TimestampRef,
    check_section,
    inspect_section,
    join_front_matter,
    make_ref,
    parse_ref,
    split_front_matter,
    tidy_section,
)
from vid2book.document.render import to_html, to_portable_markdown
from vid2book.document.site import InteractiveSiteBuilder

__all__ = [
    "BLOCK_KINDS",
    "FORMAT_VERSION",
    "LEARNING_KINDS",
    "WRITER_BLOCKS",
    "Book",
    "InteractiveSiteBuilder",
    "Section",
    "SiteBuilder",
    "SourceVideo",
    "TimestampRef",
    "check_section",
    "export_markdown",
    "inspect_section",
    "join_front_matter",
    "load_book",
    "make_ref",
    "parse_ref",
    "split_front_matter",
    "tidy_section",
    "to_html",
    "to_portable_markdown",
]
