"""The reader's bottom bar in the engine: its boxes at 1100 x 750 (the
body now ends at y 704), clicks on the slider's track, a held slider
that previews and jumps once on release, focus, the mirrored fill, the
slider's keys and the wheel, go to page (G, the entry's keys and focus),
the tab order through the whole page, the narrow window and controls
that never move. The test chapter has 13 pages."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_reader_strip import PAGES, TITLE, _box, _focused, _open
from .test_reader_zoom import _active, _wheel

BAR_Y, BAR_HEIGHT = 704, 46
CENTRE_Y = BAR_Y + 1 + (BAR_HEIGHT - 1) / 2  # under the 1 px line
PAGE = 1080  # an 800 x 1200 page in the strip's column
# The page's tab order, from the page (single chapter, no failed page).
TAB_ORDER = ["readerBack", "layout_continuous", "layout_single", "layout_double", "readerView",
             "readerZoomOut", "readerZoomIn", "readerFullscreen", "readerSeek",
             "readerPageField"]
CONTROLS = ["readerBack", "readerTitleBlock", "readerLayouts", "readerView", "readerZoomOut",
            "readerZoomIn", "readerFullscreen", "readerSeek", "readerPageField",
            "readerPercent"]


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    """make_view(mode): see ``reader_fakes.Readers``."""
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


def _key(window, key, modifiers=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(window, key, modifiers or Qt.KeyboardModifier.NoModifier)


def _step_x(seek, step):
    """The scene x of the thumb's centre at ``step`` (track left to
    right): 7 px in from each end of the track."""
    x, _y, width, _h = _box(seek)
    steps = seek.property("to") - seek.property("from")
    return x + 7 + (width - 14) * step / steps


def _point(x, y=CENTRE_Y):
    from PySide6.QtCore import QPoint

    return QPoint(round(x), round(y))


def _click(window, x, y=CENTRE_Y):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _point(x, y))


def _centre(item):
    x, y, width, height = _box(item)
    return x + width / 2, y + height / 2


def _jumps(vm, monkeypatch):
    """Count the page window's strip jumps."""
    window, made = vm._window, []
    real = window.jump_to_page

    def jump(page):
        made.append(page)
        return real(page)

    monkeypatch.setattr(window, "jump_to_page", jump)
    return made


def _tab_until(quick_window, name, limit=len(TAB_ORDER) + 2):
    from PySide6.QtCore import Qt

    visited = []
    for _ in range(limit):
        _key(quick_window.window, Qt.Key.Key_Tab)
        visited.append(_focused(quick_window))
        if visited[-1] == name:
            break
    return visited


# S58 7.2-1
def test_the_bar_boxes(qtbot, make_view, quick_window, find, assert_quiet):
    make_view("continuous")
    page, _strip = _open(qtbot, quick_window, find)
    assert _box(find(page, "readerBottomBar")) == pytest.approx((0, BAR_Y, 1100, BAR_HEIGHT),
                                                               abs=1)
    assert _box(find(page, "readerBottomBarLine")) == pytest.approx((0, BAR_Y, 1100, 1), abs=1)
    assert _box(find(page, "readerBody")) == pytest.approx((0, 54, 1100, 650), abs=1)
    seek = find(page, "readerSeek")
    x, _y, width, height = _box(seek)
    assert (x, width, height) == pytest.approx((20, 890, 20), abs=1)
    assert _centre(seek)[1] == pytest.approx(CENTRE_Y, abs=1)
    field = find(page, "readerPageField")
    text = find(page, "readerPageFieldText")
    x, _y, width, height = _box(field)
    assert (x, width) == pytest.approx((924, 104), abs=1)
    assert height == pytest.approx(text.property("implicitHeight") + 10, abs=1)
    assert _centre(field)[1] == pytest.approx(CENTRE_Y, abs=1)
    assert text.property("text") == f"1 / {PAGES}"
    assert text.property("font").pixelSize() == 13
    assert find(page, "readerPageFieldFill").property("radius") == 8
    percent = find(page, "readerPercent")
    x, _y, width, _h = _box(percent)
    assert (x, width) == pytest.approx((1042, 38), abs=1)
    assert _centre(percent)[1] == pytest.approx(CENTRE_Y, abs=1)
    assert percent.property("text") == f"{100 // PAGES}%"
    assert percent.property("font").pixelSize() == 12
    assert_quiet(quick_window)


# S58 7.2-2 (TestGrooveClicks::test_every_click_between_steps_jumps_once)
def test_every_click_between_steps_jumps_once(qtbot, make_view, quick_window, find,
                                              monkeypatch, assert_quiet):
    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    seek = find(page, "readerSeek")
    jumps = _jumps(vm, monkeypatch)
    for spot, step in ((3.3, 3), (6.8, 7), (10.6, 11)):
        _click(window, _step_x(seek, spot))
        qtbot.waitUntil(lambda step=step: vm.property("pageText") == f"{step + 1} / {PAGES}",
                        timeout=2000)
        qtbot.waitUntil(lambda step=step: strip.property("contentY") == pytest.approx(
            step * PAGE, abs=1), timeout=2000)
        assert seek.property("value") == pytest.approx(step)
    assert jumps == [3, 7, 11]
    assert _focused(quick_window) == "readerKeys"  # a click leaves focus where it was
    assert_quiet(quick_window)


# S58 7.2-2 (test_same_spot_twice_jumps_twice_and_a_turn_never_jumps)
def test_same_spot_twice_jumps_twice_and_a_turn_never_jumps(qtbot, make_view, quick_window,
                                                             find, monkeypatch, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    seek = find(page, "readerSeek")
    jumps = _jumps(vm, monkeypatch)
    _click(window, _step_x(seek, 5))
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(5 * PAGE, abs=1),
                    timeout=2000)
    _key(window, Qt.Key.Key_PageDown)  # a turn: the strip moves, no jump
    qtbot.waitUntil(lambda: strip.property("contentY") > 5 * PAGE + 100, timeout=2000)
    assert jumps == [5]
    _click(window, _step_x(seek, 5))
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(5 * PAGE, abs=1),
                    timeout=2000)
    assert jumps == [5, 5]
    assert_quiet(quick_window)


# S58 7.2-3 (test_held_click_previews_then_a_drag_ends_in_one_jump)
def test_held_click_previews_then_a_drag_ends_in_one_jump(qtbot, make_view, quick_window,
                                                          find, monkeypatch, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    reader = make_view("continuous")
    window = _active(qtbot, quick_window)
    page, strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    seek = find(page, "readerSeek")
    jumps = _jumps(vm, monkeypatch)
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mousePress(window, left, none, _point(_step_x(seek, 0)))
    qtbot.waitUntil(lambda: seek.property("pressed") is True, timeout=2000)
    for step in (1, 2, 4, 6):
        QTest.mouseMove(window, _point(_step_x(seek, step)))
    qtbot.waitUntil(lambda: vm.property("pageText") == f"7 / {PAGES}", timeout=2000)
    assert strip.property("contentY") == pytest.approx(0, abs=1)  # only a preview
    assert vm.property("seekUnit") == 0 and jumps == []
    QTest.mouseRelease(window, left, none, _point(_step_x(seek, 6)))
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(6 * PAGE, abs=1),
                    timeout=2000)
    assert jumps == [6] and vm.property("seekUnit") == 6
    assert_quiet(quick_window)


# S58 7.2-5 (test_the_accent_stays_on_the_read_side)
def test_the_accent_stays_on_the_read_side(qtbot, make_view, quick_window, find, named_items,
                                           assert_quiet):
    reader = make_view("single")  # right to left
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    assert vm.property("seekMirrored") is True
    vm.goToPage(5)
    seek = find(page, "readerSeek")
    qtbot.waitUntil(lambda: seek.property("value") == pytest.approx(4), timeout=2000)
    (track,) = named_items(seek, "sliderTrack")
    (fill,) = named_items(seek, "sliderFill")
    (thumb,) = named_items(seek, "sliderThumb")
    thumb_centre = _centre(thumb)[0]
    tx, _ty, tw, _th = _box(track)
    fx, _fy, fw, _fh = _box(fill)
    # Read from the right: the fill runs from the track's right end to the
    # thumb's centre, which is right of the middle at view 5 of 13.
    assert fx + fw == pytest.approx(tx + tw, abs=1)
    assert fx == pytest.approx(thumb_centre, abs=1)
    assert thumb_centre > tx + tw / 2
    assert_quiet(quick_window)


# S58 7.2-6 (test_keys_on_the_slider_read_and_the_wheel_is_ignored)
def test_keys_on_the_slider_read_and_the_wheel_is_ignored(qtbot, make_view, quick_window,
                                                          find, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("single")  # right to left: Left reads forward
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    seek = find(page, "readerSeek")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert _tab_until(quick_window, "readerSeek") == TAB_ORDER[:-1]
    _key(window, Qt.Key.Key_Left)
    assert vm.property("viewIndex") == 1
    qtbot.waitUntil(lambda: seek.property("value") == pytest.approx(1), timeout=2000)
    _key(window, Qt.Key.Key_Return)  # nothing
    assert vm.property("viewIndex") == 1 and seek.property("value") == pytest.approx(1)
    assert _focused(quick_window) == "readerSeek"
    _wheel(window, *_centre(seek), -120)
    _wheel(window, *_centre(seek), 120)
    assert vm.property("viewIndex") == 1 and seek.property("value") == pytest.approx(1)
    assert_quiet(quick_window)


# S58 7.2-7 (TestGoToPage::test_g_opens_the_field_and_enter_jumps)
def test_g_opens_the_field_and_enter_jumps(qtbot, make_view, quick_window, find,
                                           assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("single")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    entry, field = find(page, "readerPageEntry"), find(page, "readerPageField")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _key(window, Qt.Key.Key_G)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    assert field.property("visible") is False
    assert _focused(quick_window) == "readerPageEntryInput"
    entry_input = find(page, "readerPageEntryInput")
    assert entry_input.property("text") == "1"
    assert entry_input.property("selectedText") == "1"
    x, _y, width, height = _box(entry)
    assert (x, width) == pytest.approx((924, 104), abs=1)
    assert height == pytest.approx(entry_input.property("implicitHeight") + 8, abs=1)
    assert _centre(entry)[1] == pytest.approx(CENTRE_Y, abs=1)
    _key(window, Qt.Key.Key_5)
    assert entry_input.property("text") == "5"
    _key(window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: vm.property("viewIndex") == 4, timeout=2000)
    assert entry.property("visible") is False and field.property("visible") is True
    assert _focused(quick_window) == "readerKeys"
    assert vm.property("pageText") == f"5 / {PAGES}"
    assert_quiet(quick_window)


# S58 7.2-7 (TestGoToPage::test_empty_input_and_esc_change_nothing)
def test_empty_input_and_esc_change_nothing(qtbot, make_view, quick_window, find,
                                            assert_quiet):
    from PySide6.QtCore import Qt

    # A clock the test moves: G again within a moment would be held.
    now = [100.0]
    reader = make_view("single", clock=lambda: now[0])
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    entry = find(page, "readerPageEntry")
    entry_input = find(page, "readerPageEntryInput")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _key(window, Qt.Key.Key_G)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    _key(window, Qt.Key.Key_Backspace)
    assert entry_input.property("text") == ""
    assert find(page, "readerPageEntryPlaceholder").property("visible") is True
    _key(window, Qt.Key.Key_Return)
    assert entry.property("visible") is False and vm.property("viewIndex") == 0
    now[0] += 0.3
    _key(window, Qt.Key.Key_G)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    _key(window, Qt.Key.Key_9)
    _key(window, Qt.Key.Key_Escape)
    assert entry.property("visible") is False and vm.property("viewIndex") == 0
    assert quick_window.services.nav.page == "reader"
    assert _focused(quick_window) == "readerKeys"
    assert_quiet(quick_window)


# S58 7.2-7 (TestGoToPage::test_the_open_field_owns_every_key)
def test_the_open_field_owns_every_key(qtbot, make_view, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("single")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    entry = find(page, "readerPageEntry")
    entry_input = find(page, "readerPageEntryInput")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _key(window, Qt.Key.Key_G)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    _key(window, Qt.Key.Key_End)  # the cursor to the end, nothing for the reader
    for key in (Qt.Key.Key_A, Qt.Key.Key_N, Qt.Key.Key_F):  # letters are refused
        _key(window, key)
    assert entry_input.property("text") == "1"
    for key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_PageDown,
                Qt.Key.Key_Space, Qt.Key.Key_Plus):
        _key(window, key)
    assert vm.property("viewIndex") == 0 and vm.property("zoomText") == "100%"
    assert vm.property("chapterText") == "Chapter 1"
    _key(window, Qt.Key.Key_Escape)  # closes the field; the reader stays
    assert entry.property("visible") is False
    assert quick_window.services.nav.page == "reader"
    assert_quiet(quick_window)


# S58 7.2-7 (test_keyboard_activation_returns_focus_to_the_field), 7.2-4
def test_keyboard_activation_returns_focus_to_the_field(qtbot, make_view, quick_window, find,
                                                        assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("single")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    entry = find(page, "readerPageEntry")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert _tab_until(quick_window, "readerPageField") == TAB_ORDER
    _key(window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    assert _focused(quick_window) == "readerPageEntryInput"
    _key(window, Qt.Key.Key_3)
    _key(window, Qt.Key.Key_Enter)
    qtbot.waitUntil(lambda: vm.property("viewIndex") == 2, timeout=2000)
    assert _focused(quick_window) == "readerPageField"
    assert_quiet(quick_window)


# S58 7.2-4 (test_a_click_leaves_focus_where_it_was, the page field)
def test_a_click_on_the_field_gives_the_focus_back(qtbot, make_view, quick_window, find,
                                                   assert_quiet):
    from PySide6.QtCore import Qt

    make_view("single")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    entry = find(page, "readerPageEntry")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _click(window, *_centre(find(page, "readerPageField")))
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    assert _focused(quick_window) == "readerPageEntryInput"
    _key(window, Qt.Key.Key_Escape)
    assert entry.property("visible") is False
    assert _focused(quick_window) == "readerKeys"
    # A click elsewhere closes it without a jump, the focus where it went.
    _key(window, Qt.Key.Key_G)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    find(page, "readerKeys").forceActiveFocus()
    assert entry.property("visible") is False
    assert _focused(quick_window) == "readerKeys"
    assert_quiet(quick_window)


# S58 7.2-9 (TestTabOrderWithoutPages)
def test_a_chapter_without_pages_skips_the_slider_and_field(qtbot, make_view, quick_window,
                                                            find, assert_quiet):
    make_view("continuous")
    _active(qtbot, quick_window)
    vm = quick_window.services.reader
    quick_window.services.nav.openReader(TITLE, "2")  # not downloaded
    qtbot.waitUntil(lambda: vm.property("state") == "failed", timeout=10_000)
    page = find(quick_window.window, "page_reader")
    seek, field = find(page, "readerSeek"), find(page, "readerPageField")
    assert seek.property("enabled") is False and field.property("enabled") is False
    assert vm.property("pageText") == "— / —" and vm.property("percentText") == "0%"
    assert find(page, "readerPercent").property("text") == "0%"
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    visited = _tab_until(quick_window, "readerPageField")
    assert "readerSeek" not in visited and "readerPageField" not in visited
    assert_quiet(quick_window)


def _boxes(page, find):
    return {name: _box(find(page, name)) for name in CONTROLS}


# S58 7.2-10 (TestCompactToolbar::test_narrow_window_keeps_every_control_whole)
def test_narrow_window_keeps_every_control_whole(qtbot, make_view, quick_window, find,
                                                 assert_quiet):
    reader = make_view("single")
    page, _strip = _open(qtbot, quick_window, find)
    with qtbot.waitSignal(reader.vm.geometryChanged, timeout=3000):
        quick_window.window.resize(900, 750)
    bar = find(page, "readerBottomBar")
    qtbot.waitUntil(lambda: bar.property("width") == pytest.approx(900), timeout=2000)
    boxes = _boxes(page, find)
    for name, (x, y, width, height) in boxes.items():
        assert x >= 0 and x + width <= 900 + 0.5, name
        assert y >= 0 and y + height <= 750 + 0.5, name
        assert width > 0 and height > 0, name
    for name in ("readerBack", "readerView", "readerPageField"):
        item = find(page, name)
        assert item.property("width") >= item.property("implicitWidth") - 0.5, name
    top = ["readerBack", "readerTitleBlock", "readerLayouts", "readerView", "readerZoomOut",
           "readerFullscreen"]
    for left, right in zip(top, top[1:]):
        assert boxes[left][0] + boxes[left][2] <= boxes[right][0] + 0.5, (left, right)
    bottom = ["readerSeek", "readerPageField", "readerPercent"]
    for left, right in zip(bottom, bottom[1:]):
        assert boxes[left][0] + boxes[left][2] + 14 == pytest.approx(boxes[right][0], abs=1)
    assert boxes["readerSeek"][2] == pytest.approx(900 - 20 - 14 - 104 - 14 - 38 - 20, abs=1)
    assert_quiet(quick_window)


# S58 7.2-10 (TestDisplayBounds::test_nothing_in_either_bar_moves)
def test_nothing_in_either_bar_moves(qtbot, make_view, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("single")
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    before = _boxes(page, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    for _ in range(3):
        _key(window, Qt.Key.Key_Left)  # right to left: forward
    vm.zoomIn()
    vm.goToPage(PAGES)
    qtbot.waitUntil(lambda: vm.property("pageText") == f"{PAGES} / {PAGES}", timeout=2000)
    assert vm.property("percentText") == "100%"
    after = _boxes(page, find)
    for name in CONTROLS:
        assert (after[name][0], after[name][2]) == pytest.approx(
            (before[name][0], before[name][2]), abs=0.5), name
    assert_quiet(quick_window)


def test_the_tab_walk_closes_over_the_bars(qtbot, make_view, quick_window, find, tab_walk,
                                           assert_quiet):
    make_view("single")
    _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    names = tab_walk(quick_window, find(page, "readerKeys"))
    assert names[:len(TAB_ORDER) + 1] == ["readerKeys", *TAB_ORDER]
    assert_quiet(quick_window)
