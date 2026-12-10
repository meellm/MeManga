"""The first run (``App.firstRun``; the widget's ``_first_run_setup``,
``_ensure_browsers`` and the two start-up notices): once the window is
up, at most four things are asked or told, one at a time and each only
when it applies: the state recovery notice, the settings validation
notice, "Where should downloads go?" (kind ``"downloadLocation"``) for
a new library, and "Browser components" (kind ``"browserAsk"``) when the
probe finds them missing and the question was not skipped before.

A step opens only while no other dialog is open; a dialog the user
opened meanwhile is waited for. The browser question waits for the
probe ``App.browserInstall`` owns; the app is usable meanwhile.

Lifetime: the dialog stack holds weak calls; the signals of the dialog
stack and the installer are connected only while waited for, and
close() drops them.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import first_run as steps
from ..core.browser_install import SKIP_KEY
from ..core.download_location import (CONFIRMED_KEY, FOLDER_KEY, download_dir_problem,
                                      needs_download_location)
from ..core.guard import guarded
from ..core.weak import WeakCall

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

FOLDER_KIND = "downloadLocation"
ASK_KIND = "browserAsk"
# The browser question shown again after an install (an inner step).
ASK = "ask"
INSTALL, SKIP, QUIT = "install", "skip", "quit"
INSTALLER_KIND = "browserInstall"


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "FirstRunViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("FirstRunViewModel is provided by App.firstRun")
class FirstRunViewModel(QObject):
    """What the download folder and browser question dialogs show."""

    changed = Signal()
    # The folder could not be used: the field takes the focus again.
    folderFocusRequested = Signal()

    def __init__(self, controller: Any, dialogs: Any, browser_install: Any = None,
                 pickers: Any = None, *, close_window: Callable[[], Any] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._browser_install = browser_install
        self._pickers = pickers
        self._close_window = close_window
        self._steps: list[str] = []
        self._started = False
        self._closed = False
        # The serial of the first-run dialog open now (0: none).
        self._serial = 0
        self._folder_used = False
        self._choice = SKIP
        self._failure = ""
        self._waits = {"dialogs": False, "probe": False, "installer": False}
        self._values = {"folderText": "", "folderProblem": "", "askTitle": steps.BROWSER_TITLE,
                        "askText": steps.BROWSER_PROMPT_TEXT, "askPrimary": steps.DOWNLOAD_NOW,
                        "askDetails": "", "askDetailsShown": False}
        # A dialog stack that emptied: the next step opens after the
        # callbacks of the dialog that closed have run.
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(0)
        self._retry.timeout.connect(self._next)

    # ── what QML reads ──────────────────────────────────────────────
    folderText = Property(str, _value("folderText"), notify=changed)
    # Why the folder cannot be used ("" when it can, or unchecked).
    folderProblem = Property(str, _value("folderProblem"), notify=changed)
    askTitle = Property(str, _value("askTitle"), notify=changed)
    askText = Property(str, _value("askText"), notify=changed)
    askPrimary = Property(str, _value("askPrimary"), notify=changed)
    # The error of a failed install ("" on the first question).
    askDetails = Property(str, _value("askDetails"), notify=changed)
    askDetailsShown = Property(bool, _value("askDetailsShown"), notify=changed)

    # ── the sequence ────────────────────────────────────────────────

    def start(self) -> None:
        """Run the sequence (once, after the window is shown)."""
        if self._started or self._closed:
            return
        self._started = True
        self._steps = steps.plan(self._config(), getattr(self._controller, "state", None))
        if self._browser_install is not None:
            # In the background while the other steps are shown.
            self._browser_install.probe_once()
        self._next()

    def close(self) -> None:
        """Stop: nothing more is asked."""
        self._closed = True
        self._steps.clear()
        self._retry.stop()
        for name in list(self._waits):
            self._wait(name, False)

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setFolderText(self, text: str) -> None:
        self._set(folderText=str(text or ""))

    @Slot()
    @guarded
    def browseFolder(self) -> None:
        """Ask for a folder; a choice fills the field."""
        if self._pickers is None or not self._open_kind(FOLDER_KIND):
            return
        path = self._pickers.choose_folder(steps.PICKER_TITLE,
                                           self._values["folderText"].strip())
        if path:
            self._set(folderText=path, folderProblem="")

    @Slot()
    @guarded
    def useFolder(self) -> None:
        """Use the folder in the field: a folder that cannot be used says
        why and the dialog stays."""
        config = self._config()
        if config is None or not self._open_kind(FOLDER_KIND):
            return
        text = self._values["folderText"].strip()
        problem = download_dir_problem(config, text)
        if problem:
            self._set(folderProblem=problem)
            self.folderFocusRequested.emit()
            return
        config.set(FOLDER_KEY, text)
        self._folder_used = True
        self._dialogs.accept(self._serial)

    @Slot()
    @guarded
    def installBrowsers(self) -> None:
        self._answer(INSTALL)

    @Slot()
    @guarded
    def skipBrowsers(self) -> None:
        self._answer(SKIP)

    @Slot()
    @guarded
    def quitApp(self) -> None:
        self._answer(QUIT)

    @Slot()
    @guarded
    def toggleAskDetails(self) -> None:
        self._set(askDetailsShown=not self._values["askDetailsShown"])

    # ── internals ───────────────────────────────────────────────────

    def _config(self) -> Any:
        return getattr(self._controller, "config", None)

    def _set(self, **values: Any) -> None:
        new = {**self._values, **values}
        if new != self._values:
            self._values = new
            self.changed.emit()

    def _open_kind(self, kind: str) -> bool:
        dialogs = self._dialogs
        return bool(self._serial) and dialogs.holds(self._serial) and dialogs.kind == kind

    def _wait(self, name: str, on: bool) -> None:
        if self._waits[name] == on:
            return
        self._waits[name] = on
        signal, slot = {
            "dialogs": (getattr(self._dialogs, "changed", None), self._dialogs_changed),
            "probe": (getattr(self._browser_install, "probed", None), self._next),
            "installer": (getattr(self._browser_install, "dialogClosed", None),
                          self._installer_closed),
        }[name]
        if signal is None:
            return
        if on:
            signal.connect(slot)
        else:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    def _dialogs_changed(self) -> None:
        if not self._dialogs.depth:
            self._retry.start()

    def _ending(self) -> bool:
        """Closed, or the app is closing: a question it closes was not
        answered, and nothing more is asked."""
        return self._closed or bool(getattr(self._controller, "closing", False))

    def _next(self) -> None:
        """Open the next step that applies, when nothing else is open."""
        if self._ending() or self._serial or self._waits["installer"]:
            return
        dialogs = self._dialogs
        if not self._steps or dialogs is None:
            self._steps.clear()
            self._wait("dialogs", False)
            return
        if dialogs.depth:
            self._wait("dialogs", True)
            return
        self._wait("dialogs", False)
        step = self._steps[0]
        if step == steps.BROWSERS:
            self._browsers()
            return
        self._steps.pop(0)
        if step == ASK:
            self._ask()
        elif step == steps.FOLDER:
            self._folder()
        else:
            text = steps.notice_text(self._config(),
                                     getattr(self._controller, "state", None), step)
            if not text:
                self._next()
                return
            self._serial = dialogs.notice(steps.NOTICE_TITLE, text,
                                          on_close=WeakCall(self._step_closed))

    def _step_closed(self) -> None:
        self._serial = 0
        self._next()

    def _folder(self) -> None:
        config = self._config()
        if config is None or not needs_download_location(config):
            self._next()
            return
        self._folder_used = False
        self._set(folderText=str(config.download_dir), folderProblem="")
        self._serial = self._dialogs.open(FOLDER_KIND, on_close=WeakCall(self._folder_closed))

    def _folder_closed(self) -> None:
        """Every way out records that the question was asked; a folder
        that was used is shown wherever the folder shows. Quitting the app
        while it is open is no answer: it is asked at the next start."""
        self._serial = 0
        used, self._folder_used = self._folder_used, False
        if self._ending():
            return
        self._save(CONFIRMED_KEY, True)
        if used and self._controller is not None:
            self._controller.reload("download folder")
        self._next()

    def _browsers(self) -> None:
        installer = self._browser_install
        if installer is None:
            self._steps.clear()
            return
        if installer.checks() is None:
            # Asked when the probe is in.
            self._wait("probe", True)
            installer.probe_once()
            return
        self._wait("probe", False)
        self._steps.pop(0)
        if steps.should_ask_browsers(self._config(), installer.is_installed()):
            self._failure = ""
            self._ask()
        else:
            self._next()

    def _ask(self) -> None:
        failure = self._failure
        self._choice = SKIP
        self._set(askTitle=steps.FAILED_TITLE if failure else steps.BROWSER_TITLE,
                  askText=steps.FAILED_TEXT if failure else steps.BROWSER_PROMPT_TEXT,
                  askPrimary=steps.TRY_AGAIN if failure else steps.DOWNLOAD_NOW,
                  askDetails=failure, askDetailsShown=False)
        self._serial = self._dialogs.open(ASK_KIND, on_close=WeakCall(self._ask_closed))

    def _answer(self, choice: str) -> None:
        if not self._open_kind(ASK_KIND):
            return
        self._choice = choice
        if choice == INSTALL:
            self._dialogs.accept(self._serial)
        else:
            self._dialogs.reject(self._serial)

    def _ask_closed(self) -> None:
        """Esc and the close button are "Skip for now"; quitting the app
        while it is open is no answer."""
        self._serial = 0
        choice, self._choice = self._choice, SKIP
        if self._ending():
            return
        if choice == INSTALL:
            self._install()
        elif choice == QUIT:
            self._steps.clear()
            if self._close_window is not None:
                self._close_window()
        else:
            self._save(SKIP_KEY, True)
            if self._controller is not None:
                self._controller.toast(steps.SKIPPED_TOAST, "info")
            self._next()

    def _install(self) -> None:
        installer = self._browser_install
        dialogs = self._dialogs
        installer.open()
        if dialogs.depth and dialogs.kind == INSTALLER_KIND:
            self._wait("installer", True)
            return
        # Not started (offline: a toast says so): the question again.
        self._failure = ""
        self._steps.insert(0, ASK)
        self._next()

    def _installer_closed(self) -> None:
        self._wait("installer", False)
        if self._closed:
            return
        outcome = self._browser_install.outcome()
        if outcome == "failed":
            self._failure = steps.failure_detail(self._browser_install.failure())
            self._steps.insert(0, ASK)
        elif outcome == "cancelled":
            self._failure = ""
            self._steps.insert(0, ASK)
        # Done: the installer forgot the skip. Still running (the dialog
        # was closed for it): its end says how it went.
        self._next()

    def _save(self, key: str, value: Any) -> None:
        config = self._config()
        if config is None:
            return
        try:
            config.set(key, value)
            config.save()
        except Exception:
            logger.exception("Could not save %s", key)
