"""Progress reporting interface.

The core never prints. It tells a ``Reporter`` what is happening and the front end (the
CLI today, a web UI later) decides how to show it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Protocol

log = logging.getLogger("vid2book.report")

Advance = Callable[[str], None]


class Reporter(Protocol):
    def stage(self, name: str, title: str) -> None:
        """A pipeline stage starts."""
        ...

    def info(self, message: str) -> None: ...

    def warning(self, message: str) -> None: ...

    def progress(self, label: str, total: int) -> AbstractContextManager[Advance]:
        """Context manager yielding a callback that advances by one item."""
        ...


class LogReporter:
    """Reporter that only writes to the log; the default for library use and tests."""

    def stage(self, name: str, title: str) -> None:
        log.info("stage %s: %s", name, title)

    def info(self, message: str) -> None:
        log.info(message)

    def warning(self, message: str) -> None:
        log.warning(message)

    @contextmanager
    def progress(self, label: str, total: int) -> Iterator[Advance]:
        def advance(description: str) -> None:
            log.info("%s: %s", label, description)

        yield advance
