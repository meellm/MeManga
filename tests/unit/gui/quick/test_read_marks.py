"""Mark all read (S23, DT26): every listed unread chapter is marked, one
event per action, Undo unmarks exactly those, and the trackers hear about
them only when the undo offer ended. Nothing else changes."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import read_marks

from .test_chapters_vm import TITLE, make_vm, nav  # noqa: F401  (fixtures)


class Trackers:
    def __init__(self):
        self.finished = []

    def chapter_finished(self, title, chapters):
        self.finished.append((title, list(chapters)))
        return True

    def request_drain(self, reason):
        return True

    def shutdown(self, *args, **kwargs):
        pass


@pytest.fixture
def trackers(controller):
    made = Trackers()
    controller.trackers = made
    return made


@pytest.fixture
def events(controller):
    seen = []
    controller.events.subscribe("chapter_read", seen.append)
    return seen


def _read(controller, count=40):
    return [str(n) for n in range(1, count + 1)
            if controller.state.is_chapter_read(TITLE, str(n))]


def test_mark_all_marks_only_unread_and_returns_them(controller, event_bus, events):
    controller.state.mark_chapter_read(TITLE, "2")
    newly = read_marks.mark_all(controller, TITLE, ["1", "2", "3"])
    assert newly == ["1", "3"]
    assert _read(controller, 3) == ["1", "2", "3"]
    event_bus.poll()
    assert events == [{"title": TITLE, "chapter": "3", "chapters": ["1", "3"]}]


def test_mark_all_covers_chapters_outside_the_shown_rows(make_vm, controller, trackers):
    vm = make_vm(40)
    vm.setFilter("downloaded")  # no row shown
    assert vm.property("canMarkAllRead") is True
    vm.markAllRead()
    assert _read(controller) == [str(n) for n in range(1, 41)]
    assert controller.toasts.shown == [("All chapters marked read", "success")]
    assert vm.property("canMarkAllRead") is False


def test_one_chapter_says_its_number(make_vm, controller, trackers):
    vm = make_vm(2)
    controller.state.mark_chapter_read(TITLE, "1")
    vm.refresh()
    vm.markAllRead()
    assert controller.toasts.shown == [("Chapter 2 marked read", "success")]


def test_nothing_unread_does_nothing(make_vm, controller, trackers, event_bus, events):
    vm = make_vm(3)
    for n in ("1", "2", "3"):
        controller.state.mark_chapter_read(TITLE, n)
    vm.refresh()
    assert vm.property("canMarkAllRead") is False
    vm.markAllRead()
    assert controller.toasts.shown == []
    event_bus.poll()
    assert events == []
    assert make_vm(0, title="Claymore").property("canMarkAllRead") is False


def test_undo_unmarks_exactly_the_newly_marked(make_vm, controller, trackers):
    vm = make_vm(5)
    controller.state.mark_chapter_read(TITLE, "3")
    vm.refresh()
    vm.markAllRead()
    controller.toasts.act()
    assert _read(controller, 5) == ["3"]
    assert controller.toasts.shown[-1] == ("4 chapters are unread again.", "info")
    assert vm.property("canMarkAllRead") is True
    assert read_marks.unmarked_text(1) == "1 chapter is unread again."


def test_trackers_hear_only_after_the_offer_ended(make_vm, controller, trackers):
    vm = make_vm(3)
    vm.markAllRead()
    assert trackers.finished == []
    controller.toasts.leave()
    assert trackers.finished == [(TITLE, ["1", "2", "3"])]


def test_undo_tells_the_trackers_nothing(make_vm, controller, trackers):
    vm = make_vm(3)
    vm.markAllRead()
    controller.toasts.act()
    controller.undo.flush()
    assert trackers.finished == []


def test_no_file_is_removed_and_no_place_is_cleared(make_vm, controller, trackers, tmp_path):
    controller.config.set("reader.remove_after_read", True)
    state = controller.state
    state.add_downloaded_chapter(TITLE, "1")
    state.set_reader_position(TITLE, "1", mode="continuous", page_index=2, page_offset=0.0,
                              page_count=10)
    vm = make_vm(3)
    vm.markAllRead()
    controller.toasts.leave()
    assert state.get_downloaded_chapters(TITLE) == ["1"]
    assert state.get_reader_position(TITLE, "1")["page_index"] == 2


def test_the_reading_position_does_not_move(make_vm, controller, trackers):
    controller.state.set_reading_progress(TITLE, "2")
    vm = make_vm(10)
    vm.markAllRead()
    assert controller.state.get_reading_progress(TITLE)["last_chapter"] == "2"


def test_one_event_per_action(make_vm, controller, trackers, event_bus, events):
    vm = make_vm(10)
    vm.markAllRead()
    event_bus.poll()
    assert len(events) == 1 and events[0]["chapters"] == [str(n) for n in range(1, 11)]
    controller.toasts.act()
    event_bus.poll()
    assert len(events) == 2 and events[1] == {"title": TITLE, "chapter": "", "chapters": []}
