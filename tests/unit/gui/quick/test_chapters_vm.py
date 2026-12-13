"""The series page's chapter list view model: the rows shown, the
collapsed view and the sort, row-precise download updates, refreshes on
events about the shown series only, opening a chapter and cleaning up."""

from __future__ import annotations

import logging

import pytest

from memanga.gui import tracker_texts
from memanga.gui.quick.viewmodels.chapters import (NO_CHAPTERS, REFRESH_MS,
                                                   ChaptersViewModel)
from memanga.gui.quick.viewmodels.detail import DetailViewModel

from .conftest import FakeNav
from .test_detail_vm import TimerSpy

TITLE = "Berserk"
LIBRARY = [{"title": TITLE}, {"title": "Claymore"}]


class Changes:
    """The model's dataChanged ranges and resets."""

    def __init__(self, model):
        self.ranges = []
        self.resets = 0
        model.dataChanged.connect(self.on_data_changed)
        model.modelReset.connect(self.on_reset)

    def on_data_changed(self, first, last, _roles):
        self.ranges.append((first.row(), last.row()))

    def on_reset(self):
        self.resets += 1


@pytest.fixture
def nav():
    made = FakeNav()
    made.page = "detail"
    return made


@pytest.fixture
def make_vm(controller, nav):
    made = []

    def make(count=40, title=TITLE, library=LIBRARY):
        controller.config.set("manga", [dict(m) for m in library])
        if count:
            controller.state.set_available_chapters(
                title, [{"number": str(n)} for n in range(1, count + 1)])
        vm = ChaptersViewModel(controller, nav)
        made.append(vm)
        vm.set_series(title)
        return vm

    yield make
    for vm in made:
        vm.close()


def _keys(vm):
    return [row[0] for row in vm._model.rows()]


def _handler(vm, event):
    handlers = [h for e, h in vm._subscriptions if e == event]
    assert len(handlers) == 1
    return handlers[0]


def _count_changes(vm):
    seen = []
    vm.changed.connect(lambda: seen.append(1))
    return seen


def _count_reads(vm):
    reads = []
    original = vm._read_context

    def read(*args):
        reads.append(1)
        return original(*args)

    vm._read_context = read
    return reads


# 10
def test_a_long_series_shows_the_latest_twelve(make_vm):
    vm = make_vm(40)
    assert vm.property("count") == 12
    assert vm.property("total") == 40
    assert _keys(vm) == [str(n) for n in range(40, 28, -1)]
    assert vm.property("hasMore") is True
    assert vm.property("collapsed") is True
    assert vm.property("listNote") == "Showing the latest 12 ·"
    assert vm.property("listLink") == "Show all 40"
    assert vm.property("unreadText") == "40 unread"
    assert vm.property("sortLabel") == "Newest first"

    vm.toggleAll()
    assert vm.property("count") == 40
    assert vm.property("hasMore") is True
    assert vm.property("listNote") == "Showing all 40 ·"
    assert vm.property("listLink") == "Show fewer"

    vm.toggleAll()
    assert vm.property("count") == 12


def test_the_list_note_is_empty_while_the_footer_is_not_drawn(make_vm):
    vm = make_vm(40)
    vm.setFilter("unread")
    assert vm.property("hasMore") is False
    assert vm.property("listNote") == ""
    vm.setFilter("all")
    assert vm.property("listNote") == "Showing the latest 12 ·"


def test_a_series_of_twelve_has_no_footer(make_vm):
    vm = make_vm(12)
    assert vm.property("count") == 12
    assert vm.property("hasMore") is False
    assert vm.property("listNote") == ""
    vm.toggleAll()  # nothing to show or hide
    assert vm.property("collapsed") is True


# 11
def test_oldest_first_shows_every_row(make_vm):
    vm = make_vm(40)
    vm.setSort("oldest")
    assert vm.property("count") == 40
    assert _keys(vm)[0] == "1"
    assert vm.property("hasMore") is False
    assert vm.property("sortLabel") == "Oldest first"
    vm.setSort("newest")
    assert vm.property("count") == 12  # still collapsed

    vm.toggleAll()
    vm.setSort("oldest")
    vm.setSort("newest")
    assert vm.property("count") == 40
    assert vm.property("listLink") == "Show fewer"
    vm.setSort("sideways")
    assert vm.property("sort") == "newest"


def test_sort_and_show_all_read_nothing_again(make_vm):
    vm = make_vm(40)
    reads = _count_reads(vm)
    vm.setSort("oldest")
    vm.setSort("newest")
    vm.toggleAll()
    assert reads == []


def test_a_new_series_starts_collapsed_and_newest_first(make_vm, controller):
    vm = make_vm(40)
    vm.toggleAll()
    vm.setSort("oldest")
    controller.state.set_available_chapters(
        "Claymore", [{"number": str(n)} for n in range(1, 31)])
    vm.set_series("Claymore")
    assert (vm.property("sort"), vm.property("collapsed")) == ("newest", True)
    assert vm.property("count") == 12


# 12
@pytest.mark.parametrize("event, payload", [
    ("download_complete", {"task_id": "Claymore:3", "title": "Claymore", "chapter": "3"}),
    ("download_error", {"task_id": "Claymore:3", "title": "Claymore", "chapter": "3"}),
    ("download_cancelled", {"task_id": "Claymore:3"}),
    ("download_progress", {"task_id": "Claymore:3", "current": 1, "total": 2}),
    ("download_queued", {"task_id": "Claymore:3", "title": "Claymore", "chapter": "3"}),
    ("download_started", {"task_id": "Claymore:3", "title": "Claymore", "chapter": "3"}),
    ("chapter_removed", {"title": "Claymore", "chapter": "3"}),
    ("chapter_read", {"title": "Claymore", "chapter": "3"}),
    ("check_complete", {"results": [{"manga": {"title": "Claymore"}}]}),
])
def test_events_of_another_series_do_nothing(make_vm, event, payload):
    vm = make_vm(40)
    reads = _count_reads(vm)
    seen = _count_changes(vm)
    changes = Changes(vm._model)
    _handler(vm, event)(payload)
    assert reads == []
    assert seen == []
    assert (changes.ranges, changes.resets) == ([], 0)
    assert not vm._refresh_timer.isActive()
    assert vm._live == {}


def test_events_while_another_page_is_shown_do_nothing(make_vm, nav):
    vm = make_vm(40)
    nav.page = "library"
    reads = _count_reads(vm)
    _handler(vm, "download_complete")({"task_id": f"{TITLE}:40", "title": TITLE})
    _handler(vm, "chapter_read")({"title": TITLE, "chapter": "40"})
    _handler(vm, "download_progress")({"task_id": f"{TITLE}:40", "current": 1, "total": 2})
    assert reads == []
    assert not vm._refresh_timer.isActive()
    assert vm._live == {}


# 13
def test_progress_changes_one_row_once_per_percentage(make_vm):
    vm = make_vm(40)
    model = vm._model
    changes = Changes(model)
    progress = _handler(vm, "download_progress")
    progress({"task_id": f"{TITLE}:39", "current": 1, "total": 4})
    assert changes.ranges == [(1, 1)]
    assert model.byKey("39")["busyText"] == "25%"
    assert model.byKey("39")["subLine"] == "Downloading · 25%"
    progress({"task_id": f"{TITLE}:39", "current": 1, "total": 4})
    assert changes.ranges == [(1, 1)]
    progress({"task_id": f"{TITLE}:39", "current": 2, "total": 4})
    assert changes.ranges == [(1, 1), (1, 1)]
    # A row that is not shown (collapsed away) emits nothing.
    progress({"task_id": f"{TITLE}:3", "current": 1, "total": 4})
    assert changes.ranges == [(1, 1), (1, 1)]
    assert changes.resets == 0


def test_queued_and_started_change_their_row(make_vm):
    vm = make_vm(40)
    model = vm._model
    _handler(vm, "download_queued")({"task_id": f"{TITLE}:40", "title": TITLE,
                                     "chapter": "40"})
    assert (model.byKey("40")["kind"], model.byKey("40")["busyText"]) == ("queued", "Queued")
    _handler(vm, "download_started")({"task_id": f"{TITLE}:40", "title": TITLE,
                                      "chapter": "40"})
    assert (model.byKey("40")["kind"], model.byKey("40")["busyText"]) == ("downloading", "…")


# 14
def test_a_finished_download_changes_only_its_row(make_vm, controller):
    vm = make_vm(40)
    model = vm._model
    _handler(vm, "download_started")({"task_id": f"{TITLE}:39", "title": TITLE,
                                      "chapter": "39"})
    changes = Changes(model)
    controller.state.add_downloaded_chapter(TITLE, "39")
    _handler(vm, "download_complete")({"task_id": f"{TITLE}:39", "title": TITLE,
                                       "chapter": "39"})
    assert changes.ranges == [(1, 1)]
    assert changes.resets == 0
    assert model.byKey("39")["kind"] == "unread"
    assert model.byKey("39")["canOpen"] is True
    assert vm._live == {}


def test_a_cancelled_download_drops_its_live_state(make_vm):
    vm = make_vm(40)
    model = vm._model
    _handler(vm, "download_queued")({"task_id": f"{TITLE}:40", "title": TITLE,
                                     "chapter": "40"})
    _handler(vm, "download_cancelled")({"task_id": f"{TITLE}:40"})
    assert model.byKey("40")["kind"] == "remote"
    assert vm._live == {}


# 15
def test_changes_of_this_series_refresh_once_through_the_timer(make_vm):
    vm = make_vm(40)
    spy = TimerSpy(vm._refresh_timer)
    vm._refresh_timer = spy
    removed = _handler(vm, "chapter_removed")
    removed({"title": TITLE, "chapter": "3"})
    removed({"title": TITLE, "chapter": "4"})
    assert spy.starts == 1
    assert spy.interval() == REFRESH_MS
    _handler(vm, "check_complete")({"results": []})  # none listed
    _handler(vm, "check_complete_silent")({})
    assert spy.starts == 1


def test_a_failing_refresh_is_logged(make_vm, monkeypatch, caplog):
    vm = make_vm(40)

    def fail():
        raise RuntimeError("state gone")

    monkeypatch.setattr(vm, "refresh", fail)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm._on_refresh_timeout()
    assert "Chapter list refresh failed" in caplog.text


# 16
def test_open_only_a_chapter_on_disk(make_vm, controller, nav):
    controller.state.add_downloaded_chapter(TITLE, "40")
    vm = make_vm(40)
    vm.open("40")
    vm.open("39")
    assert nav.calls == [("openReader", TITLE, "40")]


def _online(controller, nav, seam, count=3):
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    controller.state.set_available_chapters(
        TITLE, [{"number": str(n), "url": f"https://source.test/{n}"}
                for n in range(1, count + 1)])
    vm = ChaptersViewModel(controller, nav, read_online=seam)
    vm.set_series(TITLE)
    return vm


def test_a_chapter_that_reads_online_opens(controller, nav):
    from memanga.gui.quick.seams.read_online import FakeReadOnline

    seam = FakeReadOnline()
    vm = _online(controller, nav, seam)
    try:
        row = vm.model.byKey("3")
        assert (row["subLine"], row["canOpen"], row["action"]) == (
            "New · reads online", True, "download")
        vm.open("3")
        vm.activate("2")  # Enter opens it; its Download stays a button
        assert nav.calls == [("openReader", TITLE, "3"), ("openReader", TITLE, "2")]
    finally:
        vm.close()


def test_without_online_reading_a_chapter_is_downloaded_not_opened(controller, nav,
                                                                  monkeypatch):
    from memanga.gui.quick.seams.read_online import FakeReadOnline

    seam = FakeReadOnline(on=False)
    vm = _online(controller, nav, seam)
    asked = []
    monkeypatch.setattr(vm, "download", asked.append)
    try:
        assert vm.model.byKey("3")["subLine"] == "New · not downloaded"
        vm.open("3")
        vm.activate("3")
        assert nav.calls == []
        assert asked == ["3"]
    finally:
        vm.close()


@pytest.mark.parametrize("event", ["network_offline", "network_online",
                                   "read_online_changed"])
def test_the_rows_follow_the_network_and_the_setting(controller, nav, event):
    from memanga.gui.quick.seams.read_online import FakeReadOnline

    seam = FakeReadOnline()
    vm = _online(controller, nav, seam)
    try:
        controller.network.is_online = event != "network_offline"
        seam.on = event != "read_online_changed"
        _handler(vm, event)(None)
        assert vm._refresh_timer.isActive()
        vm._on_refresh_timeout()
        expected = "New · reads online" if event == "network_online" else "New · not downloaded"
        assert vm.model.byKey("1")["subLine"] == expected
    finally:
        vm.close()


# 17
def test_empty_texts(make_vm):
    vm = make_vm(0)
    assert vm.property("count") == 0
    assert vm.property("emptyText") == NO_CHAPTERS
    assert vm.property("unreadText") == ""
    assert vm.property("hasMore") is False

    vm = make_vm(0, title="Claymore",
                 library=[{"title": TITLE}, {"title": "Claymore", "sources": []}])
    assert vm.property("emptyText") == tracker_texts.NO_SOURCE_CHAPTERS


def test_rows_shown_leave_no_empty_text(make_vm):
    assert make_vm(3).property("emptyText") == ""


# 18
def test_close_unsubscribes_everything(make_vm, controller):
    vm = make_vm(40)
    handlers = [h for _e, h in vm._subscriptions]
    assert handlers
    vm.close()
    assert vm._subscriptions == []
    for subscribers in controller.events._subscribers.values():
        assert not any(h is mine for h in subscribers for mine in handlers)


def test_the_series_page_owns_and_closes_its_list(controller):
    nav = FakeNav()
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    controller.state.set_available_chapters(
        TITLE, [{"number": str(n)} for n in range(1, 41)])
    detail = DetailViewModel(controller, nav)
    try:
        chapters = detail._chapters
        assert isinstance(chapters, ChaptersViewModel)
        assert chapters.parent() is detail
        nav.open(TITLE)
        assert chapters.series == TITLE
        assert chapters.property("count") == 12

        # The entry disappears: the list is emptied.
        controller.config.set("manga", [dict(LIBRARY[1])])
        detail.refresh()
        assert chapters.series == ""
        assert chapters.property("count") == 0
        assert chapters.property("emptyText") == ""
    finally:
        detail.close()
    assert chapters._subscriptions == []
