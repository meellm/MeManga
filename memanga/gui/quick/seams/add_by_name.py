"""Finding a series by its name for "Add manga" ("Find it for me"): the
series matching a typed name, then the primary and backup sources picked
for the one chosen.

The shipped implementation is a sample (``STUB``): a built-in list of
well-known series, answered after a short delay, and two real supported
sources with addresses made from the title. A real backend replaces it;
the dialog and its view-model need no change then. Answers come on the
GUI thread; nothing touches the network.
"""

from __future__ import annotations

import itertools
import re
from typing import Any, Callable, Iterable, Protocol

from PySide6.QtCore import QTimer

# done(token, value)
Done = Callable[[int, Any], None]
# defer(milliseconds, callback)
Defer = Callable[[int, Callable[[], None]], None]

LOOKUP_MS = 350
PICK_MS = 500
MAX_MATCHES = 8
PRIMARY_REASON = "Most complete · updates first"
BACKUP_REASON = "Same chapters · separate site"
SOURCES = ("mangadex.org", "weebcentral.com")
# (title, chapters, sources found on): the mockup's eight, then four more.
SERIES = (
    ("Blue Lock", 290, 9),
    ("Blue Lock: Episode Nagi", 38, 4),
    ("Blue Box", 180, 7),
    ("Blue Period", 75, 6),
    ("Kagurabachi", 73, 8),
    ("One Piece", 1130, 12),
    ("Vagabond", 327, 6),
    ("Dungeon Meshi", 97, 7),
    ("Berserk", 375, 8),
    ("Vinland Saga", 220, 7),
    ("Chainsaw Man", 200, 9),
    ("Frieren: Beyond Journey's End", 140, 8),
)


def slug(title: str) -> str:
    """``title`` as an address segment: lower case, words joined by "-"."""
    return re.sub(r"[^a-z0-9]+", "-", str(title or "").lower()).strip("-")


class AddByName(Protocol):
    """``lookup`` and ``pick_sources`` return a token and answer later
    through ``done(token, value)``; ``cancel`` drops a pending answer.

    A match is ``{"id", "title", "cover_url", "chapters", "sources"}``; a
    pick is ``{"primary": {"source", "url", "reason"}, "backup": {...} or
    None}``."""

    def lookup(self, query: str, done: Done) -> int: ...

    def cancel(self, token: int) -> None: ...

    def pick_sources(self, match: dict, done: Done) -> int: ...


def _later(ms: int, callback: Callable[[], None]) -> None:
    QTimer.singleShot(ms, callback)


def _supported() -> Iterable[str]:
    from ....downloader.sources import get_supported_sources

    return get_supported_sources()


def _defaults() -> Iterable[str]:
    from ....scrapers.catalog import DEFAULT_ENABLED_SOURCES

    return DEFAULT_ENABLED_SOURCES


def matches_for(query: str) -> list[dict]:
    """The sample series whose title holds ``query`` (any case)."""
    wanted = str(query or "").strip().casefold()
    if not wanted:
        return []
    return [{"id": slug(title), "title": title, "cover_url": "", "chapters": chapters,
             "sources": sources}
            for title, chapters, sources in SERIES if wanted in title.casefold()][:MAX_MATCHES]


class SampleAddByName:
    """The sample: answers from :data:`SERIES` after ``LOOKUP_MS`` and
    picks :data:`SOURCES` after ``PICK_MS`` (the first two default search
    sources when one of them is not supported)."""

    STUB = True
    available = True
    reason = ""

    def __init__(self, defer: Defer | None = None,
                 supported: Callable[[], Iterable[str]] | None = None,
                 defaults: Callable[[], Iterable[str]] | None = None) -> None:
        self._defer = defer if defer is not None else _later
        self._supported = supported if supported is not None else _supported
        self._defaults = defaults if defaults is not None else _defaults
        self._tokens = itertools.count(1)
        self._cancelled: set[int] = set()

    def lookup(self, query: str, done: Done) -> int:
        token = next(self._tokens)
        found = matches_for(query)
        self._defer(LOOKUP_MS, lambda: self._answer(token, done, found))
        return token

    def cancel(self, token: int) -> None:
        self._cancelled.add(int(token))

    def pick_sources(self, match: dict, done: Done) -> int:
        token = next(self._tokens)
        pick = self.pick_for(match)
        self._defer(PICK_MS, lambda: self._answer(token, done, pick))
        return token

    def sources(self) -> tuple[str, str]:
        """The primary and backup source keys the sample picks."""
        supported = set(self._supported())
        if all(source in supported for source in SOURCES):
            return SOURCES
        first = [source for source in self._defaults() if source in supported][:2]
        return (first[0], first[1]) if len(first) == 2 else SOURCES

    def pick_for(self, match: dict) -> dict:
        primary, backup = self.sources()
        segment = slug(match.get("title", ""))
        return {"primary": {"source": primary, "url": f"https://{primary}/title/{segment}",
                            "reason": PRIMARY_REASON},
                "backup": {"source": backup, "url": f"https://{backup}/title/{segment}",
                           "reason": BACKUP_REASON}}

    def _answer(self, token: int, done: Done, value: Any) -> None:
        if token in self._cancelled:
            self._cancelled.discard(token)
            return
        done(token, value)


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
