"""Which window chrome a run uses, decided once before the window is made.

The system frame (``WindowChrome``, "native") is never removed. The
config key ``gui.native_title_bar`` is read by presence: true is the
system's title bar, false MeManga's own, a missing key this system's
default. The first of these decides, in this order:

1. ``MEMANGA_WINDOW_CHROME``: ``native`` gives the system frame, ``custom``
   the backend where one exists (points 2 to 6 are skipped);
2. the key is true: the system frame;
3. a failure is recorded in the application settings (``chrome/failed``),
   or the last start that tried the backend did not reach its first frame
   (the ``chrome/starting`` marker is set): the system frame, even when
   the key is false, so a broken title bar can never lock a user out (a
   start whose window could not draw at all clears the marker: that is
   not the title bar's failure, see ``launch.DrawWatch``);
4. the platform has no backend: the system frame;
5. the key is false: the backend;
6. the default of the platform and its window system (``default_for``).

A backend that cannot be made or installed leaves the system frame and
is recorded. One missing from the build leaves it for that run only:
nothing is recorded, so a fixed build tries again. A backend becomes a default only after it passed on that system
(Linux on X11 so far); elsewhere the setting turns it on.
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
# The backend is not in this build (never recorded: not the session's fault).
FAILED_MISSING = "missing"

# (platform key, window system) -> the chrome used while the key is
# missing; any other pair gets the system frame. The window system is
# ``QGuiApplication.platformName()`` ("xcb", "wayland", "windows",
# "cocoa", "offscreen"...).
DEFAULTS = {("linux", "xcb"): CUSTOM}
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
    FAILED_MISSING: ("MeManga's own title bar is missing from this build, so the system title "
                     "bar is used."),
}


def platform_key(platform: str) -> str:
    """``sys.platform`` as a key of ``DEFAULTS`` and ``BACKENDS``."""
    return "linux" if str(platform).startswith("linux") else str(platform)


def has_backend(platform: str) -> bool:
    """Whether ``platform`` has a custom chrome at all (the setting's row
    is shown only then)."""
    return platform_key(platform) in BACKENDS


def default_for(platform: str, session: str) -> str:
    """The chrome of ``platform`` under the window system ``session``
    while the config key is missing."""
    return DEFAULTS.get((platform_key(platform), str(session or "")), NATIVE)


def decide(platform: str, session: str, env: Mapping[str, str] | None, choice: bool | None,
           failed: bool, starting: bool) -> tuple[str, str]:
    """``(mode, reason)``: "native" or "custom", and why (``REASON_*``).
    ``choice`` is the config key: True, False or None (missing). No side
    effects."""
    backend = platform_key(platform) in BACKENDS
    forced = str((env or {}).get(ENV, "")).strip().lower()
    if forced == NATIVE:
        return NATIVE, REASON_ENV
    if forced == CUSTOM:
        return (CUSTOM, REASON_ENV) if backend else (NATIVE, REASON_NO_BACKEND)
    if choice is True:
        return NATIVE, REASON_SETTING
    if failed:
        return NATIVE, REASON_FAILED
    if starting:
        return NATIVE, REASON_CRASHED
    if not backend:
        return NATIVE, REASON_NO_BACKEND
    if choice is False:
        return CUSTOM, REASON_SETTING
    return default_for(platform, session), REASON_DEFAULT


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


def config_choice(config: Any) -> bool | None:
    """The config key: True, False, or None when it is missing or not a
    true/false value."""
    if config is None:
        return None
    try:
        value = config.get(CONFIG_KEY, None)
    except Exception:
        logger.exception("%s could not be read", CONFIG_KEY)
        return None
    return value if isinstance(value, bool) else None


def effective_native(platform: str, session: str, config: Any, settings: Any) -> bool:
    """What the "Use the system title bar" switch shows: on when the key
    is true, when a failure is recorded, or when the key is missing and
    the system frame is this system's default. The environment switch is
    not read (it overrides a run, not the stored choice)."""
    choice = config_choice(config)
    if choice is True or recorded_failure(settings):
        return True
    if choice is False:
        return False
    return default_for(platform, session) == NATIVE


def _load(path: str) -> type:
    module, _, name = path.partition(":")
    return getattr(importlib.import_module(module), name)


def backend_problem(platform: str, *, load: Callable[[str], type] = _load) -> str:
    """Why the backend of ``platform`` cannot be imported, in one line
    ("<module>: <error type>: <message>"); "" when it loads or the
    platform has none. The class is not made and no setting is touched."""
    path = BACKENDS.get(platform_key(platform))
    if path is None:
        return ""
    try:
        load(path)
    except Exception as error:
        message = " ".join(str(error).split())
        return f"{path.partition(':')[0]}: {type(error).__name__}: {message}"
    return ""


def _failed_install(settings: Any) -> WindowChrome:
    mark_started(settings)
    record_failure(settings, FAILED_INSTALL)
    chrome = WindowChrome()
    chrome.fallback = FAILED_INSTALL
    return chrome


def make(platform: str, session: str, env: Mapping[str, str] | None, config: Any,
         settings: Any, *, load: Callable[[str], type] = _load) -> WindowChrome:
    """The chrome of this run. A marker left by a start that did not reach
    its first frame is cleared and, unless the environment forces the
    backend, recorded as a failure; the native chrome then says why in
    ``fallback``. A backend missing from the build (an ImportError) is
    logged in one line and replaced by the native one for this run only;
    one that fails otherwise or cannot be made is logged, recorded and
    replaced."""
    starting = is_starting(settings)
    mode, reason = decide(platform, session, env, config_choice(config),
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
        cls = load(BACKENDS[platform_key(platform)])
    except ImportError as error:
        # A fault of the build, not of this session: nothing is recorded,
        # so the next start (a fixed build) decides again.
        logger.error("The window chrome backend is not in this build: %s", error)
        mark_started(settings)
        chrome = WindowChrome()
        chrome.fallback = FAILED_MISSING
        return chrome
    except Exception:
        logger.exception("The window chrome backend could not be made")
        return _failed_install(settings)
    try:
        return cls()
    except Exception:
        logger.exception("The window chrome backend could not be made")
        return _failed_install(settings)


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
