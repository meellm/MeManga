"""The reader view-model's fullscreen (the widget reader's
``test_reader_fullscreen.py``): F, F11, the button and Esc, every way out
through one path, the window state from outside (late, minimised),
the credit line, the pins, the notice, nothing read, chapter changes,
the fit, the pointer while windowed, close, and no chrome. A fake
chrome, a fake poll timer and a clock the test moves."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import QObject, Qt, Signal

from memanga.gui.quick.reader.fullscreen import NOTICE
from memanga.gui.quick.reader.session import FAILED, OPEN, OPENING
from memanga.gui.quick.reader.window import PageWindow
from memanga.gui.quick.viewmodels.reader import ReaderViewModel

from .conftest import FakeNav
from .reader.page_fakes import FakeLoader, pages
from .test_reader_vm import ESC, LIBRARY, NONE, FakeSession, _activate

_K = Qt.Key
F, F11, N = _K.Key_F.value, _K.Key_F11.value, _K.Key_N.value
CTRL = Qt.KeyboardModifier.ControlModifier.value
HEIGHT = 750.0
# Seconds between two presses of one key: more than the held gap.
AGAIN = 0.3


class FakeChrome(QObject):
    """The window part: ``calls`` records ``setFullscreen``; with
    ``applies`` the window takes the state at once (else the test reports
    it with ``report``)."""

    changed = Signal()

    def __init__(self, applies=True):
        super().__init__()
        self.fullscreen = self.minimized = self.maximized = False
        self.applies = applies
        self.calls = []

    def setFullscreen(self, on):  # noqa: N802 (the slot's name)
        self.calls.append(on)
        if self.applies:
            self.report(fullscreen=on)

    def report(self, **states):
        for name, value in states.items():
            setattr(self, name, value)
        self.changed.emit()


class FakeTimer(QObject):
    timeout = Signal()

    def __init__(self):
        super().__init__()
        self.active, self.interval, self.single = False, None, None

    def setInterval(self, ms):  # noqa: N802
        self.interval = ms

    def setSingleShot(self, on):  # noqa: N802
        self.single = on

    def start(self):
        self.active = True

    def stop(self):
        self.active = False


def _reader(controller, *, chrome=True, applies=True, options=None, neighbours=None):
    """A view model on chapter 12 of Berserk (40 pages), opened, the
    body 1100 x 650."""
    nav = FakeNav()
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    session = FakeSession()
    window = PageWindow(None, loader=FakeLoader(), defer=lambda _fn: None)
    now, timer = [100.0], FakeTimer()
    fake = FakeChrome(applies) if chrome else None
    vm = ReaderViewModel(controller, nav, session=session, window=window,
                         clock=lambda: now[0], lines=lambda: 3, defer=lambda _fn: None,
                         chrome=fake, fs_timer=timer)
    vm.placeRequested.connect(lambda x, y: vm.scrolled(x, y))
    vm.viewport(1100, 650, 1.0)
    _activate(nav, "Berserk", "12")
    if options is not None:
        session.options = dict(options)
    session.neighbours = dict(neighbours or {})
    session.show(OPEN, pages=pages(40, 800, 1200))
    return SimpleNamespace(vm=vm, session=session, window=window, nav=nav, now=now,
                           timer=timer, chrome=fake)


def _press(r, key, modifiers=NONE, held=False, after=0.0):
    """A press ``after`` seconds; the same key again within a moment is
    held (S118), so a second press comes ``after=AGAIN``."""
    r.now[0] += after
    return r.vm.key(key, modifiers, held)


def _on(r):
    return r.vm.property("fullscreen")


def _rest(r, seconds=3.0):
    """The pointer rests mid-page for ``seconds``, then the poll runs."""
    r.vm.fullscreenPointer(500, 300, True, HEIGHT)
    r.now[0] += seconds
    r.timer.timeout.emit()


def _all_off(r):
    return (_on(r), r.vm.property("barsShown"), r.vm.property("cursorHidden")) == (
        False, False, False)


# S60-10
def test_f_enters_and_leaves_a_normal_window(controller):
    r = _reader(controller)
    assert _press(r, F) is True
    assert _on(r) is True
    assert r.chrome.calls == [True]
    assert r.vm.property("noticeText") == NOTICE
    assert r.timer.active is True and r.timer.interval == 100 and r.timer.single is False
    assert _press(r, F, after=AGAIN) is True
    assert _on(r) is False
    assert r.chrome.calls == [True, False]
    assert r.vm.property("noticeText") == ""
    assert r.timer.active is False
    r.vm.close()


# S60-11 (test_the_button_is_checked_by_the_state)
def test_f11_and_the_button_do_the_same(controller):
    r = _reader(controller)
    assert _press(r, F11) is True
    assert _on(r) is True
    r.vm.toggleFullscreen()
    assert _on(r) is False
    r.vm.toggleFullscreen()
    assert _on(r) is True
    assert _press(r, F11, after=AGAIN) is True
    assert _on(r) is False
    assert r.chrome.calls == [True, False, True, False]
    r.vm.close()


# S60-12
def test_held_keys_and_ctrl_f_do_nothing(controller):
    r = _reader(controller)
    assert _press(r, F, held=True) is False
    assert _press(r, F11, held=True) is False
    assert _press(r, F, CTRL) is False
    assert _press(r, F11, CTRL) is False
    assert _on(r) is False and r.chrome.calls == []
    r.vm.close()


# S118: a repeat without its flag (X11) is told by the time
def test_f_again_within_a_moment_is_held(controller):
    r = _reader(controller)
    assert _press(r, F) is True
    assert _press(r, F, after=0.04) is False
    assert _on(r) is True and r.chrome.calls == [True]
    r.vm.close()


def test_esc_again_within_a_moment_leaves_only_fullscreen(controller):
    r = _reader(controller)
    _press(r, F, after=AGAIN)
    assert _press(r, ESC, after=AGAIN) is True
    assert _press(r, ESC, after=0.04) is False
    assert _on(r) is False and r.nav.calls == []
    r.vm.close()


# S60-13 (test_field_then_fullscreen_then_the_reader; the field closes
# itself in QML)
def test_esc_leaves_fullscreen_before_the_reader(controller):
    r = _reader(controller)
    _press(r, F)
    assert _press(r, ESC) is True
    assert _on(r) is False
    assert r.nav.calls == []
    assert _press(r, ESC, after=AGAIN) is True
    assert r.nav.calls == [("back",)]
    r.vm.close()


# S60-14
def test_every_way_out_restores_the_window(controller):
    ways = {
        "F": lambda r: _press(r, F),
        "F11": lambda r: _press(r, F11),
        "Esc": lambda r: _press(r, ESC),
        "the button": lambda r: r.vm.toggleFullscreen(),
        "leaving the reader": lambda r: r.nav.hooks["reader"][1](),
    }
    for name, leave in ways.items():
        r = _reader(controller)
        _press(r, F)
        _rest(r)
        assert r.vm.property("cursorHidden") is True, name
        leave(r)
        assert r.chrome.calls == [True, False], name
        assert _all_off(r), name
        assert r.timer.active is False, name
        r.vm.close()


# S60-15
def test_left_from_outside_keeps_that_state(controller):
    r = _reader(controller)
    _press(r, F)
    r.chrome.report(fullscreen=False)
    assert _all_off(r)
    assert r.chrome.calls == [True]
    assert r.vm.property("noticeText") == ""
    r.vm.close()


# S60-16
def test_a_late_fullscreen_state_is_waited_for(controller):
    r = _reader(controller, applies=False)
    _press(r, F)
    r.chrome.report()  # another change, the state not applied yet
    assert _on(r) is True
    r.chrome.report(fullscreen=True)
    assert _on(r) is True
    r.chrome.report(fullscreen=False)
    assert _on(r) is False
    assert r.chrome.calls == [True]
    r.vm.close()


# S60-17
def test_minimizing_keeps_fullscreen(controller):
    r = _reader(controller)
    _press(r, F)
    r.chrome.report(fullscreen=False, minimized=True)
    assert _on(r) is True
    r.chrome.report(fullscreen=True, minimized=False)
    assert _on(r) is True
    assert r.chrome.calls == [True]
    r.vm.close()


# S60-18 (test_hidden_in_fullscreen_and_back_as_the_network_is, the credit)
def test_the_credit_is_hidden_in_fullscreen_and_back(controller):
    r = _reader(controller)
    r.session.show(OPEN, credit="Scans by a group")
    assert r.vm.property("creditText") == "Scans by a group"
    _press(r, F)
    assert r.vm.property("creditText") == ""
    _press(r, F, after=AGAIN)
    assert r.vm.property("creditText") == "Scans by a group"
    r.vm.close()


# S60-19
def test_a_chapter_that_cannot_open_keeps_the_bars(controller):
    r = _reader(controller)
    r.session.show(FAILED, failure="The chapter file is damaged.")
    assert _press(r, F) is True
    assert r.vm.property("barsShown") is True
    _rest(r, 5)
    assert r.vm.property("barsShown") is True
    assert r.vm.property("cursorHidden") is False
    r.vm.close()


# Entering asks QML for the pointer once, after ``changed`` is delivered:
# an answer while QML still takes ``changed`` would loop on ``fullscreen``.
def test_entering_asks_for_the_pointer_after_its_values(controller):
    r = _reader(controller)
    seen = []
    r.vm.changed.connect(lambda: seen.append(("changed", _on(r))))
    r.vm.pointerWanted.connect(lambda: seen.append(("pointer", _on(r))))
    r.vm.pointerWanted.connect(lambda: r.vm.fullscreenPointer(500, 300, True, HEIGHT))
    _press(r, F)
    pointers = [i for i, (what, _on_now) in enumerate(seen) if what == "pointer"]
    assert len(pointers) == 1 and seen[pointers[0]] == ("pointer", True)
    assert ("changed", True) in seen[:pointers[0]]
    # The answer counts: the pointer rests, so the cursor hides.
    r.now[0] += 3
    r.timer.timeout.emit()
    assert r.vm.property("cursorHidden") is True
    _press(r, F)  # leaving asks nothing
    assert [what for what, _on_now in seen].count("pointer") == 1
    r.vm.close()


def test_a_change_asked_while_announcing_follows_it(controller):
    """QML answering ``changed`` (a focus change pins the bars) gets a
    second ``changed`` after the first is delivered, never inside it."""
    r = _reader(controller)
    seen = []
    depth = [0]

    def changed():
        depth[0] += 1
        seen.append((depth[0], _on(r), r.vm.property("barsShown")))
        if _on(r) and not r.vm.property("barsShown"):
            r.vm.barsPinned(True)
        depth[0] -= 1

    r.vm.changed.connect(changed)
    _press(r, F)
    assert seen == [(1, True, False), (1, True, True)]
    assert r.vm.property("barsShown") is True
    r.vm.close()


# S60-20
def test_the_page_field_and_a_held_slider_keep_them(controller):
    r = _reader(controller)
    _press(r, F)
    _rest(r, 0)
    assert r.vm.property("barsShown") is False
    r.vm.barsPinned(True)
    assert r.vm.property("barsShown") is True  # at once
    _rest(r, 5)
    assert r.vm.property("barsShown") is True
    r.vm.barsPinned(False)
    r.now[0] += 1.4
    r.timer.timeout.emit()
    assert r.vm.property("barsShown") is True
    r.now[0] += 0.2
    r.timer.timeout.emit()
    assert r.vm.property("barsShown") is False
    r.vm.close()


def test_the_open_menu_keeps_them(controller):
    r = _reader(controller)
    r.vm.barsPinned(True)  # the menu opened while windowed
    _press(r, F)
    assert r.vm.property("barsShown") is True
    r.vm.close()


# S60-21
def test_another_notice_stays_and_follows_the_leave(controller):
    r = _reader(controller)
    _press(r, F)
    r.vm.notice.show("Saved as default")
    _press(r, F, after=AGAIN)
    assert r.vm.property("noticeText") == "Saved as default"
    r.vm.close()


def test_disarm_keeps_the_fullscreen_notice(controller):
    r = _reader(controller)
    _press(r, F)
    r.vm.pointerPressed()  # drops the strip's arming and its notice only
    assert r.vm.property("noticeText") == NOTICE
    r.vm.close()


def test_a_quick_leave_takes_the_entry_notice(controller):
    r = _reader(controller)
    _press(r, F)
    _press(r, ESC)
    assert r.vm.property("noticeText") == ""
    r.vm.close()


# S60-22
def test_entering_and_leaving_never_read(controller):
    r = _reader(controller)
    _press(r, F)
    r.vm.viewport(1100, 750, 1.0)  # the body takes the window
    _press(r, F, after=AGAIN)
    r.vm.viewport(1100, 650, 1.0)
    assert r.session.marks == 0 and r.session.autosaves == 0
    r.vm.close()


def test_leaving_the_reader_from_fullscreen_keeps_it_unread(controller):
    r = _reader(controller)
    _press(r, F)
    r.vm.viewport(1100, 750, 1.0)
    r.nav.hooks["reader"][1]()
    assert r.session.marks == 0 and r.session.autosaves == 0
    assert r.session.calls[-1] == ("leave",)
    r.vm.close()


# S60-23
def test_n_a_crossing_and_the_panel_keep_it(controller):
    r = _reader(controller, neighbours={+1: "13", -1: "11"})
    _press(r, F)
    assert _press(r, N) is True
    assert ("openReader", "Berserk", "13") in r.nav.calls
    _activate(r.nav, "Berserk", "13")  # the reader stays the page
    r.session.show(OPEN, chapter="13", pages=pages(20, 800, 1200))
    assert _on(r) is True
    r.vm.previousChapter()
    assert ("openReader", "Berserk", "11") in r.nav.calls
    assert _on(r) is True and r.chrome.calls == [True]
    r.vm.close()


def test_a_chapter_still_opening_keeps_it(controller):
    r = _reader(controller)
    _press(r, F)
    r.session.show(OPENING, chapter="13", notice=True)
    assert _on(r) is True
    assert _press(r, F, after=AGAIN) is True  # every state
    assert _on(r) is False
    r.vm.close()


# S60-24
def test_f_never_changes_the_fit(controller):
    r = _reader(controller, options={"mode": "single", "direction": "ltr"})
    fit, entry = r.vm.property("fit"), dict(controller.config.get("manga")[0])
    _press(r, F)
    _press(r, F, after=AGAIN)
    assert r.vm.property("fit") == fit
    assert controller.config.get("manga")[0] == entry
    r.vm.close()


# S60-25
def test_the_pointer_is_ignored_while_windowed(controller):
    r = _reader(controller)
    r.vm.fullscreenPointer(500, 10, True, HEIGHT)
    r.now[0] += 5
    r.vm.fullscreenPointer(500, 10, True, HEIGHT)
    assert _all_off(r)
    _press(r, F)
    assert r.vm.property("barsShown") is False  # no pointer carried in
    r.vm.close()


def test_a_press_and_a_drag_show_the_cursor(controller):
    r = _reader(controller)
    _press(r, F)
    for act in (r.vm.pointerPressed, r.vm.panStarted, lambda: r.vm.clicked(500, 1100, 0)):
        _rest(r)
        assert r.vm.property("cursorHidden") is True
        act()
        assert r.vm.property("cursorHidden") is False
        r.vm.panEnded()
    r.vm.close()


def test_a_drag_keeps_the_cursor(controller):
    r = _reader(controller)
    _press(r, F)
    r.vm.panStarted()
    _rest(r)
    assert r.vm.property("cursorHidden") is False
    r.vm.panEnded()
    r.timer.timeout.emit()
    assert r.vm.property("cursorHidden") is True
    r.vm.close()


def test_the_pointer_near_an_edge_shows_the_bars(controller):
    r = _reader(controller)
    _press(r, F)
    r.vm.fullscreenPointer(500, 20, True, HEIGHT)
    assert r.vm.property("barsShown") is True
    r.vm.fullscreenPointer(500, 300, True, HEIGHT)
    r.now[0] += 1.5
    r.timer.timeout.emit()
    assert r.vm.property("barsShown") is False
    r.vm.close()


# S60-26
def test_close_leaves_the_window_alone(controller):
    r = _reader(controller)
    _press(r, F)
    r.vm.close()
    assert r.chrome.calls == [True]
    assert r.timer.active is False
    r.chrome.report(fullscreen=False)  # no longer followed
    assert r.chrome.calls == [True]


# S60-27
def test_without_a_chrome_fullscreen_still_works(controller):
    r = _reader(controller, chrome=False)
    _press(r, F)
    assert _on(r) is True and r.vm.property("noticeText") == NOTICE
    _press(r, ESC)
    assert _all_off(r)
    r.vm.close()


def test_only_the_reader_enters(controller):
    r = _reader(controller)
    r.nav.hooks["reader"][1]()  # left
    r.vm.toggleFullscreen()
    assert _on(r) is False and r.chrome.calls == []
    r.vm.close()
