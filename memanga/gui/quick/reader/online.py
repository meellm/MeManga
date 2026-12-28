"""The reader's side of reading a chapter online (the ``read_online``
seam, ``seams/read_online.py``): the chapter's listed entry, the one open
request of the session, its pages and its answer, the folder let go once
the reader no longer shows them, and which chapters that are not on disk
can be read so (the previous and next chapters).

An answer for a request that was cancelled or replaced is never used: its
folder is let go at once. A folder is let go on the next turn of the event
loop, after the window dropped its pages.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QTimer

# The end hint's addition when the next chapter would open online.
READS_ONLINE = " · reads online"


def _next_turn(fn: Callable[[], None]) -> None:
    QTimer.singleShot(0, fn)


def listed_entries(state: Any, series: str) -> dict[str, dict]:
    """The series' listed chapters by number."""
    entries = {}
    for entry in state.get_available_chapters(series) or []:
        if isinstance(entry, dict) and str(entry.get("number", "")):
            entries[str(entry["number"])] = entry
    return entries


class OnlineReading:
    """One session's online opens. ``seam`` None: nothing reads online."""

    def __init__(self, seam: Any = None, *, defer: Callable[[Callable[[], None]], Any] | None = None
                 ) -> None:
        self._seam = seam
        self._defer = defer if defer is not None else _next_turn
        self._serial = 0
        self._token: int | None = None
        self._waiting = False
        self.folder: Path | None = None

    @property
    def seam(self) -> Any:
        return self._seam

    def entry(self, state: Any, series: str, chapter: str) -> dict | None:
        """``chapter``'s listed entry, else None."""
        if self._seam is None or not series:
            return None
        return listed_entries(state, series).get(str(chapter))

    def offered(self, manga: dict | None, entry: dict | None) -> bool:
        """Whether the seam is the one to answer for the chapter, with its
        pages or with why there are none (the network is down)."""
        return (self._seam is not None and manga is not None and entry is not None
                and bool(self._seam.offered(manga, entry)))

    def can_read(self, manga: dict | None, entry: dict | None) -> bool:
        return (self._seam is not None and manga is not None and entry is not None
                and bool(self._seam.can_read(manga, entry)))

    def source(self, manga: dict, entry: dict) -> str:
        return str(self._seam.source_of(manga, entry) or "") if self._seam is not None else ""

    def readable(self, state: Any, manga: dict | None, series: str,
                 on_disk: set[str]) -> list[str]:
        """The listed chapters not in ``on_disk`` that can be read online."""
        if self._seam is None or manga is None or not series:
            return []
        return [num for num, entry in listed_entries(state, series).items()
                if num not in on_disk and self.can_read(manga, entry)]

    def start(self, manga: dict, entry: dict, done: Callable[[Path], None],
              failed: Callable[[str], None],
              progress: Callable[[int, int], None] | None = None,
              page: Callable[[int, int, Path, int, int], None] | None = None,
              ended: Callable[[str], None] | None = None, first: int = 0) -> None:
        """Ask for the chapter's folder; ``done(folder)`` or ``failed(text)``
        follow (perhaps at once), ``progress(current, total)`` while its pages
        arrive. Any earlier request is cancelled. ``first``: the index of the
        page fetched first.

        ``page(index, total, path, width, height)`` gets each page as soon
        as it can be shown; from the first one on ``folder`` is the
        chapter's. ``ended(text)`` follows instead of ``failed`` when the
        request fails after that: the pages given stay until
        :meth:`let_go`."""
        self.cancel()
        self._serial += 1
        serial = self._serial
        self._waiting = True

        def answered(_token: int, folder: Path) -> None:
            if serial != self._serial or not self._waiting:
                self._let_go_later(Path(folder))
                return
            self._waiting = False
            self._token = None
            self.folder = Path(folder)
            done(self.folder)

        def refused(_token: int, text: str) -> None:
            if serial != self._serial or not self._waiting:
                return
            self._waiting = False
            self._token = None
            failed(str(text))

        def pages(_token: int, current: int, total: int) -> None:
            if serial == self._serial and self._waiting and progress is not None:
                progress(current, total)

        def arrived(_token: int, index: int, total: int, path: Path, width: int,
                    height: int) -> None:
            if serial != self._serial or not self._waiting:
                return
            self.folder = Path(path).parent
            page(index, total, Path(path), width, height)

        def broke_off(_token: int, text: str) -> None:
            if serial != self._serial or not self._waiting:
                return
            self._waiting = False
            self._token = None
            ended(str(text))

        token = self._seam.open(dict(manga), dict(entry), answered, refused, progress=pages,
                                page=arrived if page is not None else None,
                                ended=broke_off if ended is not None else None,
                                first=first)
        if self._waiting:
            self._token = token

    def cancel(self) -> None:
        """No answer pending is used any more."""
        if self._waiting and self._token is not None and self._seam is not None:
            self._seam.cancel(self._token)
        self._serial += 1
        self._waiting = False
        self._token = None

    def let_go(self, now: bool = False) -> None:
        """The reader no longer shows the open folder: it goes after the
        window dropped its pages (``now``: at once, when closing)."""
        folder, self.folder = self.folder, None
        if folder is None or self._seam is None:
            return
        if now:
            self._seam.release(folder)
        else:
            self._let_go_later(folder)

    def _let_go_later(self, folder: Path) -> None:
        seam = self._seam
        if seam is not None:
            self._defer(lambda: seam.release(folder))
