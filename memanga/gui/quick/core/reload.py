"""The reload contract: after the config and the state were changed in
place as a whole (a backup import), every view reads them again.

``Reloader.run`` first runs the ``before`` hooks (open dialogs closed,
open Undo offers flushed: both hold entries that may be gone), then the
registered refreshers in their order, each on its own (a failure is
logged and the others run), then publishes ``library_updated`` with
``{"action": "reload"}`` for listeners that only need the usual event.
A handler that was refreshed already skips that event
(:func:`handled_by_reload`). Refreshers are bound methods held weakly:
the registry never keeps a view-model alive. A reload asked while one
runs is run once more at its end. No Qt.
"""

from __future__ import annotations

import inspect
import logging
import weakref
from typing import Any, Callable, Iterable

logger = logging.getLogger("memanga.gui.quick")

RELOAD = "reload"
# Said once when the page shown was about a series that is gone.
GONE_TEXT = "This series is no longer in your library."


class Reloader:
    """The refreshers of one run, in order."""

    def __init__(self, events: Any, *, before: Iterable[Callable[[], Any]] = ()) -> None:
        self._events = events
        self.before: list[Callable[[], Any]] = list(before)
        # (order, registration number, weak method)
        self._entries: list[tuple[int, int, weakref.WeakMethod]] = []
        self._count = 0
        self._running = False
        self._again = False

    def register(self, method: Callable[[], Any], order: int = 100) -> None:
        """Call ``method`` (a bound method) on each reload, by ``order``."""
        if not inspect.ismethod(method):
            raise TypeError("only a bound method can be registered for reloads")
        self._count += 1
        self._entries.append((int(order), self._count, weakref.WeakMethod(method)))

    def holds(self, owner: Any) -> bool:
        """Whether a live refresher of ``owner`` is registered."""
        for _order, _number, ref in self._entries:
            method = ref()
            if method is not None and method.__self__ is owner:
                return True
        return False

    def run(self, reason: str = "") -> int:
        """Reload; returns how many refreshers ran (0 when one already
        runs: it repeats once at its end)."""
        if self._running:
            self._again = True
            return 0
        self._running = True
        try:
            ran = self._run_once(reason)
            while self._again:
                self._again = False
                ran += self._run_once(reason)
            return ran
        finally:
            self._running = False

    def _run_once(self, reason: str) -> int:
        for hook in list(self.before):
            try:
                hook()
            except Exception:
                logger.exception("A step before the reload failed")
        self._entries = [entry for entry in self._entries if entry[2]() is not None]
        ran = failed = 0
        for _order, _number, ref in sorted(self._entries, key=lambda e: (e[0], e[1])):
            method = ref()
            if method is None:
                continue
            ran += 1
            try:
                method()
            except Exception:
                failed += 1
                logger.exception("%s could not reload", type(method.__self__).__name__)
        try:
            self._events.publish("library_updated", {"action": RELOAD, "reason": reason})
        except Exception:
            logger.exception("The reload could not be announced")
        logger.info("Reloaded (%s): %d refreshed, %d failed", reason or "no reason", ran, failed)
        return ran


def handled_by_reload(controller: Any, owner: Any, data: Any) -> bool:
    """True when ``data`` is the reload's own event and ``owner`` was
    refreshed by that reload already."""
    if not (isinstance(data, dict) and data.get("action") == RELOAD):
        return False
    reloader = getattr(controller, "reloader", None)
    return reloader is not None and reloader.holds(owner)
