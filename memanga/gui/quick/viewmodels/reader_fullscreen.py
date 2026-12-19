"""The reader view-model's fullscreen: entering and leaving (F, F11, the
top bar's button, Esc, leaving the reader, the window system), the
floating bars and the cursor (``reader.fullscreen.Bars``, ticked every
``POLL_MS`` while fullscreen only).

Every way out goes through ``_leave_fullscreen``. The window part is the
chrome's (``setFullscreen``); fullscreen ended from outside is believed
only after the window was seen fullscreen once, since window systems
apply the state late. QML reports the pointer (in fullscreen only, and
once on ``pointerWanted`` after entering) and whether a bar is in use
(``barsPinned``, at any time); this side decides ``barsShown`` and
``cursorHidden``. QML never calls back from its own ``fullscreen``
change, so every value has one owner and flows one way.

A mixin of :class:`reader.ReaderViewModel`, which holds ``_session``,
``_notice``, ``_inputs``, ``_inside`` and ``_clock`` and provides
``_refresh``.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QTimer

from ..reader.fullscreen import NOTICE, POLL_MS, Bars
from ..reader.session import FAILED

logger = logging.getLogger("memanga.gui.quick")


class ReaderFullscreenMixin:
    """Fullscreen, the floating bars and the cursor of the reader."""

    def _fullscreen_init(self, chrome: Any = None, timer: Any = None) -> None:
        self._fs = False
        # The window was seen fullscreen since entering.
        self._fs_seen = False
        # A bar is in use (QML).
        self._fs_pinned = False
        self._bars = Bars(self._clock)
        self._chrome = chrome
        self._fs_timer = timer if timer is not None else QTimer(self)
        self._fs_timer.setInterval(POLL_MS)
        self._fs_timer.setSingleShot(False)
        self._fs_timer.timeout.connect(self._fs_tick)
        if chrome is not None:
            chrome.changed.connect(self._on_chrome_changed)

    def _fullscreen_close(self) -> None:
        """Stop the poll and the window following; the window keeps its
        state (closing changes none)."""
        self._fs_timer.stop()
        chrome, self._chrome = self._chrome, None
        if chrome is not None:
            chrome.changed.disconnect(self._on_chrome_changed)

    def _fullscreen_values(self) -> dict:
        on = self._fs
        return {"fullscreen": on, "barsShown": on and self._bars.shown,
                "cursorHidden": on and self._bars.cursor_hidden}

    def _toggle_fullscreen(self) -> None:
        if self._fs:
            self._leave_fullscreen()
        else:
            self._enter_fullscreen()

    def _enter_fullscreen(self) -> None:
        """Fullscreen at once (the window follows when the system applies
        it), only on the reader."""
        if self._fs or not self._inside:
            return
        chrome = self._chrome
        if chrome is not None:
            chrome.setFullscreen(True)
        self._fs = True
        self._fs_seen = bool(chrome is not None and chrome.fullscreen)
        self._bars.enter(self._pinned())
        self._fs_timer.start()
        self._notice.show(NOTICE)
        self._refresh()
        # Only now, with ``changed`` delivered: QML's answer ticks the bars
        # and emits ``changed`` again, which must not happen while QML is
        # still taking the first one (a binding loop on ``fullscreen``).
        self.pointerWanted.emit()

    def _leave_fullscreen(self, outside: bool = False) -> None:
        """The one way out. ``outside``: the window system ended it, so
        its window state stands."""
        if not self._fs:
            return
        self._fs = False
        self._fs_timer.stop()
        self._bars.leave()
        if self._notice.text == NOTICE:
            # Only the entry notice goes; another one stays.
            self._notice.hide()
        if not outside and self._chrome is not None:
            self._chrome.setFullscreen(False)
        self._refresh()

    def _on_chrome_changed(self) -> None:
        try:
            chrome = self._chrome
            if not self._fs or chrome is None:
                return
            if chrome.fullscreen:
                self._fs_seen = True
            elif self._fs_seen and not chrome.minimized:
                self._leave_fullscreen(outside=True)
        except Exception:
            logger.exception("The reader could not follow the window's state")

    def _pinned(self) -> bool:
        return self._fs_pinned or self._session.state == FAILED

    def _fs_tick(self) -> None:
        try:
            if not self._fs:
                return
            self._bars.tick(self._pinned(), held=self._inputs.pan.active)
            self._refresh()
        except Exception:
            logger.exception("The reader could not update its fullscreen bars")

    def _fs_activity(self) -> None:
        """A press, a click or a drag on the page shows the cursor."""
        if self._fs:
            hidden = self._bars.cursor_hidden
            self._bars.activity()
            if hidden:
                self._refresh()

    def _fullscreen_pointer(self, x: float, y: float, inside: bool, height: float) -> None:
        if self._fs:
            self._bars.pointer(x, y, inside, height)
            self._fs_tick()

    def _bars_pinned(self, pinned: bool) -> None:
        self._fs_pinned = bool(pinned)
        if self._fs:
            self._fs_tick()
