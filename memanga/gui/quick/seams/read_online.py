"""Reading a chapter online, without downloading it: the setting, whether
a listed chapter can be read so, and opening it as a folder of pages the
reader shows like a saved chapter.

The setting is the config key ``reader.read_online`` (on by default). A
chapter can be read online with the setting on, the network up and an
address in its listed entry. :class:`SourceReadOnline` fetches its pages
from its source with the engine's chapter download into the open
library's own cache folder; nothing is saved to the download folder and
nothing is recorded as downloaded. Its folders are deleted on a
background thread only.
"""

from __future__ import annotations

import itertools
import logging
import os
import re
import secrets
import shutil
import stat
import threading
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from PySide6.QtCore import QTimer

# Looked up here at each use, so ``_cache_location`` can be replaced on
# this module.
from ..core.cache_paths import cache_location as _cache_location
from ..core.cache_paths import namespace

logger = logging.getLogger("memanga.gui.quick")

SETTING = "reader.read_online"
EVENT = "read_online_changed"
# Published from the fetch's thread; forwarded on the GUI thread.
PROGRESS_EVENT = "read_online_progress"
PROGRESS_MS = 100
PAGE_EVENT = "read_online_page"
OFFLINE = "You're offline. This chapter is not on this device."
NOT_OPENED = "This chapter could not be opened online."
NO_CONNECTION = ("This chapter could not be opened online. Check your connection and try "
                 "again.")
# The reader's own fetch budget: a page that fails is asked twice in the
# first fetch and once more in one retry pass (a download to disk: three
# times, then three passes). A reader waits on screen; what is still
# missing after that gets its Retry.
PAGE_ATTEMPTS = 2
RETRY_ROUNDS = 1
# Published by the network check when the network goes: every running
# fetch is stopped and answered at once.
OFFLINE_EVENT = "network_offline"
# What a download error says when it wraps a lost connection without
# keeping it as its cause.
CONNECTION_WORDS = ("ConnectionPool", "Max retries exceeded", "timed out")
ROOT_NAME = "online"
# A clear of many folders gives the interpreter and the disk to the window
# for a moment after each removed folder, from the SWEEP_PAUSE_FROM-th on:
# a usual cache (or the first open's sweep of a few leftovers) stays
# instant, a very large one costs 2 ms per folder.
SWEEP_PAUSE_S = 0.002
SWEEP_PAUSE_FROM = 8

# done(token, folder)
Done = Callable[[int, Path], None]
# failed(token, text)
Failed = Callable[[int, str], None]
# defer(milliseconds, callback)
Defer = Callable[[int, Callable[[], None]], None]
# progress(token, current, total)
Progress = Callable[[int, int, int], None]
# page(token, index, total, path, width, height): one page, ``index`` from 0;
# 0, 0 when its size is not known
Page = Callable[[int, int, int, Path, int, int], None]
# ended(token, text)
Ended = Callable[[int, str], None]
# run(fn, done(result), failed(error)): background work, answers on the GUI thread
Run = Callable[[Callable[[], Any], Callable[[Any], None], Callable[[BaseException], None]], Any]


class ReadOnline(Protocol):
    """``open`` returns a token and answers later through ``done(token,
    folder)`` or ``failed(token, text)``; ``page`` gets each page as it
    arrives, before that answer, and ``ended(token, text)`` answers instead
    of ``failed`` when the chapter broke off after a page: its folder stays,
    to be released like a whole one. ``first`` is the index of the page
    wanted first (a saved place); the pages are fetched from it on.
    ``cancel`` drops a pending answer;
    ``release`` deletes a folder ``open`` gave once its pages are let go
    (in the background);
    ``cache_bytes`` and ``clear_cache`` measure and empty the cache of
    chapters read online (background work: never on the GUI thread);
    ``stop_all`` stops every open when the app closes."""

    def enabled(self) -> bool: ...

    def set_enabled(self, on: bool) -> BaseException | None: ...

    def can_read(self, manga: dict, entry: dict) -> bool: ...

    def source_of(self, manga: dict, entry: dict) -> str: ...

    def open(self, manga: dict, entry: dict, done: Done, failed: Failed, *,
             progress: Progress | None = None, page: Page | None = None,
             ended: Ended | None = None, first: int = 0) -> int: ...

    def cancel(self, token: int) -> None: ...

    def release(self, folder: Path) -> None: ...

    def cache_bytes(self) -> int: ...

    def clear_cache(self) -> None: ...

    def stop_all(self) -> None: ...


def _later(ms: int, callback: Callable[[], None]) -> None:
    QTimer.singleShot(ms, callback)


def _sweep_pause() -> None:
    time.sleep(SWEEP_PAUSE_S)


def _primary(manga: dict) -> str:
    sources = manga.get("sources")
    if isinstance(sources, list) and sources and isinstance(sources[0], dict):
        if sources[0].get("source"):
            return str(sources[0]["source"])
    return str(manga.get("source") or "")


class _Setting:
    """The setting, the network and the source rule."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller

    def enabled(self) -> bool:
        config = getattr(self._controller, "config", None)
        value = config.get(SETTING, True) if config is not None else True
        return value if isinstance(value, bool) else True

    def set_enabled(self, on: bool) -> BaseException | None:
        """Store the setting; a failed save leaves the old value."""
        on = bool(on)
        config = getattr(self._controller, "config", None)
        if config is None:
            return None
        old = config.get(SETTING)
        config.set(SETTING, on)
        try:
            config.save()
        except Exception as error:  # noqa: BLE001 (the caller says it)
            config.set(SETTING, old if isinstance(old, bool) else True)
            return error
        events = getattr(self._controller, "events", None)
        if events is not None:
            events.publish(EVENT, {"on": on})
        return None

    def online(self) -> bool:
        network = getattr(self._controller, "network", None)
        return network is None or bool(network.is_online)

    def can_read(self, manga: dict, entry: dict) -> bool:
        entry = entry if isinstance(entry, dict) else {}
        address = str(entry.get("url") or entry.get("source_url") or "").strip()
        return bool(address) and self.enabled() and self.online()

    def source_of(self, manga: dict, entry: dict) -> str:
        entry = entry if isinstance(entry, dict) else {}
        return str(entry.get("source") or "") or _primary(manga if isinstance(manga, dict)
                                                           else {})


def _network_check_on(config: Any) -> bool:
    """Whether the app's network check runs: ``gui.network_check``, on by
    default and read as the app reads it. A config that cannot say (no
    ``get``, or one that fails) leaves it on."""
    get = getattr(config, "get", None)
    if not callable(get):
        return True
    try:
        return bool(get("gui.network_check", True))
    except Exception:  # noqa: BLE001 (the default stands)
        return True


def _download_chapter(*args: Any, **kwargs: Any) -> Any:
    from ....downloader import download_chapter

    return download_chapter(*args, **kwargs)


# A folder of this seam: an open's chapter, "<run>-<token>", ``run`` 16
# lower-case hex digits. The names of earlier builds (a work folder
# "w<run>-<token>", plain "12" and "w12") are recognised as leftovers only.
_OWN_NAME = re.compile(r"w?(?:[0-9a-f]{16}-)?[0-9]+")
_RUN_ID = re.compile(r"[0-9a-f]{16}")


def _own_name(name: str) -> bool:
    """Whether ``name`` is one of this seam's folder names (ASCII only)."""
    return _OWN_NAME.fullmatch(name) is not None


def _showable(path: Path) -> tuple[Path, int, int]:
    """The page at ``path`` as a file the reader can show, and its size.
    Pages stay as the source sent them; only one Qt cannot read (an AVIF
    page without Qt's plugin) becomes a JPEG beside its place."""
    from ..reader.page_files import page_file_size

    size = page_file_size(path)
    if size is None:
        from ....downloader.formats.images import _image_to_jpeg_bytes

        try:
            data, width, height = _image_to_jpeg_bytes(path)
            jpeg = path.with_suffix(".jpg")
            jpeg.write_bytes(data)
            if jpeg != path:
                path.unlink(missing_ok=True)
        except Exception as error:  # noqa: BLE001 (the page stays as it is)
            logger.warning("Page %s cannot be shown: %s", path.name, error)
            return path, 0, 0
        return jpeg, width, height
    return path, size[0], size[1]


def _on_gui_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def _ignore(_value: Any = None) -> None:
    return None


class SourceReadOnline(_Setting):
    """Fetches the chapter's pages from its source with the engine's chapter
    download, as the image files the source sends, into
    ``{root}/{run}-{token}``, gives each page as it arrives and answers with
    that folder. Nothing goes to the download folder and nothing is
    recorded: the fetch gets no state and no post-processing.

    ``root`` defaults to ``online/<namespace>`` in the cache location: the
    open library's own folder; nothing outside it is listed, measured or
    deleted. Folders are deleted on a background thread only, and only one
    no open, fetch or reader owns (``_claim``).

    A folder name is used by one open of one run, once: ``run`` is this
    seam's own id (``run_id``, random by default), tokens are never handed
    out twice. A name without this run's id is a leftover nobody in this
    run owns or ever will, so any deleter may claim it at any time; a name
    with it belongs to its token. The first open of a run starts a sweep
    of the leftovers in the background and does not wait for it.

    ``fetch`` (the engine's ``download_chapter``), ``defer``, ``run``,
    ``clock``, ``pause`` (the sweep's pause between folders) and ``run_id``
    are arguments for tests. ``run`` answers the job's id, or 0 when it
    refuses the job (as ``Tasks.run``); None counts as taken."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, controller: Any = None, *, root: Path | None = None,
                 defer: Defer | None = None, run: Run | None = None,
                 fetch: Callable[..., Any] | None = None,
                 clock: Callable[[], float] | None = None,
                 pause: Callable[[], None] | None = None,
                 run_id: str | None = None) -> None:
        super().__init__(controller)
        run_id = secrets.token_hex(8) if run_id is None else run_id
        if _RUN_ID.fullmatch(run_id) is None:
            raise ValueError("run_id must be 16 lower-case hex digits")
        self._run_id = run_id
        self._root_path = root
        self._defer = defer if defer is not None else _later
        self._run = run
        self._fetch = fetch if fetch is not None else _download_chapter
        self._clock = clock if clock is not None else time.monotonic
        self._pause = pause if pause is not None else _sweep_pause
        self._tokens = itertools.count(1)
        # Per pending token: its cancel event, its progress callback, when
        # progress was last forwarded, its page callback and the pages it
        # was given.
        self._stops: dict[int, threading.Event] = {}
        self._progress: dict[int, Progress] = {}
        self._page: dict[int, Page] = {}
        self._given: dict[int, set[int]] = {}
        self._forwarded: dict[int, float] = {}
        # Per running fetch (GUI thread only): what stops and answers it
        # when the network goes.
        self._cuts: dict[int, Callable[[], None]] = {}
        # Who owns a folder, read from the background too: tokens asked
        # and still wanted, tokens whose fetch job has not answered,
        # folders a reader shows, and names claimed for deletion.
        self._lock = threading.Lock()
        # The highest token handed out: a name of this run with a higher
        # one has no open yet, so nothing may claim it.
        self._last = 0
        self._pending: set[int] = set()
        self._working: set[int] = set()
        self._held: set[Path] = set()
        self._doomed: set[str] = set()
        # The sweep of earlier runs' leftovers was handed to the background.
        self._leftovers_swept = False
        # The app is closing (``stop_all``): nothing starts, and clears and
        # deletes stop at the next folder.
        self._closing = False
        events = getattr(controller, "events", None)
        if events is not None:
            events.subscribe(PROGRESS_EVENT, self._on_progress)
            events.subscribe(PAGE_EVENT, self._on_page)
            events.subscribe(OFFLINE_EVENT, self._on_offline)

    @property
    def root(self) -> Path:
        if self._root_path is None:
            self._root_path = _cache_location() / ROOT_NAME / namespace(self._controller)
        return self._root_path

    def clear(self) -> None:
        """Delete the folders nobody owns, the ones earlier runs left among
        them (the first open of a run starts the same sweep). Never on the
        GUI thread: called there, it is handed to the background."""
        self._off_gui(self._sweep)

    def open(self, manga: dict, entry: dict, done: Done, failed: Failed, *,
             progress: Progress | None = None, page: Page | None = None,
             ended: Ended | None = None, first: int = 0) -> int:
        """``progress(token, current, total)``, when given, follows the
        pages as they arrive (at most once per PROGRESS_MS).

        ``page(token, index, total, path, width, height)``, when given, gets
        every page once, as soon as its file can be shown, in the order they
        arrive and all of them before ``done``. A fetch that fails after a
        page answers ``ended(token, text)`` and its folder is the caller's
        like a whole chapter's, until ``release``. Without ``ended`` it
        answers ``failed`` and the folder goes. After ``stop_all`` the token
        never starts and never answers. ``first``: the engine's
        ``first_page``."""
        token = next(self._tokens)
        with self._lock:
            if self._closing:
                return token
            self._last = max(self._last, token)
            self._pending.add(token)
            self._stops[token] = threading.Event()
        if progress is not None:
            self._progress[token] = progress
        if page is not None:
            self._page[token] = page
            self._given[token] = set()
        manga = dict(manga) if isinstance(manga, dict) else {}
        entry = dict(entry) if isinstance(entry, dict) else {}
        self._defer(0, lambda: self._start(token, manga, entry, done, failed, ended, first))
        return token

    def cancel(self, token: int) -> None:
        """Drop the token's answer and the pages still to come, and stop its
        fetch. Its folder stays owned until the fetch job answers: it may
        still be writing."""
        token = int(token)
        with self._lock:
            self._pending.discard(token)
            stop = self._stops.pop(token, None)
        if stop is not None:
            stop.set()  # a fetch in progress stops
        self._forget(token)

    def _forget(self, token: int) -> None:
        """Nothing is forwarded for the token any more."""
        for kept in (self._progress, self._forwarded, self._page, self._given, self._cuts):
            kept.pop(token, None)

    def stop_all(self) -> None:
        """The app is closing: every open is dropped and its fetch told to
        stop, no open starts any more, and a clear or delete stops at its
        next folder (what is left is a leftover for the next run). A fetch
        job still answers, as after ``cancel``. Calling it again does
        nothing more."""
        with self._lock:
            self._closing = True
            stops = list(self._stops.values())
            self._pending.clear()
            self._stops.clear()
        for stop in stops:
            stop.set()
        for kept in (self._progress, self._forwarded, self._page, self._given, self._cuts):
            kept.clear()

    def cache_bytes(self) -> int:
        """Bytes the chapters read online take on disk (this library's)."""
        root = self.root
        total = 0
        for base, _dirs, files in os.walk(root):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    pass
        return total

    def clear_cache(self) -> None:
        """Delete the chapter folders no reader holds and none being
        fetched. Never on the GUI thread: called there, it is handed to
        the background."""
        self._off_gui(self._sweep)

    def release(self, folder: Path) -> None:
        """Delete ``folder`` in the background when it is one of this
        seam's (an open's folder or a leftover, right under the root) and nobody owns it any more; anything else is left. Only
        the path is checked here, nothing on disk."""
        try:
            path = Path(folder)
        except TypeError:
            return
        if path.parent != self.root or not _own_name(path.name):
            return
        with self._lock:
            self._held.discard(path)
        self._delete_later([path.name])

    # ── ownership ──────────────────────────────────────────────────

    def _folder(self, token: int) -> Path:
        """The token's chapter folder: the only place a folder name is
        made."""
        return self.root / f"{self._run_id}-{token}"

    def _token_of(self, name: str) -> int | None:
        """The token of a folder name of this run, None for any other name
        (a leftover of an earlier run, or of another seam)."""
        bare = name[1:] if name.startswith("w") else name
        run, dash, token = bare.partition("-")
        if not dash or run != self._run_id or not (token.isascii() and token.isdigit()):
            return None
        return int(token)

    def _owned(self, name: str) -> bool:
        """Under the lock: whether an open, a fetch or a reader owns the
        folder ``name``. A leftover is nobody's. A name of this run with a
        token not handed out yet is owned already: no claim can come
        before its open."""
        token = self._token_of(name)
        if token is None:
            return False
        return (token > self._last or token in self._pending or token in self._working
                or self._folder(token) in self._held)

    def _claim(self, name: str) -> bool:
        """Claim the folder ``name`` for deletion: false when it is not one
        of this seam's, is owned or is claimed already."""
        if not _own_name(name):
            return False
        with self._lock:
            if name in self._doomed or self._owned(name):
                return False
            self._doomed.add(name)
            return True

    def _unclaim(self, name: str) -> None:
        with self._lock:
            self._doomed.discard(name)

    def _finish(self, token: int, folder: Path | None) -> bool:
        """The token's open is over; whether it was still wanted. A wanted
        ``folder`` is held from the same step on, so a clear never finds
        it unowned."""
        with self._lock:
            wanted = token in self._pending
            self._pending.discard(token)
            self._working.discard(token)
            self._stops.pop(token, None)
            if wanted and folder is not None:
                self._held.add(folder)
        self._forget(token)
        return wanted

    # ── deleting, in the background ────────────────────────────────

    def _remove(self, name: str) -> None:
        """Delete ``root/name`` when it is a real folder (not a link)."""
        path = self.root / name
        try:
            if not stat.S_ISDIR(os.lstat(path).st_mode):
                return
        except OSError:
            return
        shutil.rmtree(path, ignore_errors=True)

    def _sweep(self) -> None:
        """Delete each unowned folder of the root; ownership is asked per
        folder, when it is claimed. From the SWEEP_PAUSE_FROM-th removed
        folder on, a pause after each (its name already given back)."""
        try:
            names = sorted(os.listdir(self.root))
        except OSError:
            return
        removed = 0
        for name in names:
            if self._closing:
                return
            if self._claim(name):
                try:
                    self._remove(name)
                finally:
                    self._unclaim(name)
                removed += 1
                if removed >= SWEEP_PAUSE_FROM:
                    self._pause()

    def _delete_later(self, names: list[str]) -> None:
        """One background job per claimed name. A refused job leaves the
        folder for a later clear or the next run."""
        for name in names:
            if not self._claim(name):
                continue

            def job(name: str = name) -> None:
                try:
                    if not self._closing:
                        self._remove(name)
                finally:
                    self._unclaim(name)

            if not self._submit(job):
                self._unclaim(name)

    def _off_gui(self, sweep: Callable[[], None]) -> None:
        if _on_gui_thread():
            self._submit(sweep)
        else:
            sweep()

    def _sweep_leftovers(self) -> None:
        """Once a run, in the background: sweep what earlier runs left.
        Nothing waits for it: no open of this run uses a leftover's name.
        A refused sweep is tried again at the next open."""
        if self._leftovers_swept:
            return
        self._leftovers_swept = self._submit(self._sweep)

    # ── fetching ───────────────────────────────────────────────────

    def _start(self, token: int, manga: dict, entry: dict, done: Done,
               failed: Failed, ended: Ended | None = None, first: int = 0) -> None:
        with self._lock:
            if token not in self._pending:
                return
        self._sweep_leftovers()
        if not self.online():
            self._finish(token, None)
            failed(token, OFFLINE)
            return
        from ..core.chapter_download import EntryProblem, chapter_from_entry

        try:
            # The source the strip names is the one fetched from.
            chapter = chapter_from_entry(entry, source=self.source_of(manga, entry))
        except EntryProblem:
            self._finish(token, None)
            failed(token, NOT_OPENED)
            return
        with self._lock:
            stop = self._stops.get(token) or threading.Event()
            self._working.add(token)
        folder = self._folder(token)
        fetch = self._fetch
        events = getattr(self._controller, "events", None)
        # The open library's MangaDex choices; no state: nothing is recorded.
        config_dir = getattr(getattr(self._controller, "config", None), "config_dir", None)
        # The pages on disk so far, as their events say them.
        arrived: list[dict] = []
        # Set when the network went while it ran (before its stop).
        lost = threading.Event()
        # One probe is asked of a running network check when a page first
        # fails, so a lost connection is noticed in seconds.
        recheck = getattr(getattr(self._controller, "network", None), "force_recheck", None)
        config = getattr(self._controller, "config", None)
        if recheck is not None and (config is None or not _network_check_on(config)):
            recheck = None
        asked: list[bool] = []

        def job() -> Path | _Broken:
            def pages(current: int, total: int) -> None:
                # More pages done than saved: one failed. Nothing may escape
                # here: the engine does not guard this callback.
                if recheck is not None and not asked and current > len(arrived):
                    asked.append(True)
                    try:
                        recheck()
                    except Exception:  # noqa: BLE001 (the fetch goes on)
                        logger.debug("The network check could not be asked", exc_info=True)
                if events is not None:
                    events.publish(PROGRESS_EVENT, {"token": token, "current": int(current),
                                                    "total": int(total)})

            def page(index: int, total: int, path: Any) -> None:
                shown, width, height = _showable(Path(path))
                data = {"token": token, "index": int(index), "total": int(total),
                        "name": shown.name, "width": width, "height": height}
                arrived.append(data)
                if events is not None:
                    events.publish(PAGE_EVENT, data)

            # A failure is answered, not raised: the task runner would log
            # each one with its traceback, a cancel too. ``broke`` reports.
            try:
                result = fetch(manga, chapter, folder, state=None, progress_callback=pages,
                               cancel_event=stop, post_processing=None, allow_partial=False,
                               config_dir=config_dir, page_dir=folder, on_page=page,
                               first_page=first, max_retries=RETRY_ROUNDS,
                               page_attempts=PAGE_ATTEMPTS)
                if result is None or not Path(result).is_dir():
                    raise OSError("no pages were written")
            except Exception as error:  # noqa: BLE001 (answered to broke)
                # Pages a reader may be showing stay, for ``ended``; when the
                # network went, ``cut`` (or ``over``) decides. The stop is
                # read before ``lost``: ``cut`` sets ``lost`` first.
                stopped = stop.is_set()
                kept = lost.is_set() or (ended is not None and bool(arrived) and not stopped
                                         and not isinstance(error, InterruptedError))
                if not kept:
                    # Its own folder, here: the token owns it until it answers.
                    shutil.rmtree(folder, ignore_errors=True)
                return _Broken(error, kept)
            return folder

        def cut() -> None:
            """The network went: the fetch is told to stop and its reader is
            answered now. The job ends later (a request already sent runs
            to its timeout); ``over`` then settles the folder."""
            lost.set()  # before the stop: the job leaves the folder alone
            stop.set()
            kept = ended is not None and bool(arrived)
            if kept:
                for data in list(arrived):
                    self._on_page(data)  # every page it has comes first
            with self._lock:
                wanted = token in self._pending
                self._pending.discard(token)
                self._stops.pop(token, None)
                if wanted and kept:
                    self._held.add(folder)
            self._forget(token)
            if not wanted:
                return
            logger.warning("Could not open chapter %s online: the network went offline",
                           entry.get("number"))
            if kept and ended is not None:
                ended(token, NO_CONNECTION)
            else:
                failed(token, OFFLINE)

        def over() -> bool:
            """Whether the fetch was answered when the network went; then
            only its folder is left to settle: it goes unless a reader
            holds it."""
            if not lost.is_set():
                return False
            with self._lock:
                self._working.discard(token)
                held = folder in self._held
            if not held:
                self._delete_later([folder.name])
            return True

        def fetched(result: Any) -> None:
            if over():
                return
            broken = isinstance(result, _Broken)
            if not broken or result.kept:
                # The answer may overtake page events: every page comes first.
                for data in arrived:
                    self._on_page(data)
            if broken:
                broke(result.error, result.kept)
            elif self._finish(token, folder):
                done(token, folder)
            else:
                self.release(folder)

        def broke(error: BaseException, kept: bool = False) -> None:
            if over():
                return
            if not self._finish(token, folder if kept else None):
                if kept:
                    self.release(folder)
                return  # cancelled: nobody waits for it
            if isinstance(error, InterruptedError):
                return
            if expected_failure(error):
                # The network or the source: one line says it.
                logger.warning("Could not open chapter %s online: %s",
                               entry.get("number"), error)
            else:
                logger.warning("Could not open chapter %s online", entry.get("number"),
                               exc_info=error)
            text = failure_text(error, chapter.source)
            if kept and ended is not None:
                ended(token, text)
            else:
                failed(token, text)

        self._cuts[token] = cut
        if not self._submit(job, fetched, broke) and self._finish(token, None):
            failed(token, NOT_OPENED)

    def _on_offline(self, _data: Any = None) -> None:
        """The network is gone: every running fetch is stopped and answered
        now. An event the network check has already taken back is
        ignored."""
        if self.online():
            return
        for cut in list(self._cuts.values()):
            cut()

    def _on_progress(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        token = data.get("token")
        progress = self._progress.get(token)
        if progress is None:
            return
        now = self._clock()
        last = self._forwarded.get(token)
        if last is not None and now - last < PROGRESS_MS / 1000:
            return
        self._forwarded[token] = now
        progress(token, int(data.get("current") or 0), int(data.get("total") or 0))

    def _on_page(self, data: Any) -> None:
        """Give one page to the token's reader, once."""
        if not isinstance(data, dict):
            return
        token = data.get("token")
        page, given = self._page.get(token), self._given.get(token)
        if page is None or given is None or data["index"] in given:
            return
        given.add(data["index"])
        page(token, data["index"], data["total"], self._folder(token) / data["name"],
             data["width"], data["height"])

    def _submit(self, fn: Callable[[], Any], done: Callable[[Any], None] = _ignore,
                failed: Callable[[BaseException], None] = _ignore) -> bool:
        """Run ``fn`` in the background; whether the runner took it. Only
        with no runner at all (bare unit use) does it run here."""
        run = self._run
        if run is None:
            tasks = getattr(self._controller, "tasks", None)
            run = tasks.run if tasks is not None else None
        if run is None:
            try:
                result = fn()
            except Exception as error:  # noqa: BLE001 (reported through failed)
                failed(error)
            else:
                done(result)
            return True
        return run(fn, done, failed) != 0


class _Broken:
    """A fetch that failed, answered as the job's result; ``kept``: its
    folder is still there, with the pages it gave."""

    def __init__(self, error: BaseException, kept: bool = False) -> None:
        self.error = error
        self.kept = kept


def expected_failure(error: BaseException) -> bool:
    """Whether ``error`` is how a fetch fails on the network or the source
    (said in one line), not a fault of the code (logged with its
    traceback). Network errors are OSErrors (requests' among them)."""
    from ....downloader.errors import DownloaderError

    return isinstance(error, (OSError, DownloaderError))


def failure_text(error: BaseException, source: str) -> str:
    """What the reader says when a chapter could not be fetched."""
    from ....downloader.errors import DownloaderError, SourceUnavailableError
    from ..core.errors import network_failure, summarize_error

    if isinstance(error, SourceUnavailableError):
        host = getattr(error, "host", "") or source or "The source"
        return f"{host} asked to wait. Try again in a little while."
    if network_failure(error) or (
            isinstance(error, DownloaderError) and error.__cause__ is None
            and error.__context__ is None
            and any(word in str(error) for word in CONNECTION_WORDS)):
        return NO_CONNECTION
    return f"{NOT_OPENED.rstrip('.')}: {summarize_error(error)}"


class FakeReadOnline:
    """Tests: ``folder`` for every open, its pages and then the answer given
    at once (or held in ``pending`` with ``hold``); ``on``, ``up`` and
    ``source`` answer the questions; records ``opens``, ``cancelled`` and
    ``released``, and keeps the last open's ``progress`` callback. With
    ``hold``, ``give_page`` and ``end`` play the last open's pages and its
    failure after them; ``release_pending`` gives the rest. ``firsts``:
    each open's ``first``."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, folder: Path | None = None, *, on: bool = True, up: bool = True,
                 source: str = "mangadex.org") -> None:
        self.folder = folder
        self.on = on
        self.up = up
        self.source = source
        self.fail_text = ""
        self.hold = False
        self.pending: list[Callable[[], None]] = []
        self.opens: list[tuple[str, str]] = []
        self.firsts: list[int] = []
        self.progress: Progress | None = None
        self._last: tuple[int, Page | None, Ended | None] = (0, None, None)
        self._given: set[int] = set()  # pages the last open was given
        self.cancelled: list[int] = []
        self.released: list[Path] = []
        # The cache: its size, and how often it was cleared.
        self.cache_size = 0
        self.clears = 0
        # How often ``stop_all`` was called.
        self.stops = 0
        self._tokens = itertools.count(1)

    def enabled(self) -> bool:
        return self.on

    def set_enabled(self, on: bool) -> BaseException | None:
        self.on = bool(on)
        return None

    def can_read(self, manga: dict, entry: dict) -> bool:
        entry = entry if isinstance(entry, dict) else {}
        return self.on and self.up and bool(entry.get("url") or entry.get("source_url"))

    def source_of(self, manga: dict, entry: dict) -> str:
        return self.source

    def open(self, manga: dict, entry: dict, done: Done, failed: Failed, *,
             progress: Progress | None = None, page: Page | None = None,
             ended: Ended | None = None, first: int = 0) -> int:
        token = next(self._tokens)
        self._last = (token, page, ended)
        self.opens.append((str(manga.get("title", "")), str(entry.get("number", ""))))
        self.firsts.append(first)
        self.progress = progress
        if self.fail_text:
            answer = (lambda: failed(token, self.fail_text))
        else:
            given = self._given = set()

            def answer() -> None:
                self._give_rest(token, page, given)
                done(token, self.folder)
        if self.hold:
            self.pending.append(answer)
        else:
            answer()
        return token

    def release_pending(self) -> None:
        pending, self.pending = self.pending, []
        for answer in pending:
            answer()

    def _give_rest(self, token: int, page: Page | None, given: set[int]) -> None:
        """Every page of ``folder`` not in ``given`` arrives."""
        if page is None or self.folder is None:
            return
        from ..reader.page_files import index_chapter_folder

        refs = index_chapter_folder(self.folder)
        for index, ref in enumerate(refs):
            if index not in given:
                given.add(index)
                page(token, index, len(refs), ref.source, ref.width, ref.height)

    def give_page(self, index: int, total: int, path: Path, width: int = 0,
                  height: int = 0) -> None:
        """The last open's page ``index`` arrives."""
        token, page, _ended = self._last
        self._given.add(index)
        if page is not None:
            page(token, index, total, Path(path), width, height)

    def end(self, text: str) -> None:
        """The last open breaks off after its pages; its answer is dropped."""
        token, _page, ended = self._last
        self.pending.clear()
        if ended is not None:
            ended(token, text)

    def cancel(self, token: int) -> None:
        self.cancelled.append(int(token))

    def release(self, folder: Path) -> None:
        self.released.append(Path(folder))

    def cache_bytes(self) -> int:
        return self.cache_size

    def clear_cache(self) -> None:
        self.clears += 1
        self.cache_size = 0

    def stop_all(self) -> None:
        self.stops += 1
