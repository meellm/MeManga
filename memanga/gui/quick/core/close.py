"""Closing the window: the widget window's ``closeEvent`` and
``_close_window`` as a state machine over the dialog stack.

The window's ``closing`` handler calls :meth:`CloseFlow.request`, however
the close was asked for (the title bar, the system's quit, a logout). A
request while nothing runs starts the flow: it asks what it must, one
question at a time (each answer moves it on), saves, stops the downloads
and waits, without a button, for the work still running. It goes on past
a save only when that save is done or the user chose to close without it;
a slow one is waited for while the window stays alive. With nothing to
ask and nothing to wait for, that first request is accepted. Otherwise
it is refused; at the end the flow is ``allowed`` and closes the window
again, which is accepted. A request while the flow runs is refused and
changes nothing. Keeping MeManga open, at any question, leaves
everything as it was. Each step is logged.

What comes after (the pump, the timers, the trackers, the final save,
the worker and the network) stays in the controller's ``shutdown``.
Nothing here runs a nested event loop; every step logs what fails and
goes on, except a save: one that raises asks, as one that failed.
"Close without saving" always goes on, so a close can always finish.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Sequence

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ...counts import plural, verb
from ...workers import close_downloads_text, closing_wait_text
from .controller import QUIT_SAVE_S

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

IDLE = "idle"
ASKING_DRAFT = "asking_draft"
ASKING_DOWNLOADS = "asking_downloads"
ASKING_SETTINGS = "asking_settings"
ASKING_STATE = "asking_state"
SAVING = "saving"
WAITING = "waiting"
ALLOWED = "allowed"

TITLE = "MeManga"
KEEP_DOWNLOADING_LABEL = "Keep downloading"
STOP_AND_CLOSE_LABEL = "Stop and close"
KEEP_OPEN_LABEL = "Keep MeManga open"
CLOSE_UNSAVED_LABEL = "Close without saving"
DRAFT_TEXT = "Your changes in Settings are not saved yet."
WAIT_KIND = "closingWait"
TICK_MS = 100
SAVE_SHOWN_AFTER_S = 1.0
SAVING_TEXT = ("Saving your latest changes…\n\nThis is taking longer than usual. MeManga "
               "closes by itself when this is done, and asks first if something "
               "cannot be saved.")


def settings_text(path: Any) -> str:
    """The question when the settings cannot be saved."""
    return ("MeManga could not finish saving your latest settings to "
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
        text += (f" {plural(late, 'chapter')} finished downloading while "
                 f"closing; {verb(late, 'its file is', 'their files are')} saved, "
                 "but that could not be recorded, so MeManga may download "
                 f"{verb(late, 'it', 'them')} again.")
    return text


class _Save(threading.Thread):
    """One ``flush_pending`` off the window's thread. Touches no Qt object;
    ``saved`` counts once the thread has ended."""

    def __init__(self, what: str, flush: Callable[[float], bool]) -> None:
        super().__init__(name="memanga-close-save", daemon=True)
        self._what, self._flush = what, flush
        self.saved = False

    def run(self) -> None:
        self.saved = bool(CloseFlow._attempt(self._what, lambda: self._flush(QUIT_SAVE_S)))


@QmlElement
@QmlUncreatable("CloseFlow is provided by App.closeFlow")
class CloseFlow(QObject):
    """One close of the window, from the first request to ``allowed``.
    ``save_reading_position`` is the reader's save point; ``close_window``
    asks the window to close again; ``stop_work`` are called once the
    close goes on, before the work is waited for (the online chapters'
    fetches); ``settings_draft_dirty``: whether the Settings page has
    changes that are not saved, and ``open_settings`` shows them;
    ``timers`` makes the two child timers (tests)."""

    changed = Signal()

    def __init__(self, controller: Any, dialogs: Any, *,
                 save_reading_position: Callable[[], object],
                 close_window: Callable[[], object],
                 stop_work: Sequence[Callable[[], object]] = (),
                 settings_draft_dirty: Callable[[], bool] = lambda: False,
                 open_settings: Callable[[], object] = lambda: None,
                 timers: Callable[[QObject], Any] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._save_reading_position = save_reading_position
        self._close_window = close_window
        self._stop_work = tuple(stop_work)
        self._settings_draft_dirty = settings_draft_dirty
        self._open_settings = open_settings
        self._state = IDLE
        # True while ``request`` runs: an end reached there is its answer.
        self._requesting = False
        self._wait_text = ""
        self._wait_serial = 0
        self._saving: tuple[_Save, Callable[[bool], None]] | None = None
        # The question asked last.
        self._question = 0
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
        """The window asks to close: true only once the flow allows it,
        which may be at once. A request while nothing runs starts the
        flow; one while it runs changes nothing."""
        logger.info("Close requested (%s)", self._state)
        if self._state == IDLE:
            self._requesting = True
            try:
                self._ask_draft()
            finally:
                self._requesting = False
        return self._state == ALLOWED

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
        logger.info("Close: kept open")
        self._tick_timer.stop()
        self._set(IDLE)

    def _ask(self, state: str, message: str, keep: str, close: str,
             go_on: Callable[[], None], kept: Callable[[], None] | None = None) -> bool:
        """Ask, and whether it could be asked."""
        self._hide_wait()
        self._set(state)
        serial = self._attempt("asking", lambda: self._dialogs.confirm(
            TITLE, message, close, cancel_label=keep, danger=True, default="cancel",
            on_confirm=go_on, on_cancel=kept or self._keep))
        self._question = int(serial or 0)
        if serial is None:
            go_on()  # nobody can be asked: the close goes on
        return serial is not None

    def _ask_draft(self) -> None:
        # Changes on the Settings page are lost with the window: asked
        # first, so the answer "keep" has touched nothing.
        if self._attempt("reading the settings draft", self._settings_draft_dirty, False):
            logger.info("Close: asking about unsaved settings")
            self._ask(ASKING_DRAFT, DRAFT_TEXT, KEEP_OPEN_LABEL, CLOSE_UNSAVED_LABEL,
                      self._ask_downloads, kept=self._keep_draft)
            return
        self._ask_downloads()

    def _keep_draft(self) -> None:
        self._keep()
        self._attempt("opening the settings", self._open_settings)

    @staticmethod
    def _has_work(counts: dict) -> bool:
        # A worker already shut down starts nothing more.
        return not counts.get("stopped") and bool(
            counts.get("running") or counts.get("waiting") or counts.get("listing"))

    def _ask_downloads(self) -> None:
        # Download work is asked about before anything is saved or stopped.
        counts = self._attempt("reading the downloads", self._controller.download_work, {})
        if not self._has_work(counts):
            logger.info("Close: no download work (worker stopped: %s)",
                        bool(counts.get("stopped")))
            self._ask_settings()
            return
        logger.info("Close: asking about downloads (%s running, %s waiting, %s listing)",
                    *(counts.get(name) or 0 for name in ("running", "waiting", "listing")))
        if self._ask(ASKING_DOWNLOADS, close_downloads_text(counts), KEEP_DOWNLOADING_LABEL,
                     STOP_AND_CLOSE_LABEL, self._downloads_answered):
            self._tick_timer.start()

    def _downloads_answered(self) -> None:
        self._tick_timer.stop()
        self._ask_settings()

    def _follow_downloads(self) -> None:
        """While the question is open it follows the queue; when the work
        ends by itself the question goes and the close goes on."""
        counts = self._attempt("reading the downloads", self._controller.download_work)
        if self._state != ASKING_DOWNLOADS:
            return  # answered by what the read handled
        if counts is None:
            self._tick_timer.stop()  # unknown: the question stays as it is
        elif self._has_work(counts):
            self._attempt("updating the question", lambda: self._dialogs.update(
                self._question, close_downloads_text(counts)))
        else:
            logger.info("Close: the downloads ended")
            self._attempt("withdrawing the question",
                          lambda: self._dialogs.dismiss(self._question))
            self._downloads_answered()

    def _save(self, what: str, flush: Callable[[float], bool],
              done: Callable[[bool], None]) -> None:
        """``done(saved)`` once the save has ended: now when it is quick,
        else from the tick while the wait is shown."""
        save = _Save(what, flush)
        try:
            save.start()
        except RuntimeError:
            logger.exception("Closing: %s failed", what)
            done(False)
            return
        if not self._dialogs.holds(self._wait_serial):
            save.join(SAVE_SHOWN_AFTER_S)
        if save.is_alive():
            logger.info("Close: waiting for %s", what)
            self._saving = (save, done)
            self._show_wait(SAVING, SAVING_TEXT)
            return
        done(save.saved)

    def _follow_save(self) -> None:
        if self._saving is None or self._saving[0].is_alive():
            return
        (save, done), self._saving = self._saving, None
        self._tick_timer.stop()
        done(save.saved)

    def _show_wait(self, state: str, text: str) -> None:
        self._set(state, text)
        if not self._dialogs.holds(self._wait_serial):
            serial = self._attempt("showing the wait", lambda: self._dialogs.open(WAIT_KIND))
            self._wait_serial = int(serial or 0)
        self._tick_timer.start()

    def _hide_wait(self) -> None:
        serial, self._wait_serial = self._wait_serial, 0
        self._attempt("closing the wait", lambda: self._dialogs.dismiss(serial))

    def _ask_settings(self) -> None:
        # Settings are written a moment after a change: written now, before
        # anything stops. Keeping MeManga open leaves it as it was and
        # closing again retries; closing without saving goes on without
        # asking about the settings again.
        self._save("saving the settings", self._controller.config.flush_pending,
                   self._settings_saved)

    def _settings_saved(self, saved: bool) -> None:
        if not saved:
            logger.info("Close: asking, the settings could not be saved")
            path = getattr(self._controller.config, "config_path", "")
            self._ask(ASKING_SETTINGS, settings_text(path),
                      KEEP_OPEN_LABEL, CLOSE_UNSAVED_LABEL, self._save_position)
            return
        self._save_position()

    def _save_position(self) -> None:
        self._attempt("saving the reading position", self._save_reading_position)
        self._ask_state()

    def _ask_state(self) -> None:
        state = self._controller.state
        if getattr(state, "load_error", False):
            self._stop()
            return
        self._save("saving the state", state.flush_pending, self._state_saved)

    def _state_saved(self, saved: bool) -> None:
        if not saved:
            logger.info("Close: asking, the library state could not be saved")
            path = getattr(self._controller.state, "state_path", "")
            self._ask(ASKING_STATE, state_text(path),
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
        jobs = self._jobs()
        logger.info("Close: waiting for %d", sum(jobs))
        self._show_wait(WAITING, closing_wait_text(*jobs))

    def _jobs(self) -> tuple[int, int]:
        return self._attempt("counting the work", self._controller.owned_jobs, (0, 0))

    @Slot()
    def _tick(self) -> None:
        if self._state == ASKING_DOWNLOADS:
            self._follow_downloads()
            return
        if self._state == SAVING:
            self._follow_save()
            return
        if self._state != WAITING:
            self._tick_timer.stop()
            return
        if self._attempt("waiting for the work", self._controller.owned_settled, True):
            self._tick_timer.stop()
            self._hide_wait()
            self._allow()
            return
        self._set(WAITING, closing_wait_text(*self._jobs()))

    def _allow(self) -> None:
        logger.info("Close: allowed")
        self._set(ALLOWED, "")
        if not self._requesting:
            self._close_timer.start()

    @Slot()
    def _close_now(self) -> None:
        self._attempt("closing the window", self._close_window)
