"""A series' trackers on its page, and linking it (``App.trackers.links``;
the widget's ``TrackerBlock``, ``TrackerLinkDialog`` and
``TrackerUnlinkDialog``): one row per tracker for the series the page
shows, and the ``link_`` steps of the tracker dialog.

Rows and the dialog's card are read from the config and the state each
time (``tracker_detail.pair_views``); they hold no account name, account
id or token fact. Link and unlink are the tracker service's offline jobs,
whose results come through the controller's request router.

The list of matching entries comes from the ``tracker_matches`` seam. A
picked entry without a ``ref`` (the shipped sample) is linked in memory
only, for this session: nothing is written and nothing is sent for it.

Secrets: the id or address a user types is handed to the service and
kept only until a replace question is answered; it is never shown again,
logged or put in a message (the refusal sentences are fixed text).

Lifetime: a child of the tracker view-model, held weakly; the bus and the
router hold weak calls; close() unsubscribes.
"""

from __future__ import annotations

import time
import weakref
from datetime import datetime
from typing import Any, Callable
from urllib.parse import quote

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_service as TS
from ... import tracker_texts as TT
from ...tracker_detail import WAITING, pair_view, pair_views
from ..core import strings
from ..core.guard import guarded
from ..core.weak import WeakCall
from . import detail_facts

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

PREFIX = "link_"
PICK, ENTER, REPLACE, WORKING = "link_pick", "link_enter", "link_replace", "link_working"
MANAGE, UNLINK, FAILED = "link_manage", "link_unlink", "link_failed"
STEPS = (PICK, ENTER, REPLACE, WORKING, MANAGE, UNLINK, FAILED)
LINK_JOB, UNLINK_JOB = "link", "unlink"
# The find token while ``find`` runs: an answer given at once is this one.
ASKING = -1
EVENTS = (TS.EVENT_ACCOUNTS_CHANGED, TS.EVENT_FINISHED, "library_updated", "chapter_read")

PICK_TEXT = "Pick the {} entry that matches this series."
SEARCHING = "Looking on {}…"
NO_MATCH = "No matching entry was found on {}."
SAMPLE_TOAST = "Linked to {}."
SAMPLE_LINE = "{}: linked for this session only. Nothing is sent."
NOT_CONNECTED = "{} is not connected."
NOT_READ = "Not read from {} yet."
DAMAGED = "The stored details cannot be read."
LAST_SYNCED = "Last synced {}"
LINK, MANAGE_LABEL = "Link", "Manage"
SEARCH_PAGES = {"anilist": "https://anilist.co/search/manga?search={}",
                "mal": "https://myanimelist.net/manga.php?q={}"}
# The row's line under the tracker's name, by sync state of a linked pair.
SUBS = {"queued": "Linked · queued to send", "needs_attention": "Linked · needs attention",
        "failed": "Linked · needs attention", "damaged": "Linked · not read yet"}


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: Any) -> Any:
        return self._values[name]
    return get


def search_page(provider: str, title: str) -> str:
    """The tracker's search page for ``title``, the title encoded."""
    return SEARCH_PAGES[provider].format(quote(str(title), safe=""))


def row_sub(view: Any, sample: bool = False) -> str:
    """The row's one-line state (the table of the series page)."""
    if sample and not view.linked:
        return f"Linked · chapter {view.here} synced" if view.here else "Linked"
    if not view.linked:
        return "Not linked" if view.connected else "Account not connected"
    if not view.connected:
        return "Linked · account not connected"
    if view.sign_in:
        return "Linked · needs a new sign-in"
    sync = view.sync
    if sync == "up_to_date":
        return f"Linked · chapter {view.progress} synced"
    if sync == "ahead":
        return f"Linked · chapter {view.here} not sent yet"
    if sync == "behind":
        return f"Linked · chapter {view.progress} there"
    if sync == "retrying":
        return f"Linked · trying again at {TT.local_time(view.retry_at)}"
    return SUBS.get(sync or "", "Linked · not read yet")


@QmlElement
@QmlUncreatable("TrackerLinksFlow is provided by App.trackers")
class TrackerLinksFlow(QObject):
    """The Trackers card of the series page and its dialog steps."""

    changed = Signal()

    def __init__(self, owner: Any, controller: Any, matches: Any, *,
                 clock: Callable[[], float] = time.time,
                 open_url: Callable[[str], Any] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = weakref.ref(owner)
        self._controller = controller
        self._matches_seam = matches
        self._clock = clock
        self._open_url = open_url
        self._closed = False
        self._watched = ""
        # (title, provider) linked to a sample entry, this session only.
        self._sample_links: set[tuple[str, str]] = set()
        self._handlers: list[tuple[str, Callable]] = []
        self._reset()
        if controller is not None:
            for event in EVENTS:
                handler = WeakCall(self._on_facts_changed)
                self._handlers.append((event, handler))
                controller.events.subscribe(event, handler)
            controller.on_reload(self._on_reload, 26)
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    # One map per tracker: provider, name, sub, button, buttonName,
    # linked, description.
    rows = Property("QVariantList", _value("rows"), notify=changed)
    series = Property(str, _value("series"), notify=changed)
    provider = Property(str, _value("provider"), notify=changed)
    name = Property(str, _value("name"), notify=changed)
    text = Property(str, _value("text"), notify=changed)
    # Under the list of matches: searching, or none found.
    note = Property(str, _value("note"), notify=changed)
    # A refusal sentence on link_enter.
    message = Property(str, _value("message"), notify=changed)
    # One map per entry: title, meta, coverUrl.
    matches = Property("QVariantList", _value("matches"), notify=changed)
    searching = Property(bool, _value("searching"), notify=changed)
    fieldName = Property(str, _value("fieldName"), notify=changed)
    # link_manage: title, coverUrl, line, synced, state, connected,
    # openLabel, connectLabel.
    card = Property("QVariantMap", _value("card"), notify=changed)
    holdsClose = Property(bool, _value("holdsClose"), notify=changed)
    # Cancel on link_working until the job started.
    cancelShown = Property(bool, _value("cancelShown"), notify=changed)

    # ── what the view-models call ───────────────────────────────────

    @property
    def step(self) -> str:
        return self._step

    @property
    def tracker(self) -> str:
        """The tracker of the open dialog ("" when none)."""
        return self._provider

    def dialog_title(self) -> str:
        p = self._provider
        if self._step in (UNLINK, FAILED) or (self._step == WORKING
                                              and self._job == UNLINK_JOB):
            return TT.unlink_title(p)
        if self._step == MANAGE:
            return TT.label(p)
        return TT.link_title(p)

    def after_connect(self) -> None:
        """The connect steps ended with "Continue": picking, or back to
        the series card."""
        if self._provider and self._title:
            self._go_by_pair()

    def close(self) -> None:
        """The view-model closes: as a closed dialog, and the bus is left."""
        if self._closed:
            return
        self.closed()
        self._closed = True
        controller = self._controller
        if controller is not None:
            for event, handler in self._handlers:
                controller.events.unsubscribe(event, handler)
        self._handlers.clear()

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def watch(self, title: str) -> None:
        """The series page shows ``title`` ("" when it is left)."""
        self._watched = str(title or "")
        self._publish()

    @Slot(str)
    @guarded
    def open(self, provider: str) -> None:
        """A row's button: the dialog on the step the pair needs."""
        owner = self._owner()
        if (self._closed or owner is None or provider not in TT.PROVIDERS
                or not owner.may_open()):
            return
        entry = self._entry(self._watched)
        if entry is None:
            return
        self._reset()
        self._title, self._provider = self._watched, provider
        view = pair_view(entry, self._controller.state, provider)
        if not view.linked and not self._sample(view) and not view.connected:
            # D4: connect first, then pick.
            if not owner.begin_connect(provider, "link"):
                self._reset()
                return
        else:
            self._go_by_pair()
        owner.open_dialog()

    @Slot(int)
    @guarded
    def pick(self, index: int) -> None:
        if self._step != PICK or self._rid is not None:
            return
        if not 0 <= index < len(self._found):
            return
        match = self._found[index]
        if match.ref:
            self._request(LINK_JOB, match.ref, None)
            return
        # A sample entry: linked in memory only; nothing written or sent.
        self._sample_links.add((self._title, self._provider))
        self._toast(SAMPLE_TOAST.format(TT.label(self._provider)), "success")
        self._go(MANAGE)

    @Slot()
    @guarded
    def enterInstead(self) -> None:
        """"Enter the id or page address instead", also from the connect
        steps: a link needs no connection."""
        owner = self._owner()
        if not self._provider or self._rid is not None or owner is None:
            return
        owner.leave_connect()
        self._cancel_find()
        self._message = ""
        self._go(ENTER)

    @Slot(str)
    @guarded
    def link(self, text: str) -> None:
        if self._step != ENTER or self._rid is not None:
            return
        typed = str(text or "").strip()
        if typed:
            self._request(LINK_JOB, typed, None)

    @Slot()
    @guarded
    def replace(self) -> None:
        if self._step == REPLACE and self._replace_id is not None and self._typed:
            self._request(LINK_JOB, self._typed, self._replace_id)

    @Slot()
    @guarded
    def back(self) -> None:
        if self._step == REPLACE:
            self._typed = ""
            self._replace_id = None
            self._message = ""
            self._go(ENTER)

    @Slot()
    @guarded
    def askUnlink(self) -> None:
        view = self._view()
        if self._step != MANAGE or view is None:
            return
        self._waiting_update = view.linked and view.sync in WAITING
        self._go(UNLINK)

    @Slot()
    @guarded
    def unlink(self) -> None:
        if self._step != UNLINK or self._rid is not None:
            return
        key = (self._title, self._provider)
        view = self._view()
        if key in self._sample_links and (view is None or not view.linked):
            self._sample_links.discard(key)
            self._toast(TT.unlink_toast(self._provider, True), "success")
            self._after_unlink()
            return
        self._request(UNLINK_JOB, None, None)

    @Slot()
    @guarded
    def openSite(self) -> None:
        view = self._view()
        if view is None or self._open_url is None:
            return
        if view.url:
            self._open_url(view.url)
        elif self._sample(view):
            self._open_url(search_page(self._provider, self._title))

    @Slot()
    @guarded
    def syncNow(self) -> None:
        """D10: the open dialog goes on to the reviewed sync."""
        owner = self._owner()
        if self._step == MANAGE and owner is not None:
            owner.start_sync()

    @Slot()
    @guarded
    def connectFirst(self) -> None:
        """D5: a linked series whose tracker is not connected."""
        owner = self._owner()
        if self._step == MANAGE and owner is not None:
            owner.begin_connect(self._provider, "manage")

    @Slot()
    @guarded
    def closeAsked(self) -> None:
        """Cancel, Esc or the close button. While a request waits it is
        cancelled and the dialog closes; once its job started the dialog
        stays until the result."""
        owner = self._owner()
        if owner is None:
            return
        if self._step == WORKING and self._rid is not None:
            if self._started:
                return
            service = self._service()
            if service is not None and service.cancel(self._rid) is False:
                self._started = True
                self._publish()
                return
            self._end_request()
        owner.close_dialog()

    @Slot()
    @guarded
    def closed(self) -> None:
        """The dialog closed: a pending search is cancelled, a request is
        dropped and cancelled, the typed text is forgotten."""
        self._cancel_find()
        rid, self._rid = self._rid, None
        if rid is not None:
            self._controller.tracker_requests.drop(rid)
            service = self._service()
            if service is not None:
                service.cancel(rid)
        self._reset()
        self._publish()

    # ── results ─────────────────────────────────────────────────────

    def _on_result(self, result: Any) -> None:
        if result.request != self._rid:
            return
        step, data = result.step, dict(result.data or {})
        if step == "saving":
            self._started = True
            self._publish()
            return
        job = self._job
        self._end_request()
        if step == "linked":
            self._typed = ""
            self._replace_id = None
            self._sample_links.discard((self._title, self._provider))
            self._toast(TT.link_toast(self._provider, data), "success")
            self._go(MANAGE)
        elif step == "unlinked":
            self._toast(TT.unlink_toast(self._provider, data.get("removed")), "success")
            self._after_unlink()
        elif job == LINK_JOB and result.code == "other_id":
            old = data.get("existing_id")
            self._replace_id = old if isinstance(old, int) and not isinstance(old, bool) \
                else None
            self._question = TT.replace_question(self._title, self._provider, old,
                                                 data.get("id"))
            self._go(REPLACE)
        elif job == LINK_JOB:
            self._typed = ""
            self._replace_id = None
            self._message = TT.link_failure_text(result.code, self._provider, data)
            self._go(ENTER)
        else:
            self._question = TT.link_failure_text(result.code, self._provider, data)
            self._go(FAILED)

    def _on_found(self, token: int, found: list) -> None:
        if self._find_token not in (token, ASKING):
            return
        self._find_token = None
        self._found = list(found or [])
        self._publish()

    def _on_facts_changed(self, _data: Any = None) -> None:
        if not self._closed:
            self._publish()

    def _on_reload(self) -> None:
        if not self._closed:
            self._publish()

    # ── internals ───────────────────────────────────────────────────

    def _reset(self) -> None:
        self._title = ""
        self._provider = ""
        self._step = ""
        self._rid: int | None = None
        self._job = ""
        self._started = False
        self._waiting = False
        self._waiting_update = False
        self._typed = ""
        self._replace_id: int | None = None
        self._message = ""
        self._question = ""
        self._find_token: int | None = None
        self._found: list = []

    def _service(self) -> Any:
        return getattr(self._controller, "trackers", None)

    def _entry(self, title: str) -> dict | None:
        """The series' config entry, read now; None when it is gone."""
        if self._controller is None or not title:
            return None
        manga = self._controller.config.get("manga", []) or []
        return next((m for m in manga if isinstance(m, dict) and m.get("title") == title),
                    None)

    def _view(self) -> Any:
        entry = self._entry(self._title)
        if entry is None or not self._provider:
            return None
        return pair_view(entry, self._controller.state, self._provider)

    def _sample(self, view: Any) -> bool:
        """A sample link counts while no real one exists."""
        return not view.linked and (self._title, view.provider) in self._sample_links

    def _go_by_pair(self) -> None:
        view = self._view()
        if view is None:
            return
        if view.linked or self._sample(view):
            self._go(MANAGE)
        else:
            self._start_find()
            self._go(PICK)

    def _after_unlink(self) -> None:
        """D7: picking again when connected, else the dialog closes."""
        view = self._view()
        owner = self._owner()
        if view is not None and view.connected:
            self._start_find()
            self._go(PICK)
        elif owner is not None:
            owner.close_dialog()

    def _start_find(self) -> None:
        self._cancel_find()
        self._found = []
        state = self._controller.state
        count = getattr(state, "get_available_chapter_count", None)
        try:
            total = int(count(self._title)) if count is not None else None
        except (TypeError, ValueError):
            total = None
        self._find_token = ASKING
        token = self._matches_seam.find(self._provider, self._title, total or None,
                                        WeakCall(self._on_found))
        if self._find_token == ASKING:
            self._find_token = token

    def _cancel_find(self) -> None:
        token, self._find_token = self._find_token, None
        if token is not None and token != ASKING:
            self._matches_seam.cancel(token)

    def _request(self, job: str, text: str | None, replace_id: int | None) -> None:
        service = self._service()
        if service is None:
            return
        self._waiting = bool(getattr(service, "busy", False))
        if job == LINK_JOB:
            self._typed = text or ""
            rid = service.link(self._title, self._provider, text, replace_id=replace_id)
        else:
            rid = service.unlink(self._title, self._provider)
        self._job, self._rid, self._started = job, rid, False
        self._controller.tracker_requests.follow(rid, self._on_result)
        self._go(WORKING)

    def _end_request(self) -> None:
        if self._rid is not None:
            self._controller.tracker_requests.drop(self._rid)
        self._rid = None
        self._started = False

    def _go(self, step: str) -> None:
        if step != ENTER:
            self._message = ""
        self._step = step
        self._publish()
        owner = self._owner()
        if owner is not None:
            owner.set_step(step)

    def _toast(self, text: str, kind: str) -> None:
        toast = getattr(self._controller, "toast", None)
        if toast is not None:
            toast(text, kind)

    def _publish(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _rows(self) -> list[dict]:
        entry = self._entry(self._watched)
        if entry is None:
            return []
        rows = []
        for view in pair_views(entry, self._controller.state):
            name = TT.label(view.provider)
            sample = not view.linked and (self._watched, view.provider) in self._sample_links
            linked = view.linked or sample
            if sample:
                description = SAMPLE_LINE.format(name)
            else:
                state = TT.pair_state(view) if view.linked else ""
                description = f"{TT.pair_line(view)} {state}".strip()
            rows.append({"provider": view.provider, "name": name,
                         "sub": row_sub(view, sample),
                         "button": MANAGE_LABEL if linked else LINK,
                         "buttonName": f"Manage {name}" if linked else TT.link_name(view.provider),
                         "linked": linked, "description": description})
        return rows

    def _card(self, entry: dict | None) -> dict:
        view = self._view() if entry is not None else None
        if view is None or self._step != MANAGE:
            return {}
        name = TT.label(self._provider)
        if self._sample(view):
            status = strings.status_label(entry.get("status"))
            line = f"Chapter {view.here} · {status}" if view.here else status
            synced, state = "", ""
        else:
            if view.record == "damaged":
                line = DAMAGED
            elif view.record == "snapshot":
                line = f"Chapter {view.progress}"
                if view.total:
                    line += f" of {view.total}"
                line = f"{line} · {TT._tracker_status(view)}"
            else:
                line = NOT_READ.format(name)
            parts = []
            when = detail_facts.parse_time(view.fetched_at) if view.fetched_at else None
            if when is not None:
                ago = detail_facts.relative(when, datetime.fromtimestamp(self._clock()))
                if ago:
                    parts.append(LAST_SYNCED.format(ago))
            if view.media_id is not None:
                parts.append(f"id {view.media_id}")
            synced = " · ".join(parts)
            state = TT.pair_state(view) if view.connected else NOT_CONNECTED.format(name)
        return {"title": self._title, "coverUrl": str(entry.get("cover_url") or ""),
                "line": line, "synced": synced, "state": state,
                "connected": view.connected, "openLabel": f"Open on {name}",
                "connectLabel": f"Connect {name}"}

    def _text(self) -> str:
        p, step = self._provider, self._step
        if step == PICK:
            return PICK_TEXT.format(TT.label(p))
        if step == ENTER:
            return TT.link_intro(p)
        if step in (REPLACE, FAILED):
            return self._question
        if step == WORKING:
            if self._waiting:
                return TT.LINK_WAITING
            return TT.UNLINKING if self._job == UNLINK_JOB else TT.LINKING
        if step == UNLINK:
            return TT.unlink_question(self._title, p, self._waiting_update)
        return ""

    def _compute(self) -> dict:
        p = self._provider
        name = TT.label(p) if p else ""
        entry = self._entry(self._title) if self._title else None
        searching = self._find_token is not None
        note = ""
        if self._step == PICK:
            note = SEARCHING.format(name) if searching else \
                (NO_MATCH.format(name) if not self._found else "")
        cover = str((entry or {}).get("cover_url") or "")
        return {
            "rows": self._rows(),
            "series": self._title,
            "provider": p,
            "name": name,
            "text": self._text(),
            "note": note,
            "message": self._message if self._step == ENTER else "",
            "matches": [{"title": m.title, "meta": m.meta, "coverUrl": m.cover_url or cover}
                        for m in self._found] if self._step == PICK else [],
            "searching": searching and self._step == PICK,
            "fieldName": TT.link_field_name(p) if p else "",
            "card": self._card(entry),
            "holdsClose": self._step == WORKING and self._rid is not None,
            "cancelShown": self._step == WORKING and not self._started,
        }
