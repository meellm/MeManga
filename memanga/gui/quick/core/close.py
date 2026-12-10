"""Closing the window: the widget window's ``closeEvent`` and
``_close_window`` as a state machine over the dialog stack.

The window's ``closing`` handler calls :meth:`CloseFlow.request`. A
request while nothing runs starts the flow and is refused; the flow then
asks what it must, one question at a time (each answer moves it on),
saves, stops the downloads and waits, without a button, for the work
still running. At the end it is ``allowed`` and closes the window again;
that request is accepted. A request while the flow runs is refused and
changes nothing. Keeping MeManga open, at any question, leaves
everything as it was.

What comes after (the pump, the timers, the trackers, the final save,
the worker and the network) stays in the controller's ``shutdown``.
Nothing here runs a nested event loop; every step logs what fails and
goes on, so a close can always finish.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Sequence

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ...workers import close_downloads_text, closing_wait_text

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

IDLE = "idle"
ASKING_DOWNLOADS = "asking_downloads"
ASKING_SETTINGS = "asking_settings"
ASKING_STATE = "asking_state"
WAITING = "waiting"
ALLOWED = "allowed"

TITLE = "MeManga"
KEEP_DOWNLOADING_LABEL = "Keep downloading"
STOP_AND_CLOSE_LABEL = "Stop and close"
KEEP_OPEN_LABEL = "Keep MeManga open"
CLOSE_UNSAVED_LABEL = "Close without saving"
WAIT_KIND = "closingWait"
TICK_MS = 100


def settings_text(path: Any) -> str:
    """The question when the reader settings cannot be saved."""
    return ("Your latest reader settings could not be saved to "
            f"{path}.\n\nMeManga stays open so "
            "they are not lost. Check that the disk has space and "
            "the folder can be written to, then close MeManga again "
            "to retry.\n\nIf you close without saving, MeManga "
            "closes now and those settings may be lost.")


def state_text(path: Any) -> str:
    """The question when the library and reading changes cannot be saved."""
    return ("MeManga could not finish saving your latest library and "
            f"reading changes to {path}: another task "
            "was still using them, or the save failed.\n\nMeManga "
            "stays open so they are not lost. Wait a moment, then "
            "close MeManga again to retry. If this keeps happening, "
            "check that the disk has space and the folder can be "
            "written to.\n\nIf you close without saving, MeManga "
            "closes now and those changes may be lost.")


def last_save_text(path: Any, *, left_unsaved: bool, remove_after_read: bool,
                   trash_name: str, late: int) -> str:
    """What is said when the save after the window closed failed: after
    "Close without saving" (``left_unsaved``) or not; a removal after
    reading that may have happened; chapters saved while closing."""
    if left_unsaved:
        # Asked and chosen: nothing was saved since.
        text = ("Your latest library and reading changes could not "
                f"be saved to {path}. MeManga closes "
                "now, as you chose; those changes may be lost.")
    else:
        text = ("The last changes could not be saved to "
                f"{path}. MeManga closes now; the "
                "library and reading changes made before closing "
                "were saved, but not those made while closing.")
        if remove_after_read:
            # The reader's shutdown may have moved a finished chapter;
            # its removal is in the unsaved part. Nothing is moved back.
            text += (
                " A finished chapter may already have been moved "
                f"to the {trash_name} while closing "
                "although that could not be recorded, so MeManga "
                "may still list it as downloaded.")
    if late:
        # Their records were in the changes that were not saved.
        text += (f" {late} chapter(s) finished downloading while "
                 "closing; their files are saved, but that could "
                 "not be recorded, so MeManga may download them "
                 "again.")
    return text


@QmlElement
@QmlUncreatable("CloseFlow is provided by App.closeFlow")
class CloseFlow(QObject):
    """One close of the window, from the first request to ``allowed``.
    ``save_reading_position`` is the reader's save point; ``close_window``
    asks the window to close again; ``stop_work`` are called once the
    close goes on, before the work is waited for (the online chapters'
    fetches); ``timers`` makes the two child timers (tests)."""

    changed = Signal()

    def __init__(self, controller: Any, dialogs: Any, *,
                 save_reading_position: Callable[[], object],
                 close_window: Callable[[], object],
                 stop_work: Sequence[Callable[[], object]] = (),
                 timers: Callable[[QObject], Any] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._save_reading_position = save_reading_position
        self._close_window = close_window
        self._stop_work = tuple(stop_work)
        self._state = IDLE
        self._wait_text = ""
        self._wait_serial = 0
        # "Close without saving" for the state: the teardown removes no
        # finished chapter and says so if the last save fails too.
        self.state_left_unsaved = False
        make = timers if timers is not None else QTimer
        # Children connected to bound methods: no closure keeps the flow.
        self._tick_timer = make(self)
        self._tick_timer.setSingleShot(False)
        self._tick_timer.setInterval(TICK_MS)
        self._tick_timer.timeout.connect(self._tick)
        # The window is closed again after the handler that asked
        # returned, never from inside it.
        self._close_timer = make(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.setInterval(0)
        self._close_timer.timeout.connect(self._close_now)

    # ── what QML reads ──────────────────────────────────────────────

    def _get_state(self) -> str:
        return self._state

    def _get_wait_text(self) -> str:
        return self._wait_text

    state = Property(str, _get_state, notify=changed)
    waitText = Property(str, _get_wait_text, notify=changed)

    @Slot(result=bool)
    def request(self) -> bool:
        """The window asks to close: true only once the flow allows it.
        A request while nothing runs starts the flow; one while it runs
        changes nothing."""
        if self._state == ALLOWED:
            return True
        if self._state != IDLE:
            return False
        self._ask_downloads()
        return False

    # ── the steps ───────────────────────────────────────────────────

    def _set(self, state: str, wait_text: str | None = None) -> None:
        text = self._wait_text if wait_text is None else wait_text
        if (state, text) != (self._state, self._wait_text):
            self._state, self._wait_text = state, text
            self.changed.emit()

    @staticmethod
    def _attempt(what: str, fn: Callable[[], Any], failed: Any = None) -> Any:
        """``fn()``, or ``failed`` when it raises (logged)."""
        try:
            return fn()
        except Exception:
            logger.exception("Closing: %s failed", what)
            return failed

    def _keep(self) -> None:
        """A keep answer: everything stays as it was."""
        self._set(IDLE)

    def _ask(self, state: str, message: str, keep: str, close: str,
             go_on: Callable[[], None]) -> None:
        self._set(state)
        serial = self._attempt("asking", lambda: self._dialogs.confirm(
            TITLE, message, close, cancel_label=keep, danger=True, default="cancel",
            on_confirm=go_on, on_cancel=self._keep))
        if serial is None:
            go_on()  # nobody can be asked: the close goes on

    def _ask_downloads(self) -> None:
        # Download work is asked about first, before anything is saved or
        # stopped. A worker already shut down starts nothing more.
        counts = self._attempt("reading the downloads", self._controller.download_work)
        if counts and not counts.get("stopped") and (
                counts.get("running") or counts.get("waiting") or counts.get("listing")):
            self._ask(ASKING_DOWNLOADS, close_downloads_text(counts),
                      KEEP_DOWNLOADING_LABEL, STOP_AND_CLOSE_LABEL, self._ask_settings)
            return
        self._ask_settings()

    def _ask_settings(self) -> None:
        # The reader settings are written a moment after a change: written
        # now, before anything stops. Keeping MeManga open leaves it as it
        # was and closing again retries; closing without saving goes on
        # without asking about the settings again.
        config = self._controller.config
        if self._attempt("saving the settings", config.flush_pending, True) is False:
            self._ask(ASKING_SETTINGS, settings_text(getattr(config, "config_path", "")),
                      KEEP_OPEN_LABEL, CLOSE_UNSAVED_LABEL, self._save_position)
            return
        self._save_position()

    def _save_position(self) -> None:
        self._attempt("saving the reading position", self._save_reading_position)
        self._ask_state()

    def _ask_state(self) -> None:
        state = self._controller.state
        if not getattr(state, "load_error", False) and self._attempt(
                "saving the state", state.flush_pending, True) is False:
            self._ask(ASKING_STATE, state_text(getattr(state, "state_path", "")),
                      KEEP_OPEN_LABEL, CLOSE_UNSAVED_LABEL, self._close_unsaved)
            return
        self._stop()

    def _close_unsaved(self) -> None:
        self.state_left_unsaved = True
        self._stop()

    def _stop(self) -> None:
        # From here the close goes on: nothing new starts, the waiting list
        # is dropped, and the running chapters and jobs are waited for with
        # their events handled.
        controller = self._controller
        controller.closing = True
        self._attempt("stopping the downloads", controller.worker.stop_downloads)
        # Work the wait would count, stopped first so it ends at once.
        for stop in self._stop_work:
            self._attempt("stopping the online chapters", stop)
        self._attempt("closing the dialogs", self._dialogs.close_all)
        if self._attempt("waiting for the work", controller.owned_settled, True):
            self._allow()
            return
        self._set(WAITING, self._status_text())
        serial = self._attempt("showing the wait", lambda: self._dialogs.open(WAIT_KIND))
        self._wait_serial = int(serial or 0)
        self._tick_timer.start()

    def _status_text(self) -> str:
        jobs = self._attempt("counting the work", self._controller.owned_jobs, (0, 0))
        return closing_wait_text(*jobs)

    @Slot()
    def _tick(self) -> None:
        if self._state != WAITING:
            self._tick_timer.stop()
            return
        if self._attempt("waiting for the work", self._controller.owned_settled, True):
            self._tick_timer.stop()
            serial, self._wait_serial = self._wait_serial, 0
            if serial and self._attempt("closing the wait",
                                        lambda: self._dialogs.holds(serial), False):
                self._attempt("closing the wait", lambda: self._dialogs.accept(serial))
            self._allow()
            return
        self._set(WAITING, self._status_text())

    def _allow(self) -> None:
        self._set(ALLOWED, "")
        self._close_timer.start()

    @Slot()
    def _close_now(self) -> None:
        self._attempt("closing the window", self._close_window)
