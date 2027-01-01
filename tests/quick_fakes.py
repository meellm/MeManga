"""Test doubles for the desktop app's pickers and seams: each answers at
once with what a test gave it and records what it was asked."""

from __future__ import annotations

import itertools
from datetime import datetime
from pathlib import Path
from typing import Callable

from memanga.gui.quick.seams import add_by_name, scraper_updates, tracker_matches
from memanga.gui.quick.seams.languages import Languages, host, primary
from memanga.gui.quick.seams.read_online import OFFLINE, Done, Ended, Failed, Page, Progress
from memanga.gui.quick.seams.tracker_matches import Match


class FakePickers:
    """Answers handed out in order ("" when none is left); ``calls``
    records (kind, title, start, filters) of every call."""

    def __init__(self, answers=()) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, str, str]] = []

    def _answer(self, kind: str, title: str, start: str, filters: str) -> str:
        self.calls.append((kind, title, start, filters))
        return self.answers.pop(0) if self.answers else ""

    def choose_folder(self, title: str, start: str = "") -> str:
        return self._answer("folder", title, start, "")

    def open_file(self, title: str, start: str = "", filters: str = "") -> str:
        return self._answer("open", title, start, filters)

    def save_file(self, title: str, start: str = "", filters: str = "") -> str:
        return self._answer("save", title, start, filters)


class FakeAddByName:
    """Tests: answers at once with ``matches`` (all of them, whatever the
    query) and ``pick``; records ``lookups``, ``picks`` and ``cancelled``.
    With ``hold`` set, answers wait in ``pending`` until ``release()``."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, matches: list[dict] | None = None, pick: dict | None = None) -> None:
        self.matches = list(matches or [])
        self.pick = pick
        self.problem = ""
        self.lookups: list[str] = []
        self.picks: list[dict] = []
        self.cancelled: list[int] = []
        self.hold = False
        self.pending: list[Callable[[], None]] = []
        self._tokens = itertools.count(1)

    def _send(self, answer: Callable[[], None]) -> None:
        if self.hold:
            self.pending.append(answer)
        else:
            answer()

    def release(self) -> None:
        pending, self.pending = self.pending, []
        for answer in pending:
            answer()

    def lookup(self, query: str, done: add_by_name.Done) -> int:
        token = next(self._tokens)
        self.lookups.append(str(query))
        found = [dict(match) for match in self.matches]
        self._send(lambda: done(token, found))
        return token

    def cancel(self, token: int) -> None:
        self.cancelled.append(int(token))

    def pick_sources(self, match: dict, done: add_by_name.Done) -> int:
        token = next(self._tokens)
        self.picks.append(dict(match))
        pick = self.pick
        self._send(lambda: done(token, pick))
        return token


class FakeLanguages(Languages):
    """A fixed ``{domain: code}`` table and nothing else (tests): no
    catalogue and no domain rule."""

    def __init__(self, table: dict[str, str]) -> None:
        super().__init__(catalog=lambda: ())
        self._codes = {host(domain): primary(code) for domain, code in table.items()}

    def language_of(self, domain: str) -> str:
        return self._table().get(host(domain), "")


class FakeReadOnline:
    """Tests: ``folder`` for every open, its pages and then the answer given
    at once (or held in ``pending`` with ``hold``); ``on``, ``up`` and
    ``source`` answer the questions (an open without ``up`` answers
    ``OFFLINE``); records ``opens``, ``cancelled`` and ``released``, and
    keeps the last open's ``progress`` callback. With ``hold``,
    ``give_page`` and ``end`` play the last open's pages and its failure
    after them; ``release_pending`` gives the rest. ``firsts``: each
    open's ``first``."""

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

    def offered(self, manga: dict, entry: dict) -> bool:
        entry = entry if isinstance(entry, dict) else {}
        return self.on and bool(entry.get("url") or entry.get("source_url"))

    def can_read(self, manga: dict, entry: dict) -> bool:
        return self.up and self.offered(manga, entry)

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
        if self.fail_text or not self.up:
            text = OFFLINE if not self.up else self.fail_text
            answer = (lambda: failed(token, text))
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
        from memanga.gui.quick.reader.page_files import index_chapter_folder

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


class FakeScraperUpdates:
    """Tests: the protocol, answered at once (or held with ``hold`` until
    ``release()``). A check finds ``latest`` (None: up to date) or answers
    ``error``; ``fail`` makes ``check`` and ``apply`` raise before anything
    changes. With ``updated`` it starts in "done", ``added`` being what the
    update to ``version`` added. Calls go to ``calls``, opened pages to
    ``opened``."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, added: list[dict] | None = None, checked_at: datetime | None = None,
                 *, latest: str | None = "0.7.0", version: str = "0.6.0",
                 updated: bool = False) -> None:
        self.added = [dict(item) for item in added or []]
        self.checked_at = checked_at
        # The time a check's answer records, when set.
        self.answered_at: datetime | None = None
        self.latest = latest
        self.version = version
        self.state = "done" if updated else "idle"
        self.summary_version = version if updated else None
        self.fail: BaseException | None = None
        self.error: BaseException | None = None
        self.held: list[Callable[[], None]] = []
        self.hold = False
        self.calls: list[str] = []
        self.opened: list[str] = []

    def status(self) -> dict:
        version = (self.latest or "" if self.state == "available"
                   else self.version if self.state == "done" else "")
        return {"state": self.state, "checked_at": self.checked_at, "fixes": 0,
                "added": len(self.added) if self.state == "done" else 0, "version": version}

    def last_summary(self) -> dict | None:
        if self.summary_version is None:
            return None
        return {"updated": len(self.added), "fixed": [],
                "added": [dict(item) for item in self.added],
                "version": self.summary_version}

    def check(self, done: scraper_updates.Done) -> None:
        self.calls.append("check")
        if self.fail is not None:
            raise self.fail
        if self.state == "checking":
            return
        previous = self.state
        self.state = "checking"

        def answer() -> None:
            if self.error is not None:
                self.state = previous
                done({**self.status(), "error": str(self.error), "exception": self.error})
                return
            self.state = "available" if self.latest else "uptodate"
            if self.answered_at is not None:
                self.checked_at = self.answered_at
            done(self.status())

        if self.hold:
            self.held.append(answer)
        else:
            answer()

    def apply(self, done: scraper_updates.Done) -> None:
        self.calls.append("apply")
        if self.fail is not None:
            raise self.fail
        if self.state != "available":
            return
        self.opened.append(str(self.latest))
        done({**self.status(), "opened": True})

    def close(self) -> None:
        self.calls.append("close")
        self.held.clear()

    def release(self) -> None:
        """Gives the held answers."""
        held, self.held = self.held, []
        for answer in held:
            answer()


class FakeTrackerMatches:
    """Tests: answers at once with ``matches``; records ``finds`` and
    ``cancelled``. With ``hold`` set, answers wait in ``pending`` until
    ``release()``."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, matches: list[Match] | None = None) -> None:
        self.matches = list(matches or [])
        self.finds: list[tuple[str, str, int | None]] = []
        self.cancelled: list[int] = []
        self.hold = False
        self.pending: list[Callable[[], None]] = []
        self._tokens = itertools.count(1)

    def find(self, provider: str, title: str, total: int | None, done: tracker_matches.Done) -> int:
        token = next(self._tokens)
        self.finds.append((provider, title, total))
        found = list(self.matches)

        def answer() -> None:
            if token not in self.cancelled:
                done(token, found)
        if self.hold:
            self.pending.append(answer)
        else:
            answer()
        return token

    def cancel(self, token: int) -> None:
        self.cancelled.append(int(token))

    def release(self) -> None:
        pending, self.pending = self.pending, []
        for answer in pending:
            answer()


def count_new(state, title, count):
    """Leave a series as a check by 1.0.1 did: ``count`` new chapters listed,
    and only their number kept as new."""
    if not state.get_available_chapters(title):
        state.set_available_chapters(title, [{"number": str(901 + n)} for n in range(count)])
    state.set_new_chapters(title, count)
