"""The scraper updates view-model (``App.scraperUpdates``) over the fake
seam: the status texts and tones, the buttons per state, offline, the
up-to-date toast, "Update now" opening the release's page, the summary of
an update with its switches, and a failing backend."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from memanga.gui.quick.seams.scraper_updates import FakeScraperUpdates

NOW = datetime(2026, 12, 9, 12, 0)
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
    seam = FakeScraperUpdates(ADDED, NOW - timedelta(days=6))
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


def _updated(made):
    """The fake as after an update to 0.6.0 that added ADDED."""
    seam = made.seam
    seam.state, seam.summary_version, seam.checked_at = "done", "0.6.0", NOW
    made.vm.refresh()


# 37
@pytest.mark.parametrize("status, expected", [
    ({"state": "idle", "checked_at": NOW - timedelta(days=6)},
     ("Last checked 6 days ago", "ink2")),
    ({"state": "idle", "checked_at": None}, ("Never checked", "ink2")),
    ({"state": "checking"}, ("Checking for scraper updates…", "ink2")),
    ({"state": "uptodate", "checked_at": NOW}, ("Up to date · checked just now", "ink2")),
    ({"state": "available", "version": "0.7.0"}, ("MeManga 0.7.0 has newer scrapers", "amber")),
    ({"state": "done", "version": "0.7.0", "added": 3},
     ("Updated to 0.7.0 · 3 new sources", "ink2")),
    ({"state": "done", "version": "0.7.0", "added": 1},
     ("Updated to 0.7.0 · 1 new source", "ink2")),
    ({"state": "done", "version": "0.7.0", "added": 0}, ("Updated to 0.7.0", "ink2")),
])
def test_status_texts_and_tones(status, expected):
    from memanga.gui.quick.viewmodels.scraper_updates import status_values

    assert status_values(status, None, NOW) == expected


def test_the_times_age_with_the_page(made):
    made.seam.latest = None
    made.vm.check()
    assert made.vm.statusText == "Up to date · checked just now"
    made.clock.now = NOW + timedelta(minutes=4)
    made.sources.minuteTick.emit()
    assert made.vm.statusText == "Up to date · checked 4 min ago"


# 38
def test_buttons_follow_the_state(made):
    vm, seam = made.vm, made.seam
    assert _buttons(vm) == {"check": True, "update": False, "changes": False, "busy": False}
    seam.hold = True
    vm.check()
    assert _buttons(vm) == {"check": False, "update": False, "changes": False, "busy": True}
    seam.release()
    # A newer release: Update now, and Check again.
    assert _buttons(vm) == {"check": True, "update": True, "changes": False, "busy": False}
    assert (vm.statusText, vm.statusTone) == ("MeManga 0.7.0 has newer scrapers", "amber")
    vm.update()
    assert _buttons(vm) == {"check": True, "update": True, "changes": False, "busy": False}
    _updated(made)
    assert _buttons(vm) == {"check": True, "update": False, "changes": True, "busy": False}
    seam.added = []
    vm.refresh()
    # Nothing added: nothing to show.
    assert _buttons(vm) == {"check": True, "update": False, "changes": False, "busy": False}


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
    made.seam.latest = None
    made.vm.check()
    assert made.toasts == [("Scrapers are up to date", "info")]
    made.vm.check()
    assert made.toasts == [("Scrapers are up to date", "info")] * 2


def test_available_shows_no_toast(made):
    made.vm.check()
    assert made.toasts == []
    assert made.vm.statusText == "MeManga 0.7.0 has newer scrapers"


# 41
def test_update_now_opens_the_release_page_and_says_so(made):
    made.vm.check()
    made.vm.update()
    assert made.seam.opened == ["0.7.0"]
    assert made.toasts == [("The download page for MeManga 0.7.0 is open. The new scrapers "
                            "arrive with it.", "info")]
    # Nothing was updated: no summary, the state stays.
    assert made.dialogs.opened == [] and made.vm.canUpdate is True


def test_what_changed_needs_an_update_that_added_sources(made):
    made.vm.showChanges()
    assert made.dialogs.opened == []
    _updated(made)
    made.vm.showChanges()
    assert made.dialogs.opened == ["scrapers"]


# 42
def test_the_summary_lists_the_new_sources_and_their_switches(made):
    made.controller.config.values["sources.disabled"] = ["comick.cc", "lectormanga.es"]
    _updated(made)
    vm = made.vm
    assert vm.statusText == "Updated to 0.6.0 · 2 new sources"
    assert vm.summaryText == "MeManga 0.6.0 added 2 sources."
    assert vm.fixed == []
    assert vm.addedLabel == "New sources · 2"
    # An alias switched off switches the source off.
    assert vm.added == [{"domain": "comick.io", "language": "English", "on": False},
                        {"domain": "lectormanga.es", "language": "Spanish", "on": False}]


def test_one_source_reads_in_the_singular(qapp):
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel

    seam = FakeScraperUpdates([{"domain": "comick.io", "language": "English"}], updated=True)
    vm = ScraperUpdatesViewModel(None, seam, catalog=list)
    try:
        assert vm.summaryText == "MeManga 0.6.0 added 1 source."
        assert vm.statusText == "Updated to 0.6.0 · 1 new source"
    finally:
        vm.close()


# 43
def test_include_in_search_writes_the_selection(made):
    _updated(made)
    made.controller.config.values["sources.disabled"] = ["comick.cc", "comick.io",
                                                         "lectormanga.es"]
    made.vm.setIncluded("comick.io", True)
    assert made.controller.config.values["sources.disabled"] == ["lectormanga.es"]
    assert made.vm.added[0]["on"] is True
    assert made.sources.reloads == 1
    made.vm.setIncluded("comick.io", False)
    assert made.controller.config.values["sources.disabled"] == [
        "comick.cc", "comick.io", "lectormanga.es"]
    assert made.vm.added[0]["on"] is False


def test_a_failed_save_puts_the_switch_back(made):
    _updated(made)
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
    _updated(made)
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
    made.seam.error = OSError("HTTP 503")
    made.vm.check()  # fails later, from the background
    assert made.toasts[-1] == ("Scraper updates could not be checked: HTTP 503", "error")
    assert made.vm.statusText == "Last checked 6 days ago"
    made.seam.error = None
    made.vm.check()
    made.seam.fail = OSError("no browser")
    made.vm.update()
    assert made.toasts[-1] == ("The update failed: no browser. Nothing was changed.", "error")
    assert made.vm.canUpdate is True
    assert made.dialogs.opened == []



def _offline_error():
    import requests

    return requests.exceptions.ConnectionError(
        "HTTPSConnectionPool(host='api.github.com', port=443): Max retries exceeded "
        "with url: /repos (Caused by NameResolutionError)")


def _check_records(caplog):
    return [record for record in caplog.records
            if record.getMessage().startswith("Scraper updates could not be checked")]


@pytest.mark.parametrize("when", ["raised", "answered"])
def test_a_lost_connection_says_so_plainly_in_one_line(made, caplog, when):
    from memanga.gui.quick.viewmodels.scraper_updates import CHECK_NO_NETWORK

    if when == "raised":
        made.seam.fail = _offline_error()
    else:
        made.seam.error = _offline_error()
    with caplog.at_level("INFO", logger="memanga.gui.quick"):
        made.vm.check()
    assert made.toasts == [(CHECK_NO_NETWORK, "warning")]
    assert "HTTPSConnectionPool" not in made.toasts[0][0]
    records = _check_records(caplog)
    assert len(records) == 1
    assert records[0].levelname == "WARNING"
    assert records[0].exc_info is None
    assert made.vm.statusText == "Last checked 6 days ago"
    assert made.vm.canCheck is True


@pytest.mark.parametrize("when", ["raised", "answered"])
def test_a_server_error_keeps_its_summary_in_one_line(made, caplog, when):
    import requests

    error = requests.exceptions.HTTPError("500 Server Error: Internal Server Error")
    if when == "raised":
        made.seam.fail = error
    else:
        made.seam.error = error
    with caplog.at_level("INFO", logger="memanga.gui.quick"):
        made.vm.check()
    assert made.toasts == [("Scraper updates could not be checked: 500 Server Error: "
                            "Internal Server Error", "error")]
    records = _check_records(caplog)
    assert len(records) == 1
    assert records[0].exc_info is None


def test_a_fault_of_the_code_keeps_its_traceback(made, caplog):
    made.seam.fail = RuntimeError("a bug")
    with caplog.at_level("INFO", logger="memanga.gui.quick"):
        made.vm.check()
    assert made.toasts == [("Scraper updates could not be checked: a bug", "error")]
    records = _check_records(caplog)
    assert len(records) == 1
    assert records[0].exc_info is not None


# 45
def test_the_seam_is_real():
    from memanga.gui.quick import runtime
    from memanga.gui.quick.seams import Seams

    assert "scraper_updates" not in runtime.stub_seams(SimpleNamespace(seams=Seams()))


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

    seam = Seam()
    seam.hold = True
    toasts = []
    controller = SimpleNamespace(network=None, closing=False,
                                 toast=lambda text, kind="info": toasts.append(text))
    vm = ScraperUpdatesViewModel(controller, seam, Dialogs(), catalog=list)
    vm.check()
    vm.close()
    seam.release()
    assert toasts == []


def test_nothing_is_checked_while_closing(made):
    made.controller.closing = True
    made.vm.check()
    assert made.seam.calls == []


def test_the_switches_use_the_page_switch(made):
    _updated(made)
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
