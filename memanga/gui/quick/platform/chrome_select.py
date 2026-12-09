"""Which window chrome a run uses, decided once before the window is made.

The system frame (``WindowChrome``, "native") is never removed. A custom
backend is used only when all of these hold, in this order:

1. ``MEMANGA_WINDOW_CHROME`` is not ``native`` (``custom`` forces the
   backend and skips points 2 to 4);
2. the config key ``gui.native_title_bar`` is not true;
3. no failure is recorded in the application settings (``chrome/failed``);
4. the last start that tried the backend reached its first frame (the
   ``chrome/starting`` marker is clear);
5. the platform has a backend and it is that platform's default
   (``DEFAULTS``);
6. the backend could be imported, made and installed.

A backend becomes a platform's default only after it was tried on that
system; until then the environment switch turns it on.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any, Callable, Mapping

from PySide6.QtCore import QObject, Qt, Slot

from ..core.guard import guarded
from .chrome import (
    CUSTOM,
    FAILED_FILTER,
    FAILED_INSTALL,
    FAILED_MOVE,
    FAILED_REAPPLY,
    FAILED_RESIZE,
    NATIVE,
    WindowChrome,
)

logger = logging.getLogger("memanga.gui.quick")

ENV = "MEMANGA_WINDOW_CHROME"
CONFIG_KEY = "gui.native_title_bar"
FAILED_KEY = "chrome/failed"
STARTING_KEY = "chrome/starting"
# A start that did not reach its first frame.
FAILED_START = "start"

DEFAULTS = {"linux": NATIVE, "win32": NATIVE, "darwin": NATIVE}
BACKENDS = {
    "linux": "memanga.gui.quick.platform.chrome_linux:LinuxChrome",
    "win32": "memanga.gui.quick.platform.chrome_windows:WindowsChrome",
    "darwin": "memanga.gui.quick.platform.chrome_macos:MacChrome",
}

# Why ``decide`` chose its mode (logged once at start).
REASON_ENV = "env"
REASON_SETTING = "setting"
REASON_FAILED = "failed"
REASON_CRASHED = "crashed"
REASON_DEFAULT = "default"
REASON_NO_BACKEND = "no_backend"

NEXT_START = "The system title bar is used from the next start."
FAILURE_TEXTS = {
    FAILED_MOVE: "The window could not be moved by MeManga's own title bar. " + NEXT_START,
    FAILED_RESIZE: "The window could not be resized by MeManga's own borders. " + NEXT_START,
    FAILED_INSTALL: "MeManga's own title bar could not be started. " + NEXT_START,
    FAILED_FILTER: ("MeManga's own title bar stopped working, so the system title bar is used "
                    "from now on."),
    FAILED_REAPPLY: "MeManga's own title bar could not be kept after a window change. "
                    + NEXT_START,
}
# A run that fell back to the system frame at start.
FALLBACK_TEXTS = {
    FAILED_START: ("MeManga's own title bar could not be started last time, so the system "
                   "title bar is used."),
    FAILED_INSTALL: "MeManga's own title bar could not be started, so the system title bar is used.",
}


def platform_key(platform: str) -> str:
    """``sys.platform`` as a key of ``DEFAULTS`` and ``BACKENDS``."""
    return "linux" if str(platform).startswith("linux") else str(platform)


def has_backend(platform: str) -> bool:
    """Whether ``platform`` has a custom chrome at all (the setting's row
    is shown only then)."""
    return platform_key(platform) in BACKENDS


def decide(platform: str, env: Mapping[str, str] | None, native_setting: bool,
           failed: bool, starting: bool) -> tuple[str, str]:
    """``(mode, reason)``: "native" or "custom", and why (``REASON_*``).
    No side effects."""
    key = platform_key(platform)
    backend = key in BACKENDS
    choice = str((env or {}).get(ENV, "")).strip().lower()
    if choice == NATIVE:
        return NATIVE, REASON_ENV
    if choice == CUSTOM:
        return (CUSTOM, REASON_ENV) if backend else (NATIVE, REASON_NO_BACKEND)
    if native_setting:
        return NATIVE, REASON_SETTING
    if failed:
        return NATIVE, REASON_FAILED
    if starting:
        return NATIVE, REASON_CRASHED
    if not backend:
        return NATIVE, REASON_NO_BACKEND
    return (CUSTOM if DEFAULTS.get(key) == CUSTOM else NATIVE), REASON_DEFAULT


# ── the application settings ──────────────────────────────────────────

def _value(settings: Any, key: str) -> Any:
    if settings is None:
        return None
    return settings.value(key, None)


def _write(settings: Any, key: str, value: Any) -> None:
    """Write (or with ``None`` remove) ``key`` and sync at once: a run
    that ends without closing must still leave it on disk."""
    if settings is None:
        return
    if value is None:
        settings.remove(key)
    else:
        settings.setValue(key, value)
    sync = getattr(settings, "sync", None)
    if sync is not None:
        sync()


def recorded_failure(settings: Any) -> str:
    """The failure recorded by an earlier run, or ""."""
    value = _value(settings, FAILED_KEY)
    return str(value) if value else ""


def is_starting(settings: Any) -> bool:
    """Whether the marker of a start that tried the backend is set."""
    return str(_value(settings, STARTING_KEY) or "").lower() in ("1", "true")


def mark_starting(settings: Any) -> None:
    _write(settings, STARTING_KEY, 1)


def mark_started(settings: Any) -> None:
    _write(settings, STARTING_KEY, None)


def record_failure(settings: Any, kind: str) -> None:
    _write(settings, FAILED_KEY, str(kind))


def clear_failure(settings: Any) -> None:
    _write(settings, FAILED_KEY, None)


def _config_flag(config: Any) -> bool:
    if config is None:
        return False
    try:
        return config.get(CONFIG_KEY, False) is True
    except Exception:
        logger.exception("%s could not be read", CONFIG_KEY)
        return False


def _load(path: str) -> type:
    module, _, name = path.partition(":")
    return getattr(importlib.import_module(module), name)


def make(platform: str, env: Mapping[str, str] | None, config: Any, settings: Any, *,
         load: Callable[[str], type] = _load) -> WindowChrome:
    """The chrome of this run. A marker left by a start that did not reach
    its first frame is cleared and, unless the environment forces the
    backend, recorded as a failure; the native chrome then says why in
    ``fallback``. A backend that cannot be imported or made is logged,
    recorded and replaced by the native one."""
    starting = is_starting(settings)
    mode, reason = decide(platform, env, _config_flag(config),
                          bool(recorded_failure(settings)), starting)
    logger.info("Window chrome: %s (%s)", mode, reason)
    if mode == NATIVE:
        chrome = WindowChrome()
        if starting:
            mark_started(settings)
            if reason == REASON_CRASHED:
                record_failure(settings, FAILED_START)
                chrome.fallback = FAILED_START
        return chrome
    mark_starting(settings)
    try:
        chrome = load(BACKENDS[platform_key(platform)])()
    except Exception:
        logger.exception("The window chrome backend could not be made")
        mark_started(settings)
        record_failure(settings, FAILED_INSTALL)
        chrome = WindowChrome()
        chrome.fallback = FAILED_INSTALL
    return chrome


class ChromeWatch(QObject):
    """Records what the chrome reports for the next start: a refused move
    or resize, or an install that raised, becomes ``chrome/failed`` and
    one toast (``toast(text)``); a custom chrome's first shown frame
    clears the start marker."""

    def __init__(self, chrome: WindowChrome, settings: Any, toast: Callable[[str], Any],
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._chrome = chrome
        self._settings = settings
        self._toast = toast
        self._told = False
        self._window = None
        chrome.failed.connect(self.report)

    def watch_start(self, window: Any) -> None:
        """Clear the start marker on ``window``'s first frame (custom mode
        only), and tell a fallback made at start."""
        if self._chrome.fallback:
            self._tell(FALLBACK_TEXTS.get(self._chrome.fallback, ""))
        if self._chrome.mode != CUSTOM:
            return
        self._window = window
        window.frameSwapped.connect(self.started, Qt.ConnectionType.QueuedConnection)

    @Slot()
    @guarded
    def started(self) -> None:
        window, self._window = self._window, None
        if window is None:
            return
        window.frameSwapped.disconnect(self.started)
        mark_started(self._settings)

    @Slot(str)
    @guarded
    def report(self, kind: str) -> None:
        record_failure(self._settings, kind)
        self._tell(FAILURE_TEXTS.get(str(kind), FAILURE_TEXTS[FAILED_INSTALL]))

    def _tell(self, text: str) -> None:
        if self._told or not text:
            return
        self._told = True
        self._toast(text)
