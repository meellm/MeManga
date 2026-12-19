"""The Advanced tab of the Settings page (``App.settings.advanced``): the
scraper row's count, "Check now", the hints, and the daily check. Saving
"Enable daily auto-check" installs, moves or removes the system schedule
where the system's scheduler can run MeManga, and reschedules the in-app
daily check where it cannot; "System schedule" shows the scheduler's
state and removes a schedule. The scheduler is only reached in the
background, through ``memanga.cron``.

Lifetime: the settings view-model is the parent and is held weakly; the
effects are kept by the draft as weak calls; close() drops a running
scheduler answer and the connections to the shell and the scraper row.
"""

from __future__ import annotations

import logging
import weakref
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ....cron import (ScheduleStatus, install_schedule, parse_schedule_time, remove_schedule,
                      schedule_status, source_checkout_root)
from ..core import settings_advanced as advanced
from ..core.daily_check import system_scheduler
from ..core.errors import summarize_error
from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

STATUS, CHECKING = "Status", "Checking…"
CHECK_NOW = "Check now"
COUNT = "{} scrapers / {} domains"
DETAILS = " (details in Notifications)"
NOT_SAVED = "The daily check setting could not be put back: {}"


def _catalog() -> list:
    from ....scrapers.catalog import source_catalog

    return list(source_catalog())


def _domain_count() -> int:
    from ....downloader.sources import get_supported_sources

    return len(get_supported_sources())


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "AdvancedSettings") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("AdvancedSettings is provided by App.settings")
class AdvancedSettings(QObject):
    """What the Advanced panel shows beside the draft's values."""

    changed = Signal()
    countChanged = Signal()

    def __init__(self, settings: Any, controller: Any, shell: Any = None,
                 scraper_updates: Any = None, daily_check: Any = None, *,
                 install: Callable[..., Any] = install_schedule,
                 remove: Callable[..., Any] = remove_schedule,
                 status: Callable[..., Any] = schedule_status,
                 supported: Callable[[], bool] = system_scheduler,
                 explicit_config_dir: Any = None,
                 catalog: Callable[[], list] = _catalog,
                 domain_count: Callable[[], int] = _domain_count,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = weakref.ref(settings)
        self._controller = controller
        self._shell = shell
        self._scrapers = scraper_updates
        self._daily = daily_check
        self._install = install
        self._remove = remove
        self._status = status
        self._explicit_dir = explicit_config_dir
        self._catalog = catalog
        self._domain_count = domain_count
        try:
            self._supported = bool(supported())
        except Exception:
            logger.exception("Whether the system scheduler can be used is unknown")
            self._supported = False
        tasks = getattr(controller, "tasks", None)
        self._scope = tasks.scope() if tasks is not None else None
        self._busy = ""
        self._result = ("", "ink3")
        self._can_remove = False
        self._count: str | None = None
        # The switch and time last applied to the scheduler.
        self._applied: tuple[bool, str] = (False, "")
        self._values = self._compute()
        if shell is not None:
            shell.changed.connect(self._refresh)
        if scraper_updates is not None:
            scraper_updates.changed.connect(self._on_scrapers)

    def attach(self) -> None:
        """Build the tab: its fields join the draft, a save applies the
        schedule and the connection check."""
        settings = self._settings()
        if settings is None:
            return
        advanced.register()
        settings.register_tab(advanced.TAB)
        saved = settings.saved()
        self._applied = (saved.get("cron_enabled") is True, str(saved.get("cron_time", "")))
        settings.add_effect(advanced.SCHEDULE_KEYS, self._apply_schedule)
        settings.add_effect(("network_check",), self._apply_network)
        self._refresh()

    def close(self) -> None:
        """Drop a running scheduler answer; stop following the shell and
        the scraper row."""
        if self._scope is not None:
            self._scope.reset()
        for source, slot in ((self._shell, self._refresh), (self._scrapers, self._on_scrapers)):
            if source is None:
                continue
            try:
                source.changed.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._shell = self._scrapers = None

    # ── what QML reads ──────────────────────────────────────────────

    def _get_count(self) -> str:
        if self._count is None:
            self._count = self._read_count()
        return self._count

    scheduleHint = Property(str, _value("scheduleHint"), notify=changed)
    networkHint = Property(str, _value("networkHint"), notify=changed)
    scheduleText = Property(str, _value("scheduleText"), notify=changed)
    scheduleTone = Property(str, _value("scheduleTone"), notify=changed)
    scheduleBusy = Property(str, _value("scheduleBusy"), notify=changed)
    statusLabel = Property(str, _value("statusLabel"), notify=changed)
    canRemove = Property(bool, _value("canRemove"), notify=changed)
    checkLabel = Property(str, _value("checkLabel"), notify=changed)
    commandHint = Property(str, _value("commandHint"), notify=changed)
    scraperCount = Property(str, _get_count, notify=countChanged)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def checkNow(self) -> None:
        """Check the library now (the title bar's action)."""
        if self._shell is not None:
            self._shell.checkNow()

    @Slot()
    @guarded
    def scheduleStatus(self) -> None:
        """Ask the system's scheduler whether it holds a MeManga check."""
        if self._busy or self._scope is None:
            return
        status = self._status
        self._begin("status")
        self._scope.run(status, self._status_done, self._status_failed)

    @Slot()
    @guarded
    def removeSchedule(self) -> None:
        """Remove the schedule MeManga installed; the switch goes off."""
        if self._busy or self._scope is None:
            return
        remove = self._remove
        self._begin("remove")
        self._scope.run(remove, self._removed, self._remove_failed)

    # ── the schedule ────────────────────────────────────────────────

    def _config(self) -> Any:
        return getattr(self._controller, "config", None)

    def _begin(self, busy: str) -> None:
        self._busy = busy
        self._refresh()

    def _apply_schedule(self, values: dict) -> None:
        enabled = values.get("cron_enabled") is True
        time = str(values.get("cron_time", ""))
        was_enabled = self._applied[0]
        self._applied = (enabled, time)
        if not self._supported:
            if self._daily is not None:
                self._daily.reschedule()
            return
        if self._scope is None:
            return
        if enabled:
            parsed = parse_schedule_time(time)
            config = self._config()
            if parsed is None or config is None:
                return
            install, explicit = self._install, self._explicit_dir
            runtime_dir = getattr(config, "config_dir", None)

            def work() -> Any:
                return install(parsed[0], parsed[1], runtime_dir=runtime_dir,
                               config_dir=explicit, source_root=source_checkout_root())

            self._begin("install")
            self._scope.run(work, self._installer(was_enabled, time),
                            self._installer(was_enabled, time))
        elif was_enabled:
            self._begin("remove")
            self._scope.run(self._remove, self._removed_after_save, self._removed_after_save)

    def _installer(self, was_enabled: bool, time: str) -> Callable[[Any], None]:
        ref = weakref.ref(self)

        def answer(result: Any) -> None:
            this = ref()
            if this is not None:
                this._installed(result, was_enabled, time)
        return answer

    def _installed(self, result: Any, was_enabled: bool, time: str) -> None:
        self._busy = ""
        result = self._as_result(result, "install")
        text, tone = advanced.schedule_text(result, "install", time)
        self._result = (text, tone)
        if getattr(result, "ok", False):
            self._can_remove = True
            self._refresh()
            self._toast(text, "warning" if tone == "amber" else "success")
            return
        # Nothing is scheduled: the switch goes back to what it was.
        self._put_back("cron.enabled", was_enabled)
        self._applied = (was_enabled, self._applied[1])
        self._refresh()
        self._fail(text, result)

    def _removed_after_save(self, result: Any) -> None:
        self._busy = ""
        result = self._as_result(result, "remove")
        text, tone = advanced.schedule_text(result, "remove")
        self._result = (text, tone)
        if getattr(result, "ok", False):
            self._can_remove = False
            self._refresh()
            return
        self._refresh()
        self._fail(text, result)

    def _removed(self, result: Any) -> None:
        self._busy = ""
        result = self._as_result(result, "remove")
        text, tone = advanced.schedule_text(result, "remove")
        self._result = (text, tone)
        status = getattr(result, "status", None)
        if status is ScheduleStatus.REMOVED:
            self._can_remove = False
            self._put_back("cron.enabled", False)
            self._applied = (False, self._applied[1])
            self._refresh()
            self._toast(text, "success")
        elif status is ScheduleStatus.NOT_FOUND:
            self._can_remove = False
            self._refresh()
        else:
            self._refresh()
            self._fail(text, result)

    def _remove_failed(self, error: BaseException) -> None:
        self._removed(error)

    def _status_done(self, result: Any) -> None:
        self._busy = ""
        result = self._as_result(result, "status")
        self._result = advanced.schedule_text(result, "status")
        self._can_remove = getattr(result, "status", None) is ScheduleStatus.INSTALLED
        self._refresh()

    def _status_failed(self, error: BaseException) -> None:
        self._status_done(error)

    @staticmethod
    def _as_result(result: Any, action: str) -> Any:
        """A raised error as a failed answer (the functions report their
        failures in the result; this is the unexpected case)."""
        if isinstance(result, BaseException):
            logger.warning("The scheduler call failed (%s)", action, exc_info=result)
            status = ScheduleStatus.UNREADABLE if action == "status" else ScheduleStatus.FAILED
            return _Failed(status, summarize_error(result))
        return result

    def _put_back(self, path: str, value: bool) -> None:
        config = self._config()
        if config is None:
            return
        try:
            config.set(path, value)
            config.save()
        except Exception as error:
            logger.exception("The daily check setting could not be saved")
            self._toast(NOT_SAVED.format(summarize_error(error)), "error")
        settings = self._settings()
        if settings is not None:
            settings.reload_from_config()

    def _fail(self, text: str, result: Any) -> None:
        self._toast(text + DETAILS, "error")
        notifier = getattr(self._controller, "notifier", None)
        if notifier is not None:
            notifier.error(text, getattr(result, "detail", "") or text)

    def _toast(self, text: str, kind: str) -> None:
        toast = getattr(self._controller, "toast", None)
        if toast is not None:
            toast(text, kind)

    # ── the rest ────────────────────────────────────────────────────

    def _apply_network(self, values: dict) -> None:
        network = getattr(self._controller, "network", None)
        if network is not None and "network_check" in values:
            network.set_enabled(bool(values["network_check"]))

    def _read_count(self) -> str:
        try:
            return COUNT.format(len(self._catalog()), self._domain_count())
        except Exception:
            logger.exception("The scrapers could not be counted")
            return ""

    def _on_scrapers(self) -> None:
        if self._count is None:
            return  # not shown yet: read when it is
        count = self._read_count()
        if count != self._count:
            self._count = count
            self.countChanged.emit()

    def _refresh(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _compute(self) -> dict:
        config = self._config()
        checking = bool(getattr(self._shell, "checking", False))
        return {
            "scheduleHint": advanced.schedule_hint(self._supported),
            "networkHint": advanced.network_hint(config) if config is not None else "",
            "scheduleText": self._result[0],
            "scheduleTone": self._result[1],
            "scheduleBusy": self._busy,
            "statusLabel": CHECKING if self._busy == "status" else STATUS,
            "canRemove": self._can_remove,
            "checkLabel": CHECKING if checking else CHECK_NOW,
            "commandHint": advanced.COMMAND_HINT,
        }


class _Failed:
    """A scheduler answer for a call that raised."""

    windows = False
    unmanaged = ()
    ok = False

    def __init__(self, status: ScheduleStatus, detail: str) -> None:
        self.status = status
        self.detail = detail
