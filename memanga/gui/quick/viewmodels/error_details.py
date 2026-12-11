"""The full text of an error (``App.errorDetails``; the widget's
``ErrorDetailsDialog``): masked, with a notice when only part of it was
kept, copied to the clipboard on request. One owner, so every place that
shows an error opens the same dialog (kind ``"errorDetails"``).

Lifetime: the copy timer is a child of the view-model connected to a
bound method, and the dialog stack holds only a weak call back to it.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ....output import redact_diagnostic
from ..core.errors import incomplete_notice
from ..core.guard import guarded
from ..core.weak import WeakCall

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

KIND = "errorDetails"
TITLE = "Error details"
# The dialog's title for anything that is not an error.
PLAIN_TITLE = "Details"
COPY = "Copy details"
COPIED = "Copied"
COPIED_MS = 1500
FULL = "Full error details"
PARTIAL = "Partial error details"


def title_for(kind: Any) -> str:
    """The dialog's title for a notification of ``kind``: only an error
    is called one."""
    return TITLE if str(kind or "") == "error" else PLAIN_TITLE


def _system_clipboard() -> Any:
    from PySide6.QtGui import QGuiApplication

    return QGuiApplication.clipboard()


def _value(name: str) -> Callable[[Any], str]:
    def get(self: "ErrorDetailsViewModel") -> str:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("ErrorDetailsViewModel is provided by App")
class ErrorDetailsViewModel(QObject):
    """What the error details dialog shows."""

    changed = Signal()
    # A short text for screen readers ("Copied").
    announced = Signal(str)

    def __init__(self, dialogs: Any = None, *, clipboard: Any = None,
                 timers: Callable[[QObject], Any] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._dialogs = dialogs
        self._clipboard = clipboard
        self._serial = 0
        self._values = {"title": TITLE, "summary": "", "text": "", "notice": "",
                        "textName": FULL, "copyLabel": COPY}
        make = timers if timers is not None else QTimer
        self._copied_timer = make(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.setInterval(COPIED_MS)
        self._copied_timer.timeout.connect(self._copied_due)

    title = Property(str, _value("title"), notify=changed)
    summary = Property(str, _value("summary"), notify=changed)
    text = Property(str, _value("text"), notify=changed)
    notice = Property(str, _value("notice"), notify=changed)
    textName = Property(str, _value("textName"), notify=changed)
    copyLabel = Property(str, _value("copyLabel"), notify=changed)

    def show(self, details: Any, summary: Any = "", *, title: str = TITLE,
             complete: bool = True, total_chars: Any = None,
             notice: str | None = None) -> None:
        """Show ``details`` (the dialog opens unless it is open already;
        then its content is replaced)."""
        if notice is None:
            notice = "" if complete else incomplete_notice(total_chars)
        self._copied_timer.stop()
        self._values = {
            "title": str(title or TITLE),
            "summary": redact_diagnostic(summary, limit=None),
            "text": redact_diagnostic(details, limit=None),
            "notice": str(notice or ""),
            "textName": FULL if complete else PARTIAL,
            "copyLabel": COPY,
        }
        self.changed.emit()
        dialogs = self._dialogs
        if dialogs is not None and not (self._serial and dialogs.holds(self._serial)):
            self._serial = dialogs.open(KIND, on_close=WeakCall(self._closed))

    @Slot()
    @guarded
    def copy(self) -> None:
        """Put the masked text on the clipboard; the button says "Copied"
        for a while."""
        clipboard = self._clipboard if self._clipboard is not None else _system_clipboard()
        clipboard.setText(self._values["text"])
        self._set_copy_label(COPIED)
        self._copied_timer.start()
        self.announced.emit(COPIED)

    def close(self) -> None:
        """No timer fires after this."""
        self._copied_timer.stop()

    # ── internals ───────────────────────────────────────────────────

    def _closed(self) -> None:
        self._serial = 0
        self._copied_timer.stop()
        self._set_copy_label(COPY)

    def _copied_due(self) -> None:
        try:
            self._set_copy_label(COPY)
        except Exception:
            logger.exception("The error details could not be updated")

    def _set_copy_label(self, label: str) -> None:
        if self._values["copyLabel"] != label:
            self._values = {**self._values, "copyLabel": label}
            self.changed.emit()
