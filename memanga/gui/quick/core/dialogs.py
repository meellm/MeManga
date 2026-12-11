"""The open dialog requests, as a stack: QML shows the top one
(``Shell/DialogHost.qml``) and reports how it closed by serial.

A request is answered once. Callbacks run after the request has left the
stack and ``changed`` has been emitted, so a callback may open the next
dialog. Callback errors are logged, never raised into Qt.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

Callback = Callable[[], object]


@dataclass
class _Request:
    serial: int
    kind: str
    on_accept: Callback | None = None
    on_reject: Callback | None = None
    texts: dict = field(default_factory=dict)


@QmlElement
@QmlUncreatable("Created by the application")
class Dialogs(QObject):
    """The dialog requests waiting for an answer; the last one is on top."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._stack: list[_Request] = []
        self._last_serial = 0

    # ── what QML reads ──────────────────────────────────────────────

    def _top(self) -> _Request | None:
        return self._stack[-1] if self._stack else None

    def _confirm_value(self, key: str, empty):
        top = self._top()
        if top is None or top.kind != "confirm":
            return empty
        return top.texts.get(key, empty)

    def _get_kind(self) -> str:
        top = self._top()
        return top.kind if top else ""

    def _get_serial(self) -> int:
        top = self._top()
        return top.serial if top else 0

    def _get_depth(self) -> int:
        return len(self._stack)

    def _get_confirm_title(self) -> str:
        return self._confirm_value("title", "")

    def _get_confirm_message(self) -> str:
        return self._confirm_value("message", "")

    def _get_confirm_label(self) -> str:
        return self._confirm_value("confirm_label", "")

    def _get_cancel_label(self) -> str:
        return self._confirm_value("cancel_label", "")

    def _get_confirm_danger(self) -> bool:
        return self._confirm_value("danger", False)

    def _get_confirm_is_default(self) -> bool:
        return self._confirm_value("confirm_is_default", False)

    kind = Property(str, _get_kind, notify=changed)
    serial = Property(int, _get_serial, notify=changed)
    depth = Property(int, _get_depth, notify=changed)
    confirmTitle = Property(str, _get_confirm_title, notify=changed)
    confirmMessage = Property(str, _get_confirm_message, notify=changed)
    confirmLabel = Property(str, _get_confirm_label, notify=changed)
    cancelLabel = Property(str, _get_cancel_label, notify=changed)
    confirmDanger = Property(bool, _get_confirm_danger, notify=changed)
    confirmIsDefault = Property(bool, _get_confirm_is_default, notify=changed)

    # ── opening ─────────────────────────────────────────────────────

    def _push(self, request: _Request) -> int:
        self._stack.append(request)
        self.changed.emit()
        return request.serial

    def _next_serial(self) -> int:
        self._last_serial += 1
        return self._last_serial

    def confirm(self, title: str, message: str, confirm_label: str, *,
                cancel_label: str = "Cancel", danger: bool = False,
                default: str = "cancel", on_confirm: Callback | None = None,
                on_cancel: Callback | None = None) -> int:
        """Ask a yes/no question. ``default`` ("cancel" or "confirm") is the
        button focused when the dialog opens. Returns the request's serial."""
        texts = {
            "title": str(title or ""),
            "message": str(message or ""),
            "confirm_label": str(confirm_label or ""),
            "cancel_label": str(cancel_label or ""),
            "danger": bool(danger),
            "confirm_is_default": default == "confirm",
        }
        return self._push(_Request(self._next_serial(), "confirm",
                                   on_confirm, on_cancel, texts))

    def notice(self, title: str, message: str, *, label: str = "OK",
               on_close: Callback | None = None) -> int:
        """Tell something: the confirm dialog with one button and no
        Cancel. ``on_close`` runs however it closes. Returns the serial."""
        return self.confirm(title, message, label, cancel_label="", default="confirm",
                            on_confirm=on_close, on_cancel=on_close)

    def open(self, kind: str, on_close: Callback | None = None) -> int:
        """Open a dialog of ``kind`` (its host loader reads its own data).
        ``on_close`` runs however the dialog closes. Returns the serial."""
        return self._push(_Request(self._next_serial(), str(kind),
                                   on_close, on_close))

    @Slot(int, result=bool)
    def holds(self, serial: int) -> bool:
        """Whether request ``serial`` is still open, on top or under
        another one (a dialog that stays shown under a second one)."""
        return any(request.serial == serial for request in self._stack)

    # ── while open ──────────────────────────────────────────────────

    def update(self, serial: int, message: str) -> None:
        """Change the message of the open question ``serial``."""
        for request in self._stack:
            if (request.serial == serial and request.kind == "confirm"
                    and request.texts["message"] != message):
                request.texts["message"] = message
                self.changed.emit()

    def dismiss(self, serial: int) -> None:
        """Take request ``serial`` away, on top or under another one,
        without an answer: neither of its callbacks runs."""
        if self.holds(serial):
            self._stack = [request for request in self._stack if request.serial != serial]
            self.changed.emit()

    # ── answers ─────────────────────────────────────────────────────

    def _pop(self, serial: int) -> _Request | None:
        top = self._top()
        if top is None or top.serial != serial:
            return None  # stale: already answered, or not the one on top
        self._stack.pop()
        self.changed.emit()
        return top

    @staticmethod
    def _run(callback: Callback | None) -> None:
        if callback is None:
            return
        try:
            callback()
        except Exception:
            logger.exception("Dialog callback failed")

    @Slot(int)
    def accept(self, serial: int) -> None:
        """The top request ``serial`` was confirmed."""
        request = self._pop(serial)
        if request is not None:
            self._run(request.on_accept)

    @Slot(int)
    def reject(self, serial: int) -> None:
        """The top request ``serial`` was cancelled or closed."""
        request = self._pop(serial)
        if request is not None:
            self._run(request.on_reject)

    def close_all(self) -> None:
        """Cancel every open request: all leave the stack first, then their
        cancel callbacks run from the top down (a callback that opens a new
        dialog keeps it open)."""
        if not self._stack:
            return
        requests = list(reversed(self._stack))
        self._stack.clear()
        self.changed.emit()
        for request in requests:
            self._run(request.on_reject)
