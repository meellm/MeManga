"""Import from the trackers (``App.trackerImport``; the widget's
``TrackerImportDialog``): read one list or both through the tracker
service, review the plan row by row, import it, and say what was done.

The plan, its rows and every rule are the engine's, through
:class:`memanga.gui.tracker_import.ImportSession`; the texts are
``tracker_import_texts``. Results of the service's request come through
the controller's request router. The rows are :class:`ImportRowsModel`;
one row's editor and the source matching are ``tracker_import_edit``.

An import never sends anything to a tracker and starts no check.

Lifetime: the bus and the router hold weak calls; close() leaves both,
ends the request and stops the matching.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_import_texts as IT
from ... import tracker_service as TS
from ... import tracker_texts as TT
from ..core import import_filter as F
from ..core.guard import guarded
from ..core.weak import WeakCall
from ..models.import_rows import ImportRowsModel
from .tracker_import_edit import ImportRowEditor, SourceMatcher

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

KIND = "import"  # the dialog's kind on the dialog stack
OWNER = "import"  # this view-model's name for the source finder
BOTH = "both"
STEPS = ("connect", "reading", "review", "edit", "confirm", "discard", "importing",
         "refused", "failed", "empty", "result")
CONNECT_TEXT = "Connect {} to read your list. Nothing is added until you press Import."
CONNECT_LABEL = "Connect {}"
NOTE_ONE = "{} series on your {} list"
NOTE_BOTH = "{} series on your lists"
IMPORTED = "Imported {} series"
REFRESHED = "Tracker details refreshed"
NOTHING_TEXT = "Nothing to import."
ROLLBACKS = ("rollback_state", "rollback_config")


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: Any) -> Any:
        return self._values[name]
    return get


def _providers(account: str) -> list[str]:
    return list(TT.PROVIDERS) if account == BOTH else [account]


@QmlElement
@QmlUncreatable("TrackerImportViewModel is provided by App")
class TrackerImportViewModel(QObject):
    """The import dialog's steps, the plan's rows and their edits."""

    changed = Signal()
    # A refusal is about this row: the list shows it as the current one.
    currentKeyRequested = Signal(str)

    def __init__(self, controller: Any, dialogs: Any, trackers: Any = None,
                 finder: Any = None, seams: Any = None, *, by_name: Any = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._trackers = trackers
        self._finder = finder
        # ``by_name``: the matcher's own seam; else the seams' (tests).
        seam = by_name if by_name is not None else (
            getattr(seams, "add_by_name", None) if seams is not None else None)
        self._rows = ImportRowsModel(self)
        self._editor = ImportRowEditor(self, self)
        self._matcher = SourceMatcher(seam, self._sources_changed)
        self._closed = False
        self._serial = 0
        self._rid: int | None = None
        self._session: Any = None
        self._step = ""
        self._account = "anilist"
        self._previous_account = "anilist"
        self._phase = "read"
        self._user_edited = False
        self._finding_key = ""
        self._reading: list[str] = []
        self._truncated: list[str] = []
        self._message = ""
        self._text = ""
        self._again = False
        self._back = False
        self._back_key = ""
        self._refresh_series = 0
        self._rollback = False
        self._hidden: dict = {}
        self._confirm: dict = {}
        self._result: dict = {}
        self._handlers: list[tuple[str, Callable]] = []
        if controller is not None:
            handler = WeakCall(self._on_accounts_changed)
            self._handlers.append((TS.EVENT_ACCOUNTS_CHANGED, handler))
            controller.events.subscribe(TS.EVENT_ACCOUNTS_CHANGED, handler)
        if finder is not None:
            finder.chosen.connect(self._on_chosen)
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    step = Property(str, _value("step"), notify=changed)
    account = Property(str, _value("account"), notify=changed)
    accounts = Property("QVariantList", _value("accounts"), notify=changed)
    connectText = Property(str, _value("connectText"), notify=changed)
    connectLabel = Property(str, _value("connectLabel"), notify=changed)
    readingLines = Property("QVariantList", _value("readingLines"), notify=changed)
    filterText = Property(str, _value("filterText"), notify=changed)
    show = Property(str, _value("show"), notify=changed)
    status = Property(str, _value("status"), notify=changed)
    sort = Property(int, _value("sort"), notify=changed)
    showChoices = Property("QVariantList", _value("showChoices"), constant=True)
    statusChoices = Property("QVariantList", _value("statusChoices"), constant=True)
    sortChoices = Property("QVariantList", _value("sortChoices"), constant=True)
    showing = Property(str, _value("showing"), notify=changed)
    hiddenLine = Property(str, _value("hiddenLine"), notify=changed)
    totalsLine = Property(str, _value("totalsLine"), notify=changed)
    truncatedLine = Property(str, _value("truncatedLine"), notify=changed)
    note = Property(str, _value("note"), notify=changed)
    footerNote = Property(str, _value("footerNote"), notify=changed)
    readingHint = Property(str, _value("readingHint"), notify=changed)
    primaryLabel = Property(str, _value("primaryLabel"), notify=changed)
    message = Property(str, _value("message"), notify=changed)
    text = Property(str, _value("text"), notify=changed)
    againShown = Property(bool, _value("againShown"), notify=changed)
    backShown = Property(bool, _value("backShown"), notify=changed)
    confirm = Property("QVariantMap", _value("confirm"), notify=changed)
    result = Property("QVariantMap", _value("result"), notify=changed)
    holdsClose = Property(bool, _value("holdsClose"), notify=changed)

    def _get_rows(self) -> ImportRowsModel:
        return self._rows

    def _get_editor(self) -> ImportRowEditor:
        return self._editor

    rows = Property(ImportRowsModel, _get_rows, constant=True)
    editor = Property(ImportRowEditor, _get_editor, constant=True)

    # ── opening and the lists read ──────────────────────────────────

    @Slot()
    @guarded
    def open(self) -> None:
        """Open the dialog on the lists of the connected trackers."""
        if not self._may_open():
            return
        connected = self._connected()
        if len(connected) == 2:
            self._account = BOTH
        elif connected:
            self._account = connected[0]
        else:
            self._account = TT.PROVIDERS[0]
        self._previous_account = self._account
        self._serial = self._dialogs.open(KIND, on_close=WeakCall(self._dialog_closed))
        self._start()

    @Slot(str)
    @guarded
    def setAccount(self, value: str) -> None:
        """Read another list (or both); after edits, ask first."""
        if value not in (*TT.PROVIDERS, BOTH) or value == self._account or not self._serial:
            return
        if value == BOTH and len(self._connected()) < 2:
            return
        if self._step == "importing":
            return
        self._previous_account = self._account
        self._account = value
        if self._asks_first():
            self._ask_discard()
            return
        self._start()

    @Slot()
    @guarded
    def connectAccount(self) -> None:
        """Connect the chosen tracker: the tracker dialog opens on top."""
        if self._step == "connect" and self._trackers is not None:
            missing = [p for p in _providers(self._account) if p not in self._connected()]
            if missing:
                self._trackers.connectAccount(missing[0])

    @Slot()
    @guarded
    def readAgain(self) -> None:
        if not self._serial or self._step == "importing":
            return
        if self._asks_first():
            self._previous_account = self._account
            self._ask_discard()
            return
        self._start()

    @Slot()
    @guarded
    def discardAndRead(self) -> None:
        if self._step == "discard":
            self._start()

    @Slot()
    @guarded
    def backToList(self) -> None:
        """From the row editor, the confirm step, the discard question or
        a refusal an edit can cure: the list again."""
        if self._session is None or self._step not in ("edit", "confirm", "discard",
                                                        "refused"):
            return
        if self._step == "refused" and not self._back_key:
            return  # only a new read can follow
        if self._step == "discard":
            self._account = self._previous_account
        key = self._editor.row_key or self._back_key
        self._editor.clear()
        self._back_key = ""
        self._go("review")
        if key:
            self.currentKeyRequested.emit(key)

    @Slot()
    @guarded
    def closeAsked(self) -> None:
        """Close, Cancel or Esc: never while the import runs."""
        if self._step != "importing" and self._serial and self._dialogs is not None:
            self._dialogs.reject(self._serial)

    # ── the review ──────────────────────────────────────────────────

    @Slot(str, str, str)
    @guarded
    def setFilter(self, text: str, show: str, status: str) -> None:
        if self._session is None or show not in F.SHOWS or status not in F.STATUSES:
            return
        self._rows.set_filter(text, show, status)
        self._recount()
        self._publish()

    @Slot()
    @guarded
    def clearFilter(self) -> None:
        if self._session is not None:
            self._rows.set_filter()
            self._recount()
            self._publish()

    @Slot(int)
    @guarded
    def setSort(self, index: int) -> None:
        if self._session is not None:
            self._rows.set_sort(int(index))
            self._publish()

    @Slot(str)
    @guarded
    def toggle(self, key: str) -> None:
        view = self.view_of(key)
        if view is None or view.match in F.NO_BOX:
            return
        self._user_edited = True
        self._after(self._session.set_selected(key, not view.select), key)

    @Slot()
    @guarded
    def selectShown(self) -> None:
        self._bulk(True)

    @Slot()
    @guarded
    def unselectShown(self) -> None:
        self._bulk(False)

    @Slot()
    @guarded
    def unselectAll(self) -> None:
        if self._session is None:
            return
        self._user_edited = True
        self._after_bulk(self._session.unselect_all(), False)

    @Slot(str)
    @guarded
    def edit(self, key: str) -> None:
        if self.view_of(key) is None or self._step not in ("review", "edit"):
            return
        self._message = ""
        self._editor.show(key)
        self._go("edit")

    @Slot()
    @guarded
    def primary(self) -> None:
        """"Import {n} series": a row still needing a choice opens; with
        auto-download on somewhere the confirm step; else the import."""
        session = self._session
        if session is None or self._step not in ("review", "edit"):
            return
        issue = session.check()
        if issue is not None:
            text = IT.edit_refusal_text(issue.code, self._provider_of(issue.key))
            if issue.key and self.view_of(issue.key) is not None:
                self._editor.show(issue.key)
                self._editor.say(text)
                self._go("edit")
                self.currentKeyRequested.emit(issue.key)
            else:
                self._say(text)
            return
        if session.auto_rows():
            self._fill_confirm()
            self._go("confirm")
            return
        self.importNow()

    @Slot()
    @guarded
    def importNow(self) -> None:
        session, service = self._session, self._service()
        if session is None or service is None or self._rid is None:
            return
        if self._step not in ("review", "edit", "confirm"):
            return
        if not service.import_apply(self._rid):
            self._say(IT.NOT_STARTED_TEXT)
            return
        # Kept for the result: the session is dropped before it comes.
        self._refresh_series = session.refreshed_series()
        self._matcher.stop()
        self._phase = "import"
        self._message = ""
        self._text = IT.IMPORTING_TEXT
        self._go("importing")

    # ── what the editor and the matching call ───────────────────────

    def view_of(self, key: str) -> Any:
        session = self._session
        if session is None or not key or key not in session.keys():
            return None
        return session.view(key)

    def finding(self, key: str) -> bool:
        return self._matcher.finding(key)

    def edit_row(self, key: str, change: Callable[[Any, str], Any], *,
                 all_rows: bool = False) -> None:
        """One edit of the editor's row: the session's own method."""
        session = self._session
        if session is None or self._step != "edit":
            return
        self._user_edited = True
        result = change(session, key)
        if result.ok:
            if all_rows:
                self._rows.refresh_all()
            else:
                self._rows.refresh(result.changed or [key])
            self._editor.say(IT.AUTO_OFF_TEXT if result.auto_off else "")
        else:
            self._editor.say(IT.edit_refusal_text(result.code, self._provider_of(result.key)))
        self._recount()
        self._publish()

    def find_source(self, key: str) -> None:
        """The source finder on the row's title, for this row."""
        view = self.view_of(key)
        if view is None or not view.can_source or self._finder is None:
            return
        self._finding_key = key
        self._finder.open(view.title or (view.titles[0] if view.titles else ""), OWNER)

    def user_source(self, key: str, url: str | None) -> None:
        """A source the user chose, pasted or removed: never matched."""
        session = self._session
        if session is None or self.view_of(key) is None:
            return
        self._user_edited = True
        self._matcher.user_set(key)
        result = session.set_source(key, url)
        if result.ok:
            self._rows.refresh([key])
            text = IT.AUTO_OFF_TEXT if result.auto_off else ""
        else:
            text = IT.edit_refusal_text(result.code, self._provider_of(result.key))
        if self._step == "edit" and self._editor.row_key == key:
            self._editor.say(text)
        else:
            self._message = text
        self._recount()
        self._publish()

    # ── closing ─────────────────────────────────────────────────────

    def close(self) -> None:
        """Leave the bus and the router; an open dialog's request ends."""
        if self._closed:
            return
        self._closed = True
        if self._serial and self._dialogs is not None and self._dialogs.holds(self._serial):
            self._dialogs.reject(self._serial)
        self._end_request()
        self._matcher.stop()
        controller = self._controller
        if controller is not None:
            for event, handler in self._handlers:
                controller.events.unsubscribe(event, handler)
        self._handlers.clear()
        if self._finder is not None:
            try:
                self._finder.chosen.disconnect(self._on_chosen)
            except (RuntimeError, TypeError):
                pass

    # ── steps ───────────────────────────────────────────────────────

    def _start(self) -> None:
        """Read the chosen lists, or ask to connect the chosen tracker."""
        connected = self._connected()
        if self._account == BOTH and len(connected) < 2:
            self._account = connected[0] if connected else TT.PROVIDERS[0]
        if any(p not in connected for p in _providers(self._account)):
            self._end_request()
            self._drop_session()
            self._message = ""
            self._go("connect")
            return
        self._read()

    def _read(self) -> None:
        service = self._service()
        self._end_request()
        self._drop_session()
        self._phase = "read"
        self._reading = []
        self._truncated = []
        self._message = ""
        self._text = IT.START_TEXT
        if service is None:
            return
        self._go("reading")
        rid = service.import_fetch(_providers(self._account))
        self._rid = rid
        self._controller.tracker_requests.follow(rid, self._on_result)

    def _ask_discard(self) -> None:
        self._text = IT.DISCARD_TEXT
        self._message = ""
        self._go("discard")

    def _on_result(self, result: Any) -> None:
        if self._closed or result.request != self._rid:
            return
        step, data = result.step, result.data or {}
        if step == TS.STEP_READING:
            self._reading.append(IT.reading_text(data.get("provider"), data.get("step")))
            self._publish()
        elif step == TS.STEP_PLAN:
            self._show_plan(data)
        elif step == TS.STEP_REFUSED:
            self._show_refused(result.code, data)
        elif step == TS.STEP_FAILED:
            self._forget_request()
            self._show_failed(result.code, data)
        elif step == TS.STEP_DONE:
            self._forget_request()
            self._show_result(data)

    def _show_plan(self, data: dict) -> None:
        session = self._service().import_session(self._rid)
        if session is None:
            return
        if not session.size:
            self._end_request()
            self._text = IT.EMPTY_TEXT
            self._go("empty")
            return
        self._session = session
        self._user_edited = False
        self._truncated = [IT.truncated_text(t.get("provider"), t.get("count") or 0)
                           for t in data.get("truncated") or [] if isinstance(t, dict)]
        self._rows.set_session(session, self._matcher.finding)
        self._recount()
        self._message = ""
        self._text = ""
        self._go("review")
        self._matcher.start(session)

    def _show_refused(self, code: Any, data: dict) -> None:
        key = data.get("key")
        self._text = IT.refused_import_text(code, self._provider_of(key))
        self._message = ""
        # An edit can cure it: "Back to the list" on that row; else only
        # a new read can follow.
        cured = not IT.import_refusal_needs_read(code)
        self._back_key = key if cured and isinstance(key, str) else ""
        self._go("refused")

    def _show_failed(self, code: Any, data: dict) -> None:
        if self._phase == "import":
            self._text = IT.failed_import_text(code, data)
            self._rollback = code in ROLLBACKS
        else:
            self._text = IT.fetch_failed_text(code, data)
            self._rollback = False
        self._drop_session()
        self._message = ""
        self._go("failed")

    def _show_result(self, data: dict) -> None:
        self._drop_session()
        config = getattr(self._controller, "config", None)
        state = getattr(self._controller, "state", None)
        manga = config.get("manga", []) if config is not None else []
        entries = {e.get("title"): e for e in (manga or []) if isinstance(e, dict)}
        added = list(data.get("added") or [])
        lines = []
        for title in added:
            try:
                progress = state.library.get_progress(title)
            except Exception:
                progress = None
            lines.append(IT.added_line(title, (entries.get(title) or {}).get("status"),
                                       progress))
        autos = list(data.get("auto_download") or [])
        ahead = int(data.get("ahead") or 0)
        sourceless = any(not (entries.get(t) or {}).get("sources") for t in added)
        self._result = {
            "summary": IT.result_summary(data, self._refresh_series),
            "added": IT.capped(lines),
            "auto": IT.capped(IT.auto_result_line(a.get("title"), a.get("after"))
                              for a in autos if isinstance(a, dict)),
            "autoNote": IT.AUTO_RESULT_NOTE if autos else "",
            "ahead": IT.ahead_text(ahead) if ahead > 0 else "",
            "noSource": IT.NO_SOURCE_NOTE if sourceless else "",
            "sent": IT.RESULT_NOTHING_SENT,
        }
        count = len(added) + len(data.get("linked") or [])
        self._toast(IMPORTED.format(count) if count else REFRESHED, "success")
        self._text = ""
        self._message = ""
        self._go("result")

    def _fill_confirm(self) -> None:
        session = self._session
        totals = self._totals()
        autos = session.auto_rows()
        nothing = not totals.get("add") and not totals.get("link")
        self._confirm = {
            "totals": IT.totals_text(totals),
            "changes": IT.changes_text(session.changes(), creates=bool(totals["add"])),
            "autoHeading": IT.auto_heading(len(autos)) if autos else "",
            "autoLines": [IT.auto_line(title, progress, host)
                          for _key, title, progress, host in autos],
            "risk": IT.AUTO_RISK_TEXT if autos else "",
            "refresh": IT.refresh_only_text(totals["refresh_series"]) if nothing else "",
            "sent": IT.CONFIRM_NOTHING_SENT,
        }

    # ── edits of the list ───────────────────────────────────────────

    def _after(self, result: Any, key: str) -> None:
        if result.ok:
            self._rows.refresh(result.changed)
            self._message = IT.AUTO_OFF_TEXT if result.auto_off else ""
        else:
            text = IT.edit_refusal_text(result.code, self._provider_of(result.key))
            if result.key and result.key != key and self.view_of(result.key) is not None:
                text = f"{text} {IT.MOVED_TEXT}"
                self.currentKeyRequested.emit(result.key)
            self._message = text
        self._recount()
        self._publish()

    def _bulk(self, on: bool) -> None:
        if self._session is None:
            return
        keys = [key for key in self._rows.shown_keys()
                if self._session.view(key).match not in F.NO_BOX]
        self._user_edited = True
        self._after_bulk(self._session.select_many(keys, on), on)

    def _after_bulk(self, result: Any, on: bool) -> None:
        if result.ok:
            if result.changed:
                self._rows.refresh(result.changed)
            text = IT.bulk_text(len(result.changed), result.refused, on)
            if result.auto_off:
                text = f"{text} {IT.AUTO_OFF_TEXT}"
            self._message = text
        else:
            self._message = (f"{IT.BULK_UNDONE_TEXT} "
                             f"{IT.edit_refusal_text(result.code, self._provider_of(result.key))}")
            if result.key and self.view_of(result.key) is not None:
                self.currentKeyRequested.emit(result.key)
        self._recount()
        self._publish()

    def _sources_changed(self, keys: Any) -> None:
        # A found source changes no count and no line: only its row and
        # the editor are drawn again.
        keys = list(keys)
        self._rows.refresh(keys)
        if self._editor.row_key in keys:
            self._editor.refill()

    def _on_chosen(self, url: str) -> None:
        finder = self._finder
        key, self._finding_key = self._finding_key, ""
        if finder is None or getattr(finder, "owner", "") != OWNER or not key:
            return
        self.user_source(key, str(url))

    # ── internals ───────────────────────────────────────────────────

    def _service(self) -> Any:
        return getattr(self._controller, "trackers", None)

    def _connected(self) -> list[str]:
        state = getattr(self._controller, "state", None)
        accounts = getattr(state, "trackers", None)
        if accounts is None:
            return []
        return [p for p in TT.PROVIDERS if accounts.get_account(p) is not None]

    def _may_open(self) -> bool:
        if self._closed or self._dialogs is None or self._service() is None:
            return False
        if self._serial and self._dialogs.holds(self._serial):
            return False
        return self._trackers is None or self._trackers.may_open()

    def _asks_first(self) -> bool:
        return (self._session is not None and self._user_edited
                and self._step in ("review", "edit"))

    def _end_request(self) -> None:
        """Stop following the request and end it."""
        rid, self._rid = self._rid, None
        if rid is not None and self._controller is not None:
            self._controller.tracker_requests.drop(rid)
            service = self._service()
            if service is not None:
                service.cancel(rid)

    def _forget_request(self) -> None:
        """The request ended by itself: stop following it."""
        rid, self._rid = self._rid, None
        if rid is not None:
            self._controller.tracker_requests.drop(rid)

    def _drop_session(self) -> None:
        self._matcher.stop()
        self._session = None
        self._user_edited = False
        self._hidden = {}
        self._editor.clear()
        self._rows.clear()

    def _provider_of(self, key: Any) -> Any:
        """The tracker of a row on one list; None otherwise."""
        view = self.view_of(key) if isinstance(key, str) else None
        if view is None:
            return None
        return view.lists[0][0] if len(view.lists) == 1 else None

    def _totals(self) -> dict:
        session = self._session
        return dict(session.totals(), refresh_series=session.refreshed_series())

    def _on_accounts_changed(self, _data: Any = None) -> None:
        if self._closed or not self._serial:
            return
        if self._step == "connect":
            self._start()
        else:
            self._publish()

    def _dialog_closed(self) -> None:
        self._serial = 0
        if self._finder is not None:
            self._finder.cancel(OWNER)
        self._finding_key = ""
        self._end_request()
        self._drop_session()
        self._step = ""
        self._message = ""
        self._text = ""
        self._back_key = ""
        self._publish()
        if self._trackers is not None and not self._closed:
            # The counts may have changed: they are asked for again.
            self._trackers.ask_status_again()

    def _recount(self) -> None:
        """What the filter hides, worked out again after a change of the
        filter or of the rows' choices (a found source changes neither)."""
        self._hidden = self._rows.hidden() if self._session is not None else {}

    def _go(self, step: str) -> None:
        self._step = step
        self._publish()

    def _say(self, text: str) -> None:
        self._message = str(text or "")
        self._publish()

    def _toast(self, text: str, kind: str) -> None:
        toast = getattr(self._controller, "toast", None)
        if toast is not None:
            toast(text, kind)

    def _primary_label(self) -> str:
        if self._session is None:
            return ""
        totals = self._totals()
        count = totals.get("add", 0) + totals.get("link", 0)
        if count:
            return f"Import {count} series"
        return "Refresh tracker details" if totals["refresh_series"] else ""

    def _compute(self) -> dict:
        connected = self._connected()
        accounts = [{"value": p, "label": TT.label(p)} for p in TT.PROVIDERS]
        if len(connected) == 2:
            accounts.append({"value": BOTH, "label": "Both"})
        missing = [p for p in _providers(self._account) if p not in connected]
        name = TT.label(missing[0]) if missing else ""
        session = self._session
        text, show, status = self._rows.filter_state
        hidden = self._hidden if session is not None else {}
        note = ""
        if session is not None:
            note = (NOTE_BOTH.format(session.size) if len(session.providers) > 1
                    else NOTE_ONE.format(session.size, TT.label(session.providers[0])))
        step = self._step
        refused_back = step == "refused" and bool(self._back_key)
        primary = self._primary_label()
        footer = ""
        if step == "review" and session is not None:
            footer = self._message or (note if primary else NOTHING_TEXT)
        return {
            "step": step,
            "account": self._account,
            "accounts": accounts,
            "connectText": CONNECT_TEXT.format(name) if name else "",
            "connectLabel": CONNECT_LABEL.format(name) if name else "",
            "readingLines": list(self._reading),
            "filterText": text,
            "show": show,
            "status": status,
            "sort": self._rows.sort_choice,
            "showChoices": [{"value": v, "text": IT.SHOW_WORDS[v]} for v in F.SHOWS],
            "statusChoices": [{"value": v, "text": IT.STATUS_WORDS[v]} for v in F.STATUSES],
            "sortChoices": [words for words, _column, _desc in IT.SORT_CHOICES],
            "showing": (IT.showing_text(self._rows.rowCount(), session.size)
                        if session is not None else ""),
            "hiddenLine": IT.hidden_text(hidden) if hidden.get("rows") else "",
            "totalsLine": IT.totals_text(self._totals()) if session is not None else "",
            "truncatedLine": " ".join(self._truncated),
            "note": note,
            "footerNote": footer,
            "readingHint": IT.READING_HINT if step == "reading" else "",
            "primaryLabel": primary,
            "message": self._message,
            "text": self._text if step in ("reading", "discard", "importing", "refused",
                                           "failed", "empty") else "",
            "againShown": (step in ("discard", "empty")
                           or (step == "refused" and not refused_back)
                           or (step == "failed" and not self._rollback)),
            "backShown": step == "discard" or refused_back,
            "confirm": dict(self._confirm) if step == "confirm" else {},
            "result": dict(self._result) if step == "result" else {},
            "holdsClose": step == "importing",
        }

    def _publish(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
