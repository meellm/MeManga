"""Finding a series' entry on a tracker, for linking it from the series
page ("Pick the AniList entry that matches this series").

The tracker clients cannot search yet, so the shipped implementation is a
sample (``STUB``): it answers after a short delay with two plausible
entries, the series itself and its light novel. A sample entry has no
tracker id (``ref`` is empty): picking one links the series in memory
only, for the rest of the session; nothing is written and nothing is
sent. A real backend answers with entries that carry an id or a page
address in ``ref``, which the service's link job takes. Answers come on
the GUI thread; nothing touches the network.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Callable, Protocol

from PySide6.QtCore import QTimer

FIND_MS = 400
MANGA = "Manga"
LIGHT_NOVEL = "Light novel"

# done(token, matches)
Done = Callable[[int, list], None]
# defer(milliseconds, callback)
Defer = Callable[[int, Callable[[], None]], None]


@dataclass(frozen=True)
class Match:
    """One entry on a tracker: what is shown, and what links it."""

    title: str
    meta: str
    ref: str = ""  # what service.link takes; "" for a sample entry
    cover_url: str = ""


class TrackerMatches(Protocol):
    """``find`` returns a token and answers later through
    ``done(token, matches)``; ``cancel`` drops a pending answer."""

    def find(self, provider: str, title: str, total: int | None, done: Done) -> int: ...

    def cancel(self, token: int) -> None: ...


def _later(ms: int, callback: Callable[[], None]) -> None:
    QTimer.singleShot(ms, callback)


def sample_matches(title: str, total: int | None) -> list[Match]:
    """The sample's two entries for ``title``; none for an empty title."""
    title = str(title or "").strip()
    if not title:
        return []
    chapters = f"{MANGA} · {total} chapters" if isinstance(total, int) and total > 0 else MANGA
    return [Match(title, chapters), Match(f"{title} (Light Novel)", LIGHT_NOVEL)]


class SampleTrackerMatches:
    """The sample: :func:`sample_matches` after ``FIND_MS``."""

    STUB = True
    available = True
    reason = ""

    def __init__(self, defer: Defer | None = None) -> None:
        self._defer = defer if defer is not None else _later
        self._tokens = itertools.count(1)
        self._cancelled: set[int] = set()

    def find(self, provider: str, title: str, total: int | None, done: Done) -> int:
        token = next(self._tokens)
        found = sample_matches(title, total)
        self._defer(FIND_MS, lambda: self._answer(token, done, found))
        return token

    def cancel(self, token: int) -> None:
        self._cancelled.add(int(token))

    def _answer(self, token: int, done: Done, found: list[Match]) -> None:
        if token in self._cancelled:
            self._cancelled.discard(token)
            return
        done(token, found)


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

    def find(self, provider: str, title: str, total: int | None, done: Done) -> int:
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
