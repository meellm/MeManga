"""The scraper updates view-model (``App.scraperUpdates``) over the fake
seam: the status texts and tones, the buttons per state, offline, the
up-to-date toast, the update ending in the summary, the switches of the
summary and a failing backend."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from memanga.gui.quick.seams.scraper_updates import FakeScraperUpdates

NOW = datetime(2026, 12, 9, 12, 0)
FIXED = ["mangadex.org", "toonily.me"]
ADDED = [{"domain": "comick.io", "language": "English"},
         {"domain": "lectormanga.es", "language": "Spanish"}]


class Config:
    def __init__(self, values):
        self.values = values
        self.fail = False

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        if self.fail:
            raise OSError("disk full")


class Dialogs:
    def __init__(self):
        self.opened = []

    def open(self, kind, on_close=None):
        self.opened.append(kind)
        return len(self.opened)


@pytest.fixture
def made(qapp):
    from PySide6.QtCore import QObject, Signal

    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel

    class Sources(QObject):
        minuteTick = Signal()

        def __init__(self):
            super().__init__()
            self.reloads = 0

        def reload(self):
            self.reloads += 1

    toasts = []
    clock = SimpleNamespace(now=NOW)
    controller = SimpleNamespace(
        config=Config({"manga": [{"title": "Akira", "source": "mangadex.org"}],
                       "sources.disabled": ["comick.io", "lectormanga.es"]}),
        network=SimpleNamespace(is_online=True), closing=False,
        toast=lambda text, kind="info": toasts.append((text, kind)))
    seam = FakeScraperUpdates(FIXED, ADDED, NOW - timedelta(days=6))
    seam.answered_at = NOW
    dialogs = Dialogs()
    sources = Sources()
    catalog = [SimpleNamespace(domain="comick.io", aliases=("comick.cc",), default_enabled=False),
               SimpleNamespace(domain="lectormanga.es", aliases=(), default_enabled=False),
               SimpleNamespace(domain="mangadex.org", aliases=(), default_enabled=True)]
    vm = ScraperUpdatesViewModel(controller, seam, dialogs, sources,
                                 catalog=lambda: catalog, now=lambda: clock.now)
    found = SimpleNamespace(vm=vm, seam=seam, controller=controller, toasts=toasts,
                            dialogs=dialogs, sources=sources, clock=clock)
    yield found
    vm.close()


def _buttons(vm):
    return {"check": vm.canCheck, "update": vm.canUpdate, "changes": vm.canShowChanges,
            "busy": vm.busy}


# 37
@pytest.mark.parametrize("status, summary, expected", [
    ({"state": "idle", "checked_at": NOW - timedelta(days=6)}, None,
     ("Last checked 6 days ago", "ink2")),
    ({"state": "idle", "checked_at": None}, None, ("Never checked", "ink2")),
    ({"state": "checking"}, None, ("Checking for scraper updates…", "ink2")),
    ({"state": "available", "fixes": 6, "added": 3}, None,
     ("9 updates available · 6 fixes, 3 new sources", "amber")),
    ({"state": "available", "fixes": 1, "added": 0}, None,
     ("1 update available · 1 fix", "amber")),
    ({"state": "available", "fixes": 0, "added": 1}, None,
     ("1 update available · 1 new source", "amber")),
    ({"state": "updating", "fixes": 6, "added": 3}, None, ("Updating 9 scrapers…", "ink2")),
    ({"state": "updating", "fixes": 1, "added": 0}, None, ("Updating 1 scraper…", "ink2")),
    ({"state": "done", "checked_at": NOW}, {"fixed": ["a"] * 6, "added": ["b"] * 3},
     ("Updated just now · 6 fixed, 3 added", "ink2")),
    ({"state": "done", "checked_at": NOW - timedelta(minutes=4)}, {"fixed": ["a"], "added": []},
     ("Updated 4 min ago · 1 fixed", "ink2")),
    ({"state": "uptodate", "checked_at": NOW}, None, ("Up to date · checked just now", "ink2")),
])
def test_status_texts_and_tones(status, summary, expected):
    from memanga.gui.quick.viewmodels.scraper_updates import status_values

    assert status_values(status, summary, NOW) == expected


def test_the_times_age_with_the_page(made):
    made.vm.check()
    made.vm.update()
    assert made.vm.statusText == "Updated just now · 2 fixed, 2 added"
    made.clock.now = NOW + timedelta(minutes=4)
    made.sources.minuteTick.emit()
    assert made.vm.statusText == "Updated 4 min ago · 2 fixed, 2 added"


# 38
def test_buttons_follow_the_state(made):
    vm, seam = made.vm, made.seam
    assert _buttons(vm) == {"check": True, "update": False, "changes": False, "busy": False}
    seam.hold = True
    vm.check()
    assert _buttons(vm) == {"check": False, "update": False, "changes": False, "busy": True}
    seam.release()
    assert _buttons(vm) == {"check": False, "update": True, "changes": False, "busy": False}
    assert vm.statusTone == "amber"
    vm.update()
    assert _buttons(vm) == {"check": False, "update": False, "changes": False, "busy": True}
    seam.release()
    assert _buttons(vm) == {"check": True, "update": False, "changes": True, "busy": False}
    seam.up_to_date = True
    vm.check()
    seam.release()
    assert vm.statusText == "Up to date · checked just now"
    assert _buttons(vm) == {"check": True, "update": False, "changes": True, "busy": False}


def test_without_a_seam_nothing_is_offered(qapp):
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel

    vm = ScraperUpdatesViewModel()
    try:
        assert vm.statusText == "Never checked"
        assert (vm.canCheck, vm.canUpdate, vm.canShowChanges, vm.busy) == (False,) * 4
        vm.check()
        vm.update()
        vm.showChanges()
        vm.setIncluded("comick.io", True)
    finally:
        vm.close()


# 39
def test_check_offline_says_so_and_stays(made):
    made.controller.network.is_online = False
    made.vm.check()
    assert made.toasts == [
        ("You're offline. Scraper updates can be checked when you're back online.", "warning")]
    assert made.seam.calls == []
    assert made.vm.statusText == "Last checked 6 days ago"


# 40
def test_up_to_date_toasts_once(made):
    made.seam.up_to_date = True
    made.vm.check()
    assert made.toasts == [("Scrapers are up to date", "info")]
    made.vm.check()
    assert made.toasts == [("Scrapers are up to date", "info")] * 2


def test_available_shows_no_toast(made):
    made.vm.check()
    assert made.toasts == []
    assert made.vm.statusText == "4 updates available · 2 fixes, 2 new sources"


# 41
def test_update_opens_the_summary_and_refreshes_the_sources_page(made):
    made.vm.check()
    made.vm.update()
    assert made.dialogs.opened == ["scrapers"]
    assert made.sources.reloads == 1
    made.vm.showChanges()
    assert made.dialogs.opened == ["scrapers", "scrapers"]


def test_what_changed_needs_a_summary(made):
    made.vm.showChanges()
    assert made.dialogs.opened == []


# 42
def test_the_summary_lists_notes_and_switch_states(made):
    made.controller.config.values["sources.disabled"] = ["comick.cc", "lectormanga.es"]
    made.vm.check()
    made.vm.update()
    vm = made.vm
    assert vm.summaryText == "4 scrapers were updated."
    assert vm.fixedLabel == "Fixed · 2"
    assert vm.addedLabel == "New sources · 2"
    assert vm.fixed == [{"domain": "mangadex.org", "note": "In your library"},
                        {"domain": "toonily.me", "note": ""}]
    # An alias switched off switches the source off.
    assert vm.added == [{"domain": "comick.io", "language": "English", "on": False},
                        {"domain": "lectormanga.es", "language": "Spanish", "on": False}]


def test_one_scraper_reads_in_the_singular(qapp):
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel

    seam = FakeScraperUpdates(["mangadex.org"], [])
    vm = ScraperUpdatesViewModel(None, seam, catalog=list)
    try:
        vm.check()
        vm.update()
        assert vm.summaryText == "1 scraper was updated."
        assert vm.addedLabel == "New sources · 0"
    finally:
        vm.close()


# 43
def test_include_in_search_writes_the_selection(made):
    made.vm.check()
    made.vm.update()
    made.controller.config.values["sources.disabled"] = ["comick.cc", "comick.io",
                                                         "lectormanga.es"]
    made.vm.setIncluded("comick.io", True)
    assert made.controller.config.values["sources.disabled"] == ["lectormanga.es"]
    assert made.vm.added[0]["on"] is True
    assert made.sources.reloads == 2
    made.vm.setIncluded("comick.io", False)
    assert made.controller.config.values["sources.disabled"] == [
        "comick.cc", "comick.io", "lectormanga.es"]
    assert made.vm.added[0]["on"] is False


def test_a_failed_save_puts_the_switch_back(made):
    made.vm.check()
    made.vm.update()
    changes = []
    made.vm.changed.connect(lambda: changes.append(True))
    made.controller.config.fail = True
    made.vm.setIncluded("comick.io", True)
    assert made.toasts[-1] == ("Could not save: disk full", "error")
    assert made.controller.config.values["sources.disabled"] == ["comick.io", "lectormanga.es"]
    assert made.vm.added[0]["on"] is False
    # The switch reads its value again even though it did not change.
    assert changes


def test_a_source_not_in_the_summary_is_left_alone(made):
    made.vm.check()
    made.vm.update()
    made.vm.setIncluded("mangadex.org", False)
    assert made.controller.config.values["sources.disabled"] == ["comick.io", "lectormanga.es"]


# 44
def test_a_failing_backend_returns_to_the_earlier_state_and_says_so(made):
    made.seam.fail = OSError("no route to host")
    made.vm.check()
    assert made.toasts == [("Scraper updates could not be checked: no route to host", "error")]
    assert made.vm.statusText == "Last checked 6 days ago"
    assert made.vm.canCheck is True
    made.seam.fail = None
    made.vm.check()
    made.seam.fail = OSError("disk full")
    made.vm.update()
    assert made.toasts[-1] == ("The update failed: disk full. Nothing was changed.", "error")
    assert made.vm.canUpdate is True
    assert made.dialogs.opened == []


# 45
def test_the_sample_is_listed_as_a_stub():
    from memanga.gui.quick import runtime
    from memanga.gui.quick.seams import Seams

    assert "scraper_updates" in runtime.stub_seams(SimpleNamespace(seams=Seams()))


# 46
def test_close_stops_a_pending_step(made):
    made.seam.hold = True
    made.vm.check()
    made.vm.close()
    assert made.seam.calls[-1] == "close"
    made.seam.release()  # nothing held after close
    made.sources.minuteTick.emit()
    assert made.toasts == []


def test_an_answer_after_close_is_dropped(qapp):
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel

    class Seam(FakeScraperUpdates):
        def close(self):
            self.calls.append("close")  # keeps what it holds

    seam = Seam(["a.org"], [])
    seam.hold = True
    dialogs = Dialogs()
    vm = ScraperUpdatesViewModel(None, seam, dialogs, catalog=list)
    vm.check()
    seam.release()
    vm.update()
    vm.close()
    seam.release()
    assert dialogs.opened == []


def test_nothing_is_checked_while_closing(made):
    made.controller.closing = True
    made.vm.check()
    assert made.seam.calls == []


def test_the_switches_use_the_page_switch(made):
    made.vm.check()
    made.vm.update()
    calls = []
    answers = iter([True, False, None])
    made.sources.set_on = lambda domain, on: calls.append((domain, on)) or next(answers)
    changes = []
    made.vm.changed.connect(lambda: changes.append(True))
    made.vm.setIncluded("comick.io", True)
    made.vm.setIncluded("comick.io", True)
    assert calls == [("comick.io", True), ("comick.io", True)]
    # A refused save reads the switch again.
    assert changes
    assert made.controller.config.values["sources.disabled"] == ["comick.io", "lectormanga.es"]
    # A source the page does not know is written here.
    made.vm.setIncluded("comick.io", True)
    assert made.controller.config.values["sources.disabled"] == ["lectormanga.es"]
