"""The reader view-model at the chapter's ends: the read rule, the panels'
values, the strip's arming notice and changing the chapter (the widget
reader's read-rule tests, ``TestArmingNotice``, the panel texts and N /
P)."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from memanga.gui.quick.reader.layout import Anchor
from memanga.gui.quick.reader.position import Saved
from memanga.gui.quick.reader.session import FAILED, IDLE, OPEN, OPENING, ReaderSession
from memanga.gui.quick.reader.window import PageWindow
from quick_fakes import FakeReadOnline
from memanga.gui.quick.viewmodels import reader_input
from memanga.gui.quick.viewmodels.reader import ReaderViewModel

from .conftest import FakeNav
from .reader.page_fakes import FakeLoader, pages
from .reader.page_files import write_pages
from .reader.test_session import MANGA, TITLE, quick_open  # noqa: F401
from .test_reader_vm import LIBRARY, NONE, FakeSession, _activate, _make

_K = Qt.Key
SPACE, END, HOME = _K.Key_Space.value, _K.Key_End.value, _K.Key_Home.value
LEFT, RIGHT, DOWN = _K.Key_Left.value, _K.Key_Right.value, _K.Key_Down.value
N, P = _K.Key_N.value, _K.Key_P.value
LTR = {"mode": "single", "direction": "ltr"}
NEIGHBOURS = {+1: "13", -1: "11"}


def _reader(controller, options=None, *, count=40, size=(800, 1200), neighbours=None,
            later=False, saved=None, run=True, manga=None):
    """A view model on chapter 12 of Berserk (``count`` pages of ``size``)
    with a clock the test moves (``now``) and its deferred checks in
    ``due`` (run once after opening unless ``run`` is False). The strip's
    answer to placeRequested is simulated."""
    nav = FakeNav()
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    session = FakeSession()
    window = PageWindow(None, loader=FakeLoader(), defer=lambda _fn: None)
    now, due = [100.0], []
    vm = ReaderViewModel(controller, nav, session=session, window=window,
                         clock=lambda: now[0], lines=lambda: 3, defer=due.append)
    vm.placeRequested.connect(lambda x, y: vm.scrolled(x, y))
    vm.viewport(1100, 696, 1.0)
    _activate(nav, "Berserk", "12")
    session.neighbours = dict(neighbours or {})
    session.later = later
    if options is not None:
        session.options = dict(options)
    session.manga = manga
    session.show(OPEN, pages=pages(count, *size), saved=saved)
    r = SimpleNamespace(vm=vm, session=session, window=window, nav=nav, now=now, due=due)
    if run:
        _run(r)
    return r


def _run(r):
    passes, r.due[:] = list(r.due), []
    for deferred in passes:
        deferred()


def _opened(r):
    return [call for call in r.nav.calls if call[0] == "openReader"]


# ── the read rule ───────────────────────────────────────────────────

def test_the_user_scrolling_to_the_end_marks_once(controller):
    r = _reader(controller)
    vm, session, window = r.vm, r.session, r.window
    vm.scrolled(0, window.page_end() - 100)
    assert session.marks == 0
    vm.scrolled(0, window.page_end())
    assert session.marks == 1
    vm.scrolled(0, 100)
    vm.scrolled(0, window.maximum())
    assert session.marks == 1
    vm.close()


def test_the_readers_own_move_to_the_end_never_marks(controller):
    r = _reader(controller)
    vm, session, window = r.vm, r.session, r.window
    window.place_requested.emit(0.0, window.maximum())  # a restore, a zoom
    assert session.marks == 0
    vm.scrolled(0, window.maximum() - 100)  # back and forth below the furthest
    vm.scrolled(0, window.maximum())
    assert session.marks == 0
    assert vm.key(SPACE, NONE, False) is True  # a forward key with the end on screen
    assert session.marks == 1
    vm.close()


def test_a_zoom_that_shows_the_end_never_marks(controller):
    r = _reader(controller, count=3)
    vm, session, window = r.vm, r.session, r.window
    window.set_zoom(2.0)
    vm.scrolled(0, window.page_end() - 50)  # the end not on screen yet
    assert session.marks == 0
    vm.wheel(0, -120, 0, 0, Qt.KeyboardModifier.ControlModifier.value, 500, 300)
    vm.zoomOut()
    vm.zoomOut()
    assert session.marks == 0
    vm.close()


def test_a_forward_key_and_wheel_mark_with_the_end_on_screen(controller):
    r = _reader(controller)
    vm, session, window = r.vm, r.session, r.window
    window.place_requested.emit(0.0, window.page_end())
    vm.wheel(0, -120, 0, 0, NONE, 500, 300)
    assert session.marks == 1
    r = _reader(controller)
    r.window.place_requested.emit(0.0, r.window.page_end())
    r.vm.key(DOWN, NONE, False)
    assert r.session.marks == 1
    r.vm.close()
    vm.close()


def test_a_chapter_that_fits_is_marked_after_its_first_layout(controller):
    r = _reader(controller, count=1, size=(800, 400), run=False)
    assert r.session.marks == 0 and len(r.due) == 1
    _run(r)
    assert r.session.marks == 1
    r.vm.close()


def test_a_restored_place_is_not_marked_on_opening(controller):
    r = _reader(controller, saved=Saved(anchor=Anchor(39, 0.9)))
    assert r.window.y > 0 and r.session.marks == 0
    r.vm.close()


def test_the_check_waits_for_the_layout_and_the_chapter(controller):
    nav = FakeNav()
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    session, due = FakeSession(), []
    window = PageWindow(None, loader=FakeLoader(), defer=lambda _fn: None)
    vm = ReaderViewModel(controller, nav, session=session, window=window, defer=due.append)
    _activate(nav, "Berserk", "12")
    session.show(OPEN, pages=pages(1, 800, 400))
    assert due == []  # no viewport, no layout
    vm.viewport(1100, 696, 1.0)
    assert len(due) == 1
    session.show(OPEN, pages=pages(40))  # another chapter meanwhile
    due[0]()
    assert session.marks == 0
    vm.close()


def test_paged_arrival_on_the_last_view_marks(controller):
    r = _reader(controller, LTR)
    vm, session, window = r.vm, r.session, r.window
    window.go_to_view(38)
    assert session.marks == 0  # a jump never marks
    vm.key(RIGHT, NONE, False)
    assert vm.viewIndex == 39 and session.marks == 1
    vm.close()


def test_a_single_view_chapter_marks_on_opening(controller):
    r = _reader(controller, LTR, count=1)
    assert r.session.marks == 1
    r.vm.close()


def test_a_restored_last_view_marks_on_the_first_forward(controller):
    r = _reader(controller, LTR, saved=Saved(anchor=Anchor(39, 0.0)), neighbours=NEIGHBOURS)
    vm, session = r.vm, r.session
    assert vm.viewIndex == 39 and session.marks == 0
    vm.setLayout("double")  # still the view holding the last page
    vm.zoomIn()
    assert session.marks == 0
    vm.key(RIGHT, NONE, False)
    assert session.marks == 1 and vm.boundary == "end"
    vm.close()


# ── the panels' values ──────────────────────────────────────────────

def test_strip_panel_values(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    vm, session = r.vm, r.session
    assert (vm.endPanel, vm.boundary) == (True, "")
    assert (vm.endTitle, vm.startTitle) == ("End of Chapter 12", "Start of Chapter 12")
    assert vm.endText == ""
    assert (vm.nextText, vm.nextName) == ("Next: Chapter 13 ››", "Next chapter: Chapter 13")
    assert vm.noNextText == ""
    assert (vm.prevText, vm.prevName) == ("‹‹ Previous: Chapter 11",
                                          "Previous chapter: Chapter 11")
    assert (vm.endHint, vm.startHint) == ("", "")  # the strip's arrows never cross
    assert vm.pageName == "Chapter 12, page 1 of 40"
    assert vm.stripEnd == 40 * 1080
    session.sync_names = ["AniList", "MyAnimeList"]
    vm.key(END, NONE, False)
    assert vm.endText == "Marked as read · syncing to AniList and MyAnimeList"
    vm.close()
    r = _reader(controller)
    r.vm.key(END, NONE, False)
    assert r.vm.endText == "Marked as read"
    assert (r.vm.nextText, r.vm.noNextText) == ("", "You are caught up")
    r.vm.close()
    r = _reader(controller, later=True)
    assert r.vm.noNextText == "The next chapter is not downloaded"
    r.vm.close()


@pytest.mark.parametrize("direction, forward, back", [("ltr", "→", "←"), ("rtl", "←", "→")])
def test_paged_panel_values(controller, direction, forward, back):
    options = {"mode": "single", "direction": direction}
    r = _reader(controller, options, neighbours=NEIGHBOURS)
    vm = r.vm
    assert (vm.endPanel, vm.boundary) == (False, "")
    assert vm.endHint == f"Press {forward} again to continue"
    assert vm.startHint == f"Press {back} again to go back a chapter"
    vm.key(_K.Key_Left.value if direction == "rtl" else RIGHT, NONE, False)
    vm.key(HOME, NONE, False)
    backward = RIGHT if direction == "rtl" else LEFT
    vm.key(backward, NONE, False)
    assert vm.boundary == "start" and vm.pageName == "Chapter 12, page 1 of 40, start of chapter"
    assert vm.endPanel is False
    vm.key(END, NONE, False)
    vm.key(LEFT if direction == "rtl" else RIGHT, NONE, False)
    assert vm.boundary == "end" and vm.endPanel is True
    assert vm.pageName == "Chapter 12, page 40 of 40, end of chapter"
    assert vm.endText == "Marked as read"
    vm.close()


def test_no_neighbours_no_hints(controller):
    r = _reader(controller, LTR)
    assert (r.vm.endHint, r.vm.startHint, r.vm.prevText) == ("", "", "")
    r.vm.close()


# ── arming ──────────────────────────────────────────────────────────

def _armed(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    r.vm.key(END, NONE, False)
    r.vm.key(SPACE, NONE, False)
    assert r.vm.noticeText == "Press again for Chapter 13"
    return r


def test_arming_shows_the_notice_and_a_calm_press_crosses(controller):
    r = _armed(controller)
    r.now[0] += 0.2
    r.vm.key(SPACE, NONE, False)
    assert _opened(r) == []
    r.now[0] += 0.3
    r.vm.key(SPACE, NONE, False)
    assert _opened(r) == [("openReader", "Berserk", "13")]
    assert r.vm.noticeText == ""
    r.vm.close()


@pytest.mark.parametrize("how", ["scroll", "wheel", "mouse", "relayout", "back"])
def test_arming_is_dropped(controller, how):
    r = _armed(controller)
    vm, window = r.vm, r.window
    if how == "scroll":
        vm.scrolled(0, window.y - 100)
    elif how == "wheel":
        vm.wheel(0, -120, 0, 0, NONE, 500, 300)
    elif how == "mouse":
        vm.pointerPressed()
    elif how == "relayout":
        vm.panelHeight(200)
    else:
        vm.key(_K.Key_Up.value, NONE, False)
    assert vm.noticeText == ""
    r.now[0] += 0.5
    vm.key(SPACE, NONE, False)  # arms again, never crosses
    assert _opened(r) == []
    vm.close()


# The end panel grows when End marks the chapter read (its "Marked
# as read" line, reported by the page after the mark). A view at the
# bottom stays there, so the next forward key arms and says so.
def test_the_read_mark_growing_the_panel_keeps_the_bottom(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    vm, window = r.vm, r.window
    vm.panelHeight(120)
    vm.key(END, NONE, False)
    assert window.at_bottom()
    vm.panelHeight(160)
    assert window.at_bottom() and window.y == window.maximum()
    vm.key(SPACE, NONE, False)
    assert vm.noticeText == "Press again for Chapter 13"
    r.now[0] += 0.5
    vm.key(SPACE, NONE, False)
    assert _opened(r) == [("openReader", "Berserk", "13")]
    vm.close()


def test_disarming_leaves_another_notice(controller):
    r = _armed(controller)
    r.vm.notice.show("Saved as default")
    r.vm.pointerPressed()
    assert r.vm.noticeText == "Saved as default"
    r.vm.close()


# ── changing the chapter ────────────────────────────────────────────

def test_n_and_p_open_the_neighbours(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    assert r.vm.key(N, NONE, False) is True
    assert r.vm.key(P, NONE, False) is True
    r.vm.nextChapter()
    r.vm.previousChapter()
    assert _opened(r) == [("openReader", "Berserk", "13"), ("openReader", "Berserk", "11")] * 2
    r.vm.close()


def test_n_without_a_next_chapter_says_so(controller):
    r = _reader(controller)
    assert r.vm.key(N, NONE, False) is True
    assert r.vm.noticeText == "You are caught up" and _opened(r) == []
    r.vm.nextChapter()  # the button says nothing
    r.vm.key(P, NONE, False)
    assert _opened(r) == []
    r.vm.close()


def test_n_works_on_a_failed_chapter(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    r.session.show(FAILED, failure="gone")
    r.vm.key(N, NONE, False)
    assert _opened(r) == [("openReader", "Berserk", "13")]
    r.vm.close()


# ── changing the chapter while it opens ──────────────────────

ONLINE_MANGA = dict(MANGA, url="https://mangadex.org/title/test-manga", source="mangadex.org")
PAGE_DOWN = _K.Key_PageDown.value


class RoutingNav(FakeNav):
    """As ``Nav.openReader`` on the reader page: the reader is activated
    again with the chapter asked for."""

    def openReader(self, key, chapter):
        super().openReader(key, chapter)
        self._hook("reader", 0)({"mangaKey": key, "chapter": chapter,
                                 "settingsTab": "general"})


def _online_reader(controller, tmp_path):
    """A view model with a real session on chapter 5 of TITLE read online
    (4 to 7 listed, none on disk) and a clock the test moves (``now``);
    the seam holds every answer."""
    folder = tmp_path / "online"
    write_pages(folder, 3)
    controller.config.set("manga", [dict(ONLINE_MANGA)])
    controller.state.set_available_chapters(TITLE, [
        {"number": n, "title": "", "source": "mangadex.org", "source_url": "",
         "url": f"https://mangadex.org/chapter/{n}"} for n in ("4", "5", "6", "7")])
    seam = FakeReadOnline(folder)
    seam.hold = True
    session = ReaderSession(controller, read_online=seam, online_defer=lambda _fn: None)
    nav = RoutingNav()
    window = PageWindow(None, loader=FakeLoader(), defer=lambda _fn: None)
    now = [100.0]
    vm = ReaderViewModel(controller, nav, session=session, window=window,
                         clock=lambda: now[0], defer=lambda _fn: None)
    vm.viewport(1100, 696, 1.0)
    _activate(nav, TITLE, "5")
    return SimpleNamespace(vm=vm, session=session, seam=seam, nav=nav, folder=folder, now=now)


def test_n_while_a_chapter_opens_online_leaves_it(controller, tmp_path, quick_open):
    r = _online_reader(controller, tmp_path)
    vm, session, seam, state = r.vm, r.session, r.seam, controller.state
    assert session.state == OPENING and session.pages == []
    assert seam.opens == [(TITLE, "5")]
    assert (vm.hasPrevious, vm.hasNext) == (True, True)
    late = [seam._last]
    assert vm.key(N, NONE, False) is True
    assert _opened(r) == [("openReader", TITLE, "6")]
    assert (session.chapter, session.state) == ("6", OPENING)
    assert seam.opens == [(TITLE, "5"), (TITLE, "6")] and seam.cancelled == [1]
    late.append(seam._last)
    r.now[0] += 0.3  # a second press, not a held key
    assert vm.key(N, NONE, False) is True
    assert _opened(r)[-1] == ("openReader", TITLE, "7")
    assert session.chapter == "7" and seam.cancelled == [1, 2]
    for token, page, _ended in late:  # pages for 5 and 6 arrive late
        page(token, 0, 3, r.folder / "001.jpg", 200, 300)
    assert (session.chapter, session.state, session.pages) == ("7", OPENING, [])
    assert not state.is_chapter_read(TITLE, "5") and not state.is_chapter_read(TITLE, "6")
    # Nothing written: the entry's progress keeps its unset values.
    progress = state.get_reading_progress(TITLE)
    assert (progress.get("last_chapter"), progress.get("last_read")) == (None, None)
    seam.give_page(0, 3, r.folder / "001.jpg", 200, 300)  # chapter 7's first page
    assert (session.chapter, session.state) == ("7", OPEN)
    assert state.get_reading_progress(TITLE)["last_chapter"] == "7"
    vm.close()


def _opening(controller, **kwargs):
    """A reader whose chapter 12 is opening again (no page yet; a chapter
    on disk being indexed or one read online look the same here)."""
    r = _reader(controller, **kwargs)
    r.session.show(OPENING, pages=[])
    assert r.vm.state == OPENING
    return r


def test_n_and_p_change_the_chapter_while_it_opens(controller):
    r = _opening(controller, neighbours=NEIGHBOURS)
    assert (r.vm.hasPrevious, r.vm.hasNext) == (True, True)
    assert r.vm.key(N, NONE, False) is True
    assert r.vm.key(P, NONE, False) is True
    r.vm.nextChapter()
    r.vm.previousChapter()
    assert _opened(r) == [("openReader", "Berserk", "13"), ("openReader", "Berserk", "11")] * 2
    r.vm.close()


@pytest.mark.parametrize("later, text", [(False, "You are caught up"),
                                         (True, "The next chapter is not downloaded")])
def test_n_on_the_last_chapter_while_it_opens_says_so(controller, later, text):
    r = _opening(controller, neighbours={-1: "11"}, later=later)
    assert r.vm.key(N, NONE, False) is True
    assert r.vm.noticeText == text and _opened(r) == []
    r.vm.close()


def test_reading_keys_while_a_chapter_opens_move_nothing(controller):
    r = _opening(controller, neighbours=NEIGHBOURS)
    for key in (END, HOME, SPACE, PAGE_DOWN, END, SPACE):
        r.now[0] += 0.5
        assert r.vm.key(key, NONE, False) is True
    assert _opened(r) == [] and r.vm.noticeText == ""
    r.vm.close()


def test_a_held_n_or_p_changes_no_chapter(controller):
    r = _opening(controller, neighbours=NEIGHBOURS)
    assert r.vm.key(N, NONE, True) is False
    assert r.vm.key(P, NONE, True) is False
    r.session.show(OPEN, pages=pages(3))
    assert r.vm.key(N, NONE, True) is False
    assert _opened(r) == []
    r.vm.close()


# ── a key repeated within a moment is held ───────────────────

def test_a_held_n_while_a_chapter_opens_online_moves_one_chapter(controller, tmp_path,
                                                                 quick_open):
    # X11 can send a repeat without its flag: the time tells it.
    r = _online_reader(controller, tmp_path)
    vm, session, seam = r.vm, r.session, r.seam
    assert vm.key(N, NONE, False) is True
    for _ in range(3):
        r.now[0] += 0.04
        assert vm.key(N, NONE, False) is False
    assert _opened(r) == [("openReader", TITLE, "6")]
    assert session.chapter == "6" and seam.cancelled == [1]
    r.now[0] += 0.3  # let go, then a press
    assert vm.key(N, NONE, False) is True
    assert _opened(r)[-1] == ("openReader", TITLE, "7") and len(_opened(r)) == 2
    vm.close()


@pytest.mark.parametrize("key, chapter", [(N, "13"), (P, "11")])
@pytest.mark.parametrize("reader_state", [OPENING, OPEN])
def test_a_quick_second_n_or_p_is_held(controller, key, chapter, reader_state):
    r = (_opening if reader_state == OPENING else _reader)(controller, neighbours=NEIGHBOURS)
    assert r.vm.state == reader_state
    assert r.vm.key(key, NONE, False) is True
    r.now[0] += 0.04
    assert r.vm.key(key, NONE, False) is False
    assert _opened(r) == [("openReader", "Berserk", chapter)]
    r.vm.close()


def test_a_chapter_handed_over_keeps_the_key_held(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    assert r.vm.key(N, NONE, False) is True
    r.session.show(OPEN, chapter="13", pages=pages(20))  # the next chapter's pages
    r.now[0] += 0.04
    assert r.vm.key(N, NONE, False) is False
    assert _opened(r) == [("openReader", "Berserk", "13")]
    r.vm.close()


def test_quick_reading_keys_stay_presses(controller, monkeypatch):
    r = _reader(controller, LTR)
    flags = []
    key_action = reader_input.key_action

    def spy(key, modifiers, auto_repeat, **kwargs):
        flags.append(auto_repeat)
        return key_action(key, modifiers, auto_repeat, **kwargs)

    monkeypatch.setattr(reader_input, "key_action", spy)
    for key in (RIGHT, RIGHT):
        r.now[0] += 0.04
        assert r.vm.key(key, NONE, False) is True
    assert r.vm.viewIndex == 2  # two turns
    for key in (SPACE, SPACE):
        r.now[0] += 0.04
        assert r.vm.key(key, NONE, False) is True
    assert flags == [False] * 4  # each a press (KEY), none a repeat
    r.vm.close()


def test_n_does_nothing_without_a_chapter(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    r.session.show(IDLE, pages=[])
    assert r.vm.key(N, NONE, False) is True
    r.vm.nextChapter()
    assert _opened(r) == [] and r.vm.noticeText == ""
    r.vm.close()


def test_a_download_for_the_series_shows_the_next_chapter(controller):
    r = _reader(controller)
    assert r.vm.nextText == ""
    r.session.neighbours = {+1: "13"}
    controller.events.publish("download_complete", {"title": "Akira"})
    controller.events.poll()
    assert r.vm.nextText == ""  # another series: nothing found again
    controller.events.publish("download_complete", {"title": "Berserk"})
    controller.events.poll()
    assert r.vm.nextText == "Next: Chapter 13 ››"
    r.session.neighbours = {}
    controller.events.publish("chapter_removed", {"title": "Berserk", "chapter": "13"})
    controller.events.poll()
    assert r.vm.nextText == ""
    r.vm.close()
    controller.events.publish("download_complete", {"title": "Berserk"})
    controller.events.poll()  # unsubscribed: nothing reaches the closed reader


def test_another_chapter_keeps_the_zoom(controller):
    r = _reader(controller, neighbours=NEIGHBOURS)
    r.vm.zoomIn()
    _activate(r.nav, "Berserk", "13")  # what nav.openReader does
    assert r.vm.zoomText == "110%"
    r.vm.close()


def test_the_panel_slots_never_raise(controller, monkeypatch, caplog):
    r = _reader(controller, neighbours=NEIGHBOURS)

    def broken(*_args, **_kw):
        raise RuntimeError("broken")

    monkeypatch.setattr(r.window, "set_tail", broken)
    monkeypatch.setattr(r.window, "reveal", broken)
    monkeypatch.setattr(r.session, "neighbour", broken)
    r.vm._near = None
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        r.vm.panelHeight(120)
        r.vm.reveal(10, 20)
        r.vm.nextChapter()
        r.vm.previousChapter()
        r.vm.pointerPressed()
    messages = " ".join(rec.getMessage() for rec in caplog.records)
    for text in ("room for the end panel", "show the focused control",
                 "open the next chapter", "open the previous chapter"):
        assert text in messages
    r.vm.close()


def test_panel_height_sets_the_tail_and_reveal_moves(controller):
    r = _reader(controller)
    vm, window = r.vm, r.window
    vm.panelHeight(250)
    assert window.content_height == 40 * 1080 + 32 + 250 + 40
    assert vm.contentHeight == window.content_height
    vm.panelHeight(0)
    assert window.content_height == 40 * 1080 + 40
    vm.reveal(2000, 40)
    assert window.y == pytest.approx(2090 - 696)
    vm.close()


# ── The next-chapter prefetch, the removal through the panel ──

MANUAL = {"title": "Berserk", "status": "reading", "mode": "manual"}


def _avail(*numbers):
    return [{"number": str(n), "url": f"https://mock.test/c/{n}", "source": "mock.test"}
            for n in numbers]


def _downloads(controller):
    asked = []
    controller.worker.download_chapter = lambda **kw: asked.append(kw["chapter"].number)
    return asked


def test_opening_a_chapter_prefetches_after_the_first_layout(controller):
    controller.config.set("gui.reader_prefetch_next", True)
    controller.state.set_available_chapters("Berserk", _avail(11, 12, 13))
    asked = _downloads(controller)
    r = _reader(controller, manga=MANUAL, run=False)
    assert asked == []  # not before the chapter is on screen
    _run(r)
    assert asked == ["13"]
    r.vm.close()
    asked.clear()
    r = _reader(controller, manga=MANUAL, run=False)
    r.session.show(OPEN, pages=pages(40))  # another chapter before the call
    _run(r)
    assert asked == ["13"]  # once: the replaced chapter asked for nothing
    r.vm.close()


def test_no_prefetch_is_deferred_with_the_setting_off(controller):
    r = _reader(controller, manga=MANUAL, run=False)
    assert len(r.due) == 1  # only the "fits the view" check
    r.vm.close()


def test_prefetch_completion_reveals_next(controller):
    r = _reader(controller, manga=MANUAL)
    assert (r.vm.hasNext, r.vm.nextText) == (False, "")
    r.session.neighbours = {+1: "13 Part 1"}
    controller.events.publish("download_complete", {"title": "Berserk"})
    controller.events.poll()
    assert (r.vm.hasNext, r.vm.nextText) == (True, "Next: Chapter 13 Part 1 ››")
    r.vm.close()


def test_the_fallback_check_refreshes_next(controller):
    controller.config.set("gui.reader_prefetch_next", True)
    r = _reader(controller, manga=MANUAL)  # no cached list: one forced check
    checks = controller.worker.checks
    assert len(checks) == 1 and checks[0][3] == {"force": True, "request_id": "Berserk:12"}
    r.session.neighbours = {+1: "13"}
    controller.events.publish("check_complete", {"request_id": "Berserk:12"})
    controller.events.poll()
    assert r.vm.hasNext is True and r.vm.nextText == "Next: Chapter 13 ››"
    r.vm.close()


def test_closing_unsubscribes_check_complete(controller, monkeypatch):
    r = _reader(controller, manga=MANUAL)
    seen = []
    monkeypatch.setattr(r.vm._prefetch, "on_check_complete",
                        lambda payload, manga, chapter: seen.append(payload) or False)
    controller.events.publish("check_complete", {"request_id": "Berserk:12"})
    controller.events.poll()
    assert len(seen) == 1
    r.vm.close()
    controller.events.publish("check_complete", {"request_id": "Berserk:12"})
    controller.events.poll()
    assert len(seen) == 1


# An opened chapter tells the Library, which names it on its return.

def test_an_opened_chapter_publishes_its_reading_progress_once(controller):
    seen = []
    controller.events.subscribe("reading_progress", seen.append)
    nav = FakeNav()
    vm, session = _make(controller, nav)
    _activate(nav, "Berserk", "12")
    session.show(FAILED, failure="The source did not answer.")
    controller.events.poll()
    assert seen == []  # a failed opening writes and tells nothing
    session.show(OPEN, pages=pages(3))
    session.show(OPEN, pages=pages(4))  # opened again: once per request
    controller.events.poll()
    assert seen == [{"title": "Berserk", "chapter": "12"}]
    _activate(nav, "Berserk", "13")
    session.show(OPEN, pages=pages(3))
    controller.events.poll()
    assert seen[1:] == [{"title": "Berserk", "chapter": "13"}]
    vm.close()


def test_a_series_not_in_the_library_publishes_no_progress(controller):
    seen = []
    controller.events.subscribe("reading_progress", seen.append)
    nav = FakeNav()
    vm, session = _make(controller, nav)
    _activate(nav, "Gone", "1")
    session.show(OPEN, pages=pages(3))
    controller.events.poll()
    assert seen == []
    vm.close()


# A check's completion acts for the chapter on screen; any check, the
# network and the online switch find the neighbours again.

def _publish(controller, event, payload=None):
    controller.events.publish(event, {} if payload is None else payload)
    controller.events.poll()


def test_a_check_completion_names_the_chapter_on_screen(controller, monkeypatch):
    r = _reader(controller, manga=MANUAL)
    seen = []
    monkeypatch.setattr(r.vm._prefetch, "on_check_complete",
                        lambda payload, manga, chapter: seen.append((manga, chapter)) or True)
    _publish(controller, "check_complete", {"request_id": "Berserk:12"})
    r.session.online = True  # read online: nothing is prefetched for it
    _publish(controller, "check_complete", {"request_id": "Berserk:12"})
    r.session.online = False
    r.session.show(OPENING)
    _publish(controller, "check_complete", {"request_id": "Berserk:12"})
    r.session.show(IDLE)
    _publish(controller, "check_complete", {"request_id": "Berserk:12"})
    assert seen == [(MANUAL, "12"), (None, ""), (None, ""), (None, "")]
    r.vm.close()


def test_any_check_can_list_a_next_chapter_read_online(controller):
    r = _reader(controller)  # the last known chapter, the prefetch off
    assert (r.vm.nextText, r.vm.noNextText) == ("", "You are caught up")
    r.session.neighbours = {+1: "13"}  # listed by the check, readable online
    _publish(controller, "check_complete", {"results": []})
    assert (r.vm.nextText, r.vm.noNextText) == ("Next: Chapter 13 ››", "")
    assert r.vm.hasNext is True
    r.vm.close()


@pytest.mark.parametrize("came, went", [("network_online", "network_offline"),
                                        ("read_online_changed", "read_online_changed")])
def test_the_network_and_the_online_switch_find_the_neighbours_again(controller, came, went):
    r = _reader(controller)  # opened offline: the next chapter is online only
    assert r.vm.hasNext is False
    r.session.neighbours = {+1: "13"}
    _publish(controller, came)
    assert r.vm.hasNext is True and r.vm.nextText == "Next: Chapter 13 ››"
    r.session.neighbours = {}
    _publish(controller, went)
    assert r.vm.hasNext is False and r.vm.noNextText == "You are caught up"
    r.vm.close()


def test_nothing_is_found_again_while_the_reader_is_idle(controller):
    r = _reader(controller)
    r.session.show(IDLE)
    changes = []
    r.vm.changed.connect(lambda: changes.append(1))
    r.session.neighbours = {+1: "13"}
    for event in ("check_complete", "network_online", "network_offline",
                  "read_online_changed"):
        _publish(controller, event)
    assert changes == []
    r.vm.close()


def test_closing_unsubscribes_the_network_events(controller, monkeypatch):
    r = _reader(controller)
    found = []
    monkeypatch.setattr(r.vm, "_find_neighbours_again", lambda: found.append(1))
    _publish(controller, "network_offline")
    _publish(controller, "read_online_changed")
    assert len(found) == 2
    r.vm.close()
    for event in ("network_online", "network_offline", "read_online_changed"):
        _publish(controller, event)
    assert len(found) == 2


# The removal itself: reader/test_session.py::test_the_next_chapter_queues_the_finished_one
def test_remove_after_read_through_the_panel(controller):
    r = _reader(controller, LTR, neighbours=NEIGHBOURS)
    vm, session = r.vm, r.session
    vm.key(END, NONE, False)
    vm.key(RIGHT, NONE, False)
    assert vm.boundary == "end" and session.marks == 1
    vm.nextChapter()
    assert _opened(r) == [("openReader", "Berserk", "13")]
    _activate(r.nav, "Berserk", "13")  # what nav.openReader does
    session.neighbours = {-1: "12"}
    session.show(OPEN, pages=pages(20))
    assert vm.hasPrevious is True
    session.neighbours = {}  # chapter 12 went to the trash
    controller.events.publish("chapter_removed", {"title": "Berserk", "chapter": "12"})
    controller.events.poll()
    assert vm.hasPrevious is False and vm.prevText == ""
    vm.close()
