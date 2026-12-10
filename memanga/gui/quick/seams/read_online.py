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

import hashlib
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

from PySide6.QtCore import QStandardPaths, QTimer

logger = logging.getLogger("memanga.gui.quick")

SETTING = "reader.read_online"
EVENT = "read_online_changed"
# Published from the fetch's thread; forwarded on the GUI thread.
PROGRESS_EVENT = "read_online_progress"
PROGRESS_MS = 100
FORMAT = "jpg"
OFFLINE = "You're offline. This chapter is not on this device."
NOT_OPENED = "This chapter could not be opened online."
NO_CONNECTION = ("This chapter could not be opened online. Check your connection and try "
                 "again.")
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
# run(fn, done(result), failed(error)): background work, answers on the GUI thread
Run = Callable[[Callable[[], Any], Callable[[Any], None], Callable[[BaseException], None]], Any]


class ReadOnline(Protocol):
    """``open`` returns a token and answers later through ``done(token,
    folder)`` or ``failed(token, text)``; ``cancel`` drops a pending answer;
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
             progress: Progress | None = None) -> int: ...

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


def _download_chapter(*args: Any, **kwargs: Any) -> Any:
    from ....downloader import download_chapter

    return download_chapter(*args, **kwargs)


# A folder of this seam: an open's chapter ("<run>-<token>") or its work
# ("w<run>-<token>"), ``run`` 16 lower-case hex digits. The plain names of
# earlier builds ("12", "w12") are recognised as leftovers only.
_OWN_NAME = re.compile(r"w?(?:[0-9a-f]{16}-)?[0-9]+")
_RUN_ID = re.compile(r"[0-9a-f]{16}")


def _own_name(name: str) -> bool:
    """Whether ``name`` is one of this seam's folder names (ASCII only)."""
    return _OWN_NAME.fullmatch(name) is not None


def _cache_location() -> Path:
    return Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.CacheLocation))


def namespace(controller: Any) -> str:
    """The cache folder of the library ``controller`` opened: the first 16
    hex digits of SHA-256 of its config folder (made absolute, nothing
    read from disk), or "default" without one. The config folder's lock
    lets one app run per library, so each name has one owner."""
    config = getattr(controller, "config", None)
    folder = getattr(config, "config_dir", None)
    if not folder or not isinstance(folder, (str, os.PathLike)):
        return "default"
    path = os.path.abspath(os.fspath(folder))
    return hashlib.sha256(path.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _on_gui_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def _ignore(_value: Any = None) -> None:
    return None


class SourceReadOnline(_Setting):
    """Fetches the chapter's pages from its source with the engine's chapter
    download, as image files into ``{root}/w{run}-{token}``, then moves them
    to ``{root}/{run}-{token}`` and answers with that folder. Nothing goes
    to the download folder and nothing is recorded: the fetch gets no state,
    no file name template and no post-processing.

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
        # Per pending token: its cancel event, its progress callback and
        # when progress was last forwarded.
        self._stops: dict[int, threading.Event] = {}
        self._progress: dict[int, Progress] = {}
        self._forwarded: dict[int, float] = {}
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
             progress: Progress | None = None) -> int:
        """``progress(token, current, total)``, when given, follows the
        pages as they arrive (at most once per PROGRESS_MS). After
        ``stop_all`` the token never starts and never answers."""
        token = next(self._tokens)
        with self._lock:
            if self._closing:
                return token
            self._last = max(self._last, token)
            self._pending.add(token)
            self._stops[token] = threading.Event()
        if progress is not None:
            self._progress[token] = progress
        manga = dict(manga) if isinstance(manga, dict) else {}
        entry = dict(entry) if isinstance(entry, dict) else {}
        self._defer(0, lambda: self._start(token, manga, entry, done, failed))
        return token

    def cancel(self, token: int) -> None:
        """Drop the token's answer and stop its fetch. Its folders stay
        owned until the fetch job answers: it may still be writing."""
        token = int(token)
        with self._lock:
            self._pending.discard(token)
            stop = self._stops.pop(token, None)
        if stop is not None:
            stop.set()  # a fetch in progress stops
        self._progress.pop(token, None)
        self._forwarded.pop(token, None)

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
        self._progress.clear()
        self._forwarded.clear()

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
        seam's (an open's folder or work folder, or a leftover, right under
        the root) and nobody owns it any more; anything else is left. Only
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

    def _names(self, token: int) -> tuple[Path, Path]:
        """The token's work folder and chapter folder: the only place a
        folder name is made."""
        return (self.root / f"w{self._run_id}-{token}",
                self.root / f"{self._run_id}-{token}")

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
                or self._names(token)[1] in self._held)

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
        self._progress.pop(token, None)
        self._forwarded.pop(token, None)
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
               failed: Failed) -> None:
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
        work, folder = self._names(token)
        fetch = self._fetch
        events = getattr(self._controller, "events", None)
        # The open library's MangaDex choices; no state: nothing is recorded.
        config_dir = getattr(getattr(self._controller, "config", None), "config_dir", None)

        def job() -> Path | _Broken:
            def pages(current: int, total: int) -> None:
                if events is not None:
                    events.publish(PROGRESS_EVENT, {"token": token, "current": int(current),
                                                    "total": int(total)})

            # A failure is answered, not raised: the task runner would log
            # each one with its traceback, a cancel too. ``broke`` reports.
            try:
                result = fetch(manga, chapter, work, output_format=FORMAT, state=None,
                               progress_callback=pages, naming_template=None,
                               cancel_event=stop, post_processing=None, allow_partial=False,
                               config_dir=config_dir)
                if result is None or not Path(result).is_dir():
                    raise OSError("no pages were written")
                os.replace(result, folder)
            except Exception as error:  # noqa: BLE001 (answered to broke)
                # Its own folders, here: the token owns them until it answers.
                shutil.rmtree(work, ignore_errors=True)
                shutil.rmtree(folder, ignore_errors=True)
                return _Broken(error)
            shutil.rmtree(work, ignore_errors=True)
            return folder

        def fetched(result: Any) -> None:
            if isinstance(result, _Broken):
                broke(result.error)
                return
            if self._finish(token, folder):
                done(token, folder)
            else:
                self.release(folder)

        def broke(error: BaseException) -> None:
            if not self._finish(token, None) or isinstance(error, InterruptedError):
                return  # cancelled: nobody waits for it
            if expected_failure(error):
                # The network or the source: one line says it.
                logger.warning("Could not open chapter %s online: %s",
                               entry.get("number"), error)
            else:
                logger.warning("Could not open chapter %s online", entry.get("number"),
                               exc_info=error)
            failed(token, failure_text(error, chapter.source))

        if not self._submit(job, fetched, broke) and self._finish(token, None):
            failed(token, NOT_OPENED)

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
    """A fetch that failed, answered as the job's result."""

    def __init__(self, error: BaseException) -> None:
        self.error = error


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
    """Tests: ``folder`` for every open, answered at once (or held in
    ``pending`` with ``hold``); ``on``, ``up`` and ``source`` answer the
    questions; records ``opens``, ``cancelled`` and ``released``, and keeps
    the last open's ``progress`` callback."""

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
        self.progress: Progress | None = None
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
             progress: Progress | None = None) -> int:
        token = next(self._tokens)
        self.opens.append((str(manga.get("title", "")), str(entry.get("number", ""))))
        self.progress = progress
        if self.fail_text:
            answer = (lambda: failed(token, self.fail_text))
        else:
            answer = (lambda: done(token, self.folder))
        if self.hold:
            self.pending.append(answer)
        else:
            answer()
        return token

    def release_pending(self) -> None:
        pending, self.pending = self.pending, []
        for answer in pending:
            answer()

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
