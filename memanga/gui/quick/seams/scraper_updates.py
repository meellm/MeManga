"""Scraper updates for the Sources page: checking whether newer scrapers
exist, applying them, and what the last update changed.

The shipped implementation is a sample (``STUB``): it walks the states of
the design with short delays and reports fixes and new sources taken from
the real catalogue, deterministically. Nothing is installed or changed;
the sample only reports. A real backend replaces it; the card, the
summary dialog and their view-model need no change then. Answers come on
the GUI thread; nothing touches the network.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Iterable, Protocol

from PySide6.QtCore import QTimer

from ..core import source_list

# done(status)
Done = Callable[[dict], None]
# defer(milliseconds, callback)
Defer = Callable[[int, Callable[[], None]], None]

CHECK_MS = 1100
APPLY_MS = 1300
MAX_FIXED = 6
MAX_ADDED = 3
LAST_CHECK_AGE = timedelta(days=6)
STATES = ("idle", "checking", "available", "updating", "done", "uptodate")


class ScraperUpdates(Protocol):
    """``status()`` is ``{"state", "checked_at", "fixes", "added"}``;
    ``check`` and ``apply`` change the state at once (to "checking" or
    "updating") and answer later through ``done(status)``; in any other
    state they do nothing. ``last_summary()`` is ``{"updated", "fixed":
    [domain, ...], "added": [{"domain", "language"}, ...]}`` or None."""

    def status(self) -> dict: ...

    def check(self, done: Done) -> None: ...

    def apply(self, done: Done) -> None: ...

    def last_summary(self) -> dict | None: ...

    def close(self) -> None: ...


def _later(ms: int, callback: Callable[[], None]) -> None:
    QTimer.singleShot(ms, callback)


def _catalog() -> list:
    from ....scrapers.catalog import source_catalog

    return source_catalog()


def _language(info: Any) -> str:
    from .languages import label_for, primary

    code = primary(getattr(info, "language", None))
    return label_for(code) if code else ""


def sample_lists(catalog: Iterable[Any], config: Any = None,
                 state: Any = None) -> tuple[list[str], list[dict]]:
    """(fixed domains, added sources) of the sample: first the library's
    failing sources, then the catalogue's sources that are not adult, in
    order, up to six; then the first three searchable, not adult sources
    switched off now that are not among them."""
    catalog = list(catalog)
    main = {}
    for info in catalog:
        for name in (info.domain, *(getattr(info, "aliases", ()) or ())):
            main.setdefault(str(name), str(info.domain))
    fixed: list[str] = []

    def add(domain: str) -> None:
        if domain and domain not in fixed and len(fixed) < MAX_FIXED:
            fixed.append(domain)

    if config is not None and state is not None:
        health = state.get_all_source_health() or {}
        for domain in source_list.library_sources(config):
            if (health.get(domain) or {}).get("status") in ("warning", "error"):
                add(main.get(domain, ""))
    for info in catalog:
        if not info.nsfw:
            add(str(info.domain))
    seeded = config is not None and config.get("sources.disabled") is not None
    off = source_list.disabled(config) if config is not None else set()
    added = []
    for info in catalog:
        if len(added) == MAX_ADDED:
            break
        switched_off = info.domain in off if seeded else not info.default_enabled
        if (getattr(info, "searchable", True) and not info.nsfw and switched_off
                and info.domain not in fixed):
            added.append({"domain": str(info.domain), "language": _language(info)})
    return fixed, added


class SampleScraperUpdates:
    """The design's sequence over the real catalogue (see the module)."""

    STUB = True
    available = True
    reason = ""

    def __init__(self, controller: Any = None, *,
                 catalog: Callable[[], Iterable[Any]] | None = None,
                 defer: Defer | None = None,
                 now: Callable[[], datetime] | None = None) -> None:
        self._controller = controller
        self._catalog_of = catalog if catalog is not None else _catalog
        self._catalog: list | None = None
        self._defer = defer if defer is not None else _later
        self._now = now if now is not None else datetime.now
        self._state = "idle"
        self._checked_at: datetime | None = self._now() - LAST_CHECK_AGE
        self._pending: tuple[list[str], list[dict]] = ([], [])
        self._summary: dict | None = None
        # A step scheduled before close() (or a newer step) does nothing.
        self._generation = 0

    def _lists(self) -> tuple[list[str], list[dict]]:
        if self._catalog is None:
            self._catalog = list(self._catalog_of())
        controller = self._controller
        return sample_lists(self._catalog, getattr(controller, "config", None),
                            getattr(controller, "state", None))

    def status(self) -> dict:
        fixed, added = self._pending
        return {"state": self._state, "checked_at": self._checked_at,
                "fixes": len(fixed), "added": len(added)}

    def last_summary(self) -> dict | None:
        if self._summary is None:
            return None
        return {"updated": self._summary["updated"], "fixed": list(self._summary["fixed"]),
                "added": [dict(item) for item in self._summary["added"]]}

    def check(self, done: Done) -> None:
        if self._state not in ("idle", "done", "uptodate"):
            return
        first = self._state == "idle"
        self._state = "checking"
        self._after(CHECK_MS, done, self._checked if first else self._up_to_date)

    def apply(self, done: Done) -> None:
        if self._state != "available":
            return
        self._state = "updating"
        self._after(APPLY_MS, done, self._applied)

    def close(self) -> None:
        self._generation += 1

    def _after(self, ms: int, done: Done, step: Callable[[], None]) -> None:
        self._generation += 1
        generation = self._generation

        def run() -> None:
            if generation != self._generation:
                return
            step()
            done(self.status())

        self._defer(ms, run)

    def _checked(self) -> None:
        self._pending = self._lists()
        self._state = "available"

    def _up_to_date(self) -> None:
        self._pending = ([], [])
        self._state = "uptodate"
        self._checked_at = self._now()

    def _applied(self) -> None:
        fixed, added = self._pending
        self._summary = {"updated": len(fixed) + len(added), "fixed": list(fixed),
                         "added": [dict(item) for item in added]}
        self._state = "done"
        self._checked_at = self._now()


class FakeScraperUpdates:
    """Answers at once with the given lists; ``fail`` makes ``check`` and
    ``apply`` raise before anything changes. Calls go to ``calls``."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, fixed: list[str] | None = None, added: list[dict] | None = None,
                 checked_at: datetime | None = None, *, up_to_date: bool = False) -> None:
        self.fixed = list(fixed or [])
        self.added = [dict(item) for item in added or []]
        self.checked_at = checked_at
        # The time a "done" or "uptodate" answer records, when set.
        self.answered_at: datetime | None = None
        self.up_to_date = up_to_date
        self.state = "idle"
        self.summary: dict | None = None
        self.fail: BaseException | None = None
        self.held: list[Callable[[], None]] = []
        self.hold = False
        self.calls: list[str] = []

    def status(self) -> dict:
        waiting = self.state in ("available", "updating")
        return {"state": self.state, "checked_at": self.checked_at,
                "fixes": len(self.fixed) if waiting else 0,
                "added": len(self.added) if waiting else 0}

    def last_summary(self) -> dict | None:
        return None if self.summary is None else dict(self.summary)

    def check(self, done: Done) -> None:
        self.calls.append("check")
        if self.fail is not None:
            raise self.fail
        if self.state not in ("idle", "done", "uptodate"):
            return
        self.state = "checking"
        self._answer(done, "uptodate" if self.up_to_date else "available")

    def apply(self, done: Done) -> None:
        self.calls.append("apply")
        if self.fail is not None:
            raise self.fail
        if self.state != "available":
            return
        self.state = "updating"
        self.summary = {"updated": len(self.fixed) + len(self.added),
                        "fixed": list(self.fixed), "added": [dict(a) for a in self.added]}
        self._answer(done, "done")

    def close(self) -> None:
        self.calls.append("close")
        self.held.clear()

    def release(self) -> None:
        """Gives the held answers."""
        held, self.held = self.held, []
        for answer in held:
            answer()

    def _answer(self, done: Done, state: str) -> None:
        def answer() -> None:
            self.state = state
            if self.answered_at is not None:
                self.checked_at = self.answered_at
            done(self.status())

        if self.hold:
            self.held.append(answer)
        else:
            answer()
