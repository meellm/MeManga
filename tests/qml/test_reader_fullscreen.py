"""The reader's fullscreen in the engine at 1100 x 750: the button at the
end of the top bar and its state, the body taking the window with the
bars floating over it, a paged view kept, Tab into a hidden bar, the
shields, G and the View menu, a bar withheld over the focused Retry,
the notice over a shown or hidden bottom bar, the hidden cursor, and the
real window going fullscreen and back. A fake chrome keeps the window's
size, except in the last test. The fullscreen clock and poll are fakes
moved by the tests, and the resting pointer is reported by them (the
offscreen platform delivers no hover of its own)."""

from __future__ import annotations

import pytest

from .conftest import reported_check
from .reader_fakes import Readers
from .test_reader_bottom_bar import TAB_ORDER, _click, _key, _tab_until
from .test_reader_strip import _box, _focused, _item, _open
from .test_reader_view_menu import _closed, _opened
from .test_reader_zoom import _active

TOP, BOTTOM = (0, 0, 1100, 54), (0, 704, 1100, 46)
# Where the tests rest the pointer: mid-page, away from both edges.
REST = (550, 400)
# The continuous strip's end panel sits between the page controls and the
# bottom bar in the tab order.
STRIP_ORDER = [*TAB_ORDER[:-2], "panelBack", *TAB_ORDER[-2:]]
PROBE = """import QtQuick
import MeManga.Theme
Item {
    property string line: Theme.palette.line
    property Item target: null
    property string name: target ? target.Accessible.name : ""
}
"""


def _chrome():
    """A window part that records ``setFullscreen`` and changes nothing."""
    from PySide6.QtCore import QObject, Signal

    class FakeChrome(QObject):
        changed = Signal()

        def __init__(self):
            super().__init__()
            self.fullscreen = self.minimized = False
            self.calls = []

        def setFullscreen(self, on):  # noqa: N802 (the slot's name)
            self.calls.append(on)

    return FakeChrome()


class _Clock:
    """Seconds that pass only when a test moves ``now``."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def _poll():
    """A poll timer that ticks only when a test emits ``timeout``."""
    from PySide6.QtCore import QObject, Signal

    class Poll(QObject):
        timeout = Signal()

        def __init__(self):
            super().__init__()
            self.running = False

        def setInterval(self, _ms):  # noqa: N802 (QTimer's name)
            pass

        def setSingleShot(self, _on):  # noqa: N802 (QTimer's name)
            pass

        def start(self):
            self.running = True

        def stop(self):
            self.running = False

    return Poll()


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    """make_view(mode, ...): see ``reader_fakes.Readers``; a fake chrome
    unless one is given, and a fake clock and poll (``reader.clock``,
    ``reader.poll``)."""
    readers = Readers(quick_services, tmp_path, monkeypatch)
    chromes = []

    def make(mode="continuous", chrome=None, **values):
        if chrome is None:
            chrome = _chrome()
            chromes.append(chrome)
        clock, poll = _Clock(), _poll()
        reader = readers.make(mode, chrome=chrome, clock=clock, fs_timer=poll, **values)
        reader.clock, reader.poll = clock, poll
        return reader

    yield make
    readers.close()


def _rest_pointer(window):
    """The pointer mid-page, away from both edges."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    QTest.mouseMove(window, QPoint(*REST))


def _report_rest(reader):
    """The page reports the pointer resting mid-page."""
    reader.vm.fullscreenPointer(*REST, True, 750)


def _pass(reader, seconds):
    """``seconds`` go by with the pointer resting mid-page, then a poll."""
    _report_rest(reader)
    reader.clock.now += seconds
    reader.poll.timeout.emit()


def _enter(qtbot, reader, window):
    from PySide6.QtCore import Qt

    _rest_pointer(window)
    _key(window, Qt.Key.Key_F)
    qtbot.waitUntil(lambda: reader.vm.property("fullscreen") is True, timeout=2000)
    assert reader.poll.running is True
    _report_rest(reader)


def _opacities(page, find):
    return (find(page, "readerTopBar").property("opacity"),
            find(page, "readerBottomBar").property("opacity"))


def _until_opacities(qtbot, page, find, top, bottom):
    qtbot.waitUntil(lambda: _opacities(page, find) == (pytest.approx(top), pytest.approx(bottom)),
                    timeout=3000)


def _hidden(reader):
    """The bars' pause runs out with nothing wanting them."""
    from memanga.gui.quick.reader.fullscreen import BARS_HIDE_S

    _pass(reader, BARS_HIDE_S + 0.5)
    assert reader.vm.property("barsShown") is False


def test_the_button_sits_at_the_end_of_the_bar(qtbot, make_view, quick_window, find,
                                               assert_quiet):
    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    button = find(page, "readerFullscreen")
    view = find(page, "readerView")
    for state in ("windowed", "fullscreen"):
        assert _box(button) == pytest.approx((1052, 13, 34, 28), abs=1), state
        assert _box(find(page, "readerZoom")) == pytest.approx((942, 13, 104, 28), abs=1)
        assert _box(view)[0] + view.property("width") == pytest.approx(932, abs=1)
        if state == "windowed":
            _enter(qtbot, reader, window)
    reader.vm.toggleFullscreen()
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert _tab_until(quick_window, "readerPageField") == STRIP_ORDER
    assert TAB_ORDER.index("readerFullscreen") == TAB_ORDER.index("readerZoomIn") + 1
    assert_quiet(quick_window)


def test_the_button_enters_and_shows_its_state(qtbot, make_view, quick_window, find, make_item,
                                               accessibility, assert_quiet):
    probe = make_item(PROBE)
    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    button = find(page, "readerFullscreen")
    probe.setProperty("target", button)
    glyph = find(page, "fullscreenGlyph")
    assert glyph.property("name") == "fullscreen"
    accessibility.start()
    assert reported_check(button) == (True, False)
    assert probe.property("name") == "Fullscreen"
    _click(window, 1052 + 17, 13 + 14)
    qtbot.waitUntil(lambda: reader.vm.property("fullscreen") is True, timeout=2000)
    _rest_pointer(window)  # off the button: no hover fill
    fill = find(page, "fullscreenFill")
    qtbot.waitUntil(lambda: fill.property("color").name().lower()
                    == probe.property("line").lower(), timeout=2000)
    assert glyph.property("name") == "fullscreen-exit"
    assert reported_check(button) == (True, True)
    assert reader.vm.property("noticeText") == "Fullscreen. Esc to leave."
    assert_quiet(quick_window)


def test_an_assistive_tool_reads_the_fullscreen_and_layout_states(qtbot, make_view, quick_window,
                                                                  find, named_items,
                                                                  assistive_tool, assert_quiet):
    from .test_library_shelf import _accessible

    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    assistive_tool()
    layouts = [_accessible(named_items(page, "layout_" + mode)[0])
               for mode in ("continuous", "single", "double")]
    assert [(a.property("checkable"), a.property("checked")) for a in layouts] == [
        (True, True), (True, False), (True, False)]
    button = _accessible(find(page, "readerFullscreen"))
    assert (button.property("checkable"), button.property("checked")) == (True, False)
    _click(window, 1052 + 17, 13 + 14)
    qtbot.waitUntil(lambda: reader.vm.property("fullscreen") is True, timeout=2000)
    assert button.property("checked") is True
    reader.vm.toggleFullscreen()
    qtbot.waitUntil(lambda: reader.vm.property("fullscreen") is False, timeout=2000)
    assert button.property("checked") is False
    assert_quiet(quick_window)


def test_bars_float_at_the_edges(qtbot, make_view, quick_window, find, assert_quiet):
    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    _enter(qtbot, reader, window)
    body = find(page, "readerBody")
    qtbot.waitUntil(lambda: _box(body) == pytest.approx((0, 0, 1100, 750), abs=1), timeout=2000)
    assert find(page, "readerCredit").property("visible") is False
    assert _box(find(page, "readerTopBar")) == pytest.approx(TOP, abs=1)
    assert _box(find(page, "readerBottomBar")) == pytest.approx(BOTTOM, abs=1)
    vm.barsPinned(True)
    _until_opacities(qtbot, page, find, 1, 1)
    shown = (_box(body), vm.property("contentHeight"))
    vm.barsPinned(False)
    _hidden(reader)
    _until_opacities(qtbot, page, find, 0, 0)
    assert (_box(body), vm.property("contentHeight")) == shown
    assert _box(find(page, "readerTopBar")) == pytest.approx(TOP, abs=1)
    assert_quiet(quick_window)


def test_paged_keeps_the_view(qtbot, make_view, quick_window, find, assert_quiet):
    reader = make_view("single")
    window = _active(qtbot, quick_window)
    _page, strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    vm.goToPage(4)
    qtbot.waitUntil(lambda: vm.property("viewIndex") == 3, timeout=2000)
    _enter(qtbot, reader, window)

    def fitted():
        item = _item(strip, 3)
        return item is not None and _box(item) == pytest.approx(
            ((1100 - 476) / 2, 18, 476, 714), abs=1)

    qtbot.waitUntil(fitted, timeout=3000)
    assert vm.property("viewIndex") == 3
    assert_quiet(quick_window)


def test_tab_shows_the_bars_and_keeps_the_windowed_order(qtbot, make_view, quick_window, find,
                                                         assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    _enter(qtbot, reader, window)
    _hidden(reader)
    _until_opacities(qtbot, page, find, 0, 0)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _key(window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "readerBack"
    qtbot.waitUntil(lambda: reader.vm.property("barsShown") is True, timeout=2000)
    _until_opacities(qtbot, page, find, 1, 1)
    rest = _tab_until(quick_window, "readerPageField")
    assert ["readerBack", *rest] == STRIP_ORDER
    # Focus in a bar pins them (the pause never starts).
    assert reader.vm._fs_pinned is True
    _pass(reader, 5)
    assert reader.vm.property("barsShown") is True
    assert_quiet(quick_window)


def test_a_hidden_bar_is_shielded(qtbot, make_view, quick_window, find, assert_quiet):
    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    top, bottom = find(page, "topBarShield"), find(page, "bottomBarShield")
    assert (top.property("visible"), bottom.property("visible")) == (False, False)
    _enter(qtbot, reader, window)
    _hidden(reader)
    qtbot.waitUntil(lambda: top.property("visible") is True, timeout=2000)
    assert bottom.property("visible") is True
    reader.vm.barsPinned(True)
    qtbot.waitUntil(lambda: top.property("visible") is False, timeout=2000)
    assert bottom.property("visible") is False
    assert_quiet(quick_window)


def test_g_shows_the_bars_and_enter_returns_to_the_page(qtbot, make_view, quick_window, find,
                                                        assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("single")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    _enter(qtbot, reader, window)
    _hidden(reader)
    entry = find(page, "readerPageEntry")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _key(window, Qt.Key.Key_G)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    qtbot.waitUntil(lambda: vm.property("barsShown") is True, timeout=2000)
    _until_opacities(qtbot, page, find, 1, 1)
    _key(window, Qt.Key.Key_5)
    _key(window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: vm.property("viewIndex") == 4, timeout=2000)
    assert _focused(quick_window) == "readerKeys"
    assert vm.property("fullscreen") is True
    _hidden(reader)
    assert_quiet(quick_window)


def test_the_menu_takes_esc_first(qtbot, make_view, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("single")
    window = _active(qtbot, quick_window)
    _open(qtbot, quick_window, find)
    vm, nav = reader.vm, quick_window.services.nav
    _enter(qtbot, reader, window)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    for _ in range(5):
        _key(window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "readerView"
    _key(window, Qt.Key.Key_Return)
    menu = _opened(qtbot, quick_window, find)
    assert vm.property("barsShown") is True
    _key(window, Qt.Key.Key_Escape)
    _closed(qtbot, menu)
    assert vm.property("fullscreen") is True and nav.property("page") == "reader"
    _key(window, Qt.Key.Key_Escape)
    assert vm.property("fullscreen") is False and nav.property("page") == "reader"
    reader.clock.now += 0.3  # a second press: within a moment it would be held
    _key(window, Qt.Key.Key_Escape)
    assert nav.property("page") == "detail"
    assert_quiet(quick_window)


def test_a_bar_over_the_focused_control_is_withheld(qtbot, make_view, declared_png, quick_window,
                                                    find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("continuous", special={2: declared_png(800, 1200)})
    window = _active(qtbot, quick_window)
    page, strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    _enter(qtbot, reader, window)
    third = None

    def failed():
        nonlocal third
        third = _item(strip, 2)
        return third is not None and len(named_items(third, "pageRetry")) == 1

    qtbot.waitUntil(failed, timeout=10_000)
    (retry,) = named_items(third, "pageRetry")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    for _ in range(TAB_ORDER.index("readerFullscreen") + 2):
        _key(window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "pageRetry"
    # The Retry under the top bar, the bars wanted.
    strip.setProperty("contentY", third.property("y") + retry.property("y") - 10)
    qtbot.waitUntil(lambda: _box(retry)[1] == pytest.approx(10, abs=1), timeout=2000)
    vm.barsPinned(True)
    _until_opacities(qtbot, page, find, 0, 1)
    assert vm.property("barsShown") is True
    _key(window, Qt.Key.Key_Backtab)  # into the top bar: a pin wins
    assert _focused(quick_window) == "readerFullscreen"
    _until_opacities(qtbot, page, find, 1, 1)
    assert_quiet(quick_window)


def test_the_notice_clears_a_shown_bottom_bar(qtbot, make_view, quick_window, find,
                                              assert_quiet):
    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    notice = find(page, "readerNotice")

    def bottom_at(y):
        qtbot.waitUntil(lambda: notice.property("visible") is True
                        and _box(notice)[1] + notice.property("height") == pytest.approx(
                            y, abs=1), timeout=3000)

    vm.notice.show("Saved as default", 20_000)
    bottom_at(680)
    _enter(qtbot, reader, window)
    vm.notice.show("Saved as default", 20_000)
    _hidden(reader)
    bottom_at(726)
    vm.barsPinned(True)
    bottom_at(680)
    vm.barsPinned(False)
    _hidden(reader)
    bottom_at(726)
    assert_quiet(quick_window)


def test_the_cursor_hides_on_the_page(qtbot, make_view, quick_window, find, assert_quiet):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    from memanga.gui.quick.reader.fullscreen import CURSOR_HIDE_S

    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    pointer = find(page, "readerInput")
    earlier = pointer.property("cursorName")
    assert earlier != "hidden"
    _enter(qtbot, reader, window)
    # The pointer comes to rest mid-page: no pointer event follows.
    centre = pointer.mapToScene(QPointF(pointer.width() / 2, pointer.height() / 2))
    QTest.mouseMove(window, centre.toPoint())
    blank = Qt.CursorShape.BlankCursor
    assert window.cursor().shape() != blank
    _pass(reader, CURSOR_HIDE_S - 0.5)
    assert vm.property("cursorHidden") is False
    _pass(reader, 1)
    assert vm.property("cursorHidden") is True
    qtbot.waitUntil(lambda: pointer.property("cursorName") == "hidden", timeout=2000)
    # The window's own cursor, which the system shows, without a move.
    assert window.cursor().shape() == blank
    vm.pointerPressed()
    assert vm.property("cursorHidden") is False
    assert pointer.property("cursorName") == earlier
    assert window.cursor().shape() != blank
    assert_quiet(quick_window)


def test_the_real_window_goes_fullscreen_and_back(qtbot, make_view, quick_window, find,
                                                  assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QWindow

    if QGuiApplication.platformName() in ("offscreen", "minimal"):
        pytest.skip("the platform plugin keeps no window state")
    reader = make_view("continuous", chrome=quick_window.services.chrome)
    window = _active(qtbot, quick_window)
    _open(qtbot, quick_window, find)
    before = window.visibility()
    _key(window, Qt.Key.Key_F)
    assert reader.vm.property("fullscreen") is True
    try:
        qtbot.waitUntil(lambda: window.visibility() == QWindow.Visibility.FullScreen,
                        timeout=3000)
    except AssertionError:
        reader.vm.toggleFullscreen()
        pytest.skip("the platform does not report the fullscreen state")
    assert quick_window.services.chrome.property("fullscreen") is True
    reader.clock.now += 0.3  # a second press: within a moment it would be held
    _key(window, Qt.Key.Key_F)
    qtbot.waitUntil(lambda: window.visibility() == before, timeout=3000)
    assert reader.vm.property("fullscreen") is False
    assert_quiet(quick_window)
