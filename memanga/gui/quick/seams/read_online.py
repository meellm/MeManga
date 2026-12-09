"""Reading a chapter online, without downloading it: the setting, whether
a listed chapter can be read so, and opening it as a folder of pages the
reader shows like a saved chapter.

The setting is the config key ``reader.read_online`` (on by default). A
chapter can be read online with the setting on, the network up and an
address in its listed entry. Until the real backend exists, the sample
answers an open with a chapter of drawn pages written to its own cache
folder (``reader/sample_pages.py``); nothing is saved to the download
folder and nothing is recorded as downloaded.
"""

from __future__ import annotations

import itertools
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, Protocol

from PySide6.QtCore import QStandardPaths, QTimer

logger = logging.getLogger("memanga.gui.quick")

SETTING = "reader.read_online"
EVENT = "read_online_changed"
OPEN_MS = 400
OFFLINE = "You're offline. This chapter is not on this device."
NOT_OPENED = "This chapter could not be opened online."
ROOT_NAME = "online"

# done(token, folder)
Done = Callable[[int, Path], None]
# failed(token, text)
Failed = Callable[[int, str], None]
# defer(milliseconds, callback)
Defer = Callable[[int, Callable[[], None]], None]
# run(fn, done(result), failed(error)): background work, answers on the GUI thread
Run = Callable[[Callable[[], Any], Callable[[Any], None], Callable[[BaseException], None]], Any]


class ReadOnline(Protocol):
    """``open`` returns a token and answers later through ``done(token,
    folder)`` or ``failed(token, text)``; ``cancel`` drops a pending answer;
    ``release`` deletes a folder ``open`` gave once its pages are let go;
    ``cache_bytes`` and ``clear_cache`` measure and empty the cache of
    chapters read online (background work: never on the GUI thread)."""

    def enabled(self) -> bool: ...

    def set_enabled(self, on: bool) -> BaseException | None: ...

    def can_read(self, manga: dict, entry: dict) -> bool: ...

    def source_of(self, manga: dict, entry: dict) -> str: ...

    def open(self, manga: dict, entry: dict, done: Done, failed: Failed) -> int: ...

    def cancel(self, token: int) -> None: ...

    def release(self, folder: Path) -> None: ...

    def cache_bytes(self) -> int: ...

    def clear_cache(self) -> None: ...


def _later(ms: int, callback: Callable[[], None]) -> None:
    QTimer.singleShot(ms, callback)


def _primary(manga: dict) -> str:
    sources = manga.get("sources")
    if isinstance(sources, list) and sources and isinstance(sources[0], dict):
        if sources[0].get("source"):
            return str(sources[0]["source"])
    return str(manga.get("source") or "")


class _Setting:
    """The setting, the network and the source rule, shared by the sample
    and the real backend to come."""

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


class SampleReadOnline(_Setting):
    """The sample: after ``OPEN_MS``, writes the chapter's drawn pages into
    ``{root}/{token}`` in the background and answers with that folder.
    ``root`` defaults to the cache location's "online" folder, emptied
    before the first open of a run."""

    STUB = True
    available = True
    reason = ""

    def __init__(self, controller: Any = None, *, root: Path | None = None,
                 defer: Defer | None = None, run: Run | None = None) -> None:
        super().__init__(controller)
        self._root_path = root
        self._defer = defer if defer is not None else _later
        self._run = run
        self._tokens = itertools.count(1)
        self._pending: set[int] = set()
        # Folders handed to a reader and not released yet: a clear keeps
        # them (and those being written). Read from the background too.
        self._held: set[Path] = set()
        self._lock = threading.Lock()
        self._cleared = False

    @property
    def root(self) -> Path:
        if self._root_path is None:
            cache = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.CacheLocation)
            self._root_path = Path(cache) / ROOT_NAME
        return self._root_path

    def clear(self) -> None:
        """Delete every folder left in the root (a run starts empty)."""
        self._cleared = True
        root = self.root
        if not root.is_dir():
            return
        for child in root.iterdir():
            self.release(child)

    def open(self, manga: dict, entry: dict, done: Done, failed: Failed) -> int:
        token = next(self._tokens)
        with self._lock:
            self._pending.add(token)
        entry = dict(entry) if isinstance(entry, dict) else {}
        self._defer(OPEN_MS, lambda: self._start(token, entry, done, failed))
        return token

    def cancel(self, token: int) -> None:
        with self._lock:
            self._pending.discard(int(token))

    def cache_bytes(self) -> int:
        """Bytes the chapters read online take on disk."""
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
        written."""
        root = self.root
        if not root.is_dir():
            return
        with self._lock:
            keep = {path.name for path in self._held} | {str(t) for t in self._pending}
        for child in root.iterdir():
            if child.name not in keep:
                self.release(child)

    def release(self, folder: Path) -> None:
        """Delete ``folder`` when it is one of this seam's (a folder named by
        a token right under the root); anything else is left."""
        try:
            path = Path(folder)
            own = (path.name.isdigit() and not path.is_symlink()
                   and path.resolve().parent == self.root.resolve())
        except (OSError, ValueError):
            return
        if own:
            with self._lock:
                self._held.discard(path)
        if own and path.is_dir():
            shutil.rmtree(path, ignore_errors=True)

    def _start(self, token: int, entry: dict, done: Done, failed: Failed) -> None:
        if token not in self._pending:
            return
        if not self.online():
            with self._lock:
                self._pending.discard(token)
            failed(token, OFFLINE)
            return
        if not self._cleared:
            self.clear()
        from ..reader import sample_pages

        folder = self.root / str(token)
        count = sample_pages.page_count(entry.get("number"))

        def written(_result: Any) -> None:
            if token in self._pending:
                with self._lock:
                    self._pending.discard(token)
                    self._held.add(folder)
                done(token, folder)
            else:
                self.release(folder)

        def broke(error: BaseException) -> None:
            logger.warning("Could not write the sample chapter", exc_info=error)
            self.release(folder)
            if token in self._pending:
                with self._lock:
                    self._pending.discard(token)
                failed(token, NOT_OPENED)

        self._background(lambda: sample_pages.write_chapter(folder, count), written, broke)

    def _background(self, fn: Callable[[], Any], done: Callable[[Any], None],
                    failed: Callable[[BaseException], None]) -> None:
        run = self._run
        if run is None:
            tasks = getattr(self._controller, "tasks", None)
            run = tasks.run if tasks is not None else None
        if run is not None:
            run(fn, done, failed)
            return
        try:
            result = fn()
        except Exception as error:  # noqa: BLE001 (reported through failed)
            failed(error)
        else:
            done(result)


class FakeReadOnline:
    """Tests: ``folder`` for every open, answered at once (or held in
    ``pending`` with ``hold``); ``on``, ``up`` and ``source`` answer the
    questions; records ``opens``, ``cancelled`` and ``released``."""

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
        self.cancelled: list[int] = []
        self.released: list[Path] = []
        # The cache: its size, and how often it was cleared.
        self.cache_size = 0
        self.clears = 0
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

    def open(self, manga: dict, entry: dict, done: Done, failed: Failed) -> int:
        token = next(self._tokens)
        self.opens.append((str(manga.get("title", "")), str(entry.get("number", ""))))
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
