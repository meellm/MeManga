"""Scraper calls that a cancel leaves behind instead of waiting for.

A request that was sent cannot be interrupted, so its thread is left to end
by itself. It is a daemon thread, which does not hold up the end of the
process, and it writes into a folder of its own, not the chapter's."""

from __future__ import annotations

import shutil
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import Any

from ..scrapers.base import current_request_scope, in_request_scope

WORK_PREFIX = "dl-"

_CANCEL_POLL = 0.1


class _Outcome:
    """What a call returned or raised, whatever it raised, handed to the
    thread that waits for it."""

    value: Any = None
    error: BaseException | None = None

    def __enter__(self) -> None:
        pass

    def __exit__(
        self, _kind: type[BaseException] | None, error: BaseException | None, _trace: TracebackType | None
    ) -> bool:
        self.error = error
        return True


@contextmanager
def call(
    fn: Callable[[Path], Any], cancel: threading.Event, *, root: Path | None = None
) -> Iterator[tuple[Any, Path]]:
    """Run ``fn(folder)`` on a daemon thread, in the caller's request scope,
    and give its result and the folder; what it raises is raised here.

    ``folder`` is a new ``dl-*`` folder in ``root``, or in the system temp
    folder, and is removed on leaving the ``with`` block: move out of it what
    should stay. Once ``cancel`` is set this raises ``InterruptedError``
    without waiting for ``fn``, which removes its folder again when it ends."""
    if cancel.is_set():
        raise InterruptedError("Download cancelled")
    scope = current_request_scope()
    folder = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=root))
    outcome = _Outcome()
    finished, given_up, removing = threading.Event(), threading.Event(), threading.Lock()

    def run() -> None:
        with outcome, in_request_scope(scope):
            outcome.value = fn(folder)
        with removing:
            finished.set()
            if given_up.is_set():
                shutil.rmtree(folder, ignore_errors=True)

    try:
        threading.Thread(target=run, name="scraper-call", daemon=True).start()
        while not finished.wait(_CANCEL_POLL):
            if cancel.is_set():
                raise InterruptedError("Download cancelled")
        if outcome.error is not None:
            raise outcome.error
        yield outcome.value, folder
    finally:
        with removing:
            given_up.set()
            shutil.rmtree(folder, ignore_errors=True)
