"""The reader's short notice over the bottom of the page (the widget
reader's HUD): one text for a moment, replaced by the next one. Only the
text and its time live here; the page draws it and reads it out."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal

logger = logging.getLogger(__name__)

# How long a notice stays (the widget reader's HUD_MS).
NOTICE_MS = 2000


class Notice(QObject):
    """``text`` ("" when none) and ``changed`` when it differs. ``timer``
    is a single-shot timer to use instead of a QTimer (tests)."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None, *, timer=None) -> None:
        super().__init__(parent)
        self._text = ""
        self._timer = timer if timer is not None else QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(NOTICE_MS)
        self._timer.timeout.connect(self._on_timeout)

    @property
    def text(self) -> str:
        return self._text

    def show(self, text: str, ms: int = 0) -> None:
        """Show ``text`` for NOTICE_MS (or ``ms``), replacing any notice;
        the time starts again."""
        self._timer.stop()
        self._timer.setInterval(ms if ms > 0 else NOTICE_MS)
        self._timer.start()
        self._set(str(text))

    def hide(self) -> None:
        self._timer.stop()
        self._set("")

    def _set(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self.changed.emit()

    def _on_timeout(self) -> None:
        try:
            self.hide()
        except Exception:
            logger.exception("The reader's notice could not be hidden")
