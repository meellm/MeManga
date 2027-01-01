"""The shelf's view model: chips, the delayed text filter, the coalesced
refresh on library events, and refreshing only while its page is shown."""

from __future__ import annotations

import logging

import pytest
from quick_fakes import count_new

from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.models.base import FIRST_ROLE
from memanga.gui.quick.models.library import LibraryModel
from memanga.gui.quick.viewmodels.library import (FILTER_MS, REFRESH_MS, LibraryViewModel,
                                                  chip_maps)

from .test_library_home import _read

LIBRARY = [
    {"title": "Delta", "status": "reading"},
    {"title": "alpha", "status": "plan"},
    {"title": "Charlie", "status": "paused"},
    {"title": "Bravo", "status": "reading"},
    {"title": "Echo", "status": "dropped"},
]
EVENTS = ("check_complete", "check_complete_silent", "download_complete", "chapter_read",
          "chapter_removed", "library_updated", "reading_progress")
BADGE = FIRST_ROLE + LibraryModel.ROLES.index("badge")
A11Y = FIRST_ROLE + LibraryModel.ROLES.index("a11yName")


class Recorder:
    def __init__(self):
        self.changed = 0
        self.data = []
        self.resets = 0

    def on_changed(self):
        self.changed += 1

    def on_data(self, first, last, roles):
        self.data.append((first.row(), last.row(), sorted(roles)))

    def on_reset(self):
        self.resets += 1


@pytest.fixture
def nav(qapp):
    made = Nav()
    yield made
    made.deleteLater()


@pytest.fixture
def make_vm(controller, nav):
    made = []

    def make(library=LIBRARY):
        controller.config.set("manga", [dict(m) for m in library])
        vm = LibraryViewModel(controller, nav)
        made.append(vm)
        return vm

    yield make
    for vm in made:
        vm.close()


def _record(vm):
    seen = Recorder()
    vm.changed.connect(seen.on_changed)
    vm.model.dataChanged.connect(seen.on_data)
    vm.model.modelReset.connect(seen.on_reset)
    return seen


def _titles(vm):
    model = vm.model
    return [model.get(i)["title"] for i in range(model.rowCount())]


def _chips(vm):
    return [(c["key"], c["label"], c["count"], c["selected"]) for c in vm.property("chips")]


class TimerSpy:
    """Stands in for a view model's timer: counts start() calls and passes
    everything to the real timer."""

    def __init__(self, timer):
        self.timer = timer
        self.starts = 0

    def start(self, *args):
        self.starts += 1
        self.timer.start(*args)

    def __getattr__(self, name):
        return getattr(self.timer, name)


def _spy_starts(vm, attribute):
    spy = TimerSpy(getattr(vm, attribute))
    setattr(vm, attribute, spy)
    return spy


def _handler(vm, controller, event):
    """The view model's handler of ``event``, checked to be on the bus."""
    handlers = [h for e, h in vm._subscriptions if e == event]
    assert len(handlers) == 1
    assert any(h is handlers[0] for h in controller.events._subscribers[event])
    return handlers[0]


# 1
def test_first_refresh_fills_the_model_by_title_and_counts_the_chips(make_vm):
    vm = make_vm()
    assert _titles(vm) == ["alpha", "Bravo", "Charlie", "Delta", "Echo"]
    assert _chips(vm) == [("all", "All", "5", True), ("reading", "Reading", "2", False),
                          ("plan", "Plan to read", "1", False),
                          ("on-hold", "On hold", "1", False),
                          ("completed", "Completed", "0", False),
                          ("dropped", "Dropped", "1", False)]
    assert vm.property("chips")[1]["a11yName"] == "Reading, 2 series"
    assert (vm.property("total"), vm.property("empty"), vm.property("noMatches")) == (
        5, False, False)
    assert vm.property("statusFilter") == "all"


def test_stored_sort_key_applies(make_vm, controller):
    controller.config.set("gui.sort_by", "status")
    vm = make_vm()
    # Status order; within a status the config order (a stable sort).
    assert _titles(vm) == ["Delta", "Bravo", "alpha", "Charlie", "Echo"]


def test_chip_maps_without_counts():
    assert [c["count"] for c in chip_maps({}, "plan")] == ["0"] * 6
    assert [c["selected"] for c in chip_maps({}, "plan")] == [
        False, False, True, False, False, False]


# 2
def test_status_filter_applies_at_once(make_vm):
    vm = make_vm()
    seen = _record(vm)
    vm.setStatusFilter("reading")
    assert _titles(vm) == ["Bravo", "Delta"]
    assert vm.property("statusFilter") == "reading"
    assert [c["selected"] for c in vm.property("chips")] == [
        False, True, False, False, False, False]
    assert seen.changed == 1


def test_on_hold_filter_includes_the_older_spelling(make_vm):
    vm = make_vm()
    vm.setStatusFilter("on-hold")
    assert _titles(vm) == ["Charlie"]


def test_unknown_status_filter_selects_all(make_vm):
    vm = make_vm()
    vm.setStatusFilter("reading")
    vm.setStatusFilter("someday")
    assert vm.property("statusFilter") == "all"
    assert len(_titles(vm)) == 5


# 3
def test_query_waits_for_the_filter_timer(make_vm):
    vm = make_vm()
    seen = _record(vm)
    vm.setQuery("a")
    vm.setQuery("al")
    assert vm.property("query") == "al"
    assert seen.changed == 2
    assert len(_titles(vm)) == 5
    timer = vm._filter_timer
    assert timer.isActive() and timer.isSingleShot()
    assert timer.interval() == FILTER_MS == 250

    vm._on_filter_timeout()

    assert _titles(vm) == ["alpha"]


def test_typing_again_restarts_the_filter_timer(make_vm):
    vm = make_vm()
    spy = _spy_starts(vm, "_filter_timer")
    vm.setQuery("a")
    vm.setQuery("ab")
    # QTimer.start() on a running timer starts it over.
    assert spy.starts == 2
    assert spy.timer.isActive()
    vm.setQuery("ab")  # no change: nothing restarts
    assert spy.starts == 2


def test_query_is_trimmed_when_filtering(make_vm):
    vm = make_vm()
    vm.setQuery("  CHAR ")
    vm._on_filter_timeout()
    assert vm.property("query") == "  CHAR "
    assert _titles(vm) == ["Charlie"]


# 4
def test_an_empty_library_is_empty_not_no_matches(make_vm):
    vm = make_vm([])
    assert (vm.property("total"), vm.property("empty"), vm.property("noMatches")) == (
        0, True, False)
    vm.setQuery("x")
    vm._on_filter_timeout()
    assert (vm.property("empty"), vm.property("noMatches")) == (True, False)


def test_no_matches_then_clear_filters(make_vm):
    vm = make_vm()
    vm.setStatusFilter("completed")
    assert (vm.property("empty"), vm.property("noMatches")) == (False, True)
    vm.setStatusFilter("all")
    vm.setQuery("zzz")
    vm._on_filter_timeout()
    assert vm.property("noMatches") is True
    vm.setStatusFilter("dropped")
    vm.setQuery("zzzz")
    assert vm._filter_timer.isActive()

    vm.clearFilters()

    assert not vm._filter_timer.isActive()
    assert (vm.property("statusFilter"), vm.property("query")) == ("all", "")
    assert (vm.property("empty"), vm.property("noMatches")) == (False, False)
    assert len(_titles(vm)) == 5


# 5
@pytest.mark.parametrize("event", EVENTS)
def test_each_event_schedules_one_refresh(make_vm, controller, event):
    vm = make_vm()
    handler = _handler(vm, controller, event)
    controller.config.set("manga", LIBRARY + [{"title": "Foxtrot"}])

    handler({})

    timer = vm._refresh_timer
    assert timer.isActive() and timer.isSingleShot()
    assert timer.interval() == REFRESH_MS == 300
    assert len(_titles(vm)) == 5
    spy = _spy_starts(vm, "_refresh_timer")
    handler({})
    # Not restarted by the second event of a burst.
    assert spy.starts == 0
    assert timer.isActive()

    vm._on_refresh_timeout()

    assert not timer.isActive()
    assert "Foxtrot" in _titles(vm)


def test_a_correlated_check_schedules_nothing(make_vm, controller):
    vm = make_vm()
    _handler(vm, controller, "check_complete")({"request_id": 7, "results": []})
    assert not vm._refresh_timer.isActive()
    assert not vm._stale


def test_events_from_the_bus_reach_the_view_model(make_vm, controller):
    vm = make_vm()
    controller.events.publish("library_updated", {})
    controller.events.poll()
    assert vm._refresh_timer.isActive()


# 6
def test_another_page_only_marks_it_stale(make_vm, controller, nav):
    vm = make_vm()
    nav.go("search")
    controller.config.set("manga", LIBRARY + [{"title": "Foxtrot"}])
    _handler(vm, controller, "library_updated")({})
    assert not vm._refresh_timer.isActive()
    assert vm._stale
    assert len(_titles(vm)) == 5

    nav.go("library")

    assert not vm._stale
    assert "Foxtrot" in _titles(vm)


def test_a_chapter_opened_in_the_reader_is_named_on_return(make_vm, controller, nav):
    # The reader writes the progress and tells the Library, which is not
    # shown then: it refreshes when the user comes back.
    state = controller.state
    _read(state, "Bravo", "4", "2026-01-02T10:00:00")
    vm = make_vm()
    assert (vm.property("hero")["key"], vm.property("hero")["chapter"]) == ("Bravo", "4")
    nav.go("search")
    state.set_reading_progress("Delta", "7")
    controller.events.publish("reading_progress", {"title": "Delta", "chapter": "7"})
    controller.events.poll()
    assert vm._stale
    assert not vm._refresh_timer.isActive()
    assert vm.property("hero")["key"] == "Bravo"

    nav.go("library")

    assert not vm._stale
    assert (vm.property("hero")["key"], vm.property("hero")["chapter"]) == ("Delta", "7")
    row = vm.model.get(_titles(vm).index("Delta"))
    assert row["continueChapter"] == "7"


def test_leaving_with_a_refresh_pending_makes_it_stale(make_vm, controller, nav):
    vm = make_vm()
    _handler(vm, controller, "chapter_read")({})
    assert vm._refresh_timer.isActive()
    nav.go("downloads")
    assert not vm._refresh_timer.isActive()
    assert vm._stale


def test_built_on_another_page_refreshes_when_shown(controller, nav):
    nav.go("settings")
    controller.config.set("manga", LIBRARY)
    vm = LibraryViewModel(controller, nav)
    try:
        assert vm.model.rowCount() == 0
        nav.go("library")
        assert vm.model.rowCount() == 5
    finally:
        vm.close()


def test_coming_back_without_changes_does_not_refresh(make_vm, nav, monkeypatch):
    vm = make_vm()
    calls = []
    monkeypatch.setattr(vm, "refresh", lambda: calls.append(1))
    nav.go("search")
    nav.go("library")
    assert calls == []


# 7
def test_a_count_change_updates_one_row_in_place(make_vm, controller):
    count_new(controller.state, "Charlie", 4)
    controller.state.set_new_chapters("Charlie", 0)
    vm = make_vm()
    seen = _record(vm)
    controller.state.set_new_chapters("Charlie", 4)

    vm.refresh()

    assert seen.data == [(2, 2, sorted([BADGE, A11Y]))]
    assert seen.resets == 0
    assert vm.model.get(2)["badge"] == "New"
    # Chips, totals and flags did not change; the new-chapters card did.
    assert seen.changed == 1
    assert vm.property("newTotal") == 4


def test_a_status_change_out_of_the_filter_resets(make_vm, controller):
    vm = make_vm()
    vm.setStatusFilter("reading")
    seen = _record(vm)
    library = [dict(m) for m in LIBRARY]
    library[0]["status"] = "completed"
    controller.config.set("manga", library)

    vm.refresh()

    assert seen.resets == 1
    assert _titles(vm) == ["Bravo"]
    assert vm.property("chips")[4]["count"] == "1"
    assert seen.changed == 1


# 8
def test_open_goes_to_the_detail_page(make_vm, nav):
    vm = make_vm()
    vm.open("Bravo")
    assert (nav.page, nav.mangaKey) == ("detail", "Bravo")


def test_open_without_a_key_stays(make_vm, nav):
    vm = make_vm()
    vm.open("")
    assert nav.page == "library"


# 9
def test_a_refresh_that_changes_nothing_is_silent(make_vm):
    vm = make_vm()
    seen = _record(vm)
    vm.refresh()
    vm.setStatusFilter("all")
    assert (seen.changed, seen.data, seen.resets) == (0, [], 0)


# 10
def test_without_a_controller(qapp):
    vm = LibraryViewModel()
    try:
        assert vm.model.rowCount() == 0
        assert vm.property("total") == 0
        assert vm.property("empty") is True
        assert [c["count"] for c in vm.property("chips")] == ["0"] * 6
        vm.setStatusFilter("plan")
        assert vm.property("statusFilter") == "plan"
        vm.setQuery("x")
        vm._on_filter_timeout()
        vm.clearFilters()
        vm.open("x")
    finally:
        vm.close()


def test_close_stops_following_the_bus_and_the_page(make_vm, controller, nav):
    vm = make_vm()
    handlers = [h for _e, h in vm._subscriptions]
    _handler(vm, controller, "library_updated")({})

    vm.close()

    assert not vm._refresh_timer.isActive()
    for subscribers in controller.events._subscribers.values():
        assert not any(h is mine for h in subscribers for mine in handlers)
    controller.config.set("manga", [])
    nav.go("search")
    nav.go("library")
    assert len(_titles(vm)) == 5


def test_timer_slots_log_failures(make_vm, monkeypatch, caplog):
    vm = make_vm()

    def fail():
        raise RuntimeError("boom")

    monkeypatch.setattr(vm, "refresh", fail)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm._on_refresh_timeout()
        vm._on_filter_timeout()
    assert [r.getMessage() for r in caplog.records if r.name == "memanga.gui.quick"] == [
        "Library refresh failed", "Library filter refresh failed"]


# ── Sort, view, the card menu's actions ────────────────────────

def test_sort_choices_in_order(make_vm):
    vm = make_vm()
    assert vm.property("sortChoices") == [
        {"key": "title", "label": "Title A–Z"},
        {"key": "last_updated", "label": "Last updated"},
        {"key": "recently_added", "label": "Recently added"},
        {"key": "chapter_count", "label": "Chapter count"},
        {"key": "status", "label": "Status"},
    ]


def test_set_sort_stores_saves_and_sorts(make_vm, controller, monkeypatch):
    vm = make_vm()
    saves = []
    monkeypatch.setattr(controller.config, "save", lambda: saves.append(1))
    seen = _record(vm)
    vm.setSort("status")
    assert controller.config.get("gui.sort_by") == "status"
    assert saves == [1]
    assert (vm.property("sortBy"), vm.property("sortLabel")) == ("status", "Status")
    assert _titles(vm) == ["Delta", "Bravo", "alpha", "Charlie", "Echo"]
    assert seen.resets == 1
    assert seen.changed == 1


def test_an_unknown_sort_changes_nothing(make_vm, controller, monkeypatch):
    vm = make_vm()
    saves = []
    monkeypatch.setattr(controller.config, "save", lambda: saves.append(1))
    seen = _record(vm)
    vm.setSort("last_read")
    assert saves == []
    assert controller.config.get("gui.sort_by", "title") == "title"
    assert (seen.changed, seen.resets) == (0, 0)


@pytest.mark.parametrize("stored, expected", [(None, "title"), ("chapter_count", "chapter_count"),
                                              ("bogus", "title")])
def test_initial_sort_from_the_config(make_vm, controller, stored, expected):
    if stored is not None:
        controller.config._data.setdefault("gui", {})["sort_by"] = stored
    vm = make_vm()
    assert vm.property("sortBy") == expected


@pytest.mark.parametrize("stored, expected", [(None, "grid"), ("list", "list"),
                                              ("cards", "grid")])
def test_initial_view_mode_from_the_config(make_vm, controller, stored, expected):
    if stored is not None:
        controller.config._data.setdefault("gui", {})["view_mode"] = stored
    vm = make_vm()
    assert vm.property("viewMode") == expected


def test_set_view_mode_stores_and_leaves_the_model(make_vm, controller, monkeypatch):
    vm = make_vm()
    saves = []
    monkeypatch.setattr(controller.config, "save", lambda: saves.append(1))
    seen = _record(vm)
    vm.setViewMode("list")
    assert controller.config.get("gui.view_mode") == "list"
    assert saves == [1]
    assert vm.property("viewMode") == "list"
    assert seen.changed == 1
    assert (seen.resets, seen.data) == (0, [])
    vm.setViewMode("table")
    assert vm.property("viewMode") == "list"
    assert saves == [1]


def test_continue_reading(make_vm, controller, nav):
    state = controller.state
    state.set_reading_progress("Bravo", "4")
    vm = make_vm()
    vm.continueReading("Bravo")
    assert (nav.page, nav.mangaKey) == ("detail", "Bravo")
    state.add_downloaded_chapter("Bravo", "4")
    vm.continueReading("Bravo")
    assert (nav.page, nav.mangaKey, nav.chapter) == ("reader", "Bravo", "4")


@pytest.mark.parametrize("slot, options", [
    ("checkSeries", {"force": True}),
    ("downloadAll", {"force": True, "queue_all": True, "from_chapter": 0.0}),
])
def test_menu_requests(make_vm, controller, nav, slot, options):
    vm = make_vm()
    getattr(vm, slot)("Charlie")
    (manga, state, config, kwargs), = controller.worker.checks
    assert [m["title"] for m in manga] == ["Charlie"]
    assert (state, config) == (controller.state, controller.config)
    assert kwargs == options
    assert nav.page == "downloads"


@pytest.mark.parametrize("slot", ["checkSeries", "downloadAll"])
def test_menu_requests_offline(make_vm, controller, nav, slot):
    vm = make_vm()
    controller.network.is_online = False
    getattr(vm, slot)("Charlie")
    assert controller.worker.checks == []
    assert controller.toasts.shown == [("You're offline. Connect to download new chapters.",
                                        "warning")]
    assert nav.page == "library"


def test_set_status(make_vm, controller, monkeypatch):
    vm = make_vm()
    saves = []
    monkeypatch.setattr(controller.config, "save", lambda: saves.append(1))
    published = []
    monkeypatch.setattr(controller.events, "publish",
                        lambda event, data=None: published.append((event, data)))
    vm.setStatus("alpha", "completed")
    assert saves == [1]
    assert published == [("library_updated", {"title": "alpha", "action": "status"})]
    entry = next(m for m in controller.config.get("manga") if m["title"] == "alpha")
    assert entry["status"] == "completed"
    assert vm.model.get(0)["statusLabel"] == "Completed"
    assert _chips(vm)[2] == ("plan", "Plan to read", "0", False)
    assert _chips(vm)[4] == ("completed", "Completed", "1", False)


def test_an_unknown_status_is_ignored(make_vm, controller, monkeypatch):
    vm = make_vm()
    saves = []
    monkeypatch.setattr(controller.config, "save", lambda: saves.append(1))
    vm.setStatus("alpha", "finished")
    vm.setStatus("nobody", "completed")
    assert saves == []
    entry = next(m for m in controller.config.get("manga") if m["title"] == "alpha")
    assert entry["status"] == "plan"
