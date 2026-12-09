"""The Sources page view-model (``App.sources``) over a fake controller:
the active rows and their health, rechecking, excluding from search, the
coalesced refresh that follows the page, and closing. Ports
``pages/test_pages.py::TestSourcesPage`` where it applies.

Every view-model here runs on FakeTimer: the test fires its timers, no
test waits on real time, and every view-model is closed."""

from __future__ import annotations

import weakref
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal


from .conftest import FakeNav, FakeNetwork

NOW = datetime(2026, 12, 9, 12, 0)
LIBRARY = [
    {"title": "Berserk", "sources": [
        {"source": "mangadex.org", "url": "https://mangadex.org/title/1"},
        {"source": "mangapill.com", "url": "https://mangapill.com/manga/1"}]},
    {"title": "Akira", "source": "mangadex.org"},
]


class FakeTimer(QObject):
    """A QTimer stand-in of the view-model (its child, as the real one):
    ``fire()`` sends ``timeout`` as the real timer would."""

    timeout = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ms = 0
        self._single = False
        self._active = False

    def setSingleShot(self, single):
        self._single = bool(single)

    def setInterval(self, ms):
        self._ms = int(ms)

    def interval(self):
        return self._ms

    def start(self):
        self._active = True

    def stop(self):
        self._active = False

    def isActive(self):
        return self._active

    def fire(self):
        assert self._active, "the timer is not running"
        if self._single:
            self._active = False
        self.timeout.emit()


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


class State:
    def __init__(self):
        self.health = {}

    def get_all_source_health(self):
        return {domain: dict(record) for domain, record in self.health.items()}


class Worker:
    def __init__(self):
        self.pings = []

    def ping_sources(self, domains, state):
        self.pings.append(list(domains))


@pytest.fixture
def made(qapp, monkeypatch):
    """The view-model over a fake controller on the Sources page; ``send``
    delivers an event, ``settle`` waits for the coalesced refresh."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core import source_list
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    def counts(config, catalog):
        return len(list(catalog)), 9, 10 - len(source_list.disabled(config))

    monkeypatch.setattr(source_list, "counts", counts)
    events = EventBus()
    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [dict(m) for m in LIBRARY], "sources.disabled": []}),
        state=State(), events=events, worker=Worker(), network=FakeNetwork(), closing=False,
        toast=lambda text, kind="info": toasts.append((text, kind)))
    nav = FakeNav()
    nav.page = "sources"
    vm = SourcesViewModel(controller, nav, catalog=lambda: [1, 2, 3], now=lambda: NOW,
                          timers=FakeTimer)

    def send(event, **data):
        events.publish(event, data)
        events.poll()

    found = SimpleNamespace(vm=vm, controller=controller, nav=nav, toasts=toasts, send=send,
                            events=events)
    yield found
    vm.close()


def _rows(vm):
    model = vm.active
    return [model.get(i) for i in range(model.count)]


def _row(vm, domain):
    return next(row for row in _rows(vm) if row["domain"] == domain)


def _leave(made):
    made.nav.hooks["sources"][1]()
    made.nav.page = "library"


def _enter(made):
    made.nav.page = "sources"
    made.nav.hooks["sources"][0]()


def _spy_syncs(vm):
    """The rows of every sync of the active model. The spy keeps the model
    weakly: no reference cycle outlives the test."""
    syncs = []
    model = weakref.ref(vm.active)
    original = type(vm.active).sync

    def sync(rows):
        syncs.append(rows)
        original(model(), rows)

    vm.active.sync = sync
    return syncs


# 6
def test_active_rows_are_the_library_sources_by_domain(made):
    rows = _rows(made.vm)
    assert [r["domain"] for r in rows] == ["mangadex.org", "mangapill.com"]
    assert [r["usedText"] for r in rows] == ["2 manga", "1 manga"]
    assert made.vm.activeEmpty is False
    assert made.vm.countLine == "3 scrapers / 9 domains · 10 included in search"


# 7
@pytest.mark.parametrize("record, expected", [
    ({"status": "ok", "latency_ms": 240}, ("accent", "Working · 240 ms", "ink2", "")),
    ({"status": "warning", "latency_ms": 2900, "last_error_msg": "slow (2900 ms)"},
     ("amber", "Slow or failing · 2,900 ms", "amber", "slow (2900 ms)")),
    ({"status": "warning", "last_error_msg": "HTTP 503"},
     ("amber", "Slow or failing", "amber", "HTTP 503")),
    ({"status": "error", "latency_ms": 10, "last_error_msg": "timed out"},
     ("red", "Failing", "red", "timed out")),
    ({}, ("ink3", "Not checked yet", "ink3", "")),
])
def test_health_words_tones_and_latency(record, expected):
    from memanga.gui.quick.viewmodels.sources import health_values

    dot, text, tone, detail, _checked = health_values(record, NOW)
    assert (dot, text, tone, detail) == expected


# 8
def test_checked_text_uses_the_later_time():
    from memanga.gui.quick.viewmodels.sources import health_values

    record = {"status": "ok", "last_success": "2026-12-09T09:00:00",
              "last_error": "2026-12-09T11:56:00"}
    assert health_values(record, NOW)[4] == "checked 4 min ago"


def test_never_checked_has_no_time():
    from memanga.gui.quick.viewmodels.sources import health_values

    assert health_values({}, NOW)[4] == ""
    assert health_values({"status": "ok"}, NOW)[4] == ""


# 9
def test_recheck_all_probes_the_active_sources_once(made):
    made.vm.recheckAll()
    assert made.controller.worker.pings == [["mangadex.org", "mangapill.com"]]
    assert made.toasts == [("Checking 2 source(s)…", "info")]
    assert made.vm.rechecking is True
    assert all(r["busy"] for r in _rows(made.vm))
    made.vm.recheckAll()
    assert made.controller.worker.pings == [["mangadex.org", "mangapill.com"]]


# 10
def test_recheck_offline_says_so_and_probes_nothing(made):
    made.controller.network.is_online = False
    made.vm.recheckAll()
    made.vm.recheck("mangadex.org")
    offline = ("You're offline. Health checks resume when you're back online.", "warning")
    assert made.toasts == [offline, offline]
    assert made.controller.worker.pings == []
    assert made.vm.rechecking is False


# 11
def test_recheck_with_no_active_source_says_so(made):
    made.controller.config.values["manga"] = []
    made.vm.reload()
    made.vm.recheckAll()
    assert made.toasts == [("No active sources to check", "warning")]
    assert made.controller.worker.pings == []


# 12
def test_the_health_event_ends_the_busy_state_and_updates_rows(made):
    made.vm.recheckAll()
    model = made.vm.active
    changed, resets = [], []
    model.dataChanged.connect(lambda *args: changed.append(args))
    model.modelReset.connect(lambda: resets.append(True))
    made.controller.state.health["mangadex.org"] = {"status": "ok", "latency_ms": 240}
    made.send("sources_health_updated", count=2)
    assert made.vm.rechecking is False
    made.vm._refresh_timer.fire()
    assert _row(made.vm, "mangadex.org")["healthText"] == "Working · 240 ms"
    assert not any(r["busy"] for r in _rows(made.vm))
    assert changed and not resets


# 13
def test_an_offline_answer_ends_the_busy_state_with_a_warning(made):
    made.vm.recheckAll()
    made.send("sources_health_updated", count=0, offline=True)
    assert made.vm.rechecking is False
    assert made.toasts[-1] == (
        "You're offline. Health checks resume when you're back online.", "warning")


# 14
def test_busy_ends_by_itself_after_thirty_seconds(made):
    assert made.vm._busy_timer.interval() == 30_000
    made.vm.recheck("mangapill.com")
    assert _row(made.vm, "mangapill.com")["busy"] is True
    made.vm._busy_timer.fire()
    assert _row(made.vm, "mangapill.com")["busy"] is False


# 15
def test_recheck_one_marks_only_its_row(made):
    made.vm.recheck("mangapill.com")
    assert made.controller.worker.pings == [["mangapill.com"]]
    assert made.toasts == []
    assert made.vm.rechecking is False
    assert _row(made.vm, "mangapill.com")["busy"] is True
    assert _row(made.vm, "mangadex.org")["busy"] is False
    made.vm.recheck("mangapill.com")
    made.vm.recheck("unknown.net")
    assert made.controller.worker.pings == [["mangapill.com"]]


# 16
def test_exclude_writes_the_list_and_changes_the_count_line(made):
    made.vm.setExcluded("mangapill.com", True)
    assert made.controller.config.values["sources.disabled"] == ["mangapill.com"]
    assert _row(made.vm, "mangapill.com")["excluded"] is True
    assert made.vm.countLine == "3 scrapers / 9 domains · 9 included in search"
    assert made.toasts == [("mangapill.com is excluded from search", "info")]


def test_include_again(made):
    made.controller.config.values["sources.disabled"] = ["mangapill.com", "other.net"]
    made.vm.reload()
    made.vm.setExcluded("mangapill.com", False)
    assert made.controller.config.values["sources.disabled"] == ["other.net"]
    assert _row(made.vm, "mangapill.com")["excluded"] is False
    assert made.toasts == [("mangapill.com is included in search again", "info")]


# 17
def test_a_failed_save_says_so_and_changes_nothing(made):
    made.controller.config.fail = True
    line = made.vm.countLine
    made.vm.setExcluded("mangapill.com", True)
    assert made.controller.config.values["sources.disabled"] == []
    assert _row(made.vm, "mangapill.com")["excluded"] is False
    assert made.vm.countLine == line
    assert made.toasts == [("Could not save: disk full", "error")]


# 18
def test_exclude_is_refused_for_a_domain_that_is_not_active(made):
    made.vm.setExcluded("other.net", True)
    assert made.controller.config.values["sources.disabled"] == []
    assert made.toasts == []


# 19
def test_events_elsewhere_only_mark_it_stale(made):
    _leave(made)
    syncs = _spy_syncs(made.vm)
    made.controller.state.health["mangadex.org"] = {"status": "error"}
    made.send("sources_health_updated", count=1)
    made.send("check_complete")
    assert made.vm._stale is True
    assert made.vm._refresh_timer.isActive() is False
    assert syncs == []
    _enter(made)
    assert len(syncs) == 1
    assert _row(made.vm, "mangadex.org")["healthText"] == "Failing"


def test_many_events_cost_one_refresh(made):
    syncs = _spy_syncs(made.vm)
    made.send("sources_health_updated", count=1)
    made.send("check_complete")
    made.send("library_updated", action="add")
    assert syncs == []
    assert made.vm._refresh_timer.interval() == 250
    made.vm._refresh_timer.fire()
    assert len(syncs) == 1
    assert made.vm._refresh_timer.isActive() is False


# 20
def test_the_minute_timer_runs_only_while_the_page_is_current(made):
    assert made.vm._minute_timer.interval() == 60_000
    assert made.vm._minute_timer.isActive() is True
    _leave(made)
    assert made.vm._minute_timer.isActive() is False
    _enter(made)
    assert made.vm._minute_timer.isActive() is True


def test_the_minute_tick_is_sent_when_shown_and_each_minute(made):
    ticks = []
    made.vm.minuteTick.connect(lambda: ticks.append(True))
    _leave(made)
    _enter(made)
    assert ticks == [True]
    made.vm._minute_timer.fire()
    assert ticks == [True, True]


# 21
def test_a_series_added_inserts_a_row_and_a_removed_one_leaves(made):
    model = made.vm.active
    inserted, removed, resets = [], [], []
    model.rowsInserted.connect(lambda *args: inserted.append(args[1]))
    model.rowsRemoved.connect(lambda *args: removed.append(args[1]))
    model.modelReset.connect(lambda: resets.append(True))
    manga = made.controller.config.values["manga"]
    manga.append({"title": "Monster", "source": "comick.io"})
    made.send("library_updated", action="add")
    made.vm._refresh_timer.fire()
    assert model.count == 3
    assert [r["domain"] for r in _rows(made.vm)][0] == "comick.io"
    assert inserted == [0]
    manga[:] = [m for m in manga if m["title"] != "Berserk"]
    made.send("library_updated", action="remove")
    made.vm._refresh_timer.fire()
    assert model.count == 2
    assert [r["domain"] for r in _rows(made.vm)] == ["comick.io", "mangadex.org"]
    assert removed == [2]
    assert resets == []


# 22
def test_empty_library(made):
    made.controller.config.values["manga"] = []
    made.vm.reload()
    assert made.vm.active.count == 0
    assert made.vm.activeEmpty is True
    assert made.vm.activeEmptyText == "No active sources yet. Add a manga to get started."


# 23
def test_close_drops_subscriptions_and_timers(made):
    made.vm.recheck("mangadex.org")
    made.vm.close()
    for timer in (made.vm._refresh_timer, made.vm._minute_timer, made.vm._busy_timer):
        assert timer.isActive() is False
    assert "sources" not in made.nav.hooks or made.nav.hooks["sources"] == (None, None)
    syncs = _spy_syncs(made.vm)
    made.send("library_updated", action="add")
    made.send("sources_health_updated", count=1)
    assert syncs == []
    assert made.vm._refresh_timer.isActive() is False


def test_a_failing_refresh_is_logged_not_raised(made, caplog):
    import logging

    def broken():
        raise RuntimeError("state gone")

    made.controller.state.get_all_source_health = broken
    made.send("check_complete")
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        made.vm._refresh_timer.fire()
    assert any("could not refresh" in r.getMessage() for r in caplog.records)


def test_a_closed_view_model_goes_with_its_last_reference(qapp):
    """No reference cycle keeps it: it is deleted when the owner drops it,
    not later by the cycle collector inside some other object's event."""
    import gc

    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    controller = SimpleNamespace(
        config=Config({"manga": [dict(m) for m in LIBRARY], "sources.disabled": []}),
        state=State(), events=EventBus(), worker=Worker(), network=FakeNetwork(),
        closing=False, toast=lambda text, kind="info": None)
    nav = FakeNav()
    nav.page = "sources"
    gc.disable()
    try:
        vm = SourcesViewModel(controller, nav, catalog=list, now=lambda: NOW,
                              timers=FakeTimer)
        vm.setQuery("dex")
        vm.recheck("mangadex.org")
        vm.close()
        gone = weakref.ref(vm)
        del vm
        assert gone() is None
    finally:
        gc.enable()


def test_nothing_is_probed_while_closing(made):
    made.controller.closing = True
    made.vm.recheckAll()
    made.vm.recheck("mangadex.org")
    assert made.controller.worker.pings == []


def test_without_a_controller_the_page_is_empty(qapp):
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    nav = FakeNav()
    vm = SourcesViewModel(None, nav, timers=FakeTimer)
    try:
        assert vm.activeEmpty is True
        assert vm.countLine == ""
        vm.recheckAll()
        vm.recheck("mangadex.org")
        vm.setExcluded("mangadex.org", True)
        assert vm.rechecking is False
    finally:
        vm.close()


# 24
def test_health_line_is_unchanged_for_the_series_page():
    from memanga.gui.quick.viewmodels import detail_facts

    record = {"status": "ok", "last_success": "2026-12-09T10:00:00"}
    assert detail_facts.health_line(record, NOW) == ("Working · checked 2 h ago", "ink3")
    assert detail_facts.health_line({}, NOW) == ("Not checked yet", "ink3")
    assert detail_facts.health_line({"status": "error"}, NOW) == ("Failing", "red")
