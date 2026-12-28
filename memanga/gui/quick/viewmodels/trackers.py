"""Tracker accounts for QML (``App.trackers``; the widget page's Trackers
tab, ``_refresh_trackers`` and its request and event handlers): one row
per tracker with its state, the client-ID notes, the redirect address,
and the one tracker dialog, whose steps the flows drive (``connectFlow``
for an account, ``sync`` for Sync now, ``links`` for a series' trackers
on its page).

The keyring facts and the counts come from the tracker service's status
request, asked when the Trackers tab is shown and again after the
accounts changed or a sync finished while it is shown; only the latest
request's answer is applied. A save that went on after its dialog closed
is told by a toast when the accounts-changed event arrives.

Lifetime: the event bus and the request router hold weak calls; the
settings draft's signal is disconnected by close().
"""

from __future__ import annotations

import time
import weakref
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_service as TS
from ... import tracker_texts as TT
from ..core import settings_trackers
from ..core.guard import guarded
from ..core.weak import WeakCall
from ..seams.tracker_matches import ServiceTrackerMatches
from .tracker_connect import TrackerConnectFlow, redirect_uri
from .tracker_links import TrackerLinksFlow
from .tracker_links import PREFIX as LINK_PREFIX
from .tracker_sync import TrackerSyncFlow

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

KIND = "tracker"  # the dialog's kind on the dialog stack
VALUES = {"off": "Not connected", "connected": "Connected", "attention": "Reconnect needed",
          "waiting": "Waiting for sign-in…", "saving": "Saving…"}
WAITING_HINT = "Finish signing in in your browser."
CONNECTED_AS = "Connected as {}."
CONNECTED = "Connected."
SYNCS = "Reading progress syncs after each chapter."
WAITS = "Updates wait while automatic sending is off."
COPIED = "Copied"
# A status line that ends so asks for a new sign-in.
RECONNECT_ENDINGS = ("Reconnect.", "Reconnect before then.")
DISCONNECT_STEPS = ("disconnect", "removing")
SYNC_PREFIX = "sync_"


def _open_in_browser(url: str) -> bool:
    return QDesktopServices.openUrl(QUrl(url))


def _system_clipboard() -> Any:
    return QGuiApplication.clipboard()


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: Any) -> Any:
        return self._values[name]
    return get


def _constant(value: Any) -> Callable[[Any], Any]:
    def get(self: Any) -> Any:
        return value
    return get


@QmlElement
@QmlUncreatable("TrackersViewModel is provided by App")
class TrackersViewModel(QObject):
    """The tracker rows, the Trackers tab's notes and the tracker dialog."""

    changed = Signal()

    def __init__(self, controller: Any, dialogs: Any, settings: Any = None, *,
                 clock: Callable[[], float] = time.time,
                 open_url: Callable[[str], Any] | None = None, clipboard: Any = None,
                 matches: Any = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._settings = weakref.ref(settings) if settings is not None else None
        self._clock = clock
        self._open_url = open_url if open_url is not None else _open_in_browser
        # A getter, so the system clipboard is looked up when it is used.
        self._clipboard_of = (lambda: clipboard) if clipboard is not None else _system_clipboard
        self._closed = False
        self._facts: dict | None = None
        self._summary: dict = {}
        self._sending_since: float | None = None
        self._status_rid: int | None = None
        self._shown = False
        self._advanced = False
        self._auto_seen = False
        self._pending: set[str] = set()
        self._serial = 0
        self._step = ""
        self._connect = TrackerConnectFlow(self, controller, settings,
                                           open_url=self._open_url,
                                           clipboard=self._clipboard_of, parent=self)
        self._sync = TrackerSyncFlow(self, controller, clock=clock, parent=self)
        self._links = TrackerLinksFlow(
            self, controller, matches if matches is not None else ServiceTrackerMatches(controller),
            clock=clock, open_url=self._open_url, parent=self)
        self._handlers: list[tuple[str, Callable]] = []
        if controller is not None:
            for event, method in ((TS.EVENT_ACCOUNTS_CHANGED, self._on_accounts_changed),
                                  (TS.EVENT_STARTED, self._on_started),
                                  (TS.EVENT_FINISHED, self._on_finished)):
                handler = WeakCall(method)
                self._handlers.append((event, handler))
                controller.events.subscribe(event, handler)
            controller.on_reload(self.refresh, 25)
        if settings is not None:
            settings.changed.connect(self._settings_changed)
        self._follow_auto_open()
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    accounts = Property("QVariantList", _value("accounts"), notify=changed)
    anyConnected = Property(bool, _value("anyConnected"), notify=changed)
    redirectUri = Property(str, _value("redirectUri"), notify=changed)
    redirectProblem = Property(str, _value("redirectProblem"), notify=changed)
    advancedShown = Property(bool, _value("advancedShown"), notify=changed)
    idNotes = Property("QVariantMap", _value("idNotes"), notify=changed)
    step = Property(str, _value("step"), notify=changed)
    provider = Property(str, _value("provider"), notify=changed)
    title = Property(str, _value("title"), notify=changed)
    wide = Property(bool, _value("wide"), notify=changed)
    idPatterns = Property("QVariantMap", _constant(dict(TT.ID_PATTERNS)), constant=True)
    idHints = Property("QVariantMap", _constant(dict(TT.ID_HINTS)), constant=True)
    autoSyncLabel = Property(str, _constant(TT.AUTO_SYNC_LABEL), constant=True)
    autoSyncHint = Property(str, _constant(TT.AUTO_SYNC_HINT), constant=True)

    def _get_connect(self) -> TrackerConnectFlow:
        return self._connect

    # Not "connect": that would hide QObject.connect.
    connectFlow = Property(TrackerConnectFlow, _get_connect, constant=True)

    def _get_sync(self) -> TrackerSyncFlow:
        return self._sync

    sync = Property(TrackerSyncFlow, _get_sync, constant=True)

    def _get_links(self) -> TrackerLinksFlow:
        return self._links

    links = Property(TrackerLinksFlow, _get_links, constant=True)
    # The dialog's close button and Esc ask first (a link job waits).
    holdsClose = Property(bool, _value("holdsClose"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def tabShown(self) -> None:
        """The Trackers tab is shown: ask for the keyring facts."""
        self._shown = True
        self._ask_status()

    @Slot()
    @guarded
    def tabHidden(self) -> None:
        self._shown = False

    @Slot()
    @guarded
    def refresh(self) -> None:
        """Read the config and the state again."""
        if self._closed:
            return
        self._follow_auto_open()
        self._publish()

    @Slot()
    @guarded
    def toggleAdvanced(self) -> None:
        self._advanced = not self._advanced
        self._publish()

    @Slot()
    @guarded
    def copyRedirect(self) -> None:
        if self._controller is None:
            return
        self._clipboard_of().setText(redirect_uri(self._controller.config))
        self._toast(COPIED, "info")

    @Slot(str)
    @guarded
    def connectAccount(self, provider: str) -> None:
        """Connect or Reconnect: the connect steps in the tracker dialog."""
        if provider not in TT.PROVIDERS or not self._may_open() or self._busy():
            return
        self._connect.begin(provider)
        self._open()

    @Slot(str)
    @guarded
    def disconnectAccount(self, provider: str) -> None:
        if provider not in TT.PROVIDERS or not self._may_open():
            return
        if self._controller.state.trackers.get_account(provider) is None or self._busy():
            return
        self._connect.begin_disconnect(provider)
        self._open()

    @Slot(str)
    @guarded
    def setupAccount(self, provider: str) -> None:
        """"How to get a client ID": the dialog on its setup step."""
        if provider not in TT.PROVIDERS or not self._may_open():
            return
        self._connect.begin_setup(provider)
        self._open()

    @Slot()
    @guarded
    def syncNow(self) -> None:
        """Sync now: read every connected tracker in the dialog."""
        if self._may_open() and self.start_sync():
            self._open()

    @Slot()
    @guarded
    def closeAsked(self) -> None:
        """The dialog's close button or Esc while it holds its close."""
        if self._step.startswith(LINK_PREFIX):
            self._links.closeAsked()
        else:
            self.close_dialog()

    # ── what the flows call ─────────────────────────────────────────

    def set_step(self, step: str) -> None:
        if self._step != step:
            self._step = step
            self._publish()

    def close_dialog(self) -> None:
        """Close the tracker dialog (its on-close hook runs)."""
        if self._serial and self._dialogs is not None:
            self._dialogs.accept(self._serial)

    def links_flow(self) -> TrackerLinksFlow:
        """The series page's flow (the Detail view-model tells it the
        shown series)."""
        return self._links

    def may_open(self) -> bool:
        """No tracker dialog is open and one may open."""
        return self._may_open()

    def ask_status_again(self) -> None:
        """Another dialog changed what the counts are made of (an import):
        the rows are drawn again and the facts asked for again."""
        if self._closed:
            return
        self._facts = None
        self.refresh()
        self._ask_status()

    def open_dialog(self) -> None:
        """Open the tracker dialog on the step a flow set."""
        if self._may_open():
            self._open()

    def begin_connect(self, provider: str, then: str) -> bool:
        """The connect steps for a series' card (open or about to open);
        False when the service is busy (a toast says so)."""
        if provider not in TT.PROVIDERS or self._busy():
            return False
        self._connect.begin(provider, then)
        return True

    def leave_connect(self) -> None:
        """The link steps take over from the connect steps: an open
        sign-in is ended."""
        if self._connect.step:
            self._connect.closed()

    def continue_after_connect(self) -> None:
        self._connect.closed()
        self._links.after_connect()

    def start_sync(self) -> bool:
        """The sync steps, in the open dialog or the one about to open;
        False when nothing is connected or the service is busy."""
        if self._closed or self._controller is None:
            return False
        state = self._controller.state
        providers = [p for p in TT.PROVIDERS if state.trackers.get_account(p) is not None]
        service = getattr(self._controller, "trackers", None)
        if not providers or service is None:
            return False
        if service.account_active:
            self._toast(TT.SYNC_BUSY, "info")
            return False
        self._sync.begin(providers)
        return True

    def save_pending(self, provider: str) -> None:
        """A save went on after the dialog closed: its outcome is a toast."""
        self._pending.add(provider)
        self.refresh()

    def close(self) -> None:
        """Stop following the service; an open request is dropped."""
        if self._closed:
            return
        self._connect.close()
        self._sync.close()
        self._links.close()
        self._closed = True
        controller = self._controller
        if controller is not None:
            for event, handler in self._handlers:
                controller.events.unsubscribe(event, handler)
            if self._status_rid is not None:
                controller.tracker_requests.drop(self._status_rid)
        self._handlers.clear()
        self._status_rid = None
        settings = self._settings() if self._settings is not None else None
        if settings is not None:
            try:
                settings.changed.disconnect(self._settings_changed)
            except (RuntimeError, TypeError):
                pass

    # ── events and results ──────────────────────────────────────────

    def _on_accounts_changed(self, data: Any) -> None:
        data = data if isinstance(data, dict) else {}
        provider = data.get("provider")
        # The keyring facts were for the old connection.
        self._facts = None
        if provider in self._pending:
            # The dialog closed while its save ran: say how it ended.
            self._pending.discard(provider)
            if data.get("change") == "failed":
                self._toast(TT.failed_save_toast(data), "error")
            elif data.get("sign_in_left"):
                self._toast(TT.sign_in_left_toast(provider), "warning")
            else:
                self._toast(TT.changed_toast(provider, data.get("change")), "success")
        self.refresh()
        if self._shown:
            self._ask_status()

    def _on_started(self, _data: Any = None) -> None:
        self._sending_since = self._clock()
        self.refresh()

    def _on_finished(self, data: Any) -> None:
        self._sync.on_finished(data)
        self._sending_since = None
        summary = data.get("summary") if isinstance(data, dict) else None
        if isinstance(summary, dict) and summary:
            self._summary = summary
        self.refresh()
        if self._shown:
            self._ask_status()

    def _ask_status(self) -> None:
        service = getattr(self._controller, "trackers", None)
        if self._closed or service is None:
            return
        requests = self._controller.tracker_requests
        old = self._status_rid
        rid = service.request_status()
        if old is not None and old != rid:
            # Only the latest request's answer is applied.
            requests.drop(old)
        self._status_rid = rid
        requests.follow(rid, self._on_status)

    def _on_status(self, result: Any) -> None:
        self._controller.tracker_requests.drop(result.request)
        if result.request != self._status_rid:
            return
        self._status_rid = None
        if result.step == TS.STEP_STATUS:
            self._facts = dict(result.data or {})
            summary = self._facts.get("summary")
            if isinstance(summary, dict):
                self._summary = summary
        self.refresh()

    def _settings_changed(self) -> None:
        self.refresh()

    # ── internals ───────────────────────────────────────────────────

    def _may_open(self) -> bool:
        if self._closed or self._controller is None or self._dialogs is None:
            return False
        # One tracker dialog at a time.
        return not (self._serial and self._dialogs.holds(self._serial))

    def _busy(self) -> bool:
        service = getattr(self._controller, "trackers", None)
        if service is None:
            return True
        if service.account_active:
            self._toast(TT.BUSY_TEXT, "info")
            return True
        return False

    def _open(self) -> None:
        self._serial = self._dialogs.open(KIND, on_close=WeakCall(self._dialog_closed))
        self._publish()

    def _dialog_closed(self) -> None:
        self._serial = 0
        syncing = self._step.startswith(SYNC_PREFIX)
        self._connect.closed()
        self._sync.closed()
        self._links.closed()
        self._step = ""
        if syncing:
            # The counts may have changed: the facts are asked for again.
            self._facts = None
            self._ask_status()
        self.refresh()

    def _toast(self, text: str, kind: str) -> None:
        toast = getattr(self._controller, "toast", None)
        if toast is not None:
            toast(text, kind)

    def _auto_open(self) -> bool:
        """A saved client ID is not usable, the redirect address is bad, or
        a client-ID field has an error: Advanced opens by itself."""
        config = self._controller.config
        for provider, key in settings_trackers.CLIENT_IDS.items():
            saved = settings_trackers.saved_text(config, key)
            if saved and settings_trackers.id_problem(provider, saved):
                return True
        if self._redirect_problem(config):
            return True
        settings = self._settings() if self._settings is not None else None
        errors = settings.errors if settings is not None else {}
        return any(key in errors for key in settings_trackers.CLIENT_IDS.values())

    def _follow_auto_open(self) -> None:
        if self._controller is None:
            return
        auto = self._auto_open()
        if auto and not self._auto_seen:
            self._advanced = True
        self._auto_seen = auto

    @staticmethod
    def _redirect_problem(config: Any) -> str:
        from ....trackers.model import redirect_uri_problem

        return TT.BAD_REDIRECT if redirect_uri_problem(redirect_uri(config)) else ""

    def _publish(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _title(self) -> str:
        step, provider = self._step, self._connect.provider
        if not step:
            return ""
        if step.startswith(SYNC_PREFIX):
            return TT.SYNC_TITLE
        if step.startswith(LINK_PREFIX):
            return self._links.dialog_title()
        name = TT.label(provider)
        return f"Disconnect {name}?" if step in DISCONNECT_STEPS else name

    def _compute(self) -> dict:
        syncing = self._step.startswith(SYNC_PREFIX)
        linking = self._step.startswith(LINK_PREFIX)
        provider = self._links.tracker if linking else self._connect.provider
        values = {"accounts": [], "anyConnected": False, "redirectUri": "",
                  "redirectProblem": "", "advancedShown": self._advanced,
                  "idNotes": {provider: "" for provider in TT.PROVIDERS}, "step": self._step,
                  "provider": provider if self._step and not syncing else "",
                  "title": self._title(), "wide": syncing,
                  "holdsClose": linking and self._links.holdsClose}
        controller = self._controller
        if controller is None:
            return values
        config, state = controller.config, controller.state
        blocks = {provider: state.trackers.get_account(provider) for provider in TT.PROVIDERS}
        notes = {}
        for provider, key in settings_trackers.CLIENT_IDS.items():
            saved = settings_trackers.saved_text(config, key)
            if saved and settings_trackers.id_problem(provider, saved):
                notes[provider] = TT.INVALID_SAVED_ID
            elif blocks[provider] is not None:
                notes[provider] = TT.CONNECTED_ID_NOTE
            else:
                notes[provider] = ""
        auto_sync = config.get(settings_trackers.AUTO_SYNC, True) is not False
        values.update(
            accounts=[self._row(provider, blocks[provider], auto_sync)
                      for provider in TT.PROVIDERS],
            anyConnected=any(block is not None for block in blocks.values()),
            redirectUri=redirect_uri(config), redirectProblem=self._redirect_problem(config),
            idNotes=notes)
        return values

    def _row(self, provider: str, block: dict | None, auto_sync: bool) -> dict:
        facts = self._facts or {}
        lines = TT.status_lines(provider, block, (facts.get("rows") or {}).get(provider),
                                (self._summary or {}).get(provider), facts.get("token_file"),
                                self._clock(), self._sending_since)
        if block is None:
            state, lines = "off", lines[1:]  # the chip says "Not connected"
        else:
            if any(line.endswith(RECONNECT_ENDINGS) for line in lines):
                state = "attention"
            else:
                state = "connected"
            if lines[0].startswith("Connected"):
                name = (block.get("account") or {}).get("name")
                first = CONNECTED_AS.format(name) if isinstance(name, str) and name \
                    else CONNECTED
                lines = [f"{first} {SYNCS if auto_sync else WAITS}", *lines[1:]]
        if self._connect.connecting and self._connect.provider == provider:
            state, lines = "waiting", [WAITING_HINT]
        elif provider in self._pending:
            state = "saving"
        quiet = state in ("waiting", "saving")
        return {
            "provider": provider,
            "name": TT.label(provider),
            "value": VALUES[state],
            "lines": lines,
            "state": state,
            "connectLabel": "" if quiet else {"off": "Connect", "attention": "Reconnect"}.get(
                state, ""),
            "disconnectShown": not quiet and state in ("connected", "attention"),
            "description": " ".join(lines),
        }
