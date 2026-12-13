"""One undo offer at a time, carried by a toast with "Undo".

``offer(text, kind, restore=..., commit=...)`` shows the toast. Its action
runs ``restore`` (and never ``commit``); the toast leaving for any other
reason, a newer offer, or ``flush()`` (the application closing) runs
``commit``. ``restore`` returns the follow-up toast: a text (shown as
info), ``(text, kind)``, or "" for none. A failing ``restore`` says so in
an error toast; a failing ``commit`` is only logged. Each offer has its
own token, so a replaced toast's late close never ends the offer that
replaced it. No Qt.
"""

from __future__ import annotations

import itertools
import logging
from typing import Any, Callable

from ..core.errors import summarize_error

logger = logging.getLogger("memanga.gui.quick")

UNDO_LABEL = "Undo"
FAILED = "That could not be undone: {summary}"


class Undo:
    """The offer of the toast on screen (or waiting to be shown)."""

    available = True
    reason = ""

    def __init__(self, toasts: Any) -> None:
        self._toasts = toasts
        self._tokens = itertools.count(1)
        # (token, restore, commit) of the offer standing; None: none.
        self._offer: tuple[int, Callable[[], Any], Callable[[], Any] | None] | None = None

    def offer(self, text: str, kind: str, *, restore: Callable[[], Any],
              commit: Callable[[], Any] | None = None, label: str = UNDO_LABEL) -> None:
        """Show ``text`` with ``label``; an earlier offer ends first. Without
        a toast service nothing can be undone: ``commit`` runs at once."""
        self._end_current()
        if self._toasts is None:
            self._commit(commit)
            return
        token = next(self._tokens)
        self._offer = (token, restore, commit)
        self._toasts.show(text, kind, label, lambda: self._run(token),
                          on_close=lambda: self._end(token))

    def pending(self) -> bool:
        """Whether an offer stands."""
        return self._offer is not None

    def flush(self) -> None:
        """End the offer now (its ``commit`` runs)."""
        self._end_current()

    def _run(self, token: int) -> None:
        offer = self._offer
        if offer is None or offer[0] != token:
            return
        self._offer = None
        try:
            result = offer[1]()
        except Exception as error:
            logger.exception("Undo failed")
            self._toasts.show(FAILED.format(summary=summarize_error(error)), "error")
            return
        text, kind = result if isinstance(result, tuple) else (result, "info")
        if text:
            self._toasts.show(text, kind)

    def _end(self, token: int) -> None:
        if self._offer is not None and self._offer[0] == token:
            self._end_current()

    def _end_current(self) -> None:
        offer, self._offer = self._offer, None
        if offer is not None:
            self._commit(offer[2])

    @staticmethod
    def _commit(commit: Callable[[], Any] | None) -> None:
        if commit is None:
            return
        try:
            commit()
        except Exception:
            logger.exception("Could not finish what the undo offer held back")
