"""Finding a series by its name for "Add manga" ("Find it for me") and for
the import from the trackers: the series matching a typed name, then the
primary and backup sources picked for the one chosen.

:class:`SearchAddByName` asks the sources the Search page asks (one sweep
of the worker's ``search_manga`` on its own channel) and groups their
results by title. A pick proves its sources: each candidate's chapter
list is fetched, and only sources that listed chapters are answered. No
address is ever made up: every address answered came from a search
result and passed the engine's address rule. Answers come on the GUI
thread.
"""

from __future__ import annotations

import itertools
import re
import threading
from typing import Any, Callable, Iterable, Protocol

from PySide6.QtCore import QTimer

# done(token, value)
Done = Callable[[int, Any], None]
# defer(milliseconds, callback)
Defer = Callable[[int, Callable[[], None]], None]

CHANNEL = "add_by_name"
EVENTS = ("started", "result", "source_done", "source_failed", "complete")
MAX_MATCHES = 8
# A sweep answers with what it found 8 s after it started (when it found
# anything), else when it ends, and at the latest after 25 s.
EARLY_MS = 8_000
LATEST_MS = 25_000
# A pick tries at most this many candidates and stops at two proven ones.
MAX_TRIES = 4
WANTED = 2
PRIMARY_REASON = "Most complete · {}"
BACKUP_REASON = "Separate site · {}"
# The dialog follows each with "Or paste a link." (its link).
SEARCH_FAILED = "The sources could not be searched. Try again."
NOT_OPENED = "None of the sites that list it could be opened. Try again."


class AddByName(Protocol):
    """``lookup`` and ``pick_sources`` return a token and answer later
    through ``done(token, value)``; ``cancel`` drops a pending answer.
    ``problem`` says why the last empty answer is empty ("" when nothing
    matched).

    A match is ``{"id", "title", "cover_url", "chapters", "sources"}``; a
    pick is ``{"primary": {"source", "url", "reason", "chapters"},
    "backup": {...} or None}``."""

    problem: str

    def lookup(self, query: str, done: Done) -> int: ...

    def cancel(self, token: int) -> None: ...

    def pick_sources(self, match: dict, done: Done) -> int: ...


def _later(ms: int, callback: Callable[[], None]) -> None:
    QTimer.singleShot(ms, callback)


def _search_sources(config: Any) -> list[str]:
    from ....search import compute_search_sources

    return list(compute_search_sources(config) or [])


def _source_rank(source: str) -> int:
    from ....search import source_rank

    return source_rank(source)


def _url_issue(url: str) -> Any:
    from ....downloader.sources import source_url_issue

    return source_url_issue(url)


def _fetch_chapter_count(source: str, url: str) -> int | None:
    from ....search import fetch_chapter_count

    return fetch_chapter_count(source, url)


def _texts() -> Any:
    from ... import tracker_import_texts

    return tracker_import_texts


def group_key(title: str) -> str:
    """A title as results are grouped by: case folded, every run of other
    characters than letters and digits one space, trimmed."""
    return re.sub(r"[\W_]+", " ", str(title or "").casefold()).strip()


def chapters_text(count: int) -> str:
    return "1 chapter" if count == 1 else f"{count} chapters"


class SearchAddByName:
    """The real seam over the worker's search on ``channel`` (each user
    has its own, so one never ends the other's sweep). The functions it
    calls are arguments for tests: ``defer`` (timers), ``sources``
    (config -> search sources), ``rank`` (source -> popularity rank),
    ``url_issue`` (the address rule) and ``fetch`` (source, url ->
    chapter count or None)."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, controller: Any = None, *, channel: str = CHANNEL,
                 defer: Defer | None = None,
                 sources: Callable[[Any], Iterable[str]] | None = None,
                 rank: Callable[[str], int] | None = None,
                 url_issue: Callable[[str], Any] | None = None,
                 fetch: Callable[[str, str], int | None] | None = None) -> None:
        self._controller = controller
        self._channel = channel
        self._defer = defer if defer is not None else _later
        self._sources = sources if sources is not None else _search_sources
        self._rank = rank if rank is not None else _source_rank
        self._url_issue = url_issue if url_issue is not None else _url_issue
        self._fetch = fetch if fetch is not None else _fetch_chapter_count
        self._tokens = itertools.count(1)
        self._cancelled: set[int] = set()
        self.problem = ""
        # The running lookup: token, seq, done, groups, total, failed.
        self._lookup: dict | None = None
        # The answered groups (match id -> results by rank), for a pick.
        self._groups: dict[str, list[dict]] = {}
        self._picks: dict[int, threading.Event] = {}
        # One bound method object per event: the bus unsubscribes by identity.
        self._handlers = tuple((f"{channel}_{name}", getattr(self, f"_on_{name}"))
                               for name in EVENTS)
        events = getattr(controller, "events", None)
        if events is not None:
            for event, handler in self._handlers:
                events.subscribe(event, handler)

    def close(self) -> None:
        """Stop following the bus and end a running sweep."""
        self._end_sweep()
        for stop in self._picks.values():
            stop.set()
        self._picks.clear()
        events = getattr(self._controller, "events", None)
        if events is not None:
            for event, handler in self._handlers:
                events.unsubscribe(event, handler)

    # ── the lookup ──────────────────────────────────────────────────

    def lookup(self, query: str, done: Done) -> int:
        token = next(self._tokens)
        self._end_sweep()
        self.problem = ""
        self._groups = {}
        controller = self._controller
        if controller is None or getattr(controller, "closing", False):
            self._empty(token, done)
            return token
        texts = _texts()
        sources = list(self._sources(controller.config) or [])
        network = getattr(controller, "network", None)
        if not sources:
            self.problem = texts.NO_SOURCES_TEXT
        elif network is not None and not network.is_online:
            self.problem = texts.OFFLINE_TEXT
        if self.problem:
            self._empty(token, done)
            return token
        seq = controller.worker.search_manga(str(query or "").strip(), sources,
                                             channel=self._channel)
        if seq is None or seq < 0:
            self.problem = texts.OFFLINE_TEXT
            self._empty(token, done)
            return token
        self._lookup = {"token": token, "seq": seq, "done": done, "groups": {},
                        "total": len(sources), "failed": 0}
        self._defer(EARLY_MS, lambda: self._deadline(token, early=True))
        self._defer(LATEST_MS, lambda: self._deadline(token, early=False))
        return token

    def cancel(self, token: int) -> None:
        token = int(token)
        stop = self._picks.pop(token, None)
        if stop is not None:
            stop.set()
            return
        lookup = self._lookup
        if lookup is not None and lookup["token"] == token:
            self._end_sweep()
        self._cancelled.add(token)

    def _empty(self, token: int, done: Done) -> None:
        """Answer [] on the next turn of the event loop."""
        def answer() -> None:
            if token in self._cancelled:
                self._cancelled.discard(token)
                return
            done(token, [])
        self._defer(0, answer)

    def _end_sweep(self) -> None:
        if self._lookup is None:
            return
        self._lookup = None
        worker = getattr(self._controller, "worker", None)
        if worker is not None:
            worker.cancel_search(self._channel)

    def _current(self, data: Any) -> dict | None:
        lookup = self._lookup
        if lookup is None or not isinstance(data, dict) or data.get("seq") != lookup["seq"]:
            return None
        return lookup

    def _on_started(self, data: Any) -> None:
        lookup = self._current(data)
        if lookup is not None and data.get("total_sources"):
            lookup["total"] = int(data["total_sources"])

    def _on_result(self, data: Any) -> None:
        lookup = self._current(data)
        if lookup is None:
            return
        url = str(data.get("url") or "")
        source = str(data.get("source") or "")
        title = str(data.get("title") or "").strip()
        key = group_key(title)
        if not (url and source and key) or self._url_issue(url) is not None:
            return
        results = lookup["groups"].setdefault(key, [])
        if any(result["source"] == source for result in results):
            return  # one result per source: the first
        results.append({"source": source, "url": url, "title": title,
                        "cover_url": str(data.get("cover_url") or "")})

    def _on_source_done(self, data: Any) -> None:
        pass  # the results came already

    def _on_source_failed(self, data: Any) -> None:
        lookup = self._current(data)
        if lookup is not None:
            lookup["failed"] += 1

    def _on_complete(self, data: Any) -> None:
        lookup = self._current(data)
        if lookup is not None:
            self._lookup = None
            self._finish(lookup)

    def _deadline(self, token: int, early: bool) -> None:
        lookup = self._lookup
        if lookup is None or lookup["token"] != token or (early and not lookup["groups"]):
            return
        self._end_sweep()
        self._finish(lookup)

    def _finish(self, lookup: dict) -> None:
        matches = self._matches(lookup["groups"])
        if not matches and lookup["total"] and lookup["failed"] >= lookup["total"]:
            self.problem = SEARCH_FAILED
        lookup["done"](lookup["token"], matches)

    def _matches(self, groups: dict[str, list[dict]]) -> list[dict]:
        """The groups as matches: most sources first, then the best rank,
        then the title; at most MAX_MATCHES, each remembered for a pick."""
        ranked = []
        for key, results in groups.items():
            results = sorted(results, key=lambda r: (self._rank(r["source"]), r["source"]))
            ranked.append((-len(results), self._rank(results[0]["source"]),
                           results[0]["title"].casefold(), key, results))
        ranked.sort(key=lambda entry: entry[:4])
        self._groups = {}
        matches = []
        for _count, _rank, _title, key, results in ranked[:MAX_MATCHES]:
            self._groups[key] = results
            cover = next((r["cover_url"] for r in results if r["cover_url"]), "")
            matches.append({"id": key, "title": results[0]["title"], "cover_url": cover,
                            "chapters": 0, "sources": len(results)})
        return matches

    # ── the pick ────────────────────────────────────────────────────

    def pick_sources(self, match: dict, done: Done) -> int:
        token = next(self._tokens)
        self.problem = ""
        candidates = list(self._groups.get(str((match or {}).get("id") or ""), []))
        tasks = getattr(self._controller, "tasks", None)
        if not candidates or tasks is None:
            def none() -> None:
                if token in self._cancelled:
                    self._cancelled.discard(token)
                    return
                done(token, None)
            self._defer(0, none)
            return token
        stop = threading.Event()
        self._picks[token] = stop
        fetch = self._fetch

        def job() -> list:
            proven = []
            for index, candidate in enumerate(candidates[:MAX_TRIES]):
                if stop.is_set():
                    return []
                count = fetch(candidate["source"], candidate["url"])
                if count:
                    proven.append((candidate, int(count), index))
                if len(proven) >= WANTED:
                    break
            return proven

        tasks.run(job, lambda proven: self._picked(token, done, proven),
                  lambda _error: self._picked(token, done, []))
        return token

    def _picked(self, token: int, done: Done, proven: Any) -> None:
        stop = self._picks.pop(token, None)
        if stop is None or stop.is_set():
            return
        proven = [p for p in (proven or []) if p[1] > 0]
        if not proven:
            self.problem = NOT_OPENED
            done(token, None)
            return
        # Most chapters first; a tie goes to the better rank (tried first).
        proven.sort(key=lambda p: (-p[1], p[2]))

        def entry(item: tuple, reason: str) -> dict:
            candidate, count, _index = item
            return {"source": candidate["source"], "url": candidate["url"],
                    "reason": reason.format(chapters_text(count)), "chapters": count}

        primary = entry(proven[0], PRIMARY_REASON)
        backup = entry(proven[1], BACKUP_REASON) if len(proven) > 1 else None
        done(token, {"primary": primary, "backup": backup})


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

    def lookup(self, query: str, done: Done) -> int:
        token = next(self._tokens)
        self.lookups.append(str(query))
        found = [dict(match) for match in self.matches]
        self._send(lambda: done(token, found))
        return token

    def cancel(self, token: int) -> None:
        self.cancelled.append(int(token))

    def pick_sources(self, match: dict, done: Done) -> int:
        token = next(self._tokens)
        self.picks.append(dict(match))
        pick = self.pick
        self._send(lambda: done(token, pick))
        return token
