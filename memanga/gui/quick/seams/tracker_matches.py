"""Finding a series' entry on a tracker, for linking it from the series
page ("Pick the AniList entry that matches this series").

The entries come from the tracker service's search: one request on the
tracker thread with the connected account. Each entry carries the
series id in ``ref``, which the service's link job takes. Answers come on
the GUI thread through the controller's request router; when an answer
is empty, ``reason`` says why ("" when nothing matched).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from ... import tracker_texts as TT

MANGA = "Manga"
LIGHT_NOVEL = "Light novel"
# The kind of an entry by the provider's format (AniList's upper-case
# words, MyAnimeList's lower-case ones); others get no label.
KINDS = {
    "MANGA": MANGA, "manga": MANGA,
    "NOVEL": LIGHT_NOVEL, "light_novel": LIGHT_NOVEL,
    "novel": "Novel",
    "ONE_SHOT": "One-shot", "one_shot": "One-shot",
    "doujinshi": "Doujinshi",
    "manhwa": "Manhwa",
    "manhua": "Manhua",
    "oel": "OEL",
}

# done(token, matches)
Done = Callable[[int, list], None]


@dataclass(frozen=True)
class Match:
    """One entry on a tracker: what is shown, and what links it."""

    title: str
    meta: str
    ref: str = ""  # the series id, as service.link takes it
    cover_url: str = ""


class TrackerMatches(Protocol):
    """``find`` returns a token and answers later through
    ``done(token, matches)``; ``cancel`` drops a pending answer.
    ``reason`` says why the last answer is empty, "" when nothing
    matched."""

    reason: str

    def find(self, provider: str, title: str, total: int | None, done: Done) -> int: ...

    def cancel(self, token: int) -> None: ...


def meta_line(kind: Any, total: Any) -> str:
    """The entry's kind and chapter count, e.g. "Manga · 42 chapters"."""
    label = KINDS.get(kind, "") if isinstance(kind, str) else ""
    count = ""
    if isinstance(total, int) and not isinstance(total, bool) and total > 0:
        count = "1 chapter" if total == 1 else f"{total} chapters"
    return " · ".join(part for part in (label, count) if part)


def to_match(row: Any) -> Match | None:
    """A service search row as a Match; None when it cannot be linked."""
    if not isinstance(row, dict):
        return None
    media_id = row.get("id")
    if isinstance(media_id, bool) or not isinstance(media_id, int) or media_id <= 0:
        return None
    titles = row.get("titles")
    title = titles[0] if isinstance(titles, (list, tuple)) and titles else None
    if not isinstance(title, str) or not title:
        return None
    cover = row.get("cover_url")
    return Match(title, meta_line(row.get("format"), row.get("total")), str(media_id),
                 cover if isinstance(cover, str) else "")


class ServiceTrackerMatches:
    """The tracker service's search. ``controller`` gives the service
    (``trackers``) and the request router (``tracker_requests``)."""

    STUB = False
    available = True

    def __init__(self, controller: Any = None) -> None:
        self._controller = controller
        self.reason = ""
        self._tokens = itertools.count(1)
        # request -> (token, done, provider), and token -> request
        self._open: dict[int, tuple[int, Done, str]] = {}
        self._requests: dict[int, int] = {}

    def find(self, provider: str, title: str, total: int | None, done: Done) -> int:
        token = next(self._tokens)
        service = getattr(self._controller, "trackers", None)
        router = getattr(self._controller, "tracker_requests", None)
        rid = None
        if service is not None and router is not None:
            try:
                rid = service.search(provider, str(title or ""))
            except Exception:
                rid = None
        if rid is None:
            self.reason = TT.search_failure_text("internal", provider, {})
            done(token, [])
            return token
        self._open[rid] = (token, done, provider)
        self._requests[token] = rid
        router.follow(rid, self._on_result)
        return token

    def cancel(self, token: int) -> None:
        rid = self._requests.pop(int(token), None)
        if rid is None:
            return
        self._open.pop(rid, None)
        self._controller.tracker_requests.drop(rid)
        self._controller.trackers.cancel(rid)

    def _on_result(self, result: Any) -> None:
        entry = self._open.pop(result.request, None)
        if entry is None:
            return
        token, done, provider = entry
        self._requests.pop(token, None)
        self._controller.tracker_requests.drop(result.request)
        if result.step == "found":
            rows = (result.data or {}).get("matches") or []
            found = [m for m in map(to_match, rows) if m is not None]
            self.reason = ""
        else:
            found = []
            self.reason = TT.search_failure_text(result.code, provider,
                                                 dict(result.data or {}))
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
