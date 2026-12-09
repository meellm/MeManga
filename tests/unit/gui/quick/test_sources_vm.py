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


def _info(domain, aliases=(), *, language="en", nsfw=False, searchable=True,
          default_enabled=True):
    return SimpleNamespace(domain=domain, aliases=tuple(aliases), language=language, nsfw=nsfw,
                           searchable=searchable, default_enabled=default_enabled)


# What the page fixture's catalogue has: three sources, no adult one.
SMALL = [_info("mangadex.org"), _info("mangapill.com"), _info("comick.io")]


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
    vm = SourcesViewModel(controller, nav, catalog=lambda: list(SMALL), now=lambda: NOW,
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


# ── the grid of every supported source (S25) ────────────────────────

GRID = [
    _info("mangadex.org", ("mangadex.com",)),
    _info("weebcentral.com"),
    _info("lectormanga.es", language="es"),
    _info("template.site", searchable=False),
    _info("nolang.net", language=None),
    _info("adult.one", nsfw=True),
    _info("adult.two", nsfw=True, language="ja"),
    _info("comick.io", default_enabled=False),
]
SHOWN = ["mangadex.org", "weebcentral.com", "lectormanga.es", "template.site", "nolang.net",
         "comick.io"]
NOTE = ("Sources that serve adult content are listed separately and stay off until you "
        "switch them on.")


@pytest.fixture
def grid(qapp, monkeypatch):
    """The view-model over the GRID catalogue, on the Sources page; the
    library uses mangadex.com, weebcentral.com is switched off."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core import source_list
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    monkeypatch.setattr(source_list, "counts", lambda config, catalog: (
        len(list(catalog)), 9, 10 - len(source_list.disabled(config))))
    reads = []

    def catalog():
        reads.append(1)
        return list(GRID)

    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [{"title": "Akira", "source": "mangadex.com"}],
                       "sources.disabled": ["weebcentral.com"]}),
        state=State(), events=EventBus(), worker=Worker(), network=FakeNetwork(),
        closing=False, toast=lambda text, kind="info": toasts.append((text, kind)))
    nav = FakeNav()
    nav.page = "sources"
    vm = SourcesViewModel(controller, nav, catalog=catalog, now=lambda: NOW, timers=FakeTimer)
    yield SimpleNamespace(vm=vm, controller=controller, toasts=toasts, reads=reads, nav=nav)
    vm.close()


def _tiles(vm):
    model = vm.supported
    return [model.get(i) for i in range(model.count)]


def _domains(vm):
    return [t["domain"] for t in _tiles(vm)]


def _tile(vm, domain):
    return next(t for t in _tiles(vm) if t["domain"] == domain)


def _disabled(grid):
    return grid.controller.config.values["sources.disabled"]


# 6
def test_the_grid_lists_the_catalogue_without_adult_sources(grid):
    assert _domains(grid.vm) == SHOWN
    assert _tile(grid.vm, "mangadex.org") == {
        "domain": "mangadex.org", "subText": "English · In your library", "on": True,
        "canToggle": True, "adult": False,
        "a11yName": "mangadex.org, English · In your library"}
    assert _tile(grid.vm, "weebcentral.com")["on"] is False
    assert _tile(grid.vm, "lectormanga.es")["subText"] == "Spanish"
    assert _tile(grid.vm, "nolang.net")["subText"] == "Unknown"
    # Adult sources were switched off once, the first time.
    assert _disabled(grid) == ["adult.one", "adult.two", "weebcentral.com"]
    assert grid.controller.config.values["sources.adult_default_off"] is True


# 7
def test_the_filter_waits_150_ms_and_matches_aliases(grid):
    assert grid.vm._filter_timer.interval() == 150
    grid.vm.setQuery("MANGADEX.COM")
    assert grid.vm.query == "MANGADEX.COM"
    assert grid.vm._filter_timer.isActive()
    assert _domains(grid.vm) == SHOWN
    grid.vm._filter_timer.fire()
    assert _domains(grid.vm) == ["mangadex.org"]


# 8
def test_language_choices_have_counts_and_all_first(grid):
    assert grid.vm.languageChoices == [
        {"value": "all", "label": "All languages", "count": 6},
        {"value": "en", "label": "English", "count": 4},
        {"value": "es", "label": "Spanish", "count": 1},
        {"value": "unknown", "label": "Unknown", "count": 1}]
    grid.vm.setQuery("dex")
    grid.vm.clearQuery()
    grid.vm.toggleAdult()
    assert [(c["value"], c["count"]) for c in grid.vm.languageChoices] == [
        ("all", 8), ("en", 5), ("ja", 1), ("es", 1), ("unknown", 1)]


def test_one_language_at_a_time(grid):
    assert grid.vm.languageLabel == "All"
    grid.vm.setLanguage("es")
    assert (grid.vm.language, grid.vm.languageLabel) == ("es", "Spanish")
    assert _domains(grid.vm) == ["lectormanga.es"]
    grid.vm.setLanguage("unknown")
    assert grid.vm.languageLabel == "Unknown"
    assert _domains(grid.vm) == ["nolang.net"]
    grid.vm.setLanguage("xx")
    assert grid.vm.language == "unknown"
    grid.vm.setLanguage("all")
    assert _domains(grid.vm) == SHOWN


# 9
def test_show_adult_appends_them_and_marks_them(grid):
    assert grid.vm.adultLink == "Show adult sources"
    grid.vm.toggleAdult()
    assert grid.vm.showAdult is True
    assert _domains(grid.vm) == SHOWN + ["adult.one", "adult.two"]
    one = _tile(grid.vm, "adult.one")
    assert (one["adult"], one["on"], one["subText"]) == (True, False, "English · 18+")
    assert grid.vm.adultLink == "Hide adult sources"
    grid.vm.toggleAdult()
    assert _domains(grid.vm) == SHOWN


def test_the_hidden_count_follows_the_filter(grid):
    assert grid.vm.adultCount == 2
    grid.vm.setQuery("adult.t")
    grid.vm._apply()
    assert grid.vm.adultCount == 1
    grid.vm.clearQuery()
    grid.vm.setLanguage("es")
    assert grid.vm.adultCount == 0


def test_a_language_only_adult_sources_have_goes_with_them(grid):
    grid.vm.toggleAdult()
    grid.vm.setLanguage("ja")
    assert _domains(grid.vm) == ["adult.two"]
    grid.vm.toggleAdult()
    assert grid.vm.language == "all"
    assert _domains(grid.vm) == SHOWN


# 10
def test_shown_text(grid, made):
    assert grid.vm.shownText == f"Showing 6 of 6 sources. {NOTE}"
    grid.vm.setQuery("manga")
    grid.vm._apply()
    assert grid.vm.shownText == f"Showing 2 of 6 sources. {NOTE}"
    grid.vm.clearQuery()
    grid.vm.toggleAdult()
    assert grid.vm.shownText == f"Showing 8 of 8 sources. {NOTE}"
    # A catalogue without adult sources has one sentence and no link.
    assert made.vm.shownText == "Showing 3 of 3 sources."
    assert made.vm.adultLink == ""


# 11
def test_switch_off_disables_every_domain_of_the_scraper(grid):
    grid.vm.setOn("mangadex.org", False)
    assert _disabled(grid) == ["adult.one", "adult.two", "mangadex.com", "mangadex.org",
                               "weebcentral.com"]
    assert _tile(grid.vm, "mangadex.org")["on"] is False
    assert grid.toasts == []


def test_switch_on_enables_them_all(grid):
    grid.controller.config.values["sources.disabled"] = ["mangadex.com", "mangadex.org"]
    grid.vm.reload()
    assert _tile(grid.vm, "mangadex.org")["on"] is False
    grid.vm.setOn("mangadex.org", True)
    assert _disabled(grid) == []
    assert _tile(grid.vm, "mangadex.org")["on"] is True
    assert grid.vm.countLine == "8 scrapers / 9 domains · 10 included in search"


# 12
def test_a_switch_changes_what_search_sweeps(grid, monkeypatch):
    import memanga.scrapers as scrapers
    import memanga.scrapers.registry as registry
    import memanga.search as search

    class Dex:
        pass

    class Weeb:
        pass

    monkeypatch.setattr(scrapers, "SCRAPERS", {"mangadex.org": Dex, "mangadex.com": Dex,
                                               "weebcentral.com": Weeb})
    monkeypatch.setattr(registry, "TEMPLATE_SCRAPERS", {})
    monkeypatch.setattr(search, "BROKEN_SEARCH_SOURCES", set())
    config = grid.controller.config
    assert search.compute_search_sources(config) == ["mangadex.com"]
    grid.vm.setOn("mangadex.org", False)
    assert search.compute_search_sources(config) == []
    grid.vm.setOn("weebcentral.com", True)
    assert search.compute_search_sources(config) == ["weebcentral.com"]


# 13
def test_a_failed_save_puts_the_switch_back_and_says_so(grid):
    grid.controller.config.fail = True
    grid.vm.setOn("mangadex.org", False)
    assert grid.toasts == [("Could not save: disk full", "error")]
    assert "mangadex.org" not in _disabled(grid)
    assert _tile(grid.vm, "mangadex.org")["on"] is True


# 14
def test_unsearchable_sources_cannot_be_switched(grid):
    tile = _tile(grid.vm, "template.site")
    assert (tile["canToggle"], tile["subText"]) == (False, "English · Add by link only")
    before = list(_disabled(grid))
    grid.vm.setOn("template.site", False)
    assert _disabled(grid) == before
    assert grid.toasts == []


# 15
def test_a_switch_updates_one_row_without_a_reset(grid):
    model = grid.vm.supported
    changed, resets = [], []
    model.dataChanged.connect(lambda first, last, roles: changed.append((first.row(),
                                                                         last.row())))
    model.modelReset.connect(lambda: resets.append(True))
    grid.vm.setOn("comick.io", False)
    assert changed == [(5, 5)]
    assert resets == []


# 16
def test_the_tile_and_the_active_row_agree(grid):
    def active_excluded():
        rows = [grid.vm.active.get(i) for i in range(grid.vm.active.count)]
        return next(r["excluded"] for r in rows if r["domain"] == "mangadex.com")

    grid.vm.setExcluded("mangadex.com", True)
    assert _tile(grid.vm, "mangadex.org")["on"] is False
    assert active_excluded() is True
    assert grid.toasts == [("mangadex.com is excluded from search", "info")]
    grid.vm.setOn("mangadex.org", True)
    assert active_excluded() is False


# 17
def test_empty_texts(grid):
    from memanga.gui.quick.viewmodels import sources_grid

    assert grid.vm.supportedEmptyText == ""
    grid.vm.setQuery("zzz")
    grid.vm._apply()
    assert grid.vm.supportedEmptyText == 'No source matches "zzz".'
    entries = grid.vm._entries
    assert sources_grid.grid_values(entries, [], "", "ja", False)["supportedEmptyText"] \
        == "No sources in this language."


# 18
def test_clear_query_applies_at_once(grid):
    grid.vm.setQuery("dex")
    grid.vm._apply()
    assert _domains(grid.vm) == ["mangadex.org"]
    grid.vm.setQuery("dexx")
    grid.vm.clearQuery()
    assert grid.vm._filter_timer.isActive() is False
    assert grid.vm.query == ""
    assert _domains(grid.vm) == SHOWN


# 19
def test_the_catalogue_is_read_once(grid):
    grid.vm.reload()
    grid.vm.setOn("comick.io", False)
    grid.vm.toggleAdult()
    _leave(grid)
    _enter(grid)
    assert grid.reads == [1]


# 20
def test_an_equal_filter_result_does_not_reset_the_model(grid):
    model = grid.vm.supported
    grid.vm.setQuery("manga")
    grid.vm._apply()
    resets = []
    model.modelReset.connect(lambda: resets.append(True))
    grid.vm.setQuery("MANGA")
    grid.vm._apply()
    assert resets == []


def test_the_summary_switches_use_the_page_switch(grid):
    assert grid.vm.set_on("comick.io", False) is True
    assert grid.vm.set_on("template.site", True) is None
    assert grid.vm.set_on("unknown.net", True) is None
    grid.controller.config.fail = True
    assert grid.vm.set_on("comick.io", True) is False
