"""Sync now, as steps of the tracker dialog (``App.trackers.sync``; the
widget's ``TrackerSyncDialog`` and the page's closed-sync notice).

Every connected tracker is read; the review lists what is raised here,
what is sent and the held updates, each held one with its own tick, never
ticked for the user and cleared when its condition stops being met.
Nothing is changed before Apply. An apply can be stopped between series.
When the dialog closes during an apply, the apply stops between series and
its outcome goes to Notifications with a toast when it ends.

The read and the apply are the tracker service's; their results come
through the controller's request router. No account name, id or token is
in any text here: the service's payloads hold none.

Lifetime: a child of the tracker view-model, held weakly; the router
holds the result handler weakly.
"""

from __future__ import annotations

import json
import time
import weakref
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_service as TS
from ... import tracker_texts as TT
from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

STEPS = ("sync_reading", "sync_review", "sync_empty", "sync_applying", "sync_done",
         "sync_outdated", "sync_failed")


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: Any) -> Any:
        return self._values[name]
    return get


def held_key(row: dict) -> str:
    """A held row's key as text for QML (the service's key is a list)."""
    return json.dumps(list(row.get("key") or []))


@QmlElement
@QmlUncreatable("TrackerSyncFlow is provided by App.trackers")
class TrackerSyncFlow(QObject):
    """Read, review, apply and the results of one Sync now."""

    changed = Signal()

    def __init__(self, owner: Any, controller: Any, *,
                 clock: Callable[[], float] = time.time,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = weakref.ref(owner)
        self._controller = controller
        self._clock = clock
        # Requests whose dialog closed during their apply.
        self._closed_rids: set[int] = set()
        self._providers: list[str] = []
        self._rid: int | None = None
        self._step = ""
        self._reset()
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    text = Property(str, _value("text"), notify=changed)
    status = Property(str, _value("status"), notify=changed)
    duration = Property(str, _value("duration"), notify=changed)
    readAt = Property(str, _value("readAt"), notify=changed)
    raiseShown = Property(bool, _value("raiseShown"), notify=changed)
    raiseLabel = Property(str, _value("raiseLabel"), notify=changed)
    raiseOn = Property(bool, _value("raiseOn"), notify=changed)
    raiseLines = Property("QVariantList", _value("raiseLines"), notify=changed)
    sendShown = Property(bool, _value("sendShown"), notify=changed)
    sendLabel = Property(str, _value("sendLabel"), notify=changed)
    sendOn = Property(bool, _value("sendOn"), notify=changed)
    sendLines = Property("QVariantList", _value("sendLines"), notify=changed)
    heldHeading = Property(str, _value("heldHeading"), notify=changed)
    held = Property("QVariantList", _value("held"), notify=changed)
    notesHeading = Property(str, _value("notesHeading"), notify=changed)
    noteLines = Property("QVariantList", _value("noteLines"), notify=changed)
    summary = Property(str, _value("summary"), notify=changed)
    canApply = Property(bool, _value("canApply"), notify=changed)
    stopShown = Property(bool, _value("stopShown"), notify=changed)
    resultText = Property(str, _value("resultText"), notify=changed)
    outcome = Property(str, _value("outcome"), notify=changed)
    resultLines = Property("QVariantList", _value("resultLines"), notify=changed)

    # ── what the view-model calls ───────────────────────────────────

    @property
    def step(self) -> str:
        return self._step

    def begin(self, providers: list[str]) -> None:
        """Read ``providers`` (the connected trackers)."""
        self._providers = list(providers)
        self._drop(cancel=True)
        self._start()

    def closed(self) -> None:
        """The dialog closed: the request is dropped and cancelled; an
        apply that was running stops between series and is told later."""
        rid, self._rid = self._rid, None
        if rid is not None:
            self._requests().drop(rid)
            service = self._service()
            if service is not None and service.cancel(rid) is False:
                self._closed_rids.add(rid)
        self._step = ""
        self._reset()
        self._publish()

    def on_finished(self, data: Any) -> None:
        """``tracker_sync_finished``: a sync whose dialog closed during its
        apply is told by a notification and a toast."""
        if not isinstance(data, dict) or data.get("reason") != TS.KIND_SYNC:
            return
        rid = data.get("request")
        if rid not in self._closed_rids:
            return
        self._closed_rids.discard(rid)
        ntype, text, toast = TS.sync_closed_notice(data)
        notifier = getattr(self._controller, "notifier", None)
        if notifier is not None:
            notifier.add(ntype, text)
        show = getattr(self._controller, "toast", None)
        if show is not None:
            show(toast, "info")

    def close(self) -> None:
        """The view-model closes: nothing follows the router any more and
        no step takes an action."""
        self._drop(cancel=False)
        self._closed_rids.clear()
        self._step = ""
        self._reset()

    # ── actions ─────────────────────────────────────────────────────

    @Slot(bool)
    @guarded
    def setRaise(self, on: bool) -> None:
        if self._step == "sync_review" and self._raise_on != bool(on):
            self._raise_on = bool(on)
            self._clear_unmet()
            self._publish()

    @Slot(bool)
    @guarded
    def setSend(self, on: bool) -> None:
        if self._step == "sync_review" and self._send_on != bool(on):
            self._send_on = bool(on)
            self._clear_unmet()
            self._publish()

    @Slot(str, bool)
    @guarded
    def setHeld(self, key: str, on: bool) -> None:
        """Tick or untick one held update (only while its condition is
        met)."""
        if self._step != "sync_review":
            return
        row = next((row for row in self._held_rows() if held_key(row) == key), None)
        if row is None or (on and self._need(row)):
            return
        if on:
            self._ticked.add(key)
        else:
            self._ticked.discard(key)
        self._publish()

    @Slot()
    @guarded
    def readAgain(self) -> None:
        """A new read; every tick starts again unticked."""
        if self._step not in ("sync_review", "sync_outdated", "sync_failed"):
            return
        self._drop(cancel=True)
        self._start()

    @Slot()
    @guarded
    def apply(self) -> None:
        if self._step != "sync_review" or self._rid is None or self._data is None:
            return
        raises, sends, ticked = self._selection()
        if not (raises or sends or ticked):
            return
        keys = [row["key"] for row in ticked]
        if not self._service().sync_apply(self._rid, self._raise_on, self._send_on, keys):
            return
        seconds = sum(row.get("seconds") or 0 for row in sends + ticked)
        self._not_ticked = len(self._held_rows()) - len(ticked)
        self._status = TT.APPLYING_TEXT
        self._duration = TT.duration_text(seconds) or ""
        self._stop_shown = True
        self._go("sync_applying")

    @Slot()
    @guarded
    def stop(self) -> None:
        if self._step != "sync_applying" or self._rid is None:
            return
        if self._service().sync_stop(self._rid):
            self._status = TT.STOPPING_TEXT
            self._duration = ""
            self._stop_shown = False
            self._publish()

    # ── results ─────────────────────────────────────────────────────

    def _on_result(self, result: Any) -> None:
        if result.request != self._rid:
            return
        step, data = result.step, dict(result.data or {})
        if step == TS.STEP_PREVIEW:
            self._show_read(data)
        elif step == TS.STEP_DONE:
            self._end()
            self._show_done(data)
        elif step == TS.STEP_OUTDATED:
            self._end()
            self._reset()
            self._status = TT.outdated_text(result.code)
            self._go("sync_outdated")
        elif step == TS.STEP_FAILED:
            self._end()
            self._reset()
            self._status = TT.sync_failure_text(result.code, data)
            self._go("sync_failed")

    def _show_read(self, data: dict) -> None:
        self._reset()
        pull, push, held = (data.get("pull") or [], data.get("push") or [],
                            data.get("held") or [])
        self._notes = [TT.note_line(note, backoff_until=self._backoff(note.get("provider")))
                       for note in data.get("notes") or [] if isinstance(note, dict)]
        if not data.get("read") or not (pull or push or held):
            # Nothing to apply; the request has ended and stored nothing.
            self._end()
            self._status = TT.EMPTY_READ if data.get("read") else TT.NOTHING_READ
            self._go("sync_empty")
            return
        self._data = data
        self._read_at = TT.read_at_text(data.get("fetched_at"))
        self._go("sync_review")

    def _show_done(self, data: dict) -> None:
        not_ticked = self._not_ticked
        self._reset()
        pairs = data.get("pairs") or []
        counts = TS.sync_counts(pairs)
        raised = data.get("raised") or []
        summary = data.get("summary") or {}
        now = self._clock()
        self._result_text = TT.STOPPED_TEXT if data.get("stopped") else ""
        text = TT.sync_result_summary(len(raised), counts["sent"], counts["not_sent"],
                                      counts["queued"])
        extra = TT.not_ticked_line(not_ticked)
        self._outcome = f"{text} {extra}" if extra else text
        self._result_lines = [TT.raised_line(row) for row in raised] \
            + [TT.result_line(pair, summary, now) for pair in pairs]
        self._go("sync_done")

    # ── internals ───────────────────────────────────────────────────

    def _reset(self) -> None:
        self._data: dict | None = None
        self._raise_on = True
        self._send_on = True
        self._ticked: set[str] = set()
        self._notes: list[str] = []
        self._read_at = ""
        self._status = ""
        self._duration = ""
        self._stop_shown = False
        self._result_text = ""
        self._outcome = ""
        self._result_lines: list[str] = []
        self._not_ticked = 0

    def _start(self) -> None:
        self._reset()
        self._status = TT.sync_reading_text(self._providers)
        rid = self._service().sync_preview()
        self._rid = rid
        self._requests().follow(rid, self._on_result)
        self._go("sync_reading")

    def _drop(self, *, cancel: bool) -> None:
        rid, self._rid = self._rid, None
        if rid is None:
            return
        self._requests().drop(rid)
        service = self._service()
        if cancel and service is not None:
            service.cancel(rid)

    def _end(self) -> None:
        if self._rid is not None:
            self._requests().drop(self._rid)
        self._rid = None

    def _service(self) -> Any:
        return getattr(self._controller, "trackers", None)

    def _requests(self) -> Any:
        return self._controller.tracker_requests

    def _backoff(self, provider: Any) -> Any:
        try:
            block = self._controller.state.trackers.get_account(provider)
            return (block or {}).get("backoff_until")
        except Exception:
            return None

    def _held_rows(self) -> list[dict]:
        return list((self._data or {}).get("held") or [])

    def _need(self, row: dict) -> str:
        if row.get("needs_pull") and not self._raise_on:
            return TT.NEEDS_RAISE
        if row.get("needs_push") and not self._send_on:
            return TT.NEEDS_SEND
        return ""

    def _clear_unmet(self) -> None:
        """A consent is never kept for later: a held row whose condition
        stops being met loses its tick."""
        for row in self._held_rows():
            if self._need(row):
                self._ticked.discard(held_key(row))

    def _selection(self) -> tuple[list, list, list]:
        data = self._data or {}
        pull, push = data.get("pull") or [], data.get("push") or []
        raises = pull if self._raise_on else []
        sends = [row for row in push
                 if self._send_on and (self._raise_on or not row.get("needs_pull"))]
        ticked = [row for row in self._held_rows()
                  if held_key(row) in self._ticked and not self._need(row)]
        return raises, sends, ticked

    def _go(self, step: str) -> None:
        self._step = step
        self._publish()
        owner = self._owner()
        if owner is not None:
            owner.set_step(step)

    def _publish(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _compute(self) -> dict:
        values = {"status": self._status, "duration": self._duration, "readAt": "",
                  "raiseShown": False, "raiseLabel": "", "raiseOn": self._raise_on,
                  "raiseLines": [], "sendShown": False, "sendLabel": "",
                  "sendOn": self._send_on, "sendLines": [], "heldHeading": "", "held": [],
                  "notesHeading": TT.NOTES_HEADING if self._notes else "",
                  "noteLines": list(self._notes), "summary": "", "canApply": False,
                  "stopShown": self._stop_shown, "resultText": self._result_text,
                  "outcome": self._outcome, "resultLines": list(self._result_lines)}
        if self._step == "sync_review" and self._data is not None:
            data = self._data
            pull, push, held = data.get("pull") or [], data.get("push") or [], \
                self._held_rows()
            raises, sends, ticked = self._selection()
            values.update(
                readAt=self._read_at,
                raiseShown=bool(pull), raiseLabel=TT.raise_heading(len(pull)),
                raiseLines=[TT.pull_line(row) for row in pull],
                sendShown=bool(push), sendLabel=TT.send_heading(len(push)),
                sendLines=[TT.push_line(row, applied=self._raise_on
                                        or not row.get("needs_pull")) for row in push],
                heldHeading=TT.HELD_HEADING if held else "",
                held=[{"key": held_key(row), "statement": TT.held_statement(row),
                       "boxText": TT.held_box_text(row), "boxName": TT.held_box_name(row),
                       "ticked": held_key(row) in self._ticked and not self._need(row),
                       "need": self._need(row)} for row in held],
                summary=TT.sync_summary(len(raises), len(sends), len(ticked), len(held),
                                        has_raise=bool(pull), has_send=bool(push)),
                canApply=bool(raises or sends or ticked))
        values["text"] = " ".join(part for part in (
            values["status"], values["duration"], values["readAt"], values["summary"],
            values["resultText"], values["outcome"]) if part)
        return values
