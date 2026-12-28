"""The series page's view model: following the shown series, refreshing on
events about it only, returning to the library when it is gone, the
status and the read button."""

from __future__ import annotations

import logging
from pathlib import Path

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


def test_the_top_counts_chapters_read_elsewhere(make_vm, controller, nav):
    state = controller.state
    state.library.raise_read_elsewhere_upto("Berserk", 12)
    vm = make_vm()
    nav.open("Berserk")
    assert vm.property("progress")["a11y"] == "12 chapters read"

    state.set_available_chapters("Berserk", [{"number": str(n)} for n in range(1, 21)])
    vm.refresh()
    assert vm.property("progress")["a11y"] == "12 of 20 chapters read, 60 percent"
    assert vm.property("facts")[0]["value"] == "8 unread"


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


@pytest.mark.parametrize("position, online, said", [
    ("2", False, "You're offline. Chapter 2 is not on this device."),
    ("2", True, "Chapter 2 is not on this device. Download it to read it."),
    ("12.0", False, "You're offline. Chapter 12 is not on this device."),
    ("10.5", True, "Chapter 10.5 is not on this device. Download it to read it."),
    ("12.0", True, "Chapter 12 is not on this device. Download it to read it."),
    ("99", True, "Chapter 99 is not on this device."),
    (None, False, "You're offline. Nothing is downloaded yet."),
    (None, True, "Nothing downloaded yet. Download a chapter to start reading."),
])
def test_read_says_which_chapter_is_missing(make_vm, controller, nav, position, online, said):
    controller.network.is_online = online
    controller.state.set_available_chapters(
        "Berserk", [{"number": n} for n in ("1", "2", "10.5", "12")])
    if position is not None:
        controller.state.add_downloaded_chapter("Berserk", "1")
        controller.state.set_reading_progress("Berserk", position)
    vm = make_vm()
    nav.open("Berserk")
    vm.read()
    assert nav.calls == []
    assert controller.toasts.shown == [(said, "info")]


def test_the_facts_and_hint_follow_reading_online(controller, nav):
    from quick_fakes import FakeReadOnline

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
    from quick_fakes import FakeReadOnline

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
            ("Chapter 3 is not on this device. Download it to read it.", "info")]
    finally:
        vm.close()


def test_the_chapter_list_gets_the_seam(controller, nav):
    from quick_fakes import FakeReadOnline

    seam = FakeReadOnline()
    vm = _online_vm(controller, nav, seam)
    try:
        assert vm.chapters._read_online is seam
        row = vm.chapters.model.byKey("2")
        assert (row["subLine"], row["canOpen"]) == ("New · reads online", True)
    finally:
        vm.close()


# ── The newest chapter and what is really on this device ─────────

def _held_worker(controller):
    """Background looks wait in ``jobs_submitted`` until the test runs them."""
    controller.worker.inline = False
    return controller.worker.jobs_submitted


def _answer(event_bus, jobs, index=0):
    jobs.pop(index)()
    event_bus.poll()


def test_latest_is_the_newest_listed_chapter(make_vm, controller, nav):
    state = controller.state
    state.set_available_chapters("Berserk", [{"number": str(n)} for n in range(1, 125)])
    for n in ("1", "2", "3"):
        state.add_downloaded_chapter("Berserk", n)
    vm = make_vm()
    nav.open("Berserk")
    assert vm.property("facts")[0]["label"] == "Latest: Chapter 124"


def test_no_listing_no_latest(make_vm, controller, nav):
    controller.state.add_downloaded_chapter("Berserk", "3")
    vm = make_vm()
    nav.open("Berserk")
    assert vm.property("facts")[0]["label"] == ""


def test_the_device_label_comes_from_a_look_at_the_folders(make_vm, controller, nav,
                                                           event_bus):
    from memanga.gui.quick.core.device_files import MB

    jobs = _held_worker(controller)
    folder = Path(controller.config.download_dir) / "Berserk"
    folder.mkdir(parents=True)
    with open(folder / "Berserk - Chapter 0001.000.cbz", "wb") as handle:
        handle.truncate(3 * MB)
    for n in ("1", "2", "3"):
        controller.state.add_downloaded_chapter("Berserk", n)
    vm = make_vm()
    nav.open("Berserk")
    assert vm.property("facts")[1] == {"value": "3 on this device", "label": ""}
    assert len(jobs) == 1  # off the interface thread
    _answer(event_bus, jobs)
    assert vm.property("facts")[1]["label"] == "3 MB · CBZ · 2 not found"
    # A saved chapter: looked at again; an older answer is dropped.
    with open(folder / "Berserk - Chapter 0002.000.pdf", "wb") as handle:
        handle.truncate(MB)
    _handler(vm, "download_complete")({"title": "Claymore", "chapter": "1"})
    assert jobs == []  # another series
    _handler(vm, "download_complete")({"title": "Berserk", "chapter": "2"})
    _handler(vm, "chapter_removed")({"title": "Berserk", "chapter": "9"})
    assert len(jobs) == 2
    _answer(event_bus, jobs, 1)
    vm._on_refresh_timeout()
    assert vm.property("facts")[1]["label"] == "4 MB · PDF, CBZ · 1 not found"
    (folder / "Berserk - Chapter 0002.000.pdf").unlink()
    _answer(event_bus, jobs)  # the first of the two: stale, dropped
    assert vm.property("facts")[1]["label"] == "4 MB · PDF, CBZ · 1 not found"


def test_an_answer_for_another_series_is_dropped(make_vm, controller, nav, event_bus):
    jobs = _held_worker(controller)
    controller.state.add_downloaded_chapter("Berserk", "1")
    controller.state.add_downloaded_chapter("Claymore", "1")
    vm = make_vm()
    nav.open("Berserk")
    nav.open("Claymore")
    assert len(jobs) == 2
    _answer(event_bus, jobs)  # Berserk's
    assert vm.property("facts")[1] == {"value": "1 on this device", "label": ""}
    _answer(event_bus, jobs)
    assert vm.property("facts")[1]["label"] == ""  # no folder: never a guessed format


def test_a_left_page_drops_its_look_and_a_reload_waits_for_the_next_visit(
        make_vm, controller, nav, event_bus):
    from memanga.gui.quick.core.device_files import MB

    jobs = _held_worker(controller)
    folder = Path(controller.config.download_dir) / "Berserk"
    folder.mkdir(parents=True)
    with open(folder / "Berserk - Chapter 0001.000.cbz", "wb") as handle:
        handle.truncate(3 * MB)
    controller.state.add_downloaded_chapter("Berserk", "1")
    vm = make_vm()
    nav.open("Berserk")
    nav.leave()
    vm.reload()
    assert len(jobs) == 1  # no look while another page is shown
    refreshes = []
    real_refresh = vm.refresh
    vm.refresh = lambda *a, **kw: (refreshes.append(1), real_refresh(*a, **kw))
    _answer(event_bus, jobs)  # answered after the page was left: dropped
    assert refreshes == [] and vm.property("facts")[1]["label"] == ""
    nav.open("Berserk")
    _answer(event_bus, jobs)
    assert vm.property("facts")[1]["label"] == "3 MB · CBZ"
    # The same answer again computes nothing.
    vm.reload()
    refreshes.clear()
    _answer(event_bus, jobs)
    assert refreshes == []


def test_make_primary_offers_undo(make_vm, controller, nav):
    from .test_primary_swap import DEX, FIRST, PILL, SECOND, TITLE, _entry, _series

    vm = make_vm([_series()])
    nav.open(TITLE)
    vm.makePrimary()
    assert controller.toasts.shown == [("mangadex.org is now the primary source", "success")]
    assert controller.toasts.actions[-1][0] == "Undo"
    assert [s["url"] for s in _entry(controller)["sources"]] == [DEX, PILL]
    controller.toasts.act()
    assert _entry(controller)["sources"] == [dict(FIRST), dict(SECOND)]
    assert controller.toasts.shown[-1] == ("Primary source restored.", "success")
    assert vm.property("sources")["primary"] == "mangapill.com"


def test_a_failed_swap_back_says_so(make_vm, controller, nav, monkeypatch):
    from .test_primary_swap import TITLE, _series

    vm = make_vm([_series()])
    nav.open(TITLE)
    vm.makePrimary()

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", broken)
    controller.toasts.act()
    assert controller.toasts.shown[-1] == ("The sources were not changed (OSError).", "error")
    assert vm.property("sources")["primary"] == "mangadex.org"

