"""The Advanced tab's view-model (``App.settings.advanced``, S31: ST18,
ST19, ST20, ST21, ST22, ST28) over the real settings draft with the
application's fields, a fake config, background tasks run on demand and
injected scheduler functions (no test touches a real crontab or task
scheduler): the schedule installed, moved and removed by the save, the
in-app daily check where the system scheduler cannot be used, Status and
Remove, Check now, the connection switch, the scraper count. Ports the
scheduled-check, network, partial and post-processing tests of
``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

import gc
import weakref
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from memanga.cron import ScheduleResult, ScheduleStatus, source_checkout_root
from memanga.gui.quick.core import settings_advanced as advanced
from memanga.gui.quick.core.tasks import Tasks

from .test_settings_kindle_vm import Events, MailConfig, Notifier, Worker

CONFIG_DIR = "/srv/reader/.config/memanga"


class AdvancedConfig(MailConfig):
    config_dir = CONFIG_DIR


class Shell(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.checking = False
        self.calls = 0

    def checkNow(self):
        self.calls += 1


class Scrapers(QObject):
    changed = Signal()


class Scheduler:
    """The three scheduler functions: calls recorded, answers set."""

    def __init__(self):
        self.calls = []
        self.answers = {"install": ScheduleResult(ScheduleStatus.INSTALLED, False),
                        "remove": ScheduleResult(ScheduleStatus.REMOVED, False),
                        "status": ScheduleResult(ScheduleStatus.INSTALLED, False)}

    def install(self, hour, minute, **kwargs):
        self.calls.append(("install", hour, minute, kwargs))
        return self.answers["install"]

    def remove(self, **kwargs):
        self.calls.append(("remove",))
        return self.answers["remove"]

    def status(self, **kwargs):
        self.calls.append(("status",))
        return self.answers["status"]


def _make(qapp, *, supported=True):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events, worker = Events(), Worker()
    toasts, switched, reschedules = [], [], []
    network = SimpleNamespace(set_enabled=switched.append)
    controller = SimpleNamespace(
        config=AdvancedConfig(), worker=worker, tasks=Tasks(events, worker),
        notifier=Notifier(), network=network,
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    shell, scrapers, scheduler = Shell(), Scrapers(), Scheduler()
    catalog = SimpleNamespace(entries=[1, 2, 3], domains=5)
    daily = SimpleNamespace(reschedule=lambda: reschedules.append(1))
    vm = SettingsViewModel(
        controller, Nav(), None, pickers=FakePickers(),
        mail={"override_of": lambda: None, "stored_of": lambda cfg, **_: ("", False)},
        advanced={"shell": shell, "scraper_updates": scrapers, "daily_check": daily,
                  "install": scheduler.install, "remove": scheduler.remove,
                  "status": scheduler.status, "supported": lambda: supported,
                  "explicit_config_dir": "/srv/custom",
                  "catalog": lambda: catalog.entries, "domain_count": lambda: catalog.domains})

    def finish():
        worker.run()
        events.deliver()

    finish()  # the Kindle tab's background read
    return SimpleNamespace(vm=vm, a=vm.advanced, config=controller.config, toasts=toasts,
                           notifier=controller.notifier, scheduler=scheduler, shell=shell,
                           scrapers=scrapers, catalog=catalog, switched=switched,
                           reschedules=reschedules, worker=worker, finish=finish)


@pytest.fixture
def made(qapp):
    found = _make(qapp)
    yield found
    found.vm.close()


def _enable(made, time="18:30"):
    made.vm.set("cron_enabled", True)
    made.vm.set("cron_time", time)
    assert made.vm.save() is True
    made.finish()


# 14
def test_saving_enabled_installs_the_schedule_with_the_time_and_folders(made):
    assert {"value": "advanced", "label": "Advanced"} in made.vm.tabs
    made.vm.set("cron_enabled", True)
    made.vm.set("cron_time", "18:30")
    assert made.vm.save() is True
    assert made.a.scheduleBusy == "install"
    made.finish()
    assert made.scheduler.calls == [("install", 18, 30, {
        "runtime_dir": CONFIG_DIR, "config_dir": "/srv/custom",
        "source_root": source_checkout_root()})]
    assert (made.a.scheduleText, made.a.scheduleTone, made.a.canRemove) == (
        "Cron: daily at 18:30", "accent", True)
    assert made.toasts[-2:] == [("Settings saved", "success"), ("Cron: daily at 18:30", "success")]
    assert made.config.get("cron.enabled") is True


# 15
@pytest.mark.parametrize(("status", "text"), [
    (ScheduleStatus.UNREADABLE, "Could not read the crontab; nothing changed"),
    (ScheduleStatus.FAILED, "Cron setup failed"),
])
def test_a_failed_install_puts_the_switch_back_and_says_so(made, status, text):
    made.scheduler.answers["install"] = ScheduleResult(status, False, detail="crontab: denied")
    saves = made.config.saves
    _enable(made)
    assert made.config.get("cron.enabled") is False
    assert made.config.saves == saves + 2  # the save, then the switch put back
    assert (made.vm.values["cron_enabled"], made.vm.dirty) == (False, False)
    assert (made.a.scheduleText, made.a.scheduleTone, made.a.canRemove) == (text, "red", False)
    assert made.toasts[-1] == (text + " (details in Notifications)", "error")
    assert made.notifier.errors == [(text, "crontab: denied", "error")]


# 16
def test_an_unmanaged_line_gives_the_warning(made):
    made.scheduler.answers["install"] = ScheduleResult(ScheduleStatus.INSTALLED, False,
                                                       unmanaged=("0 6 * * * memanga",))
    _enable(made)
    assert made.toasts[-1] == (advanced.UNMANAGED_INSTALL, "warning")
    assert made.a.scheduleTone == "amber"


# 17
def test_saving_disabled_removes_a_schedule_that_was_on(made):
    _enable(made)
    made.vm.set("cron_enabled", False)
    assert made.vm.save() is True
    made.finish()
    assert [call[0] for call in made.scheduler.calls] == ["install", "remove"]
    assert (made.a.scheduleText, made.a.canRemove) == ("Cron removed", False)
    assert made.toasts[-1] == ("Settings saved", "success")


def test_saving_while_it_was_off_does_not_call_remove(made):
    made.vm.set("cron_time", "07:00")
    assert made.vm.save() is True
    made.finish()
    assert made.scheduler.calls == []


# 18
def test_a_new_time_installs_again(made):
    _enable(made, "18:30")
    made.vm.set("cron_time", "5:15")
    assert made.vm.save() is True
    made.finish()
    assert [(c[0], c[1], c[2]) for c in made.scheduler.calls] == [("install", 18, 30),
                                                                   ("install", 5, 15)]
    assert made.config.get("cron.time") == "05:15"
    assert made.a.scheduleText == "Cron: daily at 05:15"


# 19
def test_on_the_packaged_build_nothing_is_installed_and_the_daily_check_is_rescheduled(qapp):
    made = _make(qapp, supported=False)
    try:
        assert made.a.scheduleHint == advanced.schedule_hint(False)
        _enable(made)
        assert made.scheduler.calls == []
        assert made.reschedules == [1]
        assert made.config.get("cron.enabled") is True
        made.vm.set("cron_enabled", False)
        made.vm.save()
        made.finish()
        assert made.scheduler.calls == []
        assert made.reschedules == [1, 1]
    finally:
        made.vm.close()


# 20
def test_status_sets_text_tone_and_can_remove(made):
    assert (made.a.scheduleText, made.a.statusLabel, made.a.canRemove) == ("", "Status", False)
    made.a.scheduleStatus()
    assert (made.a.scheduleBusy, made.a.statusLabel) == ("status", "Checking…")
    made.finish()
    assert (made.a.scheduleText, made.a.scheduleTone, made.a.canRemove) == (
        "Cron installed", "accent", True)
    made.scheduler.answers["status"] = ScheduleResult(ScheduleStatus.NOT_FOUND, False)
    made.a.scheduleStatus()
    made.finish()
    assert (made.a.scheduleText, made.a.scheduleTone, made.a.canRemove) == (
        "No cron found", "amber", False)
    assert made.config.get("cron.enabled") is False  # asking changes nothing


def test_one_schedule_call_at_a_time(made):
    made.a.scheduleStatus()
    made.a.scheduleStatus()
    made.a.removeSchedule()
    made.finish()
    assert made.scheduler.calls == [("status",)]


def test_a_raising_status_call_reads_as_unreadable(made):
    def broken(**kwargs):
        raise OSError("crontab missing")

    made.a._status = broken
    made.a.scheduleStatus()
    made.finish()
    assert (made.a.scheduleText, made.a.scheduleTone, made.a.scheduleBusy) == (
        "The schedule could not be read", "red", "")


# 21
def test_remove_clears_the_setting_and_reloads_the_draft(made):
    _enable(made)
    made.a.removeSchedule()
    made.finish()
    assert made.config.get("cron.enabled") is False
    assert (made.vm.values["cron_enabled"], made.vm.dirty) == (False, False)
    assert (made.a.scheduleText, made.a.canRemove) == ("Cron removed", False)
    assert made.toasts[-1] == ("Cron removed", "success")


def test_remove_when_none_is_found_or_it_fails(made):
    _enable(made)
    made.scheduler.answers["remove"] = ScheduleResult(ScheduleStatus.NOT_FOUND, False)
    made.a.removeSchedule()
    made.finish()
    assert (made.a.scheduleText, made.a.scheduleTone) == ("No managed cron found", "ink3")
    assert made.config.get("cron.enabled") is True
    made.scheduler.answers["remove"] = ScheduleResult(ScheduleStatus.FAILED, False,
                                                      detail="crontab: busy")
    made.a.removeSchedule()
    made.finish()
    assert made.toasts[-1] == ("Cron removal failed (details in Notifications)", "error")
    assert made.notifier.errors[-1] == ("Cron removal failed", "crontab: busy", "error")
    assert made.config.get("cron.enabled") is True


# 22
def test_check_now_calls_the_shell_and_the_label_follows(made):
    assert made.a.checkLabel == "Check now"
    made.a.checkNow()
    assert made.shell.calls == 1
    made.shell.checking = True
    made.shell.changed.emit()
    assert made.a.checkLabel == "Checking…"
    made.shell.checking = False
    made.shell.changed.emit()
    assert made.a.checkLabel == "Check now"


# 23
def test_the_network_switch_is_applied_after_the_save(made):
    made.vm.set("network_check", False)
    assert made.switched == []
    assert made.vm.save() is True
    assert made.switched == [False]
    made.vm.set("cover_fallback", False)
    made.vm.save()
    assert made.switched == [False]
    assert "first reachable of" in made.a.networkHint


# 24
def test_partial_and_command_keys_are_written(made):
    made.vm.set("partial_enabled", True)
    made.vm.set("partial_threshold", "12")
    made.vm.set("post_enabled", True)
    assert made.vm.save() is False  # the command is empty
    assert made.vm.errors == {"post_command": advanced.NO_COMMAND}
    made.vm.set("post_command", " notify {title} ")
    made.vm.set("post_fail", True)
    made.vm.set("search_counts", False)
    assert made.vm.save() is True
    assert (made.config.get("partial_chapters.enabled"),
            made.config.get("partial_chapters.threshold_percent")) == (True, 12)
    assert made.config.get("delivery.post_processing") == {
        "enabled": True, "command": "notify {title}", "fail_on_error": True}
    assert made.config.get("gui.search_chapter_counts") is False
    assert made.a.commandHint == advanced.COMMAND_HINT


# 25
def test_scraper_count_uses_the_catalogue(made):
    seen = []
    made.a.countChanged.connect(lambda: seen.append(made.a.scraperCount))
    assert made.a.scraperCount == "3 scrapers / 5 domains"
    made.catalog.entries = [1, 2, 3, 4]
    made.scrapers.changed.emit()
    assert made.a.scraperCount == "4 scrapers / 5 domains"
    assert seen == ["4 scrapers / 5 domains"]
    made.scrapers.changed.emit()
    assert len(seen) == 1


# 26
def test_reset_removes_an_installed_schedule(made):
    _enable(made)
    made.vm.resetToDefaults()
    made.finish()
    assert [call[0] for call in made.scheduler.calls] == ["install", "remove"]
    assert made.vm.values["cron_enabled"] is False


# 27
def test_a_late_answer_after_close_is_dropped(qapp):
    made = _make(qapp)
    made.a.scheduleStatus()
    made.vm.close()
    made.finish()
    assert made.scheduler.calls == [("status",)]  # the work ran to its end
    assert made.a.scheduleText == ""
    made.shell.checking = True
    made.shell.changed.emit()  # no longer followed
    assert made.a.checkLabel == "Check now"


def test_a_closed_settings_page_and_its_advanced_tab_go_with_the_last_reference(qapp):
    gc.disable()
    try:
        made = _make(qapp)
        _enable(made)
        made.a.scheduleStatus()
        made.finish()
        made.vm.close()
        gone = weakref.ref(made.vm)
        gone_advanced = weakref.ref(made.a)
        del made
        assert gone() is None
        assert gone_advanced() is None
    finally:
        gc.enable()
