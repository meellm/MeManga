"""Covers for the Qt Quick interface: which covers are on disk, the fetch
of missing ones, the cover images QML shows, the MangaDex repair of broken
cover URLs and the backfill of titles without one.

QML asks :meth:`Covers.key` for a cover URL: a key names the cached file,
"" means the placeholder (and asks for the download). The ``Cover``
control builds an image id from it and asks :meth:`Covers.file` for the
image: worker threads render it (scaled, cropped, rounded) to a PNG file in
a per-run folder, and QML loads that plain file. No Python runs in Qt's
image loading thread, so the GUI thread never waits on it while holding
the interpreter lock. ``revision`` changes when covers arrived or images
were rendered, so bindings ask again.

Runs on the GUI thread, except :meth:`Covers._render` (a render worker:
files, QImage and the event bus only). The repair and the backfill run as
worker tasks, as in the widget interface. No exception leaves a timer
slot.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..providers import cover_maths, image_readers

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

BACKFILL_START_MS = 5000
BACKFILL_RECOVER_MS = 500
BACKFILL_PAUSE_S = 1.0
BUMP_MS = 50
FETCH_SIZE = (170, 210)
RENDER_WORKERS = 2
RENDER_KEPT = 3000  # rendered files kept in the folder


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


def _mangadex_url(manga: dict) -> str:
    """The first MangaDex series address of a library entry, or ""."""
    urls = [manga.get("url")] + [s.get("url") for s in manga.get("sources") or ()
                                 if isinstance(s, dict)]
    return next((str(u) for u in urls if u and "mangadex.org/title/" in str(u)), "")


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
                 sleep: Callable[[float], None] = time.sleep,
                 render_dir: Path | None = None, executor: Any = None) -> None:
        super().__init__(parent)
        # GUI thread, before the render pool: image_readers' notes.
        image_readers.warm_image_loader()
        self._controller = controller
        self._cache = cache
        self._sleep = sleep
        self._revision = 0
        # Rendering (GUI thread state). Ids -> file paths; a file name
        # carries a serial, so a re-rendered id gets a new URL and QML's
        # image cache never serves the old picture.
        self._render_dir = Path(render_dir) if render_dir is not None else None
        self._path_for_key = getattr(cache, "path_for_key", None)
        self._executor = executor
        self._own_executor = False
        self._stopped = False
        self._serial = 0
        self._pending: dict[str, str] = {}
        self._rendered: OrderedDict[str, str] = OrderedDict()
        self._failed: set[str] = set()
        # Pending ids whose result is out of date (their cover arrived).
        self._outdated: set[str] = set()
        if self._render_dir is not None:
            self._empty_render_dir()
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

    @Slot(str, result=str)
    def file(self, image_id: str) -> str:
        """The file URL of the image ``image_id`` names, or "" while it is
        being rendered (``revision`` changes when it is ready), when it
        failed, and for an invalid id."""
        if (self._render_dir is None or self._controller is None or self._stopped
                or not isinstance(image_id, str)):
            return ""
        path = self._rendered.get(image_id)
        if path is not None:
            return QUrl.fromLocalFile(path).toString()
        if image_id in self._pending or image_id in self._failed:
            return ""
        spec = cover_maths.parse(image_id)
        if spec is None or self._closing():
            return ""
        self._serial += 1
        name = f"{hashlib.sha1(image_id.encode('utf-8')).hexdigest()}-{self._serial}.png"
        path = str(self._render_dir / name)
        self._pending[image_id] = path
        try:
            self._get_executor().submit(self._render, image_id, spec, path,
                                        self._controller.events)
        except Exception:
            # A stopped executor: nothing more is rendered this run.
            self._pending.pop(image_id, None)
            logger.debug("Cover render not started for %s", image_id, exc_info=True)
        return ""

    @Slot(int, bool, result=str)
    def tint(self, hue: int, dark: bool) -> str:
        """The placeholder's first band colour, shown under the image."""
        return cover_maths.band_color(int(hue) % 360, bool(dark))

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
        self._stopped = True
        executor = self._executor
        if executor is not None and hasattr(executor, "shutdown"):
            executor.shutdown(wait=False, cancel_futures=True)

    def reload(self) -> None:
        """The library was replaced in place: covers that failed and the
        URLs already tried to replace are tried again; covers on disk and
        the rendered images stay."""
        if self._stopped:
            return
        self._failed.clear()
        self._fallback_attempted.clear()
        self._schedule_bump()

    def forget_cached(self) -> None:
        """The cover cache was emptied: the keys known to be on disk and
        the images drawn from them are forgotten; covers are fetched and
        drawn again when shown."""
        if self._stopped:
            return
        self._ready.clear()
        self._forget_renders("u/")
        self._schedule_bump()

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
            key = self._cache.key_for(url)
            self._ready[url] = key
            self._forget_renders(f"u/{key}/")
            self._schedule_bump()

    def on_cover_rendered(self, data) -> None:
        """A render worker finished ``data["id"]`` (``ok`` False: failed)."""
        if not isinstance(data, dict):
            return
        image_id = data.get("id")
        path = self._pending.pop(image_id, None)
        if path is None:
            return
        if image_id in self._outdated:
            # Drawn before its cover arrived: asked for again.
            self._outdated.discard(image_id)
            _remove(path)
            self._schedule_bump()
            return
        if not data.get("ok"):
            self._failed.add(image_id)
            return
        self._rendered[image_id] = path
        while len(self._rendered) > RENDER_KEPT:
            _old_id, old_path = self._rendered.popitem(last=False)
            _remove(old_path)
        self._schedule_bump()

    def on_network_recovered(self) -> None:
        if not self._closing():
            self._recover_timer.start()

    # ── rendering ───────────────────────────────────────────────────

    def _get_executor(self) -> Any:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=RENDER_WORKERS,
                                                thread_name_prefix="memanga-cover")
            self._own_executor = True
        return self._executor

    def _render(self, image_id: str, spec: Any, path: str, events: Any) -> None:
        """Worker thread: draw the image, write it next to its final name,
        then move it there, and report on the bus."""
        part = path + ".part"
        ok = False
        try:
            image = cover_maths.render(spec, self._path_for_key)
            if image.isNull() or not image.save(part, "PNG"):
                raise OSError(f"could not write {part}")
            os.replace(part, path)
            ok = True
        except Exception:
            logger.debug("Cover image %s could not be rendered", image_id, exc_info=True)
            _remove(part)
        events.publish("cover_rendered", {"id": image_id, "ok": ok})

    def _forget_renders(self, prefix: str) -> None:
        """Forget the images of ids starting with ``prefix``: drawn before
        their cover arrived, they are drawn again when asked."""
        for image_id in [i for i in self._rendered if i.startswith(prefix)]:
            _remove(self._rendered.pop(image_id))
        self._failed = {i for i in self._failed if not i.startswith(prefix)}
        self._outdated.update(i for i in self._pending if i.startswith(prefix))

    def _empty_render_dir(self) -> None:
        """The folder is a per-run cache: created, and emptied of an
        earlier run's files."""
        try:
            self._render_dir.mkdir(parents=True, exist_ok=True)
            for entry in self._render_dir.iterdir():
                if entry.is_file():
                    _remove(str(entry))
        except OSError:
            logger.warning("The cover render folder %s is not usable", self._render_dir,
                           exc_info=True)
            self._render_dir = None

    def _schedule_bump(self) -> None:
        if not self._bump_timer.isActive():
            self._bump_timer.start()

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
        ``cover_lookup_failed`` are skipped (the flag clears on a rename).
        A stored MangaDex link banner (``is_link_banner``) counts as no
        cover; it is looked up on the series' own MangaDex address."""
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
        from ...cover_fallback import is_link_banner, mangadex_fallback_allowed
        if not mangadex_fallback_allowed(controller.config):
            return
        missing = [
            m for m in controller.config.get("manga", [])
            if (not m.get("cover_url") or is_link_banner(m.get("cover_url")))
            and not m.get("cover_lookup_failed")
        ]
        titles = [m.get("title", "") for m in missing if m.get("title")]
        if not titles:
            return
        # Banners: the series' MangaDex address, where the API has its cover.
        banners = {m["title"]: _mangadex_url(m) for m in missing
                   if m.get("title") and m.get("cover_url")}
        sleep = self._sleep

        def _task():
            from ...cover_fallback import fetch_mangadex_cover, find_cover

            for t in titles:
                # Re-check per title: MangaDex may have been turned off
                # while this pass runs (issue #337). Stop without marking
                # the remaining titles failed. Closing stops it too.
                if (controller.is_closing()
                        or not mangadex_fallback_allowed(controller.config)):
                    return
                try:
                    if banners.get(t):
                        cover = find_cover(controller.config, "mangadex.org", banners[t], t)
                    else:
                        cover = fetch_mangadex_cover(t)
                except Exception:
                    cover = None
                if is_link_banner(cover):
                    cover = None

                def _mutate(entry, _cover=cover):
                    if _cover:
                        current = entry.get("cover_url")
                        if current and not is_link_banner(current):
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


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
