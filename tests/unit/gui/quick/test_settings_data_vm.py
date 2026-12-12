"""The Data section's view-model (``App.settings.data``, S32: ST23, ST24,
ST25, ST26) over a real controller, config, state and bus, the real
dialog stack, fake pickers, a fake cover cache and fake trackers: the
backup export and the two imports (checked first, a replace asked about,
the write held back while the trackers work), the cache size, its limit
and Clear cache, the browser components and the logs folder. Ports the
import, export, cache and logs tests of
``pages/test_pages.py::TestSettingsPage``."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject

from memanga.backup import export_payload
from memanga.gui.quick.core import browser_install as install
from memanga.gui.quick.core import settings_advanced as advanced
from memanga.gui.quick.core.backup_io import NOT_JSON
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.core.errors import summarize_error
from memanga.gui.quick.core.tasks import Tasks
from memanga.gui.quick.platform.pickers import FakePickers
from memanga.gui.quick.seams.read_online import FakeReadOnline
from memanga.gui.quick.viewmodels import settings_data as data
from memanga.gui.quick.viewmodels.browser_install import BrowserInstallViewModel
from memanga.gui.tracker_service import EVENT_IDLE
from memanga.gui.tracker_texts import IMPORT_CANCELLED

from .test_settings_advanced_vm import AdvancedConfig, Scheduler, Scrapers, Shell
from .test_settings_kindle_vm import Events, Notifier, Worker

MB = advanced.MB

LIBRARY = [{"title": "Berserk", "source": "mangadex.org", "url": "https://mangadex.org/b",
            "status": "reading"},
           {"title": "Claymore", "source": "mangadex.org", "url": "https://mangadex.org/c",
            "status": "plan"},
           {"title": "Dorohedoro", "source": "mangadex.org", "url": "https://mangadex.org/d",
            "status": "plan"}]


class Trackers:
    """``pause()`` answers ``free`` (False: a job is running); every call is
    recorded."""

    def __init__(self):
        self.free = True
        self.calls = []

    def pause(self):
        self.calls.append("pause")
        return self.free

    def resume(self):
        self.calls.append("resume")

    def request_drain(self, reason):
        return True

    def shutdown(self, *args, **kwargs):
        self.calls.append("shutdown")


class CoverCache:
    def __init__(self, used=0, limit_mb=200):
        self.used = used
        self.disk_limit_bytes = limit_mb * MB
        self.measured = 0
        self.clears = 0
        self.limits = []

    def disk_usage(self):
        self.measured += 1
        return self.used

    def clear(self):
        self.clears += 1
        self.used = 0

    def set_disk_limit_mb(self, value):
        self.limits.append(value)
        self.disk_limit_bytes = int(value) * MB


class Covers:
    def __init__(self):
        self.forgotten = 0

    def forget_cached(self):
        self.forgotten += 1

    def stop(self):
        pass


def _backup(path, manga, state=None):
    path.write_text(json.dumps(export_payload(manga, state or {})), encoding="utf-8")
    return str(path)


@pytest.fixture
def made(controller, event_bus, tmp_path):
    """The section over the ``controller`` fixture; ``answers`` feed the
    file pickers."""
    controller.trackers = Trackers()
    controller.notifier = Notifier()
    controller.cover_cache = CoverCache()
    controller.covers = Covers()
    reloads = []

    def reload(reason=""):
        reloads.append((reason, [m["title"] for m in controller.config.get("manga", [])],
                        len(controller.toasts.shown)))
        return 1

    controller.reload = reload
    controller.config.set("manga", [dict(m) for m in LIBRARY[:1]])
    opened = []
    answers = SimpleNamespace(opens=True)

    def opener(path):
        opened.append(path)
        return answers.opens

    owner, dialogs, pickers = QObject(), Dialogs(), FakePickers()
    online = FakeReadOnline(tmp_path / "online")
    probes = []

    def probe():
        probes.append(1)
        return {"browsers": {"status": "ok", "installed": {"firefox": True, "chromium": True}}}

    browser = BrowserInstallViewModel(controller, dialogs, probe=probe)
    section = data.DataSettings(owner, controller, pickers, dialogs, browser, online,
                                opener=opener)

    def finish():
        worker = controller.worker
        while worker.jobs_submitted:
            worker.jobs_submitted.pop(0)()
        event_bus.poll()

    found = SimpleNamespace(d=section, c=controller, dialogs=dialogs, pickers=pickers,
                            online=online, browser=browser, probes=probes, reloads=reloads,
                            opened=opened,
                            answers=answers, toasts=controller.toasts.shown,
                            trackers=controller.trackers, cache=controller.cover_cache,
                            covers=controller.covers, notifier=controller.notifier,
                            bus=event_bus, finish=finish, folder=tmp_path, owner=owner)
    yield found
    section.close()
    browser.close()


def _titles(made):
    return [m["title"] for m in made.c.config.get("manga", [])]


# 20
def test_export_asks_for_a_file_and_toasts_the_count(made):
    made.c.config.set("manga", [dict(m) for m in LIBRARY[:2]])
    target = made.folder / "backup.json"
    made.pickers.answers = [str(target)]

    made.d.exportBackup()
    made.finish()

    assert made.pickers.calls == [("save", data.EXPORT_TITLE, data.EXPORT_NAME, data.FILTER)]
    assert made.toasts[-1] == ("Exported 2 series to backup.json", "success")
    assert [m["title"] for m in json.loads(target.read_text())["manga"]] == ["Berserk",
                                                                            "Claymore"]
    assert made.d.backupBusy == ""


def test_a_cancelled_export_picker_does_nothing(made):
    made.d.exportBackup()
    made.finish()

    assert made.pickers.calls[0][0] == "save"
    assert (made.toasts, made.d.backupBusy) == ([], "")
    assert not any(path.suffix == ".json" for path in made.folder.iterdir())


def test_the_export_shows_its_status_while_running(made):
    made.c.worker.inline = False
    made.pickers.answers = [str(made.folder / "backup.json")]

    made.d.exportBackup()

    assert (made.d.backupBusy, made.d.backupText) == ("export", data.EXPORTING)
    made.finish()
    assert (made.d.backupBusy, made.d.backupText) == ("", "")


# 21
def test_a_failed_export_notifies(made):
    made.pickers.answers = [str(made.folder / "missing" / "backup.json")]

    made.d.exportBackup()
    made.finish()

    text, kind = made.toasts[-1]
    assert kind == "error"
    assert text.startswith(data.EXPORT_FAILED + ": ") and text.endswith(data.DETAILS)
    assert [what for what, _error, _kind in made.notifier.errors] == [data.EXPORT_FAILED]
    assert made.d.backupBusy == ""


# 22
def test_import_merge_reads_writes_reloads_and_toasts(made):
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:2],
                                    {"Claymore": {"downloaded": ["1"]}})]

    made.d.importMerge()
    made.finish()

    assert made.pickers.calls == [("open", data.IMPORT_TITLE, "", data.FILTER)]
    assert _titles(made) == ["Berserk", "Claymore"]
    assert made.c.state.get("manga", {})["Claymore"]["downloaded"] == ["1"]
    # The write, then the reload, then the toast.
    assert made.reloads == [("import", ["Berserk", "Claymore"], 0)]
    assert made.toasts == [("Imported 1 series", "success")]
    assert made.trackers.calls == ["pause", "resume"]
    assert made.d.backupBusy == ""


def test_the_import_shows_its_status_while_reading(made):
    made.c.worker.inline = False
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:2])]

    made.d.importMerge()

    assert (made.d.backupBusy, made.d.backupText) == ("reading", data.READING)
    made.finish()
    assert made.d.backupBusy == ""


# 23
def test_import_replace_asks_first_with_both_counts(made):
    made.c.config.set("manga", [dict(m) for m in LIBRARY])
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:2])]

    made.d.importReplace()
    made.finish()

    assert made.dialogs.kind == "confirm"
    assert made.dialogs.confirmTitle == data.REPLACE_TITLE
    assert made.dialogs.confirmMessage == data.REPLACE_MESSAGE.format(3, 2)
    assert made.dialogs.confirmLabel == data.REPLACE_LABEL
    assert made.dialogs.confirmDanger is True
    assert len(_titles(made)) == 3 and made.reloads == []

    made.dialogs.accept(made.dialogs.serial)

    assert _titles(made) == ["Berserk", "Claymore"]
    assert made.reloads == [("import", ["Berserk", "Claymore"], 0)]
    assert made.toasts == [("Replaced your library with 2 series", "success")]


def test_a_rejected_replace_writes_nothing(made):
    made.c.config.set("manga", [dict(m) for m in LIBRARY])
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:1])]

    made.d.importReplace()
    made.finish()
    made.dialogs.reject(made.dialogs.serial)

    assert len(_titles(made)) == 3
    assert (made.reloads, made.toasts, made.trackers.calls) == ([], [], [])
    assert made.d.backupBusy == ""
    # A later accept of the gone request changes nothing.
    made.dialogs.accept(1)
    assert len(_titles(made)) == 3


# 24
def test_a_bad_file_never_reaches_the_question(made):
    bad = made.folder / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    newer = made.folder / "newer.json"
    newer.write_text(json.dumps({"version": 99, "manga": []}), encoding="utf-8")
    made.pickers.answers = [str(bad), str(newer)]

    made.d.importReplace()
    made.finish()
    made.d.importReplace()
    made.finish()

    assert made.dialogs.depth == 0
    assert made.toasts[0] == (NOT_JSON, "error")
    assert made.toasts[1] == ("Backup version 99 is newer than this app supports (max 1); "
                              "update MeManga", "error")
    assert _titles(made) == ["Berserk"] and made.reloads == []
    assert made.notifier.errors == []


def test_a_bad_file_is_logged_without_a_traceback(made, caplog):
    # The user was told in a toast; the log keeps tracebacks for the
    # unexpected.
    bad = made.folder / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    made.pickers.answers = [str(bad)]

    with caplog.at_level(logging.DEBUG):
        made.d.importMerge()
        made.finish()

    assert made.toasts == [(NOT_JSON, "error")]
    assert [r for r in caplog.records if r.exc_info] == []
    assert [r.levelno for r in caplog.records
            if r.getMessage().endswith(f"ended: {NOT_JSON}")] == [logging.INFO]


# 25
def test_import_waits_for_a_running_tracker_sync(made):
    made.trackers.free = False
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:2])]

    made.d.importMerge()
    made.finish()

    assert (made.d.backupBusy, made.d.backupText) == ("waiting", data.WAITING)
    assert made.d.canCancelBackup is True
    assert _titles(made) == ["Berserk"] and made.reloads == []

    made.bus.publish(EVENT_IDLE, {})
    made.bus.poll()

    assert _titles(made) == ["Berserk", "Claymore"]
    assert made.trackers.calls == ["pause", "resume"]
    assert made.toasts == [("Imported 1 series", "success")]
    assert (made.d.backupBusy, made.d.canCancelBackup) == ("", False)


def test_cancel_ends_the_wait_and_resumes_the_trackers(made):
    made.trackers.free = False
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:2])]
    made.d.importMerge()
    made.finish()

    made.d.cancelBackup()

    assert made.trackers.calls == ["pause", "resume"]
    assert made.toasts == [(IMPORT_CANCELLED, "info")]
    assert made.d.backupBusy == ""
    # The trackers going idle later writes nothing.
    made.bus.publish(EVENT_IDLE, {})
    made.bus.poll()
    assert _titles(made) == ["Berserk"] and made.reloads == []
    assert made.trackers.calls == ["pause", "resume"]


def test_resume_is_called_on_every_path(made, monkeypatch):
    # A write that fails.
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:2])]

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(made.c.config, "save", broken)
    made.d.importMerge()
    made.finish()

    assert made.trackers.calls == ["pause", "resume"]
    assert _titles(made) == ["Berserk"]
    assert made.toasts[-1][1] == "error" and made.toasts[-1][0].startswith(data.IMPORT_FAILED)
    assert [what for what, _error, _kind in made.notifier.errors] == [data.IMPORT_FAILED]
    monkeypatch.undo()

    # The section closing during a wait.
    made.trackers.calls.clear()
    made.trackers.free = False
    made.pickers.answers = [_backup(made.folder / "in.json", LIBRARY[:2])]
    made.d.importMerge()
    made.finish()
    made.d.close()

    assert made.trackers.calls == ["pause", "resume"]
    made.bus.publish(EVENT_IDLE, {})
    made.bus.poll()
    assert _titles(made) == ["Berserk"]


# 26
def test_one_backup_action_at_a_time(made):
    made.c.worker.inline = False
    made.pickers.answers = [str(made.folder / "backup.json"),
                            _backup(made.folder / "in.json", LIBRARY[:2])]

    made.d.exportBackup()
    made.d.importMerge()
    made.d.importReplace()
    made.d.exportBackup()

    assert [kind for kind, *_rest in made.pickers.calls] == ["save"]
    made.finish()
    made.d.importMerge()
    assert [kind for kind, *_rest in made.pickers.calls] == ["save", "open"]


# 27
def test_nothing_to_import_says_so(made):
    made.pickers.answers = [_backup(made.folder / "in.json", [dict(LIBRARY[0], title="BERSERK")])]

    made.d.importMerge()
    made.finish()

    assert _titles(made) == ["Berserk"]
    assert made.toasts == [(data.NOTHING_NEW, "info")]


# 28
def test_cache_value_texts():
    limit = 200 * MB
    assert advanced.cache_value(0, limit) == "Empty"
    assert advanced.cache_value(100, limit) == "1 KB of 200 MB"
    assert advanced.cache_value(512 * 1024, limit) == "512 KB of 200 MB"
    assert advanced.cache_value(int(1.5 * MB), limit) == "1.5 MB of 200 MB"
    assert advanced.cache_value(int(12.4 * MB), 50 * MB) == "12 MB of 50 MB"


def test_the_cache_value_counts_covers_and_online_pages(made):
    made.cache.used = 3 * MB
    made.online.cache_size = int(1.5 * MB)

    made.d.shown()
    made.finish()

    assert made.d.cacheValue == "4.5 MB of 200 MB"


# 29
def test_clear_cache_asks_clears_both_and_measures_again(made):
    made.cache.used = 20 * MB
    made.online.cache_size = MB
    made.d.shown()
    made.finish()
    measured = made.cache.measured

    made.d.clearCache()

    assert made.dialogs.kind == "confirm"
    assert (made.dialogs.confirmTitle, made.dialogs.confirmLabel) == (data.CLEAR_TITLE,
                                                                       data.CLEAR_LABEL)
    assert made.cache.clears == 0
    made.c.worker.inline = False
    made.dialogs.accept(made.dialogs.serial)
    assert made.d.cacheBusy is True
    made.finish()
    made.finish()

    assert (made.cache.clears, made.online.clears, made.covers.forgotten) == (1, 1, 1)
    assert made.toasts == [(data.CLEARED, "success")]
    assert made.cache.measured == measured + 1
    assert (made.d.cacheBusy, made.d.cacheValue) == (False, "Empty")


def test_a_cancelled_clear_keeps_the_cache(made):
    made.d.clearCache()
    made.dialogs.reject(made.dialogs.serial)
    made.finish()

    assert (made.cache.clears, made.online.clears, made.toasts) == (0, 0, [])


def test_a_failed_clear_says_so_and_measures_again(made):
    def broken():
        raise OSError("read-only")

    made.cache.clear = broken
    made.d.clearCache()
    made.dialogs.accept(made.dialogs.serial)
    made.finish()

    text = data.CLEAR_FAILED.format(summarize_error(OSError("read-only")))
    assert made.toasts == [(text, "error")]
    assert made.covers.forgotten == 0 and made.d.cacheBusy is False
    assert made.cache.measured == 1


# 30
def _settings(qapp):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    events, worker = Events(), Worker()
    toasts = []
    cache = CoverCache(used=2 * MB)
    controller = SimpleNamespace(
        config=AdvancedConfig(), worker=worker, tasks=Tasks(events, worker),
        notifier=Notifier(), network=SimpleNamespace(set_enabled=lambda on: None),
        cover_cache=cache,
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    scheduler = Scheduler()
    vm = SettingsViewModel(
        controller, Nav(), Dialogs(), pickers=FakePickers(),
        mail={"override_of": lambda: None, "stored_of": lambda cfg, **_: ("", False)},
        advanced={"shell": Shell(), "scraper_updates": Scrapers(),
                  "daily_check": SimpleNamespace(reschedule=lambda: None),
                  "install": scheduler.install, "remove": scheduler.remove,
                  "status": scheduler.status, "supported": lambda: True,
                  "explicit_config_dir": None, "catalog": lambda: [],
                  "domain_count": lambda: 0})

    def finish():
        worker.run()
        events.deliver()

    finish()
    return SimpleNamespace(vm=vm, cache=cache, config=controller.config, toasts=toasts,
                           finish=finish)


def test_the_cache_limit_is_drafted_refused_out_of_range_and_applied_after_the_save(qapp):
    made = _settings(qapp)
    try:
        assert made.vm.values["cover_cache_max_mb"] == 200
        made.vm.set("cover_cache_max_mb", 5)
        assert made.vm.dirty is True and made.cache.limits == []

        assert made.vm.save() is False
        assert made.vm.errors == {"cover_cache_max_mb": advanced.BAD_CACHE_LIMIT}
        assert made.config.get("gui.cover_cache_max_mb", 200) == 200
        made.finish()
        assert made.cache.limits == []

        made.vm.set("cover_cache_max_mb", 50)
        assert made.vm.save() is True
        assert made.config.get("gui.cover_cache_max_mb") == 50
        made.finish()
        made.finish()
        assert made.cache.limits == [50]
        # Measured again against the new limit.
        assert made.vm.data.cacheValue == "2.0 MB of 50 MB"
    finally:
        made.vm.close()


# 31
def test_open_logs_toasts_either_way(made):
    made.d.openLogs()
    made.answers.opens = False
    made.d.openLogs()

    assert made.opened == [made.c.config.config_dir] * 2
    assert made.toasts == [(data.LOGS_OPENED, "info"), (data.LOGS_FAILED, "error")]


# 32
def test_shown_measures_and_probes_once(made):
    assert made.d.browserHint == install.STATUS_TEXT[None]

    made.d.shown()
    made.finish()
    made.d.shown()
    made.finish()

    assert made.probes == [1]
    assert made.cache.measured == 2
    assert made.d.browserHint == install.STATUS_TEXT[True]


def test_install_opens_the_installer(made, monkeypatch):
    opened = []
    monkeypatch.setattr(made.browser, "open", lambda: opened.append(1))

    made.d.installBrowsers()

    assert opened == [1]


def test_a_closed_section_does_nothing(made):
    made.d.close()
    made.d.exportBackup()
    made.d.shown()
    made.finish()

    assert made.pickers.calls == [] and made.cache.measured == 0
