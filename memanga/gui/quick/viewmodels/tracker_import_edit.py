"""One row of an import from the trackers, opened in its editor
(``App.trackerImport.editor``), and the source matching of the rows that
add a series.

The editor is the widget dialog's "Edit row" page (``_fill_edit`` and its
setters): every change goes through the session's method of the same
meaning, so the engine's rules decide; a refused change says why and
changes nothing.

The matching looks each new series up by its title through the
``add_by_name`` seam, one row at a time, and gives a found series the
seam's primary source: one found by the source search whose chapter list
opened. A source the user chose, pasted or removed is never touched.
"""

from __future__ import annotations

import weakref
from typing import Any, Callable, Iterable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_import_texts as IT
from ... import tracker_texts as TT
from ..core.guard import guarded
from ..seams.add_by_name import group_key

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

ADD_NEW = "Add as a new series"
# The token while a seam call runs: an answer given at once is this one.
ASKING = -1


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: Any) -> Any:
        return self._values[name]
    return get


def facts_lines(view: Any) -> list[str]:
    """The tracker lines first (status and progress decide a row), then
    "Novel", then the titles on the lists."""
    lines = []
    for provider, status, repeating, progress, total, updated in view.lists:
        amount = f"{progress} of {total}" if total else f"{progress}"
        words = "Re-reading" if repeating else TT.status_words(status)
        line = f"{TT.label(provider)}: {words} · {amount}"
        if updated:
            line += f" · updated {TT.local_date(updated)}"
        lines.append(line)
    if view.novel:
        lines.append("Novel")
    lines += [f"Title on the list: {title}" for title in view.titles]
    return lines


def link_choices(view: Any) -> list[dict]:
    """"Add as a new series" (not for a suggested row), then one "Link to"
    per candidate; ``value`` "" adds a new series."""
    if view.match == "linked" or not view.candidates:
        return []
    items = [] if view.match == "suggested" else [(ADD_NEW, None)]
    items += [(f"Link to ‘{title}’", title) for title in view.candidates]
    return [{"text": text, "value": value or "", "current": value == view.link_to}
            for text, value in items]


def follow_choices(view: Any) -> list[dict]:
    """Which list's status to follow, for a row on two lists."""
    if len(view.lists) != 2:
        return []
    (pa, sa, _ra, _pa, _ta, ua), (pb, sb, _rb, _pb, _tb, ub) = view.lists
    later_a = ua is not None and ub is not None and ua > ub
    later_b = ua is not None and ub is not None and ub > ua
    return [{"text": IT.follow_choice(provider, status, later), "value": provider,
             "current": view.follow == provider}
            for provider, status, later in ((pa, sa, later_a), (pb, sb, later_b))]


@QmlElement
@QmlUncreatable("ImportRowEditor is provided by App.trackerImport")
class ImportRowEditor(QObject):
    """The row being edited; empty while none is."""

    changed = Signal()

    def __init__(self, owner: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = weakref.ref(owner)
        self._key = ""
        self._message = ""
        self._values = self._compute(None)

    key = Property(str, _value("key"), notify=changed)
    heading = Property(str, _value("heading"), notify=changed)
    facts = Property("QVariantList", _value("facts"), notify=changed)
    resultText = Property(str, _value("resultText"), notify=changed)
    importShown = Property(bool, _value("importShown"), notify=changed)
    importOn = Property(bool, _value("importOn"), notify=changed)
    titleShown = Property(bool, _value("titleShown"), notify=changed)
    title = Property(str, _value("title"), notify=changed)
    linkChoices = Property("QVariantList", _value("linkChoices"), notify=changed)
    linkNote = Property(str, _value("linkNote"), notify=changed)
    followChoices = Property("QVariantList", _value("followChoices"), notify=changed)
    sourceShown = Property(bool, _value("sourceShown"), notify=changed)
    sourceText = Property(str, _value("sourceText"), notify=changed)
    removeSourceShown = Property(bool, _value("removeSourceShown"), notify=changed)
    finding = Property(bool, _value("finding"), notify=changed)
    autoShown = Property(bool, _value("autoShown"), notify=changed)
    autoOn = Property(bool, _value("autoOn"), notify=changed)
    autoReason = Property(str, _value("autoReason"), notify=changed)
    droppedText = Property(str, _value("droppedText"), notify=changed)
    message = Property(str, _value("message"), notify=changed)

    # ── what the view-model calls ───────────────────────────────────

    @property
    def row_key(self) -> str:
        return self._key

    def show(self, key: str) -> None:
        self._key = str(key or "")
        self._message = ""
        self.refill()

    def clear(self) -> None:
        self._key = ""
        self._message = ""
        self.refill()

    def say(self, text: str) -> None:
        self._message = str(text or "")
        self.refill()

    def refill(self) -> None:
        owner = self._owner()
        view = owner.view_of(self._key) if owner is not None and self._key else None
        finding = owner.finding(self._key) if owner is not None and view is not None else False
        values = self._compute(view, finding)
        if values != self._values:
            self._values = values
            self.changed.emit()

    # ── edits ───────────────────────────────────────────────────────

    @Slot(bool)
    @guarded
    def setImport(self, on: bool) -> None:
        self._edit(lambda session, key: session.set_selected(key, bool(on)))

    @Slot(str)
    @guarded
    def setTitle(self, text: str) -> None:
        if self._values["titleShown"]:
            self._edit(lambda session, key: session.set_title(key, str(text or "")),
                       all_rows=True)

    @Slot(str)
    @guarded
    def setLink(self, value: str) -> None:
        """Link to the candidate ``value``; "" adds a new series."""
        if any(choice["value"] == value for choice in self._values["linkChoices"]):
            self._edit(lambda session, key: session.set_link(key, value or None),
                       all_rows=True)

    @Slot(str)
    @guarded
    def setFollow(self, provider: str) -> None:
        if any(choice["value"] == provider for choice in self._values["followChoices"]):
            self._edit(lambda session, key: session.set_follow(key, provider))

    @Slot()
    @guarded
    def findSource(self) -> None:
        """"Choose…": the finder, on the row's title."""
        owner = self._owner()
        if owner is not None and self._values["sourceShown"]:
            owner.find_source(self._key)

    @Slot(str)
    @guarded
    def setSource(self, address: str) -> None:
        """A pasted address: the engine's address rule decides."""
        owner = self._owner()
        address = str(address or "").strip()
        if owner is not None and address and self._values["sourceShown"]:
            owner.user_source(self._key, address)

    @Slot()
    @guarded
    def removeSource(self) -> None:
        owner = self._owner()
        if owner is not None and self._values["removeSourceShown"]:
            owner.user_source(self._key, None)

    @Slot(bool)
    @guarded
    def setAuto(self, on: bool) -> None:
        if self._values["autoShown"]:
            self._edit(lambda session, key: session.set_auto_download(key, bool(on)))

    # ── internals ───────────────────────────────────────────────────

    def _edit(self, change: Callable[[Any, str], Any], all_rows: bool = False) -> None:
        owner = self._owner()
        if owner is None or not self._key:
            return
        owner.edit_row(self._key, change, all_rows=all_rows)

    def _compute(self, view: Any, finding: bool = False) -> dict:
        if view is None:
            return {"key": "", "heading": "", "facts": [], "resultText": "",
                    "importShown": False, "importOn": False, "titleShown": False,
                    "title": "", "linkChoices": [], "linkNote": "", "followChoices": [],
                    "sourceShown": False, "sourceText": "", "removeSourceShown": False,
                    "finding": False, "autoShown": False, "autoOn": False,
                    "autoReason": "", "droppedText": "", "message": self._message}
        linked = view.match == "linked"
        links = link_choices(view)
        source_on = bool(view.can_source)
        auto_on = view.auto in ("blocked", "off", "on")
        if linked:
            note = IT.LINKED_NOTE
        else:
            note = IT.LINK_NOTE if links else ""
        return {
            "key": view.key,
            "heading": IT.title_text(view),
            "facts": facts_lines(view),
            "resultText": IT.result_text(view),
            "importShown": view.match not in ("linked", "skipped"),
            "importOn": bool(view.select),
            "titleShown": source_on,
            "title": view.title if source_on else "",
            "linkChoices": links,
            "linkNote": note,
            "followChoices": follow_choices(view),
            "sourceShown": source_on,
            "sourceText": f"Source: {view.source_url or IT.NO_SOURCE}" if source_on else "",
            "removeSourceShown": source_on and view.source_url is not None,
            "finding": bool(finding) and source_on and view.source_url is None,
            "autoShown": auto_on,
            "autoOn": view.auto == "on",
            "autoReason": IT.auto_reason(view) if auto_on else "",
            "droppedText": IT.dropped_text(view) if view.auto == "manual_only" else "",
            "message": self._message,
        }


class SourceMatcher:
    """Looks the rows that add a series up through the ``add_by_name``
    seam, one at a time: selected rows first, then list order. ``changed``
    is called with the keys whose source cell changed."""

    def __init__(self, seam: Any, changed: Callable[[Iterable[str]], Any]) -> None:
        self._seam = seam
        self._changed = changed
        self._session: Any = None
        self._queue: list[str] = []
        self._current: str | None = None
        self._match: dict | None = None
        self._token: int | None = None
        self._user: set[str] = set()
        self._pumping = False
        self._again = False

    # ── what the view-model calls ───────────────────────────────────

    def start(self, session: Any) -> None:
        """Match the rows of ``session`` (a new plan: what ran is dropped)."""
        self.stop()
        self._user = set()
        self._session = session
        if session is None or self._seam is None:
            return
        views = [session.view(key) for key in session.keys()]
        wanted = [view for view in views if self._wanted(view)]
        wanted.sort(key=lambda view: (not view.select, view.index))
        self._queue = [view.key for view in wanted]
        if self._queue:
            # Drawn as being looked up until each one's answer comes.
            self._changed(list(self._queue))
        self._next()

    def stop(self) -> None:
        """Nothing more is looked up; a late answer is dropped."""
        token, self._token = self._token, None
        if token is not None and token != ASKING and self._seam is not None:
            self._seam.cancel(token)
        pending = ([self._current] if self._current else []) + self._queue
        self._current = None
        self._match = None
        self._queue = []
        self._session = None
        if pending:
            self._changed(pending)

    def user_set(self, key: str) -> None:
        """The user chose, pasted or removed this row's source: it is not
        matched (again)."""
        self._user.add(key)
        if key in self._queue:
            self._queue.remove(key)
            self._changed([key])
        if key == self._current:
            token, self._token = self._token, None
            if token is not None and token != ASKING and self._seam is not None:
                self._seam.cancel(token)
            self._current = None
            self._match = None
            self._changed([key])
            self._next()

    def finding(self, key: str) -> bool:
        return bool(key) and (key == self._current or key in self._queue)

    # ── internals ───────────────────────────────────────────────────

    def _wanted(self, view: Any) -> bool:
        return (bool(view.can_source) and view.source_url is None
                and view.key not in self._user)

    def _next(self) -> None:
        # An answer given at once comes back here while a lookup is being
        # started: the loop takes it up instead of going deeper.
        if self._pumping:
            self._again = True
            return
        self._pumping = True
        try:
            self._again = True
            while self._again:
                self._again = False
                self._start_one()
        finally:
            self._pumping = False

    def _start_one(self) -> None:
        session = self._session
        if session is None or self._current is not None:
            return
        while self._queue:
            key = self._queue.pop(0)
            view = session.view(key)
            if self._wanted(view):
                break
            self._changed([key])
        else:
            return
        self._current = key
        self._token = ASKING
        title = view.title or (view.titles[0] if view.titles else "")
        try:
            token = self._seam.lookup(title, self._on_lookup)
        except Exception:
            self._done(key)
            return
        if self._token == ASKING and self._current == key:
            self._token = token

    def _answers(self, token: int) -> bool:
        return self._current is not None and self._token in (token, ASKING)

    def _on_lookup(self, token: int, matches: Any) -> None:
        if not self._answers(token):
            return
        key = self._current
        view = self._session.view(key)
        # Compared as results are grouped: case and punctuation aside.
        names = {group_key(title) for title in (view.title, *view.titles) if title}
        names.discard("")
        found = next((match for match in (matches or [])
                      if isinstance(match, dict)
                      and group_key(match.get("title", "")) in names), None)
        if found is None:
            self._done(key)
            return
        self._match = dict(found)
        self._token = ASKING
        try:
            token = self._seam.pick_sources(dict(found), self._on_pick)
        except Exception:
            self._done(key)
            return
        if self._token == ASKING and self._current == key and self._match is not None:
            self._token = token

    def _on_pick(self, token: int, pick: Any) -> None:
        if not self._answers(token) or self._match is None:
            return
        key = self._current
        primary = pick.get("primary") if isinstance(pick, dict) else None
        url = primary.get("url") if isinstance(primary, dict) else None
        if url and key not in self._user:
            # A refused address counts as none found.
            self._session.set_source(key, str(url))
        self._done(key)

    def _done(self, key: str) -> None:
        self._current = None
        self._match = None
        self._token = None
        self._changed([key])
        self._next()
