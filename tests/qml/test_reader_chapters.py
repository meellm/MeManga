"""The reader's chapter panels: the end panel in place of a paged view
(its metrics, Tab and Return, a click on Next, the crossing by a second
key press, its presses, focus parking) and under the strip's last page
(its place, the content's height, Tab scrolling a button into view
without reading), the top bar's Prev and Next, and the first page that
Previous opens. The test series has chapters 1 and 2."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from .conftest import wait_for_reader_strip
from .series_fakes import Config
from .test_reader_paged import _active
from .test_reader_strip import (LIBRARY, TAB_ORDER, TITLE, _box, _cbz, _focused, _items,
                                _open)

# The bar's controls in chapter 1 (Next shows: chapter 2 is downloaded),
# without a page's Retry.
BAR = [TAB_ORDER[0], "readerNext", *TAB_ORDER[1:-1]]
BODY_CENTRE = 54 + 650 / 2  # the body is 54 to 704 (the bottom bar)


@pytest.fixture
def make_chapters(quick_services, tmp_path):
    """make_chapters(mode="single"): the reader over chapters 1 and 2 of
    the test series, left to right, in ``mode``, with a clock the test
    moves (``now``)."""
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel
    from memanga.state import State

    made = []

    def make(mode="single"):
        entry = {"reader_mode": mode, "reader_direction": "ltr"}
        config = Config({"manga": [dict(m, **entry) for m in LIBRARY]})
        config.save_later = lambda: None
        config.download_dir = str(tmp_path / "downloads")
        config.reader_click_zones = True
        state = State(config_dir=tmp_path / "state")
        folder = Path(config.download_dir) / TITLE
        folder.mkdir(parents=True)
        for chapter in ("1", "2"):
            _cbz(folder / f"{TITLE} - Chapter {chapter}.cbz")
            state.add_downloaded_chapter(TITLE, chapter)
        now = [100.0]
        controller = SimpleNamespace(config=config, state=state)
        quick_services.reader.close()
        vm = ReaderViewModel(controller, quick_services.nav, clock=lambda: now[0])
        quick_services.reader = vm
        made.append(vm)
        return SimpleNamespace(vm=vm, state=state, now=now)

    yield make
    for vm in made:
        vm.close()


def _key(window, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(window, key, Qt.KeyboardModifier.NoModifier)


def _click_at(window, x, y):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(round(x), round(y)))


def _centre_of(item):
    x, y, width, height = _box(item)
    return x + width / 2, y + height / 2


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _to_end_panel(qtbot, reader, window, page, named_items):
    """End (the last view, marked read), then Page Down: the end panel."""
    from PySide6.QtCore import Qt

    vm = reader.vm
    _key(window, Qt.Key.Key_End)
    qtbot.waitUntil(lambda: vm.property("endText") == "Marked as read", timeout=2000)
    _key(window, Qt.Key.Key_PageDown)
    qtbot.waitUntil(lambda: vm.property("boundary") == "end", timeout=2000)
    panel = _one(named_items, page, "endPanelPaged")
    qtbot.waitUntil(lambda: panel.property("visible") is True, timeout=2000)
    return panel


def _tab_through_bar(quick_window, extra):
    """Tab from the page through the bar and ``extra`` more stops."""
    from PySide6.QtCore import Qt

    visited = []
    for _ in range(len(BAR) + extra):
        _key(quick_window.window, Qt.Key.Key_Tab)
        visited.append(_focused(quick_window))
    return visited


# S57 7.2-1, 8
def test_the_end_panel_replaces_the_last_view(qtbot, make_chapters, quick_window, find,
                                              named_items, assert_quiet):
    reader = make_chapters()
    window = _active(qtbot, quick_window)
    page, strip = _open(qtbot, quick_window, find)
    panel = _to_end_panel(qtbot, reader, window, page, named_items)
    qtbot.waitUntil(lambda: _items(strip) == [], timeout=2000)  # no page item
    assert reader.state.is_chapter_read(TITLE, "1")
    assert reader.vm.property("pageName") == "Chapter 1, page 13 of 13, end of chapter"
    title = _one(named_items, panel, "panelTitle")
    read = _one(named_items, panel, "panelRead")
    following = _one(named_items, panel, "panelNext")
    back = _one(named_items, panel, "panelBack")
    hint = _one(named_items, panel, "panelHint")

    def placed():
        """The card's column has placed the rows shown with it (on its
        next polish) and the card has its final height."""
        _x, top, _w, tall = _box(panel)
        tb, rb, hb = _box(title), _box(read), _box(hint)
        return (abs(rb[1] - (tb[1] + tb[3] + 8)) <= 1
                and abs(top + tall - (hb[1] + hb[3] + 32)) <= 1
                and abs(top + tall / 2 - BODY_CENTRE) <= 1)

    qtbot.waitUntil(placed, timeout=2000)
    x, y, width, height = _box(panel)
    assert (x, width) == pytest.approx((340, 420), abs=1)
    assert y + height / 2 == pytest.approx(BODY_CENTRE, abs=1)
    assert title.property("text") == "End of Chapter 1"
    assert read.property("text") == "Marked as read"
    assert following.property("text") == "Next: Chapter 2 ››"
    assert back.property("text") == "Back to series"
    assert hint.property("text") == "Press → again to continue"
    assert not [n for n in named_items(panel, "panelNoNext") if n.property("visible")]
    for item in (title, read, following, back, hint):
        assert (_box(item)[0], _box(item)[2]) == pytest.approx((x + 32, 356), abs=1)
    tb, rb, nb, bb, hb = (_box(i) for i in (title, read, following, back, hint))
    assert (tb[1], tb[3]) == pytest.approx((y + 32, 36), abs=1)
    assert rb[1] == pytest.approx(tb[1] + tb[3] + 8, abs=1)
    assert nb[1] == pytest.approx(rb[1] + rb[3] + 20, abs=1)
    line = _one(named_items, following, "panelButtonText").property("implicitHeight")
    assert nb[3] == pytest.approx(line + 24, abs=1)
    assert bb[1] == pytest.approx(nb[1] + nb[3] + 8, abs=1)
    line = _one(named_items, back, "panelButtonText").property("implicitHeight")
    assert bb[3] == pytest.approx(line + 20, abs=1)
    assert hb[1] == pytest.approx(bb[1] + bb[3] + 10, abs=1)
    assert y + height == pytest.approx(hb[1] + hb[3] + 32, abs=1)
    assert panel.property("radius") == 24
    assert_quiet(quick_window)


# S57 7.2-2 (TestBoundaryKeyboard::test_panel_buttons_take_tab_focus_and_activate_with_return)
def test_panel_buttons_take_tab_focus_and_activate_with_return(qtbot, make_chapters,
                                                               quick_window, find,
                                                               named_items, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_chapters()
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    page.setProperty("probeMark", 7)
    _to_end_panel(qtbot, reader, window, page, named_items)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert _tab_through_bar(quick_window, 2) == BAR + ["panelNext", "panelBack"]
    _key(window, Qt.Key.Key_Backtab)
    assert _focused(quick_window) == "panelNext"
    _key(window, Qt.Key.Key_Return)
    vm = reader.vm
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 2", timeout=10_000)
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    # The page was not built again; focus went to it as the panel hid.
    assert find(quick_window.window, "page_reader").property("probeMark") == 7
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert vm.property("boundary") == "" and vm.property("viewIndex") == 0
    assert_quiet(quick_window)


# S57 7.2-2 (TestBoundaryKeyboard::test_a_click_on_the_next_button_leaves_focus_on_the_page)
def test_a_click_on_the_next_button_leaves_focus_on_the_page(qtbot, make_chapters,
                                                             quick_window, find, named_items,
                                                             assert_quiet):
    reader = make_chapters()
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    panel = _to_end_panel(qtbot, reader, window, page, named_items)
    _click_at(window, *_centre_of(_one(named_items, panel, "panelNext")))
    vm = reader.vm
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 2", timeout=10_000)
    assert _focused(quick_window) == "readerKeys"
    assert_quiet(quick_window)


# S57 7.2-3 (test_arrows_from_a_layout_button_reach_the_panel_and_cross)
def test_arrows_from_a_layout_button_reach_the_panel_and_cross(qtbot, make_chapters,
                                                               quick_window, find,
                                                               assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_chapters()
    window = _active(qtbot, quick_window)
    _open(qtbot, quick_window, find)
    vm = reader.vm
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    for _ in range(4):  # Back, Next, Continuous, Single
        _key(window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "layout_single"
    for _ in range(vm.property("viewCount")):
        _key(window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: vm.property("boundary") == "end", timeout=2000)
    _key(window, Qt.Key.Key_Right)  # too soon: stays
    assert vm.property("chapterText") == "Chapter 1"
    reader.now[0] += 1
    _key(window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 2", timeout=10_000)
    assert reader.state.is_chapter_read(TITLE, "1")
    assert_quiet(quick_window)


# S57 7.2-6
def test_the_panel_keeps_its_presses_and_the_back_zone_leaves_it(qtbot, make_chapters,
                                                                quick_window, find,
                                                                named_items, assert_quiet):
    reader = make_chapters()
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    panel = _to_end_panel(qtbot, reader, window, page, named_items)
    vm = reader.vm
    x, y, _width, height = _box(panel)
    _click_at(window, x + 16, y + height / 2)  # inside the left third, on the panel
    assert vm.property("boundary") == "end"
    _click_at(window, 100, BODY_CENTRE)  # the back zone, left to right
    qtbot.waitUntil(lambda: vm.property("boundary") == "", timeout=2000)
    assert vm.property("viewIndex") == vm.property("viewCount") - 1
    assert_quiet(quick_window)


# S57 7.2-7 (TestFocusParking::test_leaving_a_paged_panel_parks_on_the_page)
def test_leaving_a_paged_panel_parks_on_the_page(qtbot, make_chapters, quick_window, find,
                                                 named_items, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_chapters()
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    _to_end_panel(qtbot, reader, window, page, named_items)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert _tab_through_bar(quick_window, 1)[-1] == "panelNext"
    _key(window, Qt.Key.Key_Left)  # back: leaves the panel
    qtbot.waitUntil(lambda: reader.vm.property("boundary") == "", timeout=2000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert_quiet(quick_window)


# S57 7.2-4
def test_the_strip_panel_sits_under_the_last_page(qtbot, make_chapters, quick_window, find,
                                                 named_items, assert_quiet):
    reader = make_chapters("continuous")
    _active(qtbot, quick_window)
    page, strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    panel = _one(named_items, page, "endPanelStrip")
    qtbot.waitUntil(lambda: panel.property("visible") is True, timeout=2000)
    end = vm.property("stripEnd")
    assert end > 0
    assert panel.property("y") == pytest.approx(end + 32, abs=1)
    assert panel.property("width") == pytest.approx(420, abs=1)
    centred = round((strip.property("contentWidth") - panel.property("width")) / 2)
    assert panel.property("x") == pytest.approx(centred, abs=1)
    qtbot.waitUntil(lambda: strip.property("contentHeight") == pytest.approx(
        end + 32 + panel.property("height") + 40, abs=1), timeout=2000)
    assert not named_items(page, "endPanelPaged")[0].property("visible")
    assert_quiet(quick_window)


# S57 7.2-5 (TestFocusIsNotReading::test_tab_between_the_end_panel_buttons)
def test_tab_onto_the_strip_panel_shows_it_without_reading(qtbot, make_chapters, quick_window,
                                                          find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_chapters("continuous")
    _active(qtbot, quick_window)
    page, strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    panel = _one(named_items, page, "endPanelStrip")
    qtbot.waitUntil(lambda: panel.property("visible") is True, timeout=2000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert strip.property("contentY") == 0
    assert _tab_through_bar(quick_window, 1)[-1] == "panelNext"
    button = _one(named_items, panel, "panelNext")

    def shown(item):
        top = _box(item)[1]
        return top >= 54 and top + item.property("height") <= 704

    qtbot.waitUntil(lambda: shown(button), timeout=2000)
    assert vm.property("endText") == ""
    assert not reader.state.is_chapter_read(TITLE, "1")
    _key(quick_window.window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "panelBack"
    qtbot.waitUntil(lambda: shown(_one(named_items, panel, "panelBack")), timeout=2000)
    assert not reader.state.is_chapter_read(TITLE, "1")
    assert_quiet(quick_window)


# S58 7.2-8: Prev and Next in the top bar
def test_prev_and_next_sit_before_the_layouts(qtbot, make_chapters, quick_window, find,
                                              named_items, assert_quiet):
    reader = make_chapters()
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    prev, following = find(page, "readerPrev"), find(page, "readerNext")
    layouts, title = find(page, "readerLayouts"), find(page, "readerTitleBlock")
    assert prev.property("visible") is False and following.property("visible") is True
    text = _one(named_items, following, "chapterButtonText")
    assert text.property("text") == "Next ›"
    x, y, width, height = _box(following)
    assert x + width == pytest.approx(_box(layouts)[0] - 12, abs=1)
    assert width == pytest.approx(text.property("implicitWidth") + 22, abs=1)
    assert height == pytest.approx(text.property("implicitHeight") + 12, abs=1)
    assert y + height / 2 == pytest.approx(53 / 2, abs=1)
    assert _box(title)[0] + title.property("width") == pytest.approx(x - 6, abs=1)
    assert _one(named_items, following, "chapterButtonFill").property("radius") == 8
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _click_at(window, *_centre_of(following))
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 2", timeout=10_000)
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    assert prev.property("visible") is True and following.property("visible") is False
    x, _y, width, _h = _box(prev)
    assert x + width == pytest.approx(_box(layouts)[0] - 12, abs=1)
    assert _box(title)[0] + title.property("width") == pytest.approx(x - 6, abs=1)
    assert _one(named_items, prev, "chapterButtonText").property("text") == "‹ Prev"
    assert _focused(quick_window) == "readerKeys"
    assert_quiet(quick_window)


# S58 7.2-7 (TestGoToPage::test_a_chapter_change_closes_the_field)
def test_a_chapter_change_closes_the_page_entry(qtbot, make_chapters, quick_window, find,
                                                assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_chapters()
    window = _active(qtbot, quick_window)
    page, _strip = _open(qtbot, quick_window, find)
    vm = reader.vm
    entry = find(page, "readerPageEntry")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _key(window, Qt.Key.Key_G)
    qtbot.waitUntil(lambda: entry.property("visible") is True, timeout=2000)
    _click_at(window, *_centre_of(find(page, "readerNext")))
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 2", timeout=10_000)
    qtbot.waitUntil(lambda: entry.property("visible") is False, timeout=2000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    assert vm.property("viewIndex") == 0
    assert_quiet(quick_window)


# The widget reader opens every chapter on its first page unless a place
# was saved for it (issues #32 and #106); Previous keeps that.
@pytest.mark.parametrize("by", ["keys", "button"])
def test_previous_opens_a_chapter_without_a_saved_place_on_its_first_page(
        qtbot, make_chapters, quick_window, find, named_items, assert_quiet, by):
    from PySide6.QtCore import Qt

    reader = make_chapters()
    window = _active(qtbot, quick_window)
    quick_window.services.nav.openReader(TITLE, "2")
    vm = reader.vm
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 2", timeout=10_000)
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    page = find(quick_window.window, "page_reader")
    wait_for_reader_strip(qtbot, page)
    _key(window, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: vm.property("boundary") == "start", timeout=2000)
    if by == "keys":
        reader.now[0] += 1
        _key(window, Qt.Key.Key_Left)
    else:
        panel = _one(named_items, page, "startPanel")
        qtbot.waitUntil(lambda: panel.property("visible") is True, timeout=2000)
        _click_at(window, *_centre_of(_one(named_items, panel, "panelPrevious")))
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 1", timeout=10_000)
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    assert vm.property("viewCount") > 1
    assert vm.property("viewIndex") == 0 and vm.property("boundary") == ""
    assert_quiet(quick_window)
