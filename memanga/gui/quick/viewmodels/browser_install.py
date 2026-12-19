"""The browser components installer (``App.browserInstall``; the widget's
``FirefoxInstallDialog``): one owner for the settings row and its dialog
(kind ``"browserInstall"``). ``open()`` starts the real installer in the
background and shows the dialog; each line of its output comes back on
the bus and moves the step, the progress and the log; the end says done,
cancelled or failed. Whether the components are installed is probed once
in the background and set after an install; when they are found, by the
probe or by an install, a skipped first-run question is forgotten.

Lifetime: the bus holds one bound method, removed in close(); the dialog
stack holds a weak call; close() cancels a running install and drops its
late lines and its result.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import browser_install as install
from ..core.guard import guarded
from ..core.weak import WeakCall

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

KIND = "browserInstall"
IDLE, RUNNING, CANCELLING = "idle", "running", "cancelling"
DONE, FAILED, CANCELLED = "done", "failed", "cancelled"
CLOSE_LABELS = {RUNNING: "Cancel", CANCELLING: "Cancelling…"}


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "BrowserInstallViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("BrowserInstallViewModel is provided by App.browserInstall")
class BrowserInstallViewModel(QObject):
    """What the installer dialog and the settings row show."""

    changed = Signal()
    logChanged = Signal()
    # The probe is in (``checks()`` holds its result).
    probed = Signal()
    # The installer dialog closed (``outcome()`` says how its run ended).
    dialogClosed = Signal()

    def __init__(self, controller: Any = None, dialogs: Any = None, *,
                 stream: Callable[..., Any] = install.stream_install,
                 probe: Callable[[], Any] = install.probe,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._dialogs = dialogs
        self._stream = stream
        self._probe = probe
        tasks = getattr(controller, "tasks", None)
        self._scope = tasks.scope() if tasks is not None else None
        self._serial = 0
        self._run = 0
        self._cancel: threading.Event | None = None
        self._probed = False
        # The probe's result: None until it is in, {} when it failed.
        self._checks: dict | None = None
        self._closed = False
        self._lines: deque[str] = deque(maxlen=install.LOG_LINES)
        # The error of the last failed run, whole.
        self._failure = ""
        self._values = {"installed": None, "phase": IDLE, "stepText": "", "percent": -1,
                        "logShown": False, "errorText": ""}
        self._line_handler = self._on_line
        if controller is not None:
            controller.events.subscribe(install.LINE_EVENT, self._line_handler)

    # ── what QML reads ──────────────────────────────────────────────

    def _get_status_text(self) -> str:
        return install.STATUS_TEXT[self._values["installed"]]

    def _get_close_label(self) -> str:
        return CLOSE_LABELS.get(self._values["phase"], "Close")

    def _get_running(self) -> bool:
        return self._values["phase"] in (RUNNING, CANCELLING)

    def _get_log(self) -> str:
        return "\n".join(self._lines)

    # None (not known yet), True or False.
    installed = Property("QVariant", _value("installed"), notify=changed)
    statusText = Property(str, _get_status_text, notify=changed)
    # "idle", "running", "cancelling", "done", "failed" or "cancelled".
    phase = Property(str, _value("phase"), notify=changed)
    running = Property(bool, _get_running, notify=changed)
    stepText = Property(str, _value("stepText"), notify=changed)
    # 0 to 100; -1 while unknown.
    percent = Property(int, _value("percent"), notify=changed)
    # The installer's last lines, plain text.
    log = Property(str, _get_log, notify=logChanged)
    logShown = Property(bool, _value("logShown"), notify=changed)
    errorText = Property(str, _value("errorText"), notify=changed)
    closeLabel = Property(str, _get_close_label, notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def open(self) -> None:
        """Install the components and show the dialog; while an install
        runs, show its dialog again. Offline: a toast, nothing else."""
        controller = self._controller
        if self._closed or controller is None:
            return
        if self._get_running():
            self._show()
            return
        network = getattr(controller, "network", None)
        if network is not None and not network.is_online:
            controller.toast(install.OFFLINE, "warning")
            return
        self._lines.clear()
        self._failure = ""
        self._set(phase=RUNNING, stepText=install.STARTING, percent=-1, logShown=False,
                  errorText="")
        self.logChanged.emit()
        self._show()
        self._start()

    @Slot()
    @guarded
    def cancel(self) -> None:
        """Stop the running install (between two lines of its output)."""
        if self._values["phase"] != RUNNING or self._cancel is None:
            return
        self._cancel.set()
        self._set(phase=CANCELLING)

    @Slot()
    @guarded
    def close_dialog(self) -> None:
        """Close the dialog; not while an install runs or cancels."""
        dialogs = self._dialogs
        if self._get_running() or dialogs is None or not self._serial:
            return
        serial, self._serial = self._serial, 0
        if dialogs.holds(serial):
            dialogs.reject(serial)

    @Slot()
    @guarded
    def toggleLog(self) -> None:
        self._set(logShown=not self._values["logShown"])

    def probe_once(self) -> None:
        """Find out once, in the background, whether the components are
        installed."""
        if self._probed or self._closed or self._scope is None:
            return
        self._probed = True
        self._scope.run(self._probe, self._on_probed, self._on_probe_failed)

    def checks(self) -> dict | None:
        """The probe's whole result (``doctor.about_checks()``): None until
        it is in, empty when it failed."""
        return None if self._checks is None else dict(self._checks)

    def outcome(self) -> str:
        """How the last run ended: "done", "cancelled" or "failed"; ""
        while one runs or before the first."""
        phase = self._values["phase"]
        return phase if phase in (DONE, CANCELLED, FAILED) else ""

    def failure(self) -> str:
        """The whole error of the last failed run ("" otherwise)."""
        return self._failure if self._values["phase"] == FAILED else ""

    def is_installed(self) -> bool | None:
        """Whether the components are installed: None while unknown."""
        return self._values["installed"]

    def close(self) -> None:
        """Cancel a running install; its late lines and result are
        dropped."""
        self._closed = True
        if self._cancel is not None:
            self._cancel.set()
        if self._scope is not None:
            self._scope.reset()
        if self._controller is not None:
            self._controller.events.unsubscribe(install.LINE_EVENT, self._line_handler)

    # ── internals ───────────────────────────────────────────────────

    def _set(self, **values: Any) -> None:
        new = {**self._values, **values}
        if new != self._values:
            self._values = new
            self.changed.emit()

    def _show(self) -> None:
        dialogs = self._dialogs
        if dialogs is not None and not (self._serial and dialogs.holds(self._serial)):
            self._serial = dialogs.open(KIND, on_close=WeakCall(self._dialog_closed))

    def _dialog_closed(self) -> None:
        self._serial = 0
        self.dialogClosed.emit()

    def _start(self) -> None:
        self._run += 1
        run, flag = self._run, threading.Event()
        self._cancel = flag
        events, stream = self._controller.events, self._stream

        # Runs on the worker: the lines go to the GUI thread by the bus.
        def on_line(line: str) -> None:
            events.publish(install.LINE_EVENT, {"run": run, "line": str(line)})

        def job() -> Any:
            return stream(on_line=on_line, cancelled=flag.is_set)

        started = self._scope.run(job, self._on_done, self._on_error) if self._scope else 0
        if not started:
            self._end_failed("The installer could not be started.")

    def _on_line(self, data: Any = None) -> None:
        if (self._closed or not isinstance(data, dict) or data.get("run") != self._run
                or not self._get_running()):
            return
        line = str(data.get("line") or "").rstrip("\r\n")
        if not line:
            return
        self._lines.append(line)
        changes: dict[str, Any] = {}
        percent = install.percent_of(line)
        if percent is not None:
            changes["percent"] = percent
        step = install.status_of(line)
        if step and self._values["phase"] == RUNNING:
            changes["stepText"] = step
        self._set(**changes)
        self.logChanged.emit()

    def _on_done(self, result: Any) -> None:
        try:
            ok, error = result
        except (TypeError, ValueError):
            ok, error = False, f"Unexpected installer result: {result!r}"
        if ok:
            self._end_done()
        elif self._cancel is not None and self._cancel.is_set():
            self._set(phase=CANCELLED, stepText=install.CANCELLED)
        else:
            self._end_failed(error)

    def _on_error(self, error: BaseException) -> None:
        self._end_failed(f"{type(error).__name__}: {error}")

    def _end_done(self) -> None:
        controller = self._controller
        self._set(phase=DONE, stepText=install.DONE, percent=100, installed=True)
        self._forget_skip()
        controller.toast(install.INSTALLED_TOAST, "success")

    def _forget_skip(self) -> None:
        """Installed: the next launch checks as usual again."""
        config = getattr(self._controller, "config", None)
        if config is None or not config.get(install.SKIP_KEY):
            return
        try:
            config.set(install.SKIP_KEY, False)
            config.save()
        except Exception:
            logger.exception("The browser install could not be saved")

    def _end_failed(self, error: Any) -> None:
        detail = str(error or "").strip()
        self._failure = detail
        if detail:
            self._lines.append("")
            self._lines.extend(detail.splitlines())
            self.logChanged.emit()
        self._set(phase=FAILED, stepText=install.FAILED, errorText=install.first_line(detail),
                  logShown=True)
        notifier = getattr(self._controller, "notifier", None)
        if notifier is not None:
            try:
                notifier.error(install.FAILED_NOTICE, detail or install.NO_DETAIL)
            except Exception:
                logger.exception("The failed browser install could not be noted")

    def _on_probed(self, result: Any) -> None:
        self._checks = dict(result) if isinstance(result, dict) else {}
        # An install that ended since knows better than the probe.
        if self._values["installed"] is None:
            self._set(installed=install.installed_from(result))
        if self._values["installed"] is True:
            self._forget_skip()
        self.probed.emit()

    def _on_probe_failed(self, _error: BaseException) -> None:
        logger.info("Whether the browser components are installed is unknown")
        self._checks = {}
        self.probed.emit()
