"""Asking for the next chapter while reading (no Qt): the widget reader's
``_maybe_prefetch_next``, ``_resolve_next_chapter_entry``,
``_queue_prefetch``, ``_maybe_prefetch_fallback`` and
``_on_check_complete``.

With the setting on, opening a chapter of a series in manual mode asks
for the cached chapter with the lowest number above it, unless it is
downloaded. A cached list that stops at or before the open chapter may
be stale: one forced check per opened chapter refreshes it, and its
completion tries again. Every failure is quiet: a prefetch never
disturbs reading.

One check waits at a time. Its completion acts for the chapter being read
then, with the same rules: the chapter it was made for, or another chapter
of that series (its list was just refreshed); a chapter of another series
whose own check was held back meanwhile gets that check now, and nothing
is asked for any other.
"""

from __future__ import annotations

import logging
from typing import Any

from ..core import chapter_download
from .chapters import sort_key

logger = logging.getLogger("memanga.gui.quick")

SKIP = object()


def next_entry(state: Any, title: str, chapter: str) -> Any:
    """The cached chapter entry with the lowest number above ``chapter``;
    None when the list is missing or ends at or before it (it may be
    stale); SKIP when ``chapter`` has no number or that entry is
    downloaded."""
    available = state.get_available_chapters(title)
    if not available:
        return None
    current = sort_key(chapter)
    if current is None:
        return SKIP
    best_key, best = None, None
    for entry in available:
        if not isinstance(entry, dict):
            continue
        key = sort_key(entry.get("number"))
        if key is None or key <= current:
            continue
        if best_key is None or key < best_key:
            best_key, best = key, entry
    if best is None:
        return None
    downloaded = {str(c) for c in state.get_downloaded_chapters(title) or []}
    if str(best.get("number")) in downloaded:
        return SKIP
    return best


class Prefetch:
    """The next-chapter prefetch of one reader."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller
        # The request id of the forced check waiting for its completion,
        # and the last chapter one was made for ("<title>:<chapter>").
        self._waiting: str | None = None
        self._attempted: str | None = None
        # (title, chapter) of the waiting check, and the last chapter whose
        # own check was held back because one was waiting.
        self._pending: tuple[str, str] | None = None
        self._held: tuple[str, str] | None = None

    def run(self, manga: dict | None, chapter: str) -> None:
        """A chapter of ``manga`` opened: ask for the next one when the
        setting and the series allow it."""
        try:
            title = self._eligible(manga, chapter)
            if not title:
                return
            chapter = str(chapter)
            self._held = None
            entry = next_entry(self._controller.state, title, chapter)
            if entry is SKIP:
                return
            if entry is None:
                self._fallback(manga, title, chapter)
                return
            self._request(manga, entry)
        except Exception:
            logger.debug("The next chapter could not be prefetched", exc_info=True)

    def on_check_complete(self, payload: Any, manga: dict | None, chapter: str) -> bool:
        """A check finished: True when it was this reader's forced check.
        The prefetch then acts for ``manga`` and ``chapter``, the chapter
        being read now (None and "": none), when the rules still allow it."""
        try:
            if self._waiting is None or not isinstance(payload, dict):
                return False
            if payload.get("request_id") != self._waiting:
                return False
            pending, held = self._pending, self._held
            self._waiting = self._pending = self._held = None
            title = self._eligible(manga, chapter)
            if not title:
                return True
            current = (title, str(chapter))
            if pending is not None and pending[0] == title:
                # The series' list was just refreshed: the chapter being
                # read now, with no second check for it.
                self._attempted = f"{title}:{current[1]}"
                entry = next_entry(self._controller.state, title, current[1])
                if entry is not None and entry is not SKIP:
                    self._request(manga, entry)
            elif held == current:
                self.run(manga, current[1])  # its own check, held back
            return True
        except Exception:
            logger.debug("The prefetch's check could not be followed", exc_info=True)
            return False

    # ── internals ───────────────────────────────────────────────────

    def _eligible(self, manga: dict | None, chapter: str) -> str:
        """The series' title when a prefetch for ``chapter`` is allowed
        (the setting on, the series in manual mode, online); else ""."""
        if not self._controller.config.reader_prefetch_enabled:
            return ""
        if not manga or not chapter or (manga.get("mode") or "auto") != "manual":
            return ""
        title = manga.get("title", "")
        if not title or self._offline():
            return ""
        return title

    def _offline(self) -> bool:
        network = getattr(self._controller, "network", None)
        return network is not None and not network.is_online

    def _request(self, manga: dict, entry: dict) -> None:
        number = str(entry.get("number", ""))
        if not number:
            return
        controller = self._controller
        if controller.state.is_chapter_downloaded(manga.get("title", ""), number):
            return
        if not (entry.get("url") or entry.get("source_url")):
            return
        options = {**chapter_download.delivery_options(controller, manga),
                   # Fetched to be read next: it stays on disk, and the
                   # user did not ask for it by hand.
                   "delete_after_send": False, "explicit": False}
        chapter_download.request_chapter(controller, manga, entry, options)

    def _fallback(self, manga: dict, title: str, chapter: str) -> None:
        key = f"{title}:{chapter}"
        if self._attempted == key or self._offline():
            return
        if self._waiting is not None:
            self._held = (title, chapter)  # checked once the waiting one is in
            return
        self._waiting = self._attempted = key
        self._pending = (title, chapter)
        controller = self._controller
        try:
            controller.worker.check_updates([manga], controller.state, controller.config,
                                            force=True, request_id=key)
        except Exception:
            self._waiting = self._pending = None
            logger.debug("The prefetch's check could not be started", exc_info=True)
