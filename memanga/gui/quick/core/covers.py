"""Covers for the Qt Quick interface: which covers are on disk, the fetch
of missing ones, the MangaDex repair of broken cover URLs and the backfill
of titles without one.

QML asks :meth:`Covers.key` for a cover URL: a key names the cached file
for the image provider, "" shows the placeholder (and asks for the
download). ``revision`` changes when covers arrived, so bindings ask again.

Runs on the GUI thread; the repair and the backfill run as worker tasks,
as in the widget interface. No exception leaves a timer slot.
"""

from __future__ import annotations

import logging
import time
import zlib
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

BACKFILL_START_MS = 5000
BACKFILL_RECOVER_MS = 500
BACKFILL_PAUSE_S = 1.0
BUMP_MS = 50
FETCH_SIZE = (170, 210)


def hue_for(title: str) -> int:
    """The placeholder hue of a title, 0-359."""
    return zlib.crc32(str(title).encode("utf-8")) % 360


def letter_for(title: str) -> str:
    """The first letter or digit of a title, upper-cased; "" when there is
    none."""
    for char in str(title):
        if char.isalnum():
            upper = char.upper()
            # "ß" becomes "SS": keep one character.
            return upper if len(upper) == 1 else char
    return ""


# QmlElement must be the outer decorator: it registers what the inner one
# set up.
@QmlElement
@QmlUncreatable("Covers is provided by App")
class Covers(QObject):
    """Asked by URL whether a cover is ready; fetches, repairs and fills in
    covers as the widget interface does."""

    changed = Signal()

    def __init__(self, controller: Any = None, cache: Any = None,
                 parent: QObject | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__(parent)
        self._controller = controller
        self._cache = cache
        self._sleep = sleep
        self._revision = 0
        # URL -> key of covers known to be on disk (GUI thread only).
        self._ready: dict[str, str] = {}
        # Cover URLs already tried to replace after a failed fetch, once
        # per URL per session (the widget's `_cover_fallback_attempted`).
        self._fallback_attempted: set = set()
        self._bump_timer = self._single_shot(BUMP_MS, self._bump)
        self._start_timer = self._single_shot(BACKFILL_START_MS, self._backfill_slot)
        self._recover_timer = self._single_shot(BACKFILL_RECOVER_MS, self._backfill_slot)

    def _single_shot(self, interval: int, slot: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(interval)
        timer.timeout.connect(slot)
        return timer

    def _get_revision(self) -> int:
        return self._revision

    revision = Property(int, _get_revision, notify=changed)

    # ── asked by QML ────────────────────────────────────────────────

    @Slot(str, result=str)
    def key(self, url: str) -> str:
        """The key of ``url``'s cached cover, or "" (none yet: the
        download is asked for, once)."""
        if not url or not isinstance(url, str) or self._cache is None:
            return ""
        known = self._ready.get(url)
        if known is not None:
            return known
        if self._cache.has(url):
            known = self._cache.key_for(url)
            self._ready[url] = known
            return known
        # The cache refuses repeats and URLs that failed this session.
        self._cache.request(url, FETCH_SIZE)
        return ""

    @Slot(str, result=int)
    def hue(self, title: str) -> int:
        return hue_for(title)

    @Slot(str, result=int)
    def letter(self, title: str) -> int:
        """The code point of the title's letter; 0 for none."""
        letter = letter_for(title)
        return ord(letter) if letter else 0

    # ── the run ─────────────────────────────────────────────────────

    def start(self) -> None:
        """The backfill runs ``BACKFILL_START_MS`` after start."""
        if self._controller is not None:
            self._start_timer.start()

    def stop(self) -> None:
        for timer in (self._bump_timer, self._start_timer, self._recover_timer):
            timer.stop()

    def _closing(self) -> bool:
        return self._controller is None or self._controller.is_closing()

    # ── bus handlers, subscribed by the controller ──────────────────

    def on_cover_fetch_request(self, data) -> None:
        if self._closing() or self._controller.worker is None:
            return
        self._controller.worker.fetch_cover(data["url"], data.get("size", FETCH_SIZE),
                                            self._cache)

    def on_cover_loaded(self, data) -> None:
        if self._controller is None:
            return
        if data.get("error"):
            self._repair(data)
            return
        url = data.get("url")
        if url and self._cache is not None:
            self._ready[url] = self._cache.key_for(url)
            if not self._bump_timer.isActive():
                self._bump_timer.start()

    def on_network_recovered(self) -> None:
        if not self._closing():
            self._recover_timer.start()

    # ── repair and backfill (ported from the widget interface) ──────

    def _repair(self, data) -> None:
        """A stored cover URL no longer downloads (dead CDN link, hotlink
        block, non-image response): look for a replacement on MangaDex.
        Tried at most once per URL per session; skipped when the lookup is
        not allowed (issue #337), so allowing it later still works."""
        if not data.get("error") or data.get("offline"):
            return
        from ...cover_fallback import mangadex_fallback_allowed
        controller = self._controller
        if not mangadex_fallback_allowed(controller.config):
            return
        url = data.get("url") or ""
        if not url or url in self._fallback_attempted:
            return
        self._fallback_attempted.add(url)
        titles = [
            m.get("title") for m in controller.config.get("manga", [])
            if m.get("title") and m.get("cover_url") == url
        ]
        if not titles:
            return  # transient cover (search result): nothing to repair

        def _task():
            from ...cover_fallback import fetch_mangadex_cover
            for t in titles:
                if controller.is_closing():
                    return
                # Re-check per title: MangaDex may have been turned off
                # since this task was queued (issue #337). Forget the
                # attempt so allowing it again can still repair the URL.
                if not mangadex_fallback_allowed(controller.config):
                    self._fallback_attempted.discard(url)
                    return
                try:
                    cover = fetch_mangadex_cover(t)
                except Exception:
                    cover = None
                if not cover or cover == url:
                    continue

                def _mutate(entry, _cover=cover):
                    if entry.get("cover_url") != url:
                        return False  # someone else already replaced it
                    entry["cover_url"] = _cover
                    return True

                if controller.config.update_manga(t, _mutate):
                    controller.events.publish(
                        "library_updated", {"title": t, "action": "cover"}
                    )

        controller.worker.submit_task(_task)

    def backfill(self) -> None:
        """Look up covers for library entries without one, via MangaDex,
        one title at a time with a pause between requests. Entries marked
        ``cover_lookup_failed`` are skipped (the flag clears on a rename)."""
        controller = self._controller
        if self._closing():
            return
        # Offline every title would be marked failed; the network's
        # return runs this again.
        network = controller.network
        if network is not None and not network.is_online:
            return
        # MangaDex off in Sources or the lookup off in Settings (issue
        # #337): don't contact MangaDex and don't mark anything failed.
        from ...cover_fallback import mangadex_fallback_allowed
        if not mangadex_fallback_allowed(controller.config):
            return
        missing = [
            m for m in controller.config.get("manga", [])
            if not m.get("cover_url") and not m.get("cover_lookup_failed")
        ]
        titles = [m.get("title", "") for m in missing if m.get("title")]
        if not titles:
            return
        sleep = self._sleep

        def _task():
            from ...cover_fallback import fetch_mangadex_cover

            for t in titles:
                # Re-check per title: MangaDex may have been turned off
                # while this pass runs (issue #337). Stop without marking
                # the remaining titles failed. Closing stops it too.
                if (controller.is_closing()
                        or not mangadex_fallback_allowed(controller.config)):
                    return
                try:
                    cover = fetch_mangadex_cover(t)
                except Exception:
                    cover = None

                def _mutate(entry, _cover=cover):
                    if _cover:
                        if entry.get("cover_url"):
                            return False  # someone else already filled it
                        entry["cover_url"] = _cover
                        entry.pop("cover_lookup_failed", None)
                        return True
                    # Negative result: not asked again on later launches.
                    entry["cover_lookup_failed"] = True
                    return True

                updated = controller.config.update_manga(t, _mutate)
                if updated and cover:
                    controller.events.publish("library_updated", {"title": t})
                # Small throttle between API calls.
                sleep(BACKFILL_PAUSE_S)

        controller.worker.submit_task(_task)

    # ── timer slots (never raise) ───────────────────────────────────

    def _bump(self) -> None:
        try:
            self._revision += 1
            self.changed.emit()
        except Exception:
            logger.exception("Refreshing the covers failed")

    def _backfill_slot(self) -> None:
        try:
            self.backfill()
        except Exception:
            logger.exception("The cover backfill failed to start")
