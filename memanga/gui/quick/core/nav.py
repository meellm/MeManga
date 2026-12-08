"""Where the interface is: the current page, its parameters and the back
rules. Every change of destination goes through a slot here; QML only
shows the result (``Shell/PageHost.qml``) and calls the slots.

Pages register an ``activate(params)`` and a ``deactivate()`` hook (the
widget interface's ``on_show`` / ``on_hide``). A failing hook is logged and
never blocks the change.
"""

from __future__ import annotations

import logging
from typing import Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from .guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGES = ("library", "detail", "search", "downloads", "sources", "settings",
         "notifications", "reader")
TABS = ("library", "search", "downloads", "sources", "settings")
TOP_LEVEL = ("library", "search", "downloads", "sources", "settings", "notifications")
SETTINGS_TABS = ("general", "reader", "kindle", "trackers", "advanced", "about")
BACK_PAGES = ("reader", "detail", "notifications")

Activate = Callable[[dict], object]
Deactivate = Callable[[], object]


@QmlElement
@QmlUncreatable("Created by the application")
class Nav(QObject):
    """The current destination. ``changed`` is emitted once per change."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._page = "library"
        self._key = ""
        self._chapter = ""
        self._settings_tab = "general"
        self._serial = 0
        # The destination notifications was entered from: (page, key, chapter).
        self._return: tuple[str, str, str] | None = None
        self._activate: dict[str, Activate] = {}
        self._deactivate: dict[str, Deactivate] = {}

    # ── what QML reads ──────────────────────────────────────────────

    def _get_page(self) -> str:
        return self._page

    def _get_tab(self) -> str:
        if self._page in ("detail", "reader"):
            return "library"
        return self._page if self._page in TABS else ""

    def _get_manga_key(self) -> str:
        return self._key

    def _get_chapter(self) -> str:
        return self._chapter

    def _get_settings_tab(self) -> str:
        return self._settings_tab

    def _get_can_go_back(self) -> bool:
        return self._page in BACK_PAGES

    def _get_serial(self) -> int:
        return self._serial

    page = Property(str, _get_page, notify=changed)
    tab = Property(str, _get_tab, notify=changed)
    mangaKey = Property(str, _get_manga_key, notify=changed)
    chapter = Property(str, _get_chapter, notify=changed)
    settingsTab = Property(str, _get_settings_tab, notify=changed)
    canGoBack = Property(bool, _get_can_go_back, notify=changed)
    serial = Property(int, _get_serial, notify=changed)

    # ── requests ────────────────────────────────────────────────────

    @Slot(str)
    def go(self, page: str) -> None:
        """Open a top-level page; other names are ignored."""
        if page not in TOP_LEVEL:
            logger.warning("Navigation to %r ignored: not a top-level page", page)
            return
        self._change(page, "", "", self._settings_tab)

    @Slot(str)
    def openDetail(self, key: str) -> None:
        if not key:
            return
        self._change("detail", key, "", self._settings_tab)

    @Slot(str, str)
    def openReader(self, key: str, chapter: str) -> None:
        if not key or not chapter:
            return
        self._change("reader", key, chapter, self._settings_tab)

    @Slot(str)
    def openSettings(self, tab: str) -> None:
        """Open settings on ``tab``; an unknown or empty name keeps the
        current tab."""
        settings_tab = tab if tab in SETTINGS_TABS else self._settings_tab
        self._change("settings", "", "", settings_tab)

    @Slot()
    def back(self) -> None:
        """Reader to its series, detail to the library, notifications to
        where it was opened from; elsewhere nothing."""
        if self._page == "reader":
            if self._key:
                self._change("detail", self._key, "", self._settings_tab)
            else:
                self._change("library", "", "", self._settings_tab)
        elif self._page == "detail":
            self._change("library", "", "", self._settings_tab)
        elif self._page == "notifications":
            page, key, chapter = self._return or ("library", "", "")
            if page not in PAGES or page == "notifications":
                page, key, chapter = "library", "", ""
            elif page == "detail" and not key:
                page = "library"
            elif page == "reader" and not (key and chapter):
                page, key, chapter = ("detail", key, "") if key else ("library", "", "")
            self._change(page, key, chapter, self._settings_tab)

    # ── page hooks ──────────────────────────────────────────────────

    def register(self, page: str, activate: Activate | None = None,
                 deactivate: Deactivate | None = None) -> None:
        """Set the hooks of ``page`` (one of each; a later call replaces
        them, None removes one)."""
        if page not in PAGES:
            raise ValueError(f"unknown page {page!r}")
        for hooks, hook in ((self._activate, activate), (self._deactivate, deactivate)):
            if hook is None:
                hooks.pop(page, None)
            else:
                hooks[page] = hook

    @guarded
    def _call_hook(self, hook: Callable, *args) -> None:
        hook(*args)

    # ── internals ───────────────────────────────────────────────────

    def _change(self, page: str, key: str, chapter: str, settings_tab: str) -> None:
        if (page, key, chapter, settings_tab) == (
                self._page, self._key, self._chapter, self._settings_tab):
            return
        old = self._page
        if page != old and old in self._deactivate:
            self._call_hook(self._deactivate[old])
        if page == "notifications" and old != "notifications":
            self._return = (old, self._key, self._chapter)
        self._page = page
        self._key = key
        self._chapter = chapter
        self._settings_tab = settings_tab
        self._serial += 1
        if page in self._activate:
            self._call_hook(self._activate[page], {
                "mangaKey": key, "chapter": chapter, "settingsTab": settings_tab})
        self.changed.emit()
