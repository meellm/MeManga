"""The series page's view model: following the shown series, refreshing on
events about it only, returning to the library when it is gone, the
status and the read button."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick.viewmodels.detail import REFRESH_EVENTS, REFRESH_MS, DetailViewModel

from .conftest import FakeNav

LIBRARY = [
    {"title": "Berserk", "status": "reading", "author": "Kentaro Miura",
     "cover_url": "https://covers.test/berserk.jpg"},
    {"title": "Claymore", "status": "plan"},
]


class TimerSpy:
    """Counts start() calls and passes everything to the real timer."""

    def __init__(self, timer):
        self.timer = timer
        self.starts = 0

    def start(self, *args):
        self.starts += 1
        self.timer.start(*args)

    def __getattr__(self, name):
        return getattr(self.timer, name)


@pytest.fixture
def nav():
    return FakeNav()


@pytest.fixture
def make_vm(controller, nav):
    made = []

    def make(library=LIBRARY):
        controller.config.set("manga", [dict(m) for m in library])
        vm = DetailViewModel(controller, nav)
        made.append(vm)
        return vm

    yield make
    for vm in made:
        vm.close()


def _count_changes(vm):
    seen = []
    vm.changed.connect(lambda: seen.append(1))
    return seen


def _handler(vm, event):
    handlers = [h for e, h in vm._subscriptions if e == event]
    assert len(handlers) == 1
    return handlers[0]


def _spy(vm):
    spy = TimerSpy(vm._refresh_timer)
    vm._refresh_timer = spy
    return spy


# 9
def test_activation_reads_the_key_and_announces_once(make_vm, controller, nav):
    state = controller.state
    state.set_available_chapters("Berserk", [{"number": str(n)} for n in range(1, 87)])
    for n in range(1, 13):
        state.mark_chapter_read("Berserk", str(n))
    state.set_new_chapters("Berserk", 3)
    state.set_reading_progress("Berserk", "12.0")
    vm = make_vm()
    seen = _count_changes(vm)

    nav.open("Berserk")

    assert seen == [1]
    assert (vm.property("key"), vm.property("found"), vm.property("title")) == (
        "Berserk", True, "Berserk")
    assert vm.property("author") == "Kentaro Miura"
    assert vm.property("coverUrl") == "https://covers.test/berserk.jpg"
    assert vm.property("readLabel") == "Resume Ch. 12"
    assert vm.property("status") == "reading"
    assert [p["selected"] for p in vm.property("statusPills")] == [
        True, False, False, False, False]
    progress = vm.property("progress")
    assert (progress["read"], progress["total"], progress["percentText"]) == (12, 86, "14%")
    assert progress["newFraction"] == pytest.approx(3 / 86)
    assert [f["value"] for f in vm.property("facts")] == [
        "74 unread", "0 on this device", "Not checked yet"]
    vm.refresh()
    assert seen == [1]


def test_built_on_the_page_reads_the_key(controller, nav):
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    nav.page, nav.mangaKey = "detail", "Claymore"
    vm = DetailViewModel(controller, nav)
    try:
        assert (vm.property("title"), vm.property("status")) == ("Claymore", "plan")
    finally:
        vm.close()


# 10
@pytest.mark.parametrize("event", REFRESH_EVENTS)
def test_an_event_for_this_series_schedules_one_refresh(make_vm, nav, event):
    vm = make_vm()
    nav.open("Berserk")
    spy = _spy(vm)
    handler = _handler(vm, event)
    handler({"title": "Claymore"})
    assert spy.starts == 0
    payload = ({"results": [{"manga": {"title": "Berserk"}}]} if event == "check_complete"
               else {"title": "Berserk"})
    handler(payload)
    handler(payload)
    assert spy.starts == 1
    assert vm._refresh_timer.isActive() and vm._refresh_timer.isSingleShot()
    assert vm._refresh_timer.interval() == REFRESH_MS == 300


def test_check_results_name_the_series(make_vm, nav):
    vm = make_vm()
    nav.open("Berserk")
    spy = _spy(vm)
    handler = _handler(vm, "check_complete")
    handler({"results": [{"manga": {"title": "Claymore"}}]})
    assert spy.starts == 0
    handler({"results": []})
    assert spy.starts == 0
    handler({})  # no results list: may be about this series
    assert spy.starts == 1


def test_auto_check_changes_schedule_a_refresh(make_vm, controller, nav):
    vm = make_vm()
    nav.open("Berserk")
    spy = _spy(vm)
    controller.auto_check.changed.emit()
    assert spy.starts == 1


# 11
def test_events_on_another_page_only_mark_it_stale(make_vm, controller, nav):
    vm = make_vm()
    nav.open("Berserk")
    nav.leave("search")
    controller.config.get("manga")[0]["status"] = "dropped"
    _handler(vm, "library_updated")({"title": "Berserk"})
    assert not vm._refresh_timer.isActive()
    assert vm._stale
    assert vm.property("status") == "reading"
    nav.open("Berserk")
    assert not vm._stale
    assert vm.property("status") == "dropped"


def test_leaving_with_a_refresh_pending_makes_it_stale(make_vm, nav):
    vm = make_vm()
    nav.open("Berserk")
    _handler(vm, "chapter_read")({})
    assert vm._refresh_timer.isActive()
    nav.leave("downloads")
    assert not vm._refresh_timer.isActive()
    assert vm._stale
    # The values stay while the page is left.
    assert vm.property("title") == "Berserk"


# 12
def test_a_missing_series_returns_once(make_vm, controller, nav):
    vm = make_vm()
    nav.open("Berserk")
    seen = _count_changes(vm)
    controller.config.set("manga", [dict(LIBRARY[1])])
    vm._on_refresh_timeout()
    assert vm.property("found") is False
    assert seen == [1]
    assert nav.calls == [("back",)]
    vm.refresh()
    assert nav.calls == [("back",)]


def test_a_missing_series_on_another_page_stays(make_vm, nav):
    vm = make_vm()
    nav.open("Gone")
    assert nav.calls == [("back",)]
    nav.calls.clear()
    vm.refresh()  # the page is the library now
    assert vm.property("found") is False
    assert nav.calls == []


# 13
def test_set_status(make_vm, controller, nav, monkeypatch):
    vm = make_vm()
    nav.open("Berserk")
    published = []
    monkeypatch.setattr(controller.events, "publish",
                        lambda event, data=None: published.append((event, data)))
    vm.setStatus("completed")
    entry = next(m for m in controller.config.get("manga") if m["title"] == "Berserk")
    assert entry["status"] == "completed"
    assert published == [("library_updated", {"title": "Berserk", "action": "status"})]
    assert controller.toasts.shown == [("Status: Completed", "info")]
    assert vm.property("status") == "completed"


def test_set_status_ignores_unknown_and_equal(make_vm, controller, nav, monkeypatch):
    vm = make_vm()
    nav.open("Berserk")
    saves = []
    monkeypatch.setattr(controller.config, "save", lambda: saves.append(1))
    vm.setStatus("finished")
    vm.setStatus("reading")
    assert saves == []
    assert controller.toasts.shown == []


def test_set_status_failing_save(make_vm, controller, nav, monkeypatch):
    vm = make_vm()
    nav.open("Berserk")
    seen = _count_changes(vm)

    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", fail)
    vm.setStatus("dropped")
    entry = next(m for m in controller.config.get("manga") if m["title"] == "Berserk")
    assert entry["status"] == "reading"
    assert controller.toasts.shown == [("The status was not changed (OSError).", "error")]
    assert vm.property("status") == "reading"
    assert seen == [1]


# 14
def test_read_opens_the_reader_at_a_downloaded_position(make_vm, controller, nav):
    state = controller.state
    state.set_reading_progress("Berserk", "4")
    state.add_downloaded_chapter("Berserk", "4")
    vm = make_vm()
    nav.open("Berserk")
    vm.read()
    assert nav.calls == [("openReader", "Berserk", "4")]


def test_read_with_nothing_downloaded_says_so(make_vm, controller, nav):
    vm = make_vm()
    nav.open("Claymore")
    vm.read()
    assert nav.calls == []
    assert controller.toasts.shown == [
        ("Nothing downloaded yet. Download a chapter to start reading.", "info")]


# 15
def test_close_stops_following(make_vm, controller, nav):
    vm = make_vm()
    nav.open("Berserk")
    handlers = [h for _e, h in vm._subscriptions]
    _handler(vm, "library_updated")({})
    vm.close()
    assert not vm._refresh_timer.isActive()
    for subscribers in controller.events._subscribers.values():
        assert not any(h is mine for h in subscribers for mine in handlers)
    assert nav.hooks["detail"] == (None, None)
    spy = _spy(vm)
    controller.auto_check.changed.emit()
    assert spy.starts == 0


def test_without_a_controller(qapp):
    vm = DetailViewModel()
    try:
        assert vm.property("found") is False
        assert vm.property("readLabel") == "Start reading"
        assert vm.property("statusPills") == []
        vm.read()
        vm.setStatus("plan")
        vm.refresh()
    finally:
        vm.close()


# 16
def test_the_timer_slot_logs_failures(make_vm, monkeypatch, caplog):
    vm = make_vm()

    def fail(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(vm, "refresh", fail)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm._on_refresh_timeout()
    assert [r.getMessage() for r in caplog.records if r.name == "memanga.gui.quick"] == [
        "Series page refresh failed"]


# ── the completion pass: reading online from the series page ────────


def _online_vm(controller, nav, seam, manual=True):
    entry = {"title": "Berserk", "status": "reading"}
    if manual:
        entry["mode"] = "manual"
    controller.config.set("manga", [entry])
    controller.state.set_available_chapters("Berserk", [
        {"number": str(n), "url": f"https://source.test/{n}"} for n in (1, 2, 3)])
    vm = DetailViewModel(controller, nav, read_online=seam)
    nav.open("Berserk")
    return vm


def test_the_facts_and_hint_follow_reading_online(controller, nav):
    from memanga.gui.quick.seams.read_online import FakeReadOnline

    seam = FakeReadOnline()
    vm = _online_vm(controller, nav, seam)
    try:
        assert vm.property("facts")[1] == {"value": "0 on this device",
                                           "label": "Chapters read online"}
        assert vm.property("modeHint") == "Read online, or download chapters below."
        controller.network.is_online = False
        _handler(vm, "network_offline")(None)
        assert vm._refresh_timer.isActive()
        vm._on_refresh_timeout()
        assert vm.property("facts")[1]["label"] == "Nothing downloaded yet"
        assert vm.property("modeHint") == "Download chapters individually below."
        controller.network.is_online = True
        seam.on = False
        _handler(vm, "read_online_changed")({"on": False})
        vm._on_refresh_timeout()
        assert vm.property("facts")[1]["label"] == "Nothing downloaded yet"
        seam.on = True
        _handler(vm, "network_online")(None)
        vm._on_refresh_timeout()
        assert vm.property("modeHint") == "Read online, or download chapters below."
    finally:
        vm.close()


def test_the_read_button_opens_the_next_chapter_online(controller, nav):
    from memanga.gui.quick.seams.read_online import FakeReadOnline

    seam = FakeReadOnline()
    vm = _online_vm(controller, nav, seam, manual=False)
    try:
        controller.state.mark_chapter_read("Berserk", "1")
        vm.read()
        assert nav.calls == [("openReader", "Berserk", "2")]
        controller.state.set_reading_progress("Berserk", "3")
        vm.read()
        assert nav.calls[-1] == ("openReader", "Berserk", "3")
        seam.on = False
        vm.read()
        assert len(nav.calls) == 2
        assert controller.toasts.shown == [
            ("Nothing downloaded yet. Download a chapter to start reading.", "info")]
    finally:
        vm.close()


def test_the_chapter_list_gets_the_seam(controller, nav):
    from memanga.gui.quick.seams.read_online import FakeReadOnline

    seam = FakeReadOnline()
    vm = _online_vm(controller, nav, seam)
    try:
        assert vm.chapters._read_online is seam
        row = vm.chapters.model.byKey("2")
        assert (row["subLine"], row["canOpen"]) == ("New · reads online", True)
    finally:
        vm.close()

