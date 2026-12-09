"""The series page's "Download chapters" dialog (``chapters.range``): a
range of chapter numbers, three quick picks, whether chapters already on
this device are skipped, and an exact preview of what will be queued.

The dialog works on the chapter list the page shows (the chapter list
view model's cached context): the count is exact and the chapters are
admitted one by one, as one download batch, through the same request as
a row's Download button. The widget dialog asked the source for a fresh
list first; here "Check now" on the same page does that.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ....chapters import chapter_order_key, chapter_sort_key, format_chapter_value
from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

EPS = 0.001
LATEST = 10
OFFLINE_NOTE = "You're offline. Connect to download chapters."
NO_LIST_NOTE = "No chapter list yet. Use Check now on the series page first."
NOTHING_NOTE = "Every chapter in that range is already on this device or queued."
REVERSED_NOTE = "The first chapter must not be after the last."
PICK_LABELS = {"unread": "All unread", "latest": f"Latest {LATEST}", "all": "Everything"}


# ── pure rules ──────────────────────────────────────────────────────


def number_of(label: Any) -> float:
    """The chapter's number by the application's rule; 0.0 without one."""
    return chapter_sort_key(label)


def parse(text: str) -> float | None:
    """A typed bound: a finite number of at least 0, else None."""
    text = str(text or "").strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _requestable(ctx: dict) -> list[str]:
    """The chapters that can be asked for: listed with an address."""
    return [num for num, entry in ctx["merged"].items()
            if isinstance(entry, dict) and (entry.get("url") or entry.get("source_url"))]


def _values(ctx: dict) -> list[float]:
    return sorted(number_of(num) for num in _requestable(ctx))


def bounds(ctx: dict | None) -> tuple[float, float] | None:
    """The lowest and highest requestable number; None without any."""
    if ctx is None:
        return None
    values = _values(ctx)
    return (values[0], values[-1]) if values else None


def _first_unread(ctx: dict) -> float | None:
    """The lowest requestable number above the highest read one (the
    lowest when nothing is read); None when everything is read."""
    values = _values(ctx)
    if not values:
        return None
    read = ctx["read"] | ctx["external"]
    if not read:
        return values[0]
    top = max(number_of(num) for num in read)
    return next((value for value in values if value > top + EPS), None)


def defaults(ctx: dict | None) -> tuple[str, str]:
    """The texts the fields open with: from the first unread chapter (the
    highest when everything is read) to the highest."""
    span = bounds(ctx)
    if span is None:
        return ("", "")
    low = _first_unread(ctx)
    if low is None:
        low = span[1]
    return (format_chapter_value(low), format_chapter_value(span[1]))


def quick_picks(ctx: dict | None) -> list[dict]:
    """All unread, Latest 10 and Everything, each left out when its range
    holds no requestable chapter."""
    span = bounds(ctx)
    if span is None:
        return []
    picks = []
    first = _first_unread(ctx)
    if first is not None:
        picks.append(("unread", first))
    values = _values(ctx)
    picks.append(("latest", values[-min(LATEST, len(values))]))
    picks.append(("all", span[0]))
    return [{"key": key, "label": PICK_LABELS[key], "from": format_chapter_value(low),
             "to": format_chapter_value(span[1])} for key, low in picks]


def _busy(live: dict, num: str) -> bool:
    value = live.get(num)
    return bool(value) and value[0] in ("queued", "downloading")


def selection(ctx: dict | None, live: dict, low: float, high: float, skip: bool) -> list[str]:
    """The chapters a request for ``low``..``high`` asks for, oldest first:
    requestable, not waiting or running, and (with ``skip``) not on this
    device."""
    if ctx is None:
        return []
    chosen = [num for num in _requestable(ctx)
              if low - EPS <= number_of(num) <= high + EPS
              and num not in ctx["pending"] and not _busy(live, num)
              and not (skip and num in ctx["downloaded"])]
    return sorted(chosen, key=chapter_order_key)


def note(ctx: dict | None, low: float | None, high: float | None,
         count: int, offline: bool) -> tuple[str, str]:
    """The text under the fields and its tone ("accent" or "plain")."""
    span = bounds(ctx)
    if offline:
        return (OFFLINE_NOTE, "plain")
    if span is None:
        return (NO_LIST_NOTE, "plain")
    if low is None or high is None:
        return (f"Enter a range between {format_chapter_value(span[0])} and "
                f"{format_chapter_value(span[1])}.", "plain")
    if high < low:
        return (REVERSED_NOTE, "plain")
    if count > 0:
        noun = "chapter" if count == 1 else "chapters"
        return (f"{count} {noun} will be queued.", "accent")
    return (NOTHING_NOTE, "plain")


# ── the dialog's view model ─────────────────────────────────────────


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "DownloadRangeViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("Created by the application")
class DownloadRangeViewModel(QObject):
    """One opening of the dialog: the series, the chapter list it was
    opened on, and what the user typed. ``owner`` is the chapter list view
    model: it marks the queued rows."""

    changed = Signal()

    def __init__(self, controller: Any = None, owner: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._owner = owner
        self._manga: dict | None = None
        self._ctx: dict | None = None
        self._live: dict = {}
        self._from = ""
        self._to = ""
        self._skip = True
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    title = Property(str, _value("title"), notify=changed)
    fromText = Property(str, _value("fromText"), notify=changed)
    toText = Property(str, _value("toText"), notify=changed)
    skip = Property(bool, _value("skip"), notify=changed)
    # One map per pick: key, label.
    quick = Property("QVariantList", _value("quick"), notify=changed)
    note = Property(str, _value("note"), notify=changed)
    noteTone = Property(str, _value("noteTone"), notify=changed)
    count = Property(int, _value("count"), notify=changed)
    buttonText = Property(str, _value("buttonText"), notify=changed)
    canAccept = Property(bool, _value("canAccept"), notify=changed)

    # ── opening and closing ─────────────────────────────────────────

    @property
    def is_open(self) -> bool:
        return self._manga is not None

    def begin(self, manga: dict, ctx: dict | None, live: dict) -> None:
        """Open on ``manga``'s chapter list: the default range, skipping
        the chapters on this device."""
        self._manga = manga
        self._ctx = ctx
        self._live = dict(live)
        self._from, self._to = defaults(ctx)
        self._skip = True
        self._announce()

    def end(self) -> None:
        """The dialog closed: forget the series."""
        self._manga = None
        self._ctx = None
        self._live = {}
        self._announce()

    def refresh_context(self, ctx: dict | None, live: dict) -> None:
        """The chapter list changed while the dialog is open (a download
        finished, a check listed more): the preview follows it."""
        if not self.is_open:
            return
        self._ctx = ctx
        self._live = dict(live)
        self._announce()

    # ── edits ───────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setFrom(self, text: str) -> None:
        self._from = str(text)
        self._announce()

    @Slot(str)
    @guarded
    def setTo(self, text: str) -> None:
        self._to = str(text)
        self._announce()

    @Slot(bool)
    @guarded
    def setSkip(self, on: bool) -> None:
        self._skip = bool(on)
        self._announce()

    @Slot(str)
    @guarded
    def pick(self, key: str) -> None:
        """Set both fields from a quick pick."""
        found = next((p for p in quick_picks(self._ctx) if p["key"] == key), None)
        if found is None:
            return
        self._from, self._to = found["from"], found["to"]
        self._announce()

    @Slot(result=bool)
    @guarded
    def accept(self) -> bool:
        """Queue the previewed chapters. False, with nothing requested, when
        nothing can be queued; True once a request was made."""
        self._announce()
        if not self._values["canAccept"] or self._manga is None:
            return False
        from ..core.chapter_download import request_many, request_summary

        numbers = self._selection()
        entries = [self._ctx["merged"][num] for num in numbers]
        title = str(self._manga.get("title") or "")
        result = request_many(self._controller, self._manga, entries, label=title)
        if self._owner is not None and result["numbers"]:
            self._owner.mark_queued(result["numbers"])
        text, kind = request_summary(result)
        self._controller.toast(text, kind)
        return True

    # ── internals ───────────────────────────────────────────────────

    def _offline(self) -> bool:
        network = getattr(self._controller, "network", None)
        return network is not None and not network.is_online

    def _range(self) -> tuple[float | None, float | None]:
        return parse(self._from), parse(self._to)

    def _selection(self) -> list[str]:
        low, high = self._range()
        if low is None or high is None or high < low:
            return []
        return selection(self._ctx, self._live, low, high, self._skip)

    def _compute(self) -> dict:
        offline = self._offline()
        count = len(self._selection()) if self.is_open else 0
        low, high = self._range()
        text, tone = note(self._ctx, low, high, count, offline)
        return {"title": str((self._manga or {}).get("title") or ""),
                "fromText": self._from, "toText": self._to, "skip": self._skip,
                "quick": [{"key": p["key"], "label": p["label"]}
                          for p in quick_picks(self._ctx)],
                "note": text, "noteTone": tone, "count": count,
                "buttonText": f"Download {count}" if count else "Download",
                "canAccept": count > 0 and not offline}

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
