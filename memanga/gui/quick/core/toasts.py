"""The toast queue: one short message at a time at the bottom of the window,
with an optional action, read by ``Shell/ToastHost.qml``.

Reading time grows with the text (the widget interface's rule), errors and
toasts with an action stay longer, and a toast with others waiting behind
it is cut short (but stays at least MIN_SHOWN_MS). Time is read through an
injected clock so tests never wait.

A toast's ``on_close`` runs once when it stops being offered for any
reason but its action having run: it timed out, was dismissed, was
replaced by the next toast, was dropped unshown, or the service closed
(the undo offer, ``seams/undo.py``, ends with it).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from .guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

KINDS = ("info", "success", "warning", "error")
# Older callers say "warn"; the widget interface accepts it too.
KIND_ALIASES = {"warn": "warning"}
BASE_MS = 2400
LONG_MS = 5200
FREE_CHARS = 40
MS_PER_CHAR = 60
MAX_MS = 12000
MIN_SHOWN_MS = 1200
MAX_WAITING = 3
MAX_CHARS = 200


@dataclass
class _Toast:
    text: str
    kind: str
    action_label: str
    action: Callable[[], object] | None
    duration_ms: int
    on_close: Callable[[], object] | None = None


def tidy(text) -> str:
    """Whitespace collapsed; longer than MAX_CHARS cut and marked."""
    text = " ".join(str(text or "").split())
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS - 1] + "…"
    return text


def duration_ms(text: str, kind: str, has_action: bool) -> int:
    """How long a toast stays: base time plus reading time, capped."""
    base = LONG_MS if kind == "error" or has_action else BASE_MS
    return min(MAX_MS, base + MS_PER_CHAR * max(0, len(text) - FREE_CHARS))


def _closed(toast: _Toast) -> None:
    on_close, toast.on_close = toast.on_close, None
    _closed_now(on_close)


def _closed_now(on_close: Callable[[], object] | None) -> None:
    if on_close is not None:
        guarded(on_close)()


@QmlElement
@QmlUncreatable("Created by the application")
class Toasts(QObject):
    """The toast on screen and the ones waiting behind it."""

    changed = Signal()

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._clock = clock
        self._current: _Toast | None = None
        self._shown = False
        self._waiting: list[_Toast] = []
        self._serial = 0
        self._held = False
        self._deadline = 0.0  # clock time the current toast expires
        self._shown_at = 0.0  # clock time the current toast appeared
        self._held_remaining_ms = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.expire)

    # ── what QML reads ──────────────────────────────────────────────

    def _get_text(self) -> str:
        return self._current.text if self._current else ""

    def _get_kind(self) -> str:
        return self._current.kind if self._current else "info"

    def _get_action_label(self) -> str:
        return self._current.action_label if self._current else ""

    def _get_visible(self) -> bool:
        return self._shown

    def _get_serial(self) -> int:
        return self._serial

    def _get_duration_ms(self) -> int:
        return self._current.duration_ms if self._current else 0

    text = Property(str, _get_text, notify=changed)
    kind = Property(str, _get_kind, notify=changed)
    actionLabel = Property(str, _get_action_label, notify=changed)
    visible = Property(bool, _get_visible, notify=changed)
    serial = Property(int, _get_serial, notify=changed)
    durationMs = Property(int, _get_duration_ms, notify=changed)

    # ── showing ─────────────────────────────────────────────────────

    def show(self, text, kind: str = "info", action_label: str = "",
             action: Callable[[], object] | None = None,
             on_close: Callable[[], object] | None = None,
             duration: int | None = None) -> None:
        """Show ``text`` now, or after the toasts already queued;
        ``on_close`` runs when it is no longer offered (see the module).
        ``duration`` (ms) replaces the time the text and kind give."""
        text = tidy(text)
        if not text:
            _closed_now(on_close)
            return
        kind = KIND_ALIASES.get(kind, kind)
        if kind not in KINDS:
            kind = "info"
        action_label = " ".join(str(action_label or "").split())
        has_action = bool(action_label)
        ms = duration_ms(text, kind, has_action) if duration is None else max(0, int(duration))
        toast = _Toast(text, kind, action_label, action if has_action else None, ms, on_close)
        if not self._shown:
            self._present(toast)
            return
        if text == self._current.text or (self._waiting and text == self._waiting[-1].text):
            _closed_now(on_close)
            return
        self._waiting.append(toast)
        if len(self._waiting) > MAX_WAITING:
            self._drop_one_waiting()
        self._shorten_current()

    def info(self, text, **kw) -> None:
        self.show(text, "info", **kw)

    def success(self, text, **kw) -> None:
        self.show(text, "success", **kw)

    def warning(self, text, **kw) -> None:
        self.show(text, "warning", **kw)

    def error(self, text, **kw) -> None:
        self.show(text, "error", **kw)

    def _drop_one_waiting(self) -> None:
        # The oldest non-error goes; an error is never dropped for a
        # non-error. With only errors waiting, the oldest error goes.
        for index, toast in enumerate(self._waiting):
            if toast.kind != "error":
                del self._waiting[index]
                _closed(toast)
                return
        _closed(self._waiting.pop(0))

    def _present(self, toast: _Toast) -> None:
        self._current = toast
        self._shown = True
        self._serial += 1
        self._shown_at = self._clock()
        self._start(toast.duration_ms)
        if self._waiting:
            self._shorten_current()
        self.changed.emit()

    def _remaining_ms(self) -> int:
        if self._held:
            return self._held_remaining_ms
        return max(0, round((self._deadline - self._clock()) * 1000))

    def _start(self, ms: int) -> None:
        ms = max(0, int(ms))
        self._deadline = self._clock() + ms / 1000.0
        if self._held:
            self._held_remaining_ms = ms
            self.timer.stop()
        else:
            self.timer.start(ms)

    def _shorten_current(self) -> None:
        if not self._shown or self._current is None:
            return
        elapsed = (self._clock() - self._shown_at) * 1000
        floor = max(0, round(MIN_SHOWN_MS - elapsed))
        if self._held:
            self._held_remaining_ms = min(self._held_remaining_ms, floor)
        elif floor < self._remaining_ms():
            self._start(floor)

    # ── leaving ─────────────────────────────────────────────────────

    def expire(self) -> None:
        """Show the next waiting toast, or hide. Called by the timer."""
        self.timer.stop()
        leaving = self._current if self._shown else None
        if self._waiting:
            self._present(self._waiting.pop(0))
        else:
            if self._current is not None:
                self._current.action = None
            self._shown = False
            self.changed.emit()
        if leaving is not None:
            _closed(leaving)

    def close(self) -> None:
        """End of the run: no toast is offered any more."""
        self.timer.stop()
        leaving = ([self._current] if self._shown and self._current is not None else [])
        leaving += self._waiting
        self._waiting = []
        if self._current is not None:
            self._current.action = None
        self._shown = False
        self.changed.emit()
        for toast in leaving:
            _closed(toast)

    @Slot()
    def dismiss(self) -> None:
        """The user closed the toast."""
        self.expire()

    @Slot()
    def triggerAction(self) -> None:
        """Run the toast's action (errors are logged, never raised), then
        dismiss it."""
        action = self._current.action if self._shown and self._current else None
        if action is not None:
            self._current.action = None
            # The action ran: the toast's on_close does not.
            self._current.on_close = None
            try:
                action()
            except Exception:
                logger.exception("Toast action failed")
        self.dismiss()

    @Slot(bool)
    def setHeld(self, held: bool) -> None:
        """Pointer over the toast or focus on its action: the timer stops;
        released, it runs for the time that was left. A toast that appears
        while held waits too."""
        held = bool(held)
        if held == self._held:
            return
        if held:
            self._held_remaining_ms = self._remaining_ms()
            self._held = True
            self.timer.stop()
        else:
            self._held = False
            if self._shown:
                self._start(self._held_remaining_ms)
