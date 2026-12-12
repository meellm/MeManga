"""The reader's view model: opening the chapter the navigation asks for,
the texts per state, Esc, the page window it feeds, and closing."""

from __future__ import annotations

import logging

import pytest
from PySide6.QtCore import QObject, Qt, Signal

from memanga.gui.quick.reader.session import FAILED, IDLE, OPEN, OPENING
from memanga.gui.quick.reader.window import PageWindow
from memanga.gui.quick.viewmodels.reader import ReaderViewModel
from memanga.gui.quick.viewmodels.reader_values import ANNOUNCE_ROUNDS

from .conftest import FakeNav
from .reader.page_fakes import FakeLoader, deliver, pages

LIBRARY = [{"title": "Berserk", "status": "reading"}, {"title": "Akira", "status": "plan"}]
ESC = Qt.Key.Key_Escape.value
NONE = Qt.KeyboardModifier.NoModifier.value


class FakeSession(QObject):
    """Records ``open`` / ``leave`` / ``shutdown``; tests set the state.
    Showing new pages counts a new ``serial``, as a new open does.
    ``places`` records whether the window still had a place at ``leave``
    and ``shutdown``; ``autosaves`` counts ``note_position_change``.
    The neighbour chapters are ``neighbours`` ({+1: next, -1: previous})
    and ``later``; ``mark_read`` counts ``marks`` and syncs to
    ``sync_names``. ``pending`` and ``never_arrived`` are the pages of a
    chapter read online that are not there."""

    changed = Signal()
    position_saved = Signal()
    page_arrived = Signal(int)
    pages_settled = Signal(str)

    def __init__(self):
        super().__init__()
        self.state, self.notice, self.title, self.chapter = IDLE, False, "", ""
        self.pages, self.credit, self.failure = [], "", ""
        self.serial, self.files, self.saved = 0, None, None
        self.position_source = None
        self.calls, self.places = [], []
        self.autosaves = 0
        self.read_marked, self.syncing, self.sync_names = False, [], []
        self.neighbours, self.later, self.marks = {}, False, 0
        self.pending, self.never_arrived = set(), set()

    def _place(self, name):
        self.places.append((name, self.position_source() is not None))

    def note_position_change(self):
        self.autosaves += 1

    def mark_read(self):
        if self.read_marked:
            return False
        self.read_marked, self.syncing = True, list(self.sync_names)
        self.marks += 1
        return True

    def neighbour(self, direction):
        return self.neighbours.get(1 if direction > 0 else -1)

    def has_later(self):
        return self.later

    def open(self, manga, title, chapter, *, entering):
        self.calls.append(("open", manga and manga["title"], title, chapter, entering))
        self.title, self.chapter = title, chapter
        self.read_marked, self.syncing = False, []

    def leave(self):
        self.calls.append(("leave",))
        self._place("leave")

    def shutdown(self):
        self.calls.append(("shutdown",))
        self._place("shutdown")

    def show(self, state, **values):
        self.state = state
        if "pages" in values:
            self.serial += 1
            self.read_marked, self.syncing = False, []
        for name, value in values.items():
            setattr(self, name, value)
        self.changed.emit()


def _make(controller, nav=None, session=None, window=None, clock=None):
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    session = session or FakeSession()
    vm = ReaderViewModel(controller, nav or FakeNav(), session=session, window=window,
                         clock=clock)
    return vm, session


def _windowed(controller, nav=None, clock=None):
    """A view model whose page window asks a fake loader."""
    loader = FakeLoader()
    window = PageWindow(None, loader=loader, defer=lambda _fn: None)
    vm, session = _make(controller, nav, window=window, clock=clock)
    return vm, session, window, loader


def _ticking():
    """A clock the test moves (``now``): the same key pressed again
    within a moment is held (S118)."""
    now = [100.0]
    return now, lambda: now[0]


def _activate(nav, title, chapter):
    nav.hooks["reader"][0]({"mangaKey": title, "chapter": chapter, "settingsTab": "general"})


# 23
def test_activation_opens_the_session_and_writes_the_progress(controller):
    nav = FakeNav()
    vm, session = _make(controller, nav)
    _activate(nav, "Berserk", "12")
    assert session.calls == [("open", "Berserk", "Berserk", "12", True)]
    # Written once the chapter opened (S102), not when it is asked for.
    assert not controller.state.get_reading_progress("Berserk")
    session.show(OPEN, pages=pages(3))
    assert controller.state.get_reading_progress("Berserk")["last_chapter"] == "12"
    _activate(nav, "Berserk", "13")
    assert session.calls[-1] == ("open", "Berserk", "Berserk", "13", False)
    nav.hooks["reader"][1]()
    assert session.calls[-1] == ("leave",)
    _activate(nav, "Berserk", "13")
    assert session.calls[-1] == ("open", "Berserk", "Berserk", "13", True)
    vm.close()


def test_a_series_not_in_the_library_opens_nothing_and_writes_nothing(controller):
    nav = FakeNav()
    vm, session = _make(controller, nav)
    _activate(nav, "Gone", "1")
    assert session.calls == [("open", None, "Gone", "1", True)]
    session.show(FAILED, failure="This series is not in the library.")
    assert not controller.state.get_reading_progress("Gone")
    vm.close()


# S102
def test_a_chapter_that_failed_to_open_leaves_the_progress(controller):
    nav = FakeNav()
    vm, session = _make(controller, nav)
    controller.state.set_reading_progress("Berserk", "10")
    _activate(nav, "Berserk", "12")
    session.show(FAILED, failure="The source did not answer.")
    assert controller.state.get_reading_progress("Berserk")["last_chapter"] == "10"
    session.show(OPEN, pages=pages(3))  # R opened it
    assert controller.state.get_reading_progress("Berserk")["last_chapter"] == "12"
    controller.state.set_reading_progress("Berserk", "10")
    session.show(OPEN, pages=pages(4))  # opened again: written once per request
    assert controller.state.get_reading_progress("Berserk")["last_chapter"] == "10"
    nav.hooks["reader"][1]()  # left before the next one opened
    _activate(nav, "Berserk", "13")
    nav.hooks["reader"][1]()
    session.show(OPEN, pages=pages(3))
    assert controller.state.get_reading_progress("Berserk")["last_chapter"] == "10"
    vm.close()


# 24
def test_texts_per_state(controller):
    vm, session = _make(controller)
    seen = []
    vm.changed.connect(lambda: seen.append(1))
    session.show(OPENING, title="Berserk", chapter="12")
    assert vm.property("state") == "opening"
    assert vm.property("title") == "Berserk"
    assert vm.property("chapterText") == "Chapter 12"
    assert vm.property("titleTip") == "Berserk · Chapter 12"
    assert vm.property("messageText") == ""
    assert vm.property("pageName") == "Chapter 12, opening"
    assert vm.property("controlsEnabled") is False
    assert vm.property("pageCount") == 0
    session.show(OPENING, notice=True)
    assert vm.property("messageText") == "Opening chapter…"
    session.show(FAILED, notice=False, failure="Could not load chapter 12 images.")
    assert vm.property("messageText") == "Could not load chapter 12 images."
    assert vm.property("pageName") == "Chapter 12, could not be opened"
    session.show(OPEN, pages=pages(1))
    assert vm.property("messageText") == ""  # the pages are the body
    assert vm.property("pageCount") == 1
    assert vm.property("pageName") == "Chapter 12, page 1 of 1"
    assert vm.property("controlsEnabled") is True
    session.show(OPEN, pages=pages(21), credit="MangaDex · Group A")
    assert vm.property("messageText") == ""
    assert vm.property("pageCount") == 21
    assert vm.property("creditText") == "MangaDex · Group A"
    assert vm.property("creditTail") == ""  # an ordinary credit line is one label
    assert vm.property("forceDark") is False
    assert len(seen) == 5
    session.show(OPEN)  # nothing differs: nothing announced
    assert len(seen) == 5
    vm.close()


# 25
def test_escape_goes_back(controller):
    nav = FakeNav()
    now, clock = _ticking()
    vm, _session = _make(controller, nav, clock=clock)
    assert vm.key(ESC, NONE, False) is True
    assert nav.calls == [("back",)]
    shift = Qt.KeyboardModifier.ShiftModifier.value
    now[0] += 0.3
    assert vm.key(ESC, shift, False) is False
    assert vm.key(ESC, NONE, True) is False
    assert vm.key(Qt.Key.Key_X.value, NONE, False) is False
    # A reading key without a chapter is still the reader's.
    assert vm.key(Qt.Key.Key_Right.value, NONE, False) is True
    assert nav.calls == [("back",)]
    vm.close()


def test_a_failing_key_is_logged_and_unused(controller, monkeypatch, caplog):
    vm, _session = _make(controller)

    def broken():
        raise RuntimeError("no way back")

    monkeypatch.setattr(vm, "back", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert vm.key(ESC, NONE, False) is False
    assert any("Reader key" in r.getMessage() for r in caplog.records)
    vm.close()


# 26
def test_close_unregisters_and_shuts_the_session_down(controller):
    nav = FakeNav()
    vm, session = _make(controller, nav)
    assert nav.hooks["reader"][0] is not None
    vm.close()
    assert nav.hooks["reader"] == (None, None)
    assert session.calls == [("shutdown",)]


def test_the_real_session_is_owned_without_a_controller(qapp):
    nav = FakeNav()
    vm = ReaderViewModel(None, nav)
    _activate(nav, "Berserk", "1")
    assert vm.property("state") == "failed"
    assert vm.property("messageText") == "This series is not in the library."
    vm.close()
    assert vm.session._closed is True


# 27
def test_the_window_opens_with_the_session_and_closes_on_leave(controller):
    nav = FakeNav()
    vm, session, window, _loader = _windowed(controller, nav)
    vm.viewport(1100, 696, 1.0)
    session.show(OPEN, pages=pages(12))
    assert window.pages and vm.window.count == 5
    assert vm.property("messageText") == ""
    session.show(OPEN)  # the same chapter: not handed again
    assert vm.window.count == 5
    session.show(IDLE)
    assert window.pages == [] and vm.window.count == 0
    session.show(OPEN, pages=pages(3))
    assert vm.window.count == 3
    session.show(FAILED, failure="Could not load chapter 12 images.")
    assert vm.window.count == 0
    assert (vm.property("contentWidth"), vm.property("contentHeight")) == (0, 0)
    vm.close()


# 28
def test_viewport_and_scroll_reach_the_window(controller):
    vm, session, window, loader = _windowed(controller)
    signals = []
    vm.geometryChanged.connect(lambda: signals.append("geometry"))
    vm.placeRequested.connect(lambda _x, y: signals.append(("scroll", y)))
    session.show(OPEN, pages=pages(40))
    assert loader.requests == []  # no strip yet
    vm.viewport(1100, 696, 1.0)
    assert loader.requests[:4] == [(0, 720, 1080), (1, 720, 1080), (2, 720, 1080),
                                   (3, 720, 1080)]
    assert (vm.property("contentWidth"), vm.property("contentHeight")) == (1100, 40 * 1080 + 40)
    assert signals == ["geometry"]
    vm.scrolled(0, 10 * 1080)
    assert (10, 720, 1080) in loader.requests
    # A new chapter while the strip is shown: its geometry, then its top.
    signals.clear()
    session.show(OPEN, pages=pages(5))
    assert signals == ["geometry", ("scroll", 0.0)]
    vm.close()


def test_viewport_and_scroll_never_raise(controller, monkeypatch, caplog):
    vm, _session, window, _loader = _windowed(controller)

    def broken(*_args):
        raise RuntimeError("no strip")

    monkeypatch.setattr(window, "set_viewport", broken)
    monkeypatch.setattr(window, "scrolled", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm.viewport(1100, 696, 1.0)
        vm.scrolled(0, 100.0)
    messages = [r.getMessage() for r in caplog.records]
    assert any("strip's size" in m for m in messages)
    assert any("follow the scroll" in m for m in messages)
    vm.close()


def test_leaving_forgets_the_strip(controller):
    nav = FakeNav()
    vm, session, window, loader = _windowed(controller, nav)
    vm.viewport(1100, 696, 1.0)
    _activate(nav, "Berserk", "12")
    session.show(OPEN, pages=pages(40))
    nav.hooks["reader"][1]()
    mark = len(loader.requests)
    session.show(OPEN, pages=pages(40))
    assert loader.requests[mark:] == []  # no strip: nothing decodes
    vm.close()


# 29
def test_page_image(controller):
    vm, session, window, loader = _windowed(controller)
    vm.viewport(1100, 696, 1.0)
    session.show(OPEN, pages=pages(4))
    deliver(window, loader, (0, 720, 1080))
    serial = window.serial
    image = vm.page_image(f"{serial}/0/720/1080/0")
    assert image is not None and (image.width(), image.height()) == (720, 1080)
    assert vm.page_image(f"{serial - 1}/0/720/1080/0") is None
    assert vm.page_image("0/zero/720/1080/0") is None
    assert vm.page_image(f"{serial}/3/720/1080/0") is None
    tile = vm.page_image(f"{serial}/0/720/1080/1")  # past the only tile
    assert (tile.width(), tile.height()) == (1, 1)
    vm.close()


# ── S52 ─────────────────────────────────────────────────────────────

R = Qt.Key.Key_R.value


def _reading(controller, nav=None, clock=None):
    """A windowed view model at the top of a 40-page chapter; the strip's
    answer to placeRequested (a synchronous move) is simulated."""
    vm, session, window, loader = _windowed(controller, nav, clock)
    vm.placeRequested.connect(lambda x, y: vm.scrolled(x, y))
    vm.viewport(1100, 696, 1.0)
    session.show(OPEN, pages=pages(40))
    return vm, session, window, loader


# 17
def test_only_the_users_moves_start_the_autosave(controller):
    vm, session, window, _loader = _reading(controller)
    assert session.autosaves == 0  # the open's own scroll set the base
    vm.scrolled(0, 300.0)
    assert session.autosaves == 0  # same page, under one viewport height
    vm.scrolled(0, 700.0)
    assert session.autosaves == 1  # a viewport height away
    session.position_saved.emit()  # a save sets the base
    vm.scrolled(0, 1000.0)
    assert session.autosaves == 1
    vm.scrolled(0, 1100.0)
    assert session.autosaves == 2  # another anchor page
    window.place_requested.emit(0.0, 5000.0)  # the reader's own move
    assert session.autosaves == 2
    assert window.place() == (4, 5000.0)
    vm.scrolled(0, 5100.0)
    assert session.autosaves == 2
    vm.close()


def test_the_window_gives_the_session_its_place(controller):
    _vm, session, window, _loader = _reading(controller)
    assert session.position_source == window.position
    _vm.close()


# 18
def test_deactivation_saves_before_the_window_closes(controller):
    nav = FakeNav()
    vm, session, window, _loader = _reading(controller, nav)
    _activate(nav, "Berserk", "12")
    nav.hooks["reader"][1]()
    assert session.places == [("leave", True)]
    assert window.viewport_height() == 0
    vm.close()
    assert session.places[-1][0] == "shutdown"


def test_close_saves_before_the_window_shuts_down(controller):
    vm, session, _window, _loader = _reading(controller)
    vm.close()
    assert session.places == [("shutdown", True)]


# 19
def test_r_retries_the_failed_pages_on_screen(controller):
    now, clock = _ticking()
    vm, _session, window, loader = _reading(controller, clock=clock)
    deliver(window, loader, (0, 720, 1080), failed=True)
    mark = len(loader.requests)
    ctrl = Qt.KeyboardModifier.ControlModifier.value
    assert vm.key(R, ctrl, False) is False
    assert vm.key(R, NONE, True) is False
    assert loader.requests[mark:] == []
    now[0] += 0.3
    assert vm.key(R, NONE, False) is True
    assert loader.requests[mark:] == [(0, 720, 1080)]
    vm.close()


# 20
def test_retry_never_raises(controller, monkeypatch, caplog):
    vm, _session, window, loader = _reading(controller)
    deliver(window, loader, (1, 720, 1080), failed=True)
    mark = len(loader.requests)
    vm.retry(1)
    assert loader.requests[mark:] == [(1, 720, 1080)]

    def broken(_page):
        raise RuntimeError("no page")

    monkeypatch.setattr(window, "retry", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm.retry(2)
    assert any("retry page 2" in r.getMessage() for r in caplog.records)
    vm.close()


# S101
def test_retry_asks_the_session_first_then_the_window(controller):
    vm, session, window, loader = _reading(controller)
    asked, answers = [], [False, True]
    session.retry = lambda failed_pages=False: asked.append(failed_pages) or answers.pop(0)
    deliver(window, loader, (1, 720, 1080), failed=True)
    mark = len(loader.requests)
    vm.retry(1)  # the file did not change: the page is asked again
    assert asked == [True]
    assert loader.requests[mark:] == [(1, 720, 1080)]
    deliver(window, loader, (1, 720, 1080), failed=True)
    mark = len(loader.requests)
    vm.retry(1)  # it changed: the session opens the chapter again
    assert asked == [True, True]
    assert loader.requests[mark:] == []
    assert 1 in window.failed
    vm.close()


# S101
def test_r_asks_the_session_first_then_the_pages_on_screen(controller):
    now, clock = _ticking()
    vm, session, window, loader = _reading(controller, clock=clock)
    asked, answers = [], [False, True]
    session.retry = lambda failed_pages=False: asked.append(failed_pages) or answers.pop(0)
    assert vm.key(R, NONE, False) is True
    assert asked == [False]  # no page failed
    deliver(window, loader, (0, 720, 1080), failed=True)
    mark = len(loader.requests)
    now[0] += 0.3
    assert vm.key(R, NONE, False) is True
    assert asked == [False, True]
    assert loader.requests[mark:] == []  # opened again: no page retry
    vm.close()


# ── S53: the layouts ────────────────────────────────────────────────

_K = Qt.Key
LEFT, RIGHT, SPACE = _K.Key_Left.value, _K.Key_Right.value, _K.Key_Space.value
PAGE_DOWN, PAGE_UP = _K.Key_PageDown.value, _K.Key_PageUp.value
HOME, END = _K.Key_Home.value, _K.Key_End.value
SHIFT = Qt.KeyboardModifier.ShiftModifier.value
CTRL = Qt.KeyboardModifier.ControlModifier.value


def _paged(controller, options=None, nav=None, clock=None):
    """A windowed view model on chapter 12 of Berserk (40 pages, opened
    with ``options``); writes of the configuration are recorded."""
    nav = nav or FakeNav()
    vm, session, window, loader = _windowed(controller, nav, clock)
    saves = []
    controller.config.save_later = lambda: saves.append("later")
    vm.placeRequested.connect(lambda x, y: vm.scrolled(x, y))
    vm.viewport(1100, 696, 1.0)
    _activate(nav, "Berserk", "12")
    if options is not None:
        session.options = dict(options)
    session.show(OPEN, pages=pages(40))
    return vm, session, window, saves


# 21
def test_set_layout_switches_stores_and_announces_once(controller):
    vm, session, window, saves = _paged(controller)
    seen = []
    vm.changed.connect(lambda: seen.append((vm.layout, vm.paged, vm.viewCount, vm.viewIndex)))
    vm.setLayout("single")
    assert seen == [("single", True, 40, 0)]
    assert window.mode == "single" and window.current_page == 0
    assert controller.config.get("manga")[0]["reader_mode"] == "single"
    assert saves == ["later"]
    vm.setLayout("single")
    vm.setLayout("sideways")
    assert len(seen) == 1 and saves == ["later"]
    vm.setLayout("double")
    assert seen[-1] == ("double", True, 21, 0)
    assert vm.direction == "rtl"
    vm.close()


def test_set_layout_waits_for_an_open_chapter(controller):
    vm, _session, window, _loader = _windowed(controller)
    vm.setLayout("single")
    assert window.mode == "continuous" and vm.layout == "continuous"
    assert "reader_mode" not in controller.config.get("manga")[0]
    vm.close()


def test_set_layout_never_raises(controller, monkeypatch, caplog):
    vm, _session, window, _saves = _paged(controller)

    def broken(_mode):
        raise RuntimeError("no layout")

    monkeypatch.setattr(window, "set_layout", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm.setLayout("single")
    assert any("single layout" in r.getMessage() for r in caplog.records)
    vm.close()


# ── S54: reading options, use as default, reset, the notice ─────────

# 11
def test_set_option_stores_applies_and_announces_once(controller):
    vm, session, window, saves = _paged(controller, {"mode": "single"})
    seen = []
    vm.changed.connect(lambda: seen.append((vm.fit, vm.canResetSeries)))
    vm.setOption("fit", "width")
    assert seen == [("width", True)]
    assert window.fit == "width" and session.options["fit"] == "width"
    assert controller.config.get("manga")[0]["reader_fit"] == "width"
    assert saves == ["later"]
    vm.setOption("fit", "width")
    vm.setOption("zoom", "width")
    vm.setOption("fit", "sideways")
    vm.setOption("cover_alone", "no")
    assert len(seen) == 1 and saves == ["later"]
    vm.setOption("cover_alone", False)
    assert (vm.coverAlone, window.cover_alone) == (False, False)
    vm.close()


def test_strip_options_follow(controller):
    vm, _session, window, _saves = _paged(controller)
    assert (vm.stripWidth, vm.pageGap) == ("medium", "none")
    vm.setOption("strip_width", "narrow")
    vm.setOption("page_gap", "small")
    assert (vm.stripWidth, vm.pageGap) == ("narrow", "small")
    assert window.geometry.column == 520
    vm.close()


def test_set_option_never_raises(controller, monkeypatch, caplog):
    vm, _session, window, _saves = _paged(controller)

    def broken(_changes, **_kw):
        raise RuntimeError("no options")

    monkeypatch.setattr(window, "set_options", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm.setOption("fit", "width")
    assert any("fit option" in r.getMessage() for r in caplog.records)
    vm.close()


# 12
def test_paged_open_and_direction_change_show_the_notice(controller):
    vm, _session, _window, _saves = _paged(controller, {"mode": "single"})
    assert vm.noticeText == "Right to left"
    vm.setOption("direction", "ltr")
    assert vm.noticeText == "Left to right"
    vm.close()


def test_the_strip_and_the_layout_buttons_show_no_direction(controller):
    vm, _session, _window, _saves = _paged(controller)
    assert vm.noticeText == ""
    vm.setOption("direction", "ltr")
    assert vm.noticeText == ""
    vm.setLayout("single")
    assert vm.noticeText == ""
    vm.close()


# 13
def test_use_as_default_says_so_or_shows_the_error(controller, monkeypatch):
    vm, _session, _window, _saves = _paged(controller, {"mode": "double", "fit": "width"})

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", broken)
    vm.useAsDefault()
    assert controller.toasts.shown == [("The default was not saved (OSError).", "error")]
    assert vm.noticeText == "Right to left"  # the opening's, not "Saved as default"
    written = []
    monkeypatch.setattr(controller.config, "save", lambda: written.append(1))
    vm.useAsDefault()
    assert written == [1]
    assert controller.config.get("gui.reader_view_mode") == "double"
    assert controller.config.get("reader.fit") == "width"
    assert controller.config.get("reader.cover_alone") is True
    assert vm.noticeText == "Saved as default"
    vm.close()


# 14
def test_reset_series_follows_the_defaults_again(controller):
    vm, _session, window, _saves = _paged(controller)
    controller.config.set("reader.fit", "height")
    assert vm.canResetSeries is False
    vm.setLayout("single")
    vm.setOption("fit", "width")
    assert vm.canResetSeries is True
    vm.resetSeries()
    entry = controller.config.get("manga")[0]
    assert "reader_mode" not in entry and "reader_fit" not in entry
    assert (window.mode, vm.layout, window.fit) == ("continuous", "continuous", "height")
    assert controller.config.get("gui.reader_view_mode") is None  # nothing stored
    assert vm.noticeText == "Reset to default"
    assert vm.canResetSeries is False
    vm.close()


def test_reset_in_the_same_layout_applies_the_options(controller):
    vm, _session, window, _saves = _paged(controller)
    vm.setOption("strip_width", "narrow")
    vm.resetSeries()
    assert (window.strip_width, window.geometry.column) == ("medium", 720)
    vm.close()


# 15
def test_leaving_and_another_chapter_hide_the_notice(controller):
    nav = FakeNav()
    vm, session, _window, _saves = _paged(controller, {"mode": "single"}, nav)
    assert vm.noticeText == "Right to left"
    session.show(OPENING)
    assert vm.noticeText == ""
    session.show(OPEN, pages=pages(40))
    assert vm.noticeText == "Right to left"
    nav.hooks["reader"][1]()
    assert vm.noticeText == ""
    vm.close()


# ── S55: zoom, the wheel, pinch and drag ────────────────────────────

PLUS, EQUAL, MINUS, ZERO = (_K.Key_Plus.value, _K.Key_Equal.value, _K.Key_Minus.value,
                            _K.Key_0.value)


def _zooming(controller, nav=None, options=None):
    """A windowed view model on an open 40-page chapter in the strip (or
    as ``options`` say), three lines per wheel notch and a clock the test
    moves (``vm.now``); the strip's answer to placeRequested is simulated
    and recorded in ``places``."""
    nav = nav or FakeNav()
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    session = FakeSession()
    loader = FakeLoader()
    window = PageWindow(None, loader=loader, defer=lambda _fn: None)
    now = [100.0]
    vm = ReaderViewModel(controller, nav, session=session, window=window,
                         clock=lambda: now[0], lines=lambda: 3)
    places = []
    vm.placeRequested.connect(lambda x, y: places.append((x, y)))
    vm.placeRequested.connect(lambda x, y: vm.scrolled(x, y))
    vm.viewport(1100, 696, 1.0)
    _activate(nav, "Berserk", "12")
    if options is not None:
        session.options = dict(options)
    session.show(OPEN, pages=pages(40))
    vm.now = now
    return vm, session, window, places


# 22
def test_the_zoom_values_follow_the_steps(controller):
    vm, session, window, _places = _zooming(controller)
    assert (vm.zoomText, vm.canZoomIn, vm.canZoomOut) == ("100%", True, True)
    seen = []
    vm.changed.connect(lambda: seen.append(vm.zoomText))
    vm.zoomIn()
    assert seen == ["110%"] and window.zoom == pytest.approx(1.1)
    vm.zoomOut()
    vm.zoomOut()
    assert seen == ["110%", "100%", "90%"]
    for _ in range(4):
        vm.zoomOut()
    assert (vm.zoomText, vm.canZoomOut, vm.canZoomIn) == ("50%", False, True)
    session.show(OPENING)
    assert (vm.canZoomIn, vm.canZoomOut) == (False, False)
    vm.close()


# 23
def test_the_zoom_keys(controller):
    vm, _session, _window, _places = _zooming(controller)
    assert vm.key(PLUS, NONE, False) is True
    assert vm.key(EQUAL, SHIFT, True) is True  # any modifiers, held or not
    assert vm.zoomText == "125%"
    assert vm.key(MINUS, NONE, False) is True
    assert vm.zoomText == "110%"
    assert vm.key(ZERO, NONE, False) is False
    assert vm.key(ZERO, CTRL, False) is True
    assert vm.zoomText == "100%"
    vm.close()


# 24
def test_ctrl_wheel_zooms_at_the_pointer(controller):
    vm, _session, window, _places = _zooming(controller)
    vm.scrolled(0, 5000)
    geometry = window.geometry
    page = 4  # under the pointer at y 300: 5300 is on page 4 (4320-5400)
    before = (5000 + 300 - geometry.offsets[page]) / geometry.heights[page]
    vm.wheel(0, 120, 0, 0, CTRL, 500, 300)
    assert vm.zoomText == "110%"
    geometry = window.geometry
    after = (window.y + 300 - geometry.offsets[page]) / geometry.heights[page]
    assert abs(after - before) * geometry.heights[page] <= 2
    meta = Qt.KeyboardModifier.MetaModifier.value
    vm.wheel(0, 60, 0, 0, meta, 500, 300)
    vm.wheel(0, 60, 0, 0, meta, 500, 300)  # two half notches: one step
    assert vm.zoomText == "125%"
    vm.close()


def test_a_plain_wheel_scrolls_as_the_users_move(controller):
    vm, session, window, places = _zooming(controller)
    vm.wheel(0, -120, 0, 0, NONE, 500, 300)
    assert places[-1] == (0.0, 60.0)  # three lines of 20 px
    assert window.y == 60 and session.autosaves == 0
    vm.wheel(0, 0, 0, -700, NONE, 500, 300)  # a touchpad's pixels
    assert places[-1] == (0.0, 760.0)
    assert session.autosaves == 1  # a viewport height from the base
    count = len(places)
    vm.wheel(0, 240, 0, 0, NONE, 500, 300)
    vm.wheel(0, 120, 0, 0, NONE, 500, 300)
    assert places[count:] == [(0.0, 640.0), (0.0, 580.0)]  # two notches, then one
    vm.wheel(0, 9000, 0, 0, NONE, 500, 300)  # clamped at the top
    vm.wheel(0, 120, 0, 0, NONE, 500, 300)  # nothing to move
    assert places[-1] == (0.0, 0.0) and window.y == 0
    vm.close()


# 25
def test_a_pinch_zooms_to_the_nearest_rung(controller):
    vm, _session, _window, _places = _zooming(controller)
    vm.pinchStarted()
    vm.pinch(1.3, 500, 300)
    vm.pinchEnded()
    assert vm.zoomText == "125%"
    vm.close()


# 26
def test_a_drag_pans_from_where_it_began(controller):
    vm, _session, window, places = _zooming(controller)
    vm.panned(-20, -30)
    assert places == [(0.0, 0.0)]  # the open's own place only
    vm.panStarted()
    vm.panned(-20, -30)
    assert places[-1] == (0.0, 30.0)  # the strip fits the width: x stays
    vm.panned(-20, -90)
    assert places[-1] == (0.0, 90.0)
    vm.panEnded()
    vm.panned(-20, -300)
    assert places[-1] == (0.0, 90.0) and window.y == 90
    vm.close()


# 27
def test_entering_sets_100_and_another_chapter_keeps_the_zoom(controller):
    nav = FakeNav()
    vm, session, window, _places = _zooming(controller, nav)
    vm.zoomIn()
    _activate(nav, "Berserk", "13")  # from inside the reader
    session.show(OPEN, pages=pages(40))
    assert vm.zoomText == "110%"
    nav.hooks["reader"][1]()
    _activate(nav, "Berserk", "13")
    session.show(OPEN, pages=pages(40))
    assert window.zoom == 1.0 and vm.zoomText == "100%"
    vm.close()


def test_a_zoom_on_a_failed_chapter_changes_the_label_only(controller):
    vm, session = _make(controller)
    session.show(FAILED, failure="Could not load chapter 12 images.")
    vm.zoomIn()
    assert (vm.zoomText, vm.canZoomIn, vm.canZoomOut) == ("110%", False, False)
    assert vm.page_window.geometry is None
    vm.close()


def test_nothing_moves_before_the_chapter_is_open(controller):
    vm, session = _make(controller)
    places = []
    vm.placeRequested.connect(lambda x, y: places.append((x, y)))
    vm.wheel(0, -120, 0, 0, NONE, 10, 10)
    vm.wheel(0, 120, 0, 0, CTRL, 10, 10)
    vm.pinchStarted()
    vm.pinch(2.0, 10, 10)
    vm.panStarted()
    vm.panned(5, 5)
    assert places == [] and vm.zoomText == "100%"
    vm.close()


# 28
def test_the_input_slots_never_raise(controller, monkeypatch, caplog):
    vm, _session, window, _places = _zooming(controller)

    def broken(*_args, **_kw):
        raise RuntimeError("broken")

    for name in ("step_zoom", "set_zoom", "clamp"):
        monkeypatch.setattr(window, name, broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        vm.zoomIn()
        vm.zoomOut()
        vm.wheel(0, 120, 0, 0, CTRL, 10, 10)
        vm.wheel(0, -120, 0, 0, NONE, 10, 10)
        vm.pinchStarted()
        vm.pinch(2.0, 10, 10)
        vm.panStarted()
        vm.panned(5, 5)
        assert vm.key(PLUS, NONE, False) is False
    messages = " ".join(r.getMessage() for r in caplog.records)
    for text in ("zoom in", "zoom out", "take the wheel", "take the pinch",
                 "follow the drag", "Reader key"):
        assert text in messages
    vm.close()


# ── S56: the key map, wheel turns, click zones, mouse buttons ───────

DOWN, UP = _K.Key_Down.value, _K.Key_Up.value
LETTER = {name: getattr(_K, f"Key_{name}").value for name in "BWHONPGF"}
F11 = _K.Key_F11.value


# S56-11
def test_reading_keys_turn_right_to_left(controller):
    vm, session, _window, _saves = _paged(controller, {"mode": "single"})
    assert (vm.layout, vm.direction, vm.viewIndex) == ("single", "rtl", 0)
    assert vm.key(LEFT, NONE, False) is True  # forward under right to left
    assert vm.viewIndex == 1 and session.autosaves == 1
    assert vm.key(RIGHT, NONE, False) is True
    assert vm.viewIndex == 0 and session.autosaves == 2
    assert vm.key(RIGHT, NONE, False) is True  # used, though it cannot move
    assert vm.viewIndex == 0 and session.autosaves == 2
    assert vm.key(PAGE_DOWN, NONE, True) is True  # auto-repeat turns too
    assert vm.key(SPACE, NONE, False) is True  # the page fits: Space turns
    assert vm.viewIndex == 2
    assert vm.key(SPACE, SHIFT, False) is True
    assert vm.key(PAGE_UP, NONE, False) is True
    assert vm.viewIndex == 0
    assert vm.key(END, NONE, False) is True
    assert vm.viewIndex == 39
    assert vm.key(HOME, NONE, False) is True
    assert vm.viewIndex == 0
    assert vm.key(LEFT, CTRL, False) is True  # the reading keys ignore modifiers
    assert vm.viewIndex == 1 and session.autosaves == 9
    vm.close()


def test_reading_keys_turn_left_to_right_and_page_up_lands_at_the_bottom(controller):
    options = {"mode": "single", "fit": "width", "direction": "ltr"}
    vm, session, window, _saves = _paged(controller, options)
    assert vm.key(RIGHT, NONE, False) is True
    assert vm.viewIndex == 1 and window.y == 0
    assert vm.key(LEFT, NONE, False) is True
    assert vm.viewIndex == 0
    assert vm.key(RIGHT, NONE, False) is True
    assert vm.key(PAGE_UP, NONE, False) is True  # at the top: back, to the bottom
    assert vm.viewIndex == 0 and window.y == pytest.approx(window.maximum())
    assert vm.key(DOWN, NONE, False) is True  # at the bottom: Down never turns
    assert vm.viewIndex == 0
    assert vm.key(UP, NONE, False) is True
    assert window.y == pytest.approx(window.maximum() - 348)
    assert session.autosaves == 4
    vm.close()


# S56-12
def test_reading_keys_scroll_the_strip_as_the_users_move(controller):
    vm, session, window, _loader = _reading(controller)
    places = []
    vm.placeRequested.connect(lambda x, y: places.append((x, y)))
    assert vm.key(SPACE, NONE, False) is True
    assert vm.key(PAGE_DOWN, NONE, False) is True
    assert vm.key(DOWN, NONE, False) is True
    assert places == [(0.0, 591.0), (0.0, 1182.0), (0.0, 1530.0)]
    assert vm.key(UP, NONE, True) is True
    assert vm.key(SPACE, SHIFT, False) is True
    assert window.y == pytest.approx(591)
    assert vm.key(END, NONE, False) is True
    assert window.y == pytest.approx(window.maximum())
    assert vm.key(HOME, NONE, False) is True
    assert window.y == 0
    count = len(places)
    assert vm.key(LEFT, NONE, False) is True
    assert vm.key(RIGHT, NONE, False) is True  # the strip fits: nothing to pan
    assert places[count:] == [] and window.x == 0
    assert session.autosaves >= 1  # the user's moves of a screen and more
    vm.close()


# S56-13 (TestPagedFit::test_fit_keys_change_and_remember_the_fit)
def test_fit_keys_change_and_remember_the_fit(controller, caplog):
    now, clock = _ticking()
    vm, session, window, _saves = _paged(controller, {"mode": "single"}, clock=clock)
    seen = []
    vm.changed.connect(lambda: seen.append(vm.fit))
    for letter, fit in (("W", "width"), ("H", "height"), ("O", "original"), ("B", "page")):
        with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
            assert vm.key(LETTER[letter], NONE, False) is True
        # key() logs and swallows a failure; none may have happened.
        assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []
        assert window.fit == fit and session.options["fit"] == fit
        assert controller.config.get("manga")[0]["reader_fit"] == fit
    assert seen == ["width", "height", "original", "page"]
    # M4-3: each key says the fit in the View menu's words; the fit
    # already set changes nothing and says nothing new.
    vm.key(LETTER["W"], NONE, False)
    assert vm.noticeText == "Fit: Width"
    vm.key(LETTER["B"], NONE, False)
    assert vm.noticeText == "Fit: Page"
    vm.setOption("direction", "ltr")
    now[0] += 0.3
    vm.key(LETTER["B"], NONE, False)
    assert vm.noticeText == "Left to right"
    assert vm.key(LETTER["W"], CTRL, False) is False
    assert vm.key(LETTER["W"], NONE, True) is False
    vm.setLayout("continuous")
    shown = vm.noticeText
    now[0] += 0.3
    assert vm.key(LETTER["W"], NONE, False) is True  # the strip has no fit
    assert window.fit == "page"
    assert vm.noticeText == shown
    vm.close()


# S56-14: every letter of the map has a handler now (N and P since S57,
# G since S58, F and F11 since S60). The fullscreen keys are used and
# never turn, change the layout or the fit (S60:
# test_reader_fullscreen_vm.py).
def test_the_fullscreen_keys_are_used_and_never_turn(controller):
    now, clock = _ticking()
    vm, _session, _window, _saves = _paged(controller, {"mode": "single"}, clock=clock)
    before = (vm.layout, vm.fit)
    for key in (LETTER["F"], F11):
        assert vm.key(key, NONE, False) is True
        assert vm.fullscreen is True
        now[0] += 0.3
        assert vm.key(key, NONE, False) is True
        assert vm.fullscreen is False
    assert vm.viewIndex == 0
    assert (vm.layout, vm.fit) == before
    vm.close()


# S56-15 (TestClicks::test_zones_follow_the_visual_direction)
def test_zones_follow_the_visual_direction(controller):
    vm, session, _window, _saves = _paged(controller, {"mode": "single"})
    vm.clicked(90, 900, NONE)  # the left third reads forward right to left
    assert vm.viewIndex == 1 and session.autosaves == 1
    vm.clicked(810, 900, NONE)
    assert vm.viewIndex == 0
    vm.clicked(450, 900, NONE)
    vm.clicked(90, 900, SHIFT)  # a modifier: no turn
    assert vm.viewIndex == 0 and session.autosaves == 2
    vm.setOption("direction", "ltr")
    vm.clicked(810, 900, NONE)
    assert vm.viewIndex == 1
    vm.clicked(90, 900, NONE)
    assert vm.viewIndex == 0
    vm.close()


def test_click_zones_off_and_continuous_never_turn(controller):
    vm, _session, window, _saves = _paged(controller, {"mode": "single"})
    controller.config.set("reader.click_zones", False)
    vm.clicked(90, 900, NONE)
    assert vm.viewIndex == 0
    controller.config.set("reader.click_zones", True)
    vm.setLayout("continuous")
    places = []
    vm.placeRequested.connect(lambda x, y: places.append((x, y)))
    vm.clicked(90, 900, NONE)
    vm.clicked(810, 900, NONE)
    assert places == [] and window.y == 0
    vm.close()


# S56-16 (test_mouse_back_and_forward_turn_but_never_cross, the turning part)
def test_mouse_back_and_forward_turn(controller):
    vm, session, _window, _saves = _paged(controller, {"mode": "single"})
    vm.mouseTurn(1)
    assert vm.viewIndex == 1
    vm.mouseTurn(-1)
    vm.mouseTurn(-1)  # the first view: nothing
    assert vm.viewIndex == 0 and session.autosaves == 2
    vm.key(END, NONE, False)
    vm.mouseTurn(1)
    assert vm.viewIndex == 39
    vm.setLayout("continuous")
    places = []
    vm.placeRequested.connect(lambda x, y: places.append((x, y)))
    vm.mouseTurn(1)
    assert places == []
    vm.close()


# S56-17
def test_the_paged_wheel_turns_at_the_edge(controller):
    options = {"mode": "single", "fit": "width", "direction": "ltr"}
    vm, session, window, places = _zooming(controller, options=options)
    vm.wheel(0, -120, 0, 0, NONE, 500, 300)  # the tall page scrolls first
    assert vm.viewIndex == 0 and places[-1] == (0.0, 60.0)
    vm.key(RIGHT, NONE, False)
    vm.now[0] += 1
    vm.wheel(0, 120, 0, 0, NONE, 500, 300)  # at the top: back, to the bottom
    assert vm.viewIndex == 0 and window.y == pytest.approx(window.maximum())
    vm.wheel(0, 120, 0, 0, CTRL, 500, 300)
    assert vm.zoomText == "110%"
    vm.close()


def test_a_notch_over_a_fitting_page_turns(controller):
    vm, session, _window, _places = _zooming(controller, options={"mode": "single"})
    vm.wheel(0, -120, 0, 0, NONE, 500, 300)
    assert vm.viewIndex == 1 and session.autosaves == 1
    vm.wheel(0, -120, 0, 0, NONE, 500, 300)  # a notch each: one turn each
    assert vm.viewIndex == 2
    vm.now[0] += 1
    vm.wheel(-120, -40, 0, 0, NONE, 500, 300)  # mostly sideways: never a turn
    assert vm.viewIndex == 2
    vm.close()


# S56-18
def test_click_zones_value(controller):
    vm, session = _make(controller)
    assert vm.clickZones is False
    vm.close()
    vm, session, _window, _saves = _paged(controller, {"mode": "single"})
    assert vm.clickZones is True
    vm.setLayout("continuous")
    assert vm.clickZones is False
    controller.config.set("reader.click_zones", False)
    vm.setLayout("double")
    assert vm.clickZones is False
    controller.config.set("reader.click_zones", True)
    session.show(OPENING)
    assert vm.clickZones is False
    vm.close()


# M4-8: a paged chapter announces clickZones true with its first open
# values (a false one in use came from the strip, which has none).
def test_click_zones_hold_from_the_first_open(controller):
    nav = FakeNav()
    vm, session, _window, _loader = _windowed(controller, nav)
    seen = []
    vm.changed.connect(lambda: seen.append((vm.state, vm.layout, vm.clickZones)))
    vm.viewport(1100, 696, 1.0)
    _activate(nav, "Berserk", "12")
    session.options = {"mode": "single"}
    session.show(OPEN, pages=pages(40))
    opened = [entry for entry in seen if entry[0] == "open"]
    assert opened and all(entry[1:] == ("single", True) for entry in opened)
    vm.setLayout("continuous")
    assert seen[-1] == ("open", "continuous", False)
    vm.close()


# S56-19
def test_keys_clicks_and_buttons_never_raise(controller, monkeypatch, caplog):
    vm, _session, window, _saves = _paged(controller, {"mode": "single"})

    def broken(*_args, **_kw):
        raise RuntimeError("broken")

    monkeypatch.setattr(window, "step", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert vm.key(LEFT, NONE, False) is False
        vm.clicked(90, 900, NONE)
        vm.mouseTurn(1)
    messages = " ".join(r.getMessage() for r in caplog.records)
    for text in ("Reader key", "take the click", "turn by the mouse"):
        assert text in messages
    vm.close()


# ── S59: the removals after reading at close ───────────────────────

class FakeRemovals:
    def __init__(self, order, waiting=True):
        self.order = order
        self.waiting = waiting

    def finish(self, *, saved):
        self.order.append(("finish", saved))


def _closing(controller, monkeypatch, flushed=True, waiting=True):
    order = []
    vm, session = _make(controller)
    session.removals = FakeRemovals(order, waiting)
    shutdown, window_shutdown = session.shutdown, vm._window.shutdown
    monkeypatch.setattr(session, "shutdown", lambda: (order.append("session"), shutdown()))
    monkeypatch.setattr(vm._window, "shutdown",
                        lambda: (order.append("window"), window_shutdown()))
    monkeypatch.setattr(controller.state, "flush_pending",
                        lambda *_a, **_kw: order.append("flush") or flushed)
    return vm, order


# S59-19 (test_close_removes_before_the_final_state_flush)
def test_close_removes_before_the_final_state_flush(controller, monkeypatch):
    vm, order = _closing(controller, monkeypatch)
    vm.close()
    assert order == ["session", "window", "flush", ("finish", True)]


# S59-20 (test_closing_without_saving_the_settings_still_removes_the_chapter is
# the controller's; here: a state that cannot be saved keeps the chapter)
def test_close_with_a_failed_save_keeps_the_chapter(controller, monkeypatch):
    vm, order = _closing(controller, monkeypatch, flushed=False)
    vm.close()
    assert order == ["session", "window", "flush", ("finish", False)]
    vm, order = _closing(controller, monkeypatch)
    monkeypatch.setattr(controller.state, "load_error", "broken")
    vm.close()
    assert order == ["session", "window", ("finish", False)]  # not even a flush


def test_close_without_a_removal_saves_nothing_extra(controller, monkeypatch):
    vm, order = _closing(controller, monkeypatch, waiting=False)
    vm.close()
    assert order == ["session", "window", ("finish", True)]


# ── S119: a size that changes while it is announced ────────────────────

def _deliveries(vm, nest=None):
    """What the view sees: ("geometry", depth, contentHeight) per size
    delivery and ("place", y) per place; ``nest(n)`` runs inside the n-th
    size delivery, as QML writing contentHeight can change the panel."""
    seen = []
    depth = [0]

    def on_geometry():
        depth[0] += 1
        try:
            seen.append(("geometry", depth[0], vm.property("contentHeight")))
            if nest is not None:
                nest(sum(1 for item in seen if item[0] == "geometry"))
        finally:
            depth[0] -= 1

    vm.geometryChanged.connect(on_geometry)
    vm.placeRequested.connect(lambda _x, y: seen.append(("place", y)))
    return seen


def test_a_size_changed_while_announced_follows_that_delivery(controller):
    vm, _session, window, _loader = _reading(controller)
    vm.scrolled(0, window.maximum())  # at the bottom, the panel arriving

    def nest(n):
        if n == 1:
            vm.panelHeight(200)  # the panel grows while QML writes the size

    seen = _deliveries(vm, nest)
    vm.panelHeight(100)
    sizes = [item for item in seen if item[0] == "geometry"]
    assert [depth for _kind, depth, _height in sizes] == [1, 1]  # never nested
    assert sizes[-1][2] == window.content_height  # the last size reached the view
    # Each place after the size it belongs to: still the bottom.
    assert [item[0] for item in seen] == ["geometry", "geometry", "place", "place"]
    assert [item[1] for item in seen[2:]] == [window.maximum()] * 2
    assert window.at_bottom()
    vm.close()


def test_a_place_without_a_waiting_size_goes_out_at_once(controller):
    vm, _session, window, _loader = _reading(controller)

    def nest(n):
        if n == 1:
            window.place_requested.emit(0.0, 50.0)

    seen = _deliveries(vm, nest)
    vm.panelHeight(100)
    assert [item[0] for item in seen][:2] == ["geometry", "place"]
    assert seen[1] == ("place", 50.0)
    assert vm._place_waiting is None
    vm.close()


def test_a_size_that_keeps_changing_stops_after_the_rounds(controller, caplog):
    vm, _session, window, _loader = _reading(controller)
    nesting = [True]

    def nest(n):
        if nesting[0]:
            vm.panelHeight(200 if n % 2 else 300)

    seen = _deliveries(vm, nest)
    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        vm.panelHeight(100)
    warnings = [r for r in caplog.records if "kept changing" in r.getMessage()]
    assert len(warnings) == 1
    assert sum(1 for item in seen if item[0] == "geometry") == ANNOUNCE_ROUNDS
    assert vm._place_waiting is None
    nesting[0] = False
    seen.clear()
    vm.panelHeight(50)
    assert [item[0] for item in seen if item[0] == "geometry"] == ["geometry"]
    assert seen[0][2] == window.content_height
    vm.close()


@pytest.mark.qt_no_exception_capture
def test_a_failing_size_delivery_leaves_no_announcement_behind(controller):
    vm, _session, window, _loader = _reading(controller)
    broken = [True]

    def nest(_n):
        if broken[0]:
            broken[0] = False
            vm.panelHeight(200)
            raise RuntimeError("a broken view")

    seen = _deliveries(vm, nest)
    vm.panelHeight(100)
    assert vm._place_waiting is None
    assert not vm._geometry_announcing and not vm._geometry_again
    seen.clear()
    vm.panelHeight(50)  # the next size still goes out, once
    assert [item for item in seen if item[0] == "geometry"] == [
        ("geometry", 1, window.content_height)]
    vm.close()


def test_a_size_changed_while_announced_still_disarms(controller, monkeypatch):
    vm, _session, _window, _loader = _reading(controller)
    disarms = []
    monkeypatch.setattr(vm._turning, "disarm", lambda: disarms.append("disarm"))
    nested = []

    def nest(n):
        if n == 1:
            before = len(disarms)
            vm.panelHeight(200)
            nested.append(len(disarms) - before)

    _deliveries(vm, nest)
    vm.panelHeight(100)
    assert nested and nested[0] >= 1  # the nested relayout drops the arming
    vm.close()
