"""Mark all read: every listed unread chapter is marked, one
event per action, Undo unmarks exactly those, and the trackers hear about
them only when the undo offer ended. Nothing else changes. The chapter
menu marks one chapter or all up to it, or one unread again."""

from __future__ import annotations

from types import SimpleNamespace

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


def test_chapters_read_elsewhere_are_left_alone(make_vm, controller, trackers, event_bus, events):
    vm = make_vm(3)
    for n in ("1", "2", "3"):
        controller.state.mark_external_chapter(TITLE, n)
    vm.refresh()
    assert (vm.property("canMarkAllRead"), vm.property("unreadText")) == (False, "0 unread")
    vm.markAllRead()
    vm.act("3", "markPrevious")
    controller.undo.flush()
    event_bus.poll()
    assert _read(controller, 3) == []
    assert (controller.toasts.shown, trackers.finished, events) == ([], [], [])


@pytest.mark.parametrize("mark", [lambda vm: vm.markAllRead(),
                                  lambda vm: vm.act("5", "markPrevious")],
                         ids=["all", "previous"])
def test_only_unread_chapters_are_marked_and_told(make_vm, controller, trackers, mark):
    vm = make_vm(5)
    for n in ("1", "2"):
        controller.state.mark_external_chapter(TITLE, n)
    controller.state.mark_chapter_read(TITLE, "3")
    vm.refresh()

    mark(vm)
    controller.toasts.act()
    assert controller.toasts.shown[-1] == ("2 chapters are unread again.", "info")
    assert _read(controller, 5) == ["3"]
    assert controller.state.get_external_chapters(TITLE) == ["1", "2"]

    mark(vm)
    controller.toasts.leave()
    assert _read(controller, 5) == ["3", "4", "5"]
    assert trackers.finished == [(TITLE, ["4", "5"])]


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


def test_the_menu_marks_one_chapter(make_vm, controller, trackers):
    vm = make_vm(5)
    vm.act("3", "markRead")
    assert _read(controller, 5) == ["3"]
    assert vm.model.byKey("3")["mark"] == "read"
    assert controller.toasts.shown == [("Chapter 3 marked read", "success")]
    assert trackers.finished == []
    controller.toasts.leave()
    assert trackers.finished == [(TITLE, ["3"])]


def test_the_menu_marks_the_chapters_up_to_one(make_vm, controller, trackers):
    vm = make_vm(0)
    controller.state.set_available_chapters(
        TITLE, [{"number": n} for n in ("10", "2", "10.5", "1", "11")])
    controller.state.mark_chapter_read(TITLE, "2")
    vm.refresh()
    vm.act("10.5", "markPrevious")
    assert set(controller.state.get_read_chapters(TITLE)) == {"1", "2", "10", "10.5"}
    assert controller.toasts.shown == [("3 chapters marked read", "success")]
    controller.toasts.act()
    assert controller.state.get_read_chapters(TITLE) == ["2"]
    assert controller.toasts.shown[-1] == ("3 chapters are unread again.", "info")
    controller.undo.flush()
    assert trackers.finished == []


def test_the_menu_marks_a_chapter_unread_and_undo_marks_it_again(
        make_vm, controller, trackers, event_bus, events):
    for n in ("1", "2"):
        controller.state.mark_chapter_read(TITLE, n)
    vm = make_vm(3)
    vm.act("2", "markUnread")
    assert _read(controller, 3) == ["1"]
    assert vm.model.byKey("2")["mark"] == "unread"
    assert controller.toasts.shown == [("Chapter 2 marked unread", "success")]
    controller.toasts.act()
    assert _read(controller, 3) == ["1", "2"]
    assert vm.model.byKey("2")["mark"] == "read"
    assert controller.toasts.shown[-1] == ("1 chapter is read again.", "info")
    controller.undo.flush()
    assert trackers.finished == []  # neither way
    event_bus.poll()
    assert [e["chapters"] for e in events] == [[], ["2"]]


def _check(controller, count):
    entry = next(m for m in controller.config.get("manga") if m["title"] == TITLE)
    listed = [SimpleNamespace(number=str(n), url=f"https://example.test/{n}")
              for n in range(1, count + 1)]
    controller.on_check_complete({
        "results": [{"manga": entry, "chapters": [], "all_chapters": listed}], "errors": []})


@pytest.mark.parametrize("on_disk", [True, False], ids=["on disk", "not on disk"])
def test_a_chapter_read_elsewhere_is_marked_unread_and_stays_so(make_vm, controller, trackers,
                                                                on_disk):
    state = controller.state
    state.library.raise_read_elsewhere_upto(TITLE, 4)
    if on_disk:
        state.add_downloaded_chapter(TITLE, "3")
    vm = make_vm(10)

    def seen():
        vm.refresh()
        return (vm.model.byKey("3")["mark"], vm.property("unreadText"),
                int(next(c["count"] for c in vm.property("chips") if c["key"] == "unread")),
                state.get_read_counts(TITLE))

    assert seen() == ("read", "6 unread", 6, (4, 10))
    labels = {item["id"]: item["label"] for item in vm.menuFor("3")}
    assert labels["markUnread"] == "Mark as unread" and "markRead" not in labels

    vm.act("3", "markUnread")

    assert controller.toasts.shown == [("Chapter 3 marked unread", "success")]
    assert seen() == ("unread", "7 unread", 7, (3, 10))
    controller.toasts.leave()
    _check(controller, 10)
    assert seen() == ("unread", "7 unread", 7, (3, 10))
    assert trackers.finished == []


@pytest.mark.parametrize("here, elsewhere", [
    (["1", "2"], ["4"]), (["1"], ["2", "4"]), (["1", "2"], ["2", "4"])],
    ids=["here", "elsewhere", "both"])
def test_undo_puts_a_chapter_back_in_the_lists_it_was_in(
        make_vm, controller, trackers, event_bus, events, here, elsewhere):
    state = controller.state
    for n in here:
        state.mark_chapter_read(TITLE, n)
    for n in elsewhere:
        state.mark_external_chapter(TITLE, n)
    vm = make_vm(5)

    vm.act("2", "markUnread")
    assert vm.model.byKey("2")["mark"] == "unread"
    controller.toasts.act()

    assert (state.get_read_chapters(TITLE), state.get_external_chapters(TITLE)) == (
        here, elsewhere)
    assert vm.model.byKey("2")["mark"] == "read"
    assert controller.toasts.shown[-1] == ("1 chapter is read again.", "info")
    controller.undo.flush()
    event_bus.poll()
    assert [e["chapters"] for e in events] == [[], ["2"]]
    assert trackers.finished == []


def test_undo_forgets_the_unread_mark_of_its_own_action_only(make_vm, controller, trackers):
    state = controller.state
    state.library.raise_read_elsewhere_upto(TITLE, 4)
    vm = make_vm(5)
    vm.act("2", "markUnread")
    vm.act("2", "markRead")
    vm.act("3", "markUnread")
    controller.toasts.act()
    vm.act("2", "markUnread")
    controller.toasts.act()
    assert state.library.get_marked_unread(TITLE) == ["2"], "2 was read again, 3 never unread"
    assert {vm.model.byKey(n)["mark"] for n in ("2", "3")} == {"read"}


def test_a_backup_made_after_an_undo_does_not_undo_a_later_unread_mark(
        make_vm, controller, trackers):
    state = controller.state
    state.library.raise_read_elsewhere_upto(TITLE, 4)
    vm = make_vm(5)
    vm.act("3", "markUnread")
    controller.toasts.act()
    backup = {TITLE: state.get_manga_state(TITLE)}
    vm.act("3", "markUnread")
    controller.toasts.leave()
    state.merge_missing_manga_state(backup, merge_existing_downloaded=True)
    vm.refresh()
    assert vm.model.byKey("3")["mark"] == "unread"


def test_marking_one_read_elsewhere_as_read_does_nothing(make_vm, controller, trackers):
    controller.state.mark_external_chapter(TITLE, "1")
    make_vm(2).act("1", "markRead")
    assert controller.toasts.shown == []
    assert controller.state.get_read_chapters(TITLE) == []


def test_undo_of_one_marked_read_leaves_those_read_elsewhere(make_vm, controller, trackers):
    controller.state.mark_external_chapter(TITLE, "1")
    vm = make_vm(3)
    vm.act("2", "markRead")
    controller.toasts.act()
    assert _read(controller, 3) == []
    assert controller.state.get_external_chapters(TITLE) == ["1"]


def test_a_chapter_marked_unread_meanwhile_is_not_told_to_the_trackers(make_vm, controller,
                                                                      trackers):
    vm = make_vm(3)
    vm.act("3", "markPrevious")
    vm.act("2", "markUnread")  # its offer ends the first one
    assert trackers.finished == [(TITLE, ["1", "3"])]
    vm.act("2", "markRead")
    vm.act("2", "markUnread")
    controller.toasts.leave()
    assert trackers.finished == [(TITLE, ["1", "3"])]


def test_marking_what_is_already_so_does_nothing(make_vm, controller, trackers, event_bus,
                                                 events):
    controller.state.mark_chapter_read(TITLE, "1")
    vm = make_vm(2)
    vm.act("1", "markRead")
    vm.act("2", "markUnread")
    event_bus.poll()
    assert (controller.toasts.shown, events) == ([], [])


def test_marking_unread_keeps_the_place_and_the_file(make_vm, controller, trackers):
    state = controller.state
    state.add_downloaded_chapter(TITLE, "1")
    state.mark_chapter_read(TITLE, "1")
    state.set_reader_position(TITLE, "1", mode="continuous", page_index=2, page_offset=0.0,
                              page_count=10)
    vm = make_vm(3)
    vm.act("1", "markUnread")
    controller.toasts.leave()
    assert state.get_downloaded_chapters(TITLE) == ["1"]
    assert state.get_reader_position(TITLE, "1")["page_index"] == 2


def test_the_texts_for_several_chapters():
    assert read_marks.marked_text(["1", "2"]) == "2 chapters marked read"
    assert read_marks.marked_text(["1", "2"], whole_list=True) == "All chapters marked read"
    assert read_marks.marked_unread_text(["1", "2"]) == "2 chapters marked unread"
    assert read_marks.remarked_text(2) == "2 chapters are read again."
