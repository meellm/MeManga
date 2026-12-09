"""The Search page's details: why the sources of the search shown failed
(``core.search_failures``), copying that text, and the recent searches
(the queries of searches that ran, kept in the state).

A mixin of :class:`search.SearchViewModel`, which provides ``_controller``.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from ..core.search_failures import Failures

logger = logging.getLogger("memanga.gui.quick")

COPIED = "Failure details copied."
RECENT_LIMIT = 8


def copy_to_clipboard(text: str) -> None:
    """The system clipboard (plain text, the default mode only)."""
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.clipboard().setText(text)


class SearchDetailsMixin:
    """The failure details and recent searches of the search view-model."""

    _controller: Any

    def _details_init(self, clipboard: Callable[[str], None] | None) -> None:
        self._failures = Failures()
        self._failures_open = False
        self._clipboard = clipboard if clipboard is not None else copy_to_clipboard
        self._recent: list[str] = []
        self._read_recent()

    def _details_values(self) -> tuple:
        """(panel open, failure rows, notice, recent queries)."""
        failures = self._failures
        return (self._failures_open and failures.count > 0, failures.rows(), failures.notice(),
                list(self._recent))

    def _clear_failures(self) -> None:
        self._failures.clear()
        self._failures_open = False

    def _toggle_failures(self) -> None:
        if self._failures.count:
            self._failures_open = not self._failures_open

    def _copy_failures(self) -> bool:
        """Every failure's whole redacted text to the clipboard, then a
        toast; False when there is nothing to copy."""
        if not self._failures.count:
            return False
        self._clipboard(self._failures.copy_text())
        if self._controller is not None:
            self._controller.toast(COPIED, "info")
        return True

    def _read_recent(self) -> None:
        state = getattr(self._controller, "state", None)
        if state is None:
            return
        try:
            self._recent = [str(q) for q in state.get_recent_searches(RECENT_LIMIT)]
        except Exception:
            logger.exception("The recent searches could not be read")

    def _record(self, query: str) -> None:
        """A search that runs: its query becomes the first recent one."""
        state = getattr(self._controller, "state", None)
        if state is None:
            return
        try:
            state.add_search_query(query, RECENT_LIMIT)
        except Exception:
            logger.exception("The search could not be kept as recent")
        self._read_recent()
