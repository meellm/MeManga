"""The reader view-model's bottom bar (the widget reader's
``test_reader_seek``): the slider's steps per layout, a held slider that
only previews, one jump on release, go to page, the values at the
chapter's ends and panels, the place in the page's accessible name, and
Prev / Next following the downloads. A jump never reads."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt

from memanga.gui.quick.reader.session import FAILED, OPEN

from .reader.page_fakes import pages
from .test_reader_chapters_vm import END, HOME, LEFT, LTR, NEIGHBOURS, RIGHT, _reader
from .test_reader_vm import LETTER, NONE

G = Qt.Key.Key_G.value
PAGE = 1080  # an 800 x 1200 page in the strip's column


# S58-6 (TestSeekSlider::test_range_follows_the_views)
def test_range_follows_the_views(controller):
    r = _reader(controller)
    vm, window = r.vm, r.window
    assert (vm.seekUnits, vm.seekUnit, vm.seekEnabled) == (40, 0, True)
    assert (vm.pageText, vm.percentText, vm.pageNumber) == ("1 / 40", "2%", 1)
    vm.setLayout("single")
    assert vm.seekUnits == len(window.views) == 40
    vm.setLayout("double")
    assert vm.seekUnits == len(window.views) < 40
    assert vm.seekUnit == window.view_at()
    vm.close()


# S58-7 (test_drag_previews_only_then_jumps_once_on_release)
def test_drag_previews_only_then_jumps_once_on_release(controller):
    r = _reader(controller)
    vm, session, window = r.vm, r.session, r.window
    asked, saves, y = len(window._loader.requests), session.autosaves, window.y
    vm.seekPressed(0)
    vm.seekMoved(10)
    assert vm.pageText == "11 / 40"
    vm.seekMoved(12)
    assert vm.pageText == "13 / 40"
    assert (vm.seekUnit, vm.percentText) == (0, "2%")  # the place did not move
    assert window.y == y and len(window._loader.requests) == asked
    assert session.autosaves == saves
    vm.seekReleased(12)
    assert window.dominant_page() == 12 and window.y == 12 * PAGE
    assert (vm.pageText, vm.seekUnit, vm.pageNumber) == ("13 / 40", 12, 13)
    assert session.autosaves == saves + 1 and session.marks == 0
    vm.close()


# M4 fix: a fit key's announcement hold and the slider's held step are
# separate (they once shared one attribute).
def test_a_fit_key_while_the_slider_is_held(controller, caplog):
    r = _reader(controller)
    vm, window = r.vm, r.window
    vm.setLayout("single")
    vm.seekPressed(0)
    vm.seekMoved(10)
    preview = vm.pageText
    assert preview.startswith("11 ")
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert vm.key(LETTER["W"], NONE, False) is True
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []
    assert window.fit == "width" and vm.noticeText == "Fit: Width"
    assert vm.pageText == preview  # still the held step, refreshed
    vm.seekMoved(12)
    assert vm.pageText.startswith("13 ")
    vm.seekReleased(12)
    assert vm.pageNumber == 13
    vm.close()


def test_a_release_without_a_press_does_nothing(controller):
    r = _reader(controller)
    r.vm.seekMoved(10)
    r.vm.seekReleased(10)
    assert r.window.dominant_page() == 0 and r.vm.pageText == "1 / 40"
    r.vm.close()


# S58-8
def test_a_release_from_an_earlier_chapter_does_nothing(controller):
    r = _reader(controller)
    vm, session = r.vm, r.session
    vm.seekPressed(0)
    vm.seekMoved(20)
    session.show(OPEN, pages=pages(30))  # another chapter opened meanwhile
    saves = session.autosaves
    vm.seekReleased(20)
    assert r.window.dominant_page() == 0 and session.autosaves == saves
    assert vm.pageText == "1 / 30"
    vm.close()


# S58-9 (test_right_to_left_mirrors_the_slider)
def test_right_to_left_mirrors_the_slider(controller):
    for options, mirrored in ((None, False), (LTR, False),
                              ({"mode": "single", "direction": "rtl"}, True),
                              ({"mode": "continuous", "direction": "rtl"}, False)):
        r = _reader(controller, options)
        assert r.vm.seekMirrored is mirrored, options
        r.vm.close()


# S58-10 (TestJumpsNeverRead::test_paged_jump_to_the_last_view_leaves_it_unread)
def test_paged_jump_to_the_last_view_leaves_it_unread(controller):
    r = _reader(controller, LTR)
    vm, session = r.vm, r.session
    vm.goToPage(40)
    assert vm.viewIndex == 39 and vm.pageText == "40 / 40"
    assert session.marks == 0 and vm.endText == ""
    vm.key(RIGHT, NONE, False)  # a forward turn there reads
    assert session.marks == 1 and vm.boundary == "end"
    vm.close()


# S58-10 (TestJumpsNeverRead::test_continuous_jump_to_the_end_leaves_it_unread)
def test_continuous_jump_to_the_end_leaves_it_unread(controller):
    r = _reader(controller)
    vm, session = r.vm, r.session
    vm.goToPage(40)
    assert r.window.dominant_page() == 39 and vm.pageText == "40 / 40"
    assert session.marks == 0 and vm.endText == ""
    r.vm.seekPressed(39)
    r.vm.seekReleased(0)
    assert session.marks == 0 and r.window.y == 0
    vm.close()


# S58-11 (TestGoToPage)
def test_go_to_page_clamps(controller):
    r = _reader(controller)
    r.vm.goToPage(999)
    assert r.window.dominant_page() == 39
    r.vm.goToPage(0)
    assert r.window.dominant_page() == 0 and r.window.y == 0
    r.vm.close()


# S58-11 (TestGoToPage::test_two_page_opens_the_view_holding_the_page)
def test_two_page_opens_the_view_holding_the_page(controller):
    r = _reader(controller, {"mode": "double", "direction": "ltr"})
    vm, window = r.vm, r.window
    vm.goToPage(5)
    first, last = window.views[vm.viewIndex]
    assert first <= 4 <= last and first != last
    assert vm.pageText == f"{first + 1}–{last + 1} / 40"
    assert vm.pageDescription == f"Pages {first + 1}–{last + 1} of 40"
    assert vm.pageNumber == first + 1
    vm.close()


# S58-11: G asks for the entry only with pages
def test_g_asks_for_the_page_entry_only_with_pages(controller):
    r = _reader(controller)
    asked = []
    r.vm.pageEntryRequested.connect(lambda: asked.append(1))
    assert r.vm.key(G, NONE, False) is True
    assert asked == [1]
    r.session.show(FAILED, failure="gone")
    r.now[0] += 0.3  # a second press, not a held key
    r.vm.key(G, NONE, False)
    assert asked == [1]
    r.vm.close()


# S58-12 (TestDisplayBounds::test_paged_views_and_panels)
def test_paged_views_and_panels(controller):
    r = _reader(controller, LTR, neighbours=NEIGHBOURS)  # the start panel needs one
    vm = r.vm
    vm.key(END, NONE, False)
    vm.key(RIGHT, NONE, False)
    assert vm.boundary == "end"  # the end panel shows the last view's values
    assert (vm.pageText, vm.percentText, vm.seekUnit) == ("40 / 40", "100%", 39)
    vm.key(HOME, NONE, False)
    vm.key(LEFT, NONE, False)
    assert vm.boundary == "start"
    assert (vm.pageText, vm.percentText, vm.seekUnit) == ("1 / 40", "2%", 0)
    vm.close()


# S58-12 (TestDisplayBounds::test_one_unit_and_an_unopenable_chapter)
def test_one_unit_and_an_unopenable_chapter(controller):
    r = _reader(controller, count=1)
    vm = r.vm
    assert (vm.seekUnits, vm.seekEnabled) == (1, False)
    assert (vm.pageText, vm.percentText) == ("1 / 1", "100%")
    r.session.show(FAILED, failure="gone")
    assert (vm.pageText, vm.percentText, vm.pageDescription) == ("— / —", "0%", "")
    assert (vm.seekUnits, vm.seekEnabled, vm.pageNumber) == (0, False, 0)
    vm.close()


# S58-13
def test_the_page_name_follows_the_place(controller):
    r = _reader(controller)
    vm = r.vm
    assert vm.pageName == "Chapter 12, page 1 of 40"
    assert vm.pageDescription == "Page 1 of 40"
    seen = []
    vm.changed.connect(lambda: seen.append(vm.pageName))
    vm.scrolled(0, 5 * PAGE)
    assert vm.pageName == "Chapter 12, page 6 of 40"
    assert seen and seen[-1] == "Chapter 12, page 6 of 40"
    count = len(seen)
    vm.scrolled(0, 5 * PAGE + 100)  # inside the same page: nothing new
    vm.scrolled(0, 5 * PAGE + 200)
    assert len(seen) == count
    vm.close()


# S58-14 (test_no_next_chapter_then_a_download_reveals_it, the bar's part)
def test_prev_and_next_follow_the_downloads(controller):
    r = _reader(controller)
    assert (r.vm.hasPrevious, r.vm.hasNext) == (False, False)
    r.session.neighbours = {+1: "13"}
    controller.events.publish("download_complete", {"title": "Berserk"})
    controller.events.poll()
    assert (r.vm.hasPrevious, r.vm.hasNext) == (False, True)
    r.vm.close()
    r = _reader(controller, neighbours={-1: "11"})
    assert (r.vm.hasPrevious, r.vm.hasNext) == (True, False)
    r.vm.close()


# S58-15
def test_a_jump_to_the_current_place_starts_no_autosave(controller):
    r = _reader(controller, LTR)
    saves = r.session.autosaves
    r.vm.goToPage(1)
    r.vm.seekPressed(0)
    r.vm.seekReleased(0)
    assert r.session.autosaves == saves
    r.vm.goToPage(3)
    assert r.vm.viewIndex == 2 and r.session.autosaves == saves + 1
    r.vm.close()


# S58-16
def test_the_bar_slots_never_raise(controller, monkeypatch, caplog):
    r = _reader(controller)
    broken = [True]
    real = r.vm._current_values

    def values():
        if broken[0]:
            raise RuntimeError("broken")
        return real()

    def jump(*_args, **_kw):
        raise RuntimeError("broken")

    monkeypatch.setattr(r.vm, "_current_values", values)
    monkeypatch.setattr(r.window, "jump_to_page", jump)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        r.vm.seekPressed(3)
        r.vm.seekMoved(4)
        broken[0] = False
        r.vm.seekReleased(4)
        r.vm.goToPage(5)
    messages = " ".join(rec.getMessage() for rec in caplog.records)
    for text in ("hold the slider", "follow the slider", "jump to the slider's place",
                 "go to the page"):
        assert text in messages
    monkeypatch.undo()
    r.vm.close()
