"""The reader's single-page and two-page layouts: the layout buttons in
the top bar (place, tab order, Space and Return), a view's pages in the
1100 x 650 body (409 x 614 at 18 px padding; a pair touching, the lower
page on the right under right to left), the turn keys on a focused
button, back to the strip at the same page, a resize, a reopened
chapter at its saved view, and a turn showing what was decoded ahead."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_library_shelf import _accessible
from .test_reader_strip import (TITLE, _box, _focused, _item, _items, _open, _row,
                                _tab_to_retry, _until_sharp)

MODES = ("continuous", "single", "double")
BODY_TOP = 54  # the bar's height; no credit line
FITTED = (409, 614)  # an 800 x 1200 page fitted to the 1100 x 650 body
SINGLE_X = (1100 - 409) / 2
PAIR_X = (1100 - 2 * 409) / 2
PROBE = """import QtQuick
import MeManga.Theme
Item {
    property string line: Theme.palette.line
    property string accent: Theme.palette.accent
    property string ink2: Theme.palette.ink2
}
"""


@pytest.fixture
def make_paged(quick_services, tmp_path, monkeypatch):
    """make_paged(mode, page=None, wide=None): see ``reader_fakes.Readers``."""
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


def _active(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    return window


def _press(window, key, modifiers=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(window, key, modifiers or Qt.KeyboardModifier.NoModifier)


def _shown(qtbot, strip, pages):
    """Wait until the strip has an item for exactly ``pages``."""
    wanted = {f"readerPage_{page}" for page in pages}
    qtbot.waitUntil(lambda: {c.objectName() for c in _items(strip)} == wanted, timeout=2000)


def _page_box(page, x):
    return pytest.approx((x, BODY_TOP + 18, *FITTED), abs=1)


def _until_at(qtbot, strip, page, box):
    """Wait until ``page``'s item is at ``box``: an item can be shown
    before the last fit (a size change refits after the resize pause)."""
    def at():
        item = _item(strip, page)
        return item is not None and _box(item) == box

    try:
        qtbot.waitUntil(at, timeout=2000)
    except AssertionError:
        item = _item(strip, page)
        found = None if item is None else _box(item)
        raise AssertionError(f"page {page} at {found}, body {_box(strip)}, not {box}") from None


# 24
def test_the_layout_buttons_sit_at_the_bars_right(qtbot, make_paged, quick_window, find,
                                                 named_items, make_item, assert_quiet):
    probe = make_item(PROBE)
    make_paged()
    page, _strip = _open(qtbot, quick_window, find)
    # The group ends 6 px before View, which ends 10 px before the zoom
    # group (104 wide, 6 px before the 34 px fullscreen button, 14 px from
    # the right).
    view = find(page, "readerView")
    assert _box(view)[0] + view.property("width") == pytest.approx(
        1100 - 14 - 34 - 6 - 104 - 10, abs=1)
    left = _box(view)[0] - 6 - 112
    group = find(page, "readerLayouts")
    assert _box(group) == pytest.approx((left, 10, 112, 34), abs=1)
    for i, mode in enumerate(MODES):
        (button,) = named_items(page, f"layout_{mode}")
        assert _box(button) == pytest.approx((left + 3 + 36 * i, 13, 34, 28), abs=1)
    title = find(page, "readerTitleBlock")
    assert _box(title)[0] + title.property("width") == pytest.approx(left - 6, abs=1)
    # The current layout: a line fill and an accent glyph; the others an
    # ink2 glyph on no fill.
    (current,) = named_items(page, "layout_continuous")
    (other,) = named_items(page, "layout_single")
    (fill,) = named_items(current, "layoutFill")
    (glyph,) = named_items(current, "layoutGlyph")
    assert fill.property("color").name().lower() == probe.property("line").lower()
    assert glyph.property("color").name().lower() == probe.property("accent").lower()
    (fill,) = named_items(other, "layoutFill")
    (glyph,) = named_items(other, "layoutGlyph")
    assert fill.property("color").alpha() == 0
    assert glyph.property("color").name().lower() == probe.property("ink2").lower()
    assert_quiet(quick_window)


# 25, 26, 27
def test_the_layout_buttons_switch_and_turn_by_keyboard(qtbot, make_paged, quick_window, find,
                                                        assert_quiet):
    from PySide6.QtCore import Qt

    window = _active(qtbot, quick_window)
    reader = make_paged()
    vm = reader.vm
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    order = []
    for _ in range(4):
        _press(window, Qt.Key.Key_Tab)
        order.append(_focused(quick_window))
    assert order == ["readerBack", "layout_continuous", "layout_single", "layout_double"]
    # Space on "Single page": one page, fitted, focus kept.
    _press(window, Qt.Key.Key_Backtab)
    assert _focused(quick_window) == "layout_single"
    _press(window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: vm.property("layout") == "single", timeout=2000)
    assert reader.config.entry(TITLE)["reader_mode"] == "single"
    _shown(qtbot, strip, [0])
    _until_at(qtbot, strip, 0, _page_box(0, SINGLE_X))
    assert _focused(quick_window) == "layout_single"
    # Return on "Two-page spread": the cover alone, then a pair.
    _press(window, Qt.Key.Key_Tab)
    _press(window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: vm.property("layout") == "double", timeout=2000)
    _shown(qtbot, strip, [0])
    # An arrow on a layout button turns the page (Left is forward under
    # right to left); the lower page is on the right.
    _press(window, Qt.Key.Key_Left)
    assert vm.property("viewIndex") == 1
    _shown(qtbot, strip, [1, 2])
    assert _box(_item(strip, 2)) == _page_box(2, PAIR_X)
    assert _box(_item(strip, 1)) == _page_box(1, PAIR_X + 409)
    assert _focused(quick_window) == "layout_double"
    _press(window, Qt.Key.Key_End)
    assert vm.property("viewIndex") == vm.property("viewCount") - 1
    _press(window, Qt.Key.Key_Home)
    assert vm.property("viewIndex") == 0
    _press(window, Qt.Key.Key_Left)
    assert vm.property("layout") == "double" and vm.property("viewIndex") == 1
    # Back to the strip at the view's first page.
    _press(window, Qt.Key.Key_Backtab)
    _press(window, Qt.Key.Key_Backtab)
    assert _focused(quick_window) == "layout_continuous"
    _press(window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: vm.property("layout") == "continuous", timeout=2000)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(1080, abs=1),
                    timeout=2000)
    qtbot.waitUntil(lambda: _item(strip, 1) is not None, timeout=2000)
    assert _item(strip, 1).property("y") == pytest.approx(1080, abs=1)
    assert_quiet(quick_window)


# 28
def test_a_resize_centres_the_page_again(qtbot, make_paged, quick_window, find, assert_quiet):
    reader = make_paged("single")
    _page, strip = _open(qtbot, quick_window, find)
    _shown(qtbot, strip, [0])
    _until_at(qtbot, strip, 0, _page_box(0, SINGLE_X))
    with qtbot.waitSignal(reader.vm.geometryChanged, timeout=3000):
        quick_window.window.resize(900, 750)
    qtbot.waitUntil(lambda: strip.property("contentWidth") == pytest.approx(900), timeout=2000)
    assert _box(_item(strip, 0)) == _page_box(0, (900 - 409) / 2)
    assert_quiet(quick_window)


# 29
def test_a_paged_chapter_reopens_at_its_saved_view(qtbot, make_paged, quick_window, find,
                                                   assert_quiet):
    reader = make_paged("single", page=5)
    _page, strip = _open(qtbot, quick_window, find)
    assert reader.vm.property("viewIndex") == 5
    _shown(qtbot, strip, [5])
    _until_at(qtbot, strip, 5, _page_box(5, SINGLE_X))
    _until_sharp(qtbot, reader.vm, 5)
    assert 0 not in [page for page, _w, _h in reader.queued]
    assert_quiet(quick_window)


def test_a_wide_page_is_alone_in_double(qtbot, make_paged, quick_window, find, assert_quiet):
    reader = make_paged("double", page=3, wide=3)
    _page, strip = _open(qtbot, quick_window, find)
    assert reader.vm.property("viewIndex") == 2  # (0), (1, 2), (3)
    _shown(qtbot, strip, [3])
    _until_at(qtbot, strip, 3, pytest.approx((PAIR_X, BODY_TOP + 18, 818, 614), abs=1))
    assert_quiet(quick_window)


# 30
def test_a_turn_shows_what_was_decoded_ahead(qtbot, make_paged, quick_window, find,
                                             assert_quiet):
    from PySide6.QtCore import Qt

    window = _active(qtbot, quick_window)
    reader = make_paged("single")
    vm = reader.vm
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _until_sharp(qtbot, vm, 0)
    assert [page for page, _w, _h in reader.queued] == [0, 1, 2, 3]
    raster = reader.queued[1][1:]
    mark = len(reader.queued)
    _press(window, Qt.Key.Key_Left)
    assert vm.property("viewIndex") == 1
    # Only the view newly in reach is decoded.
    assert reader.queued[mark:] == [(4, *raster)]
    _until_sharp(qtbot, vm, 1)
    assert_quiet(quick_window)


def test_a_turn_from_a_focused_retry_gives_the_focus_to_the_page(qtbot, make_paged,
                                                                declared_png, quick_window,
                                                                find, assert_quiet):
    from PySide6.QtCore import Qt

    window = _active(qtbot, quick_window)
    # The first page has a header with no pixels behind it: it fails.
    vm = make_paged("single", special={0: declared_png(800, 1200)}).vm
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _row(vm, 0).get("pageState") == "failed", timeout=10_000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _tab_to_retry(quick_window)
    # Left is forward under right to left; the failed page's item goes.
    _press(window, Qt.Key.Key_Left)
    assert vm.property("viewIndex") == 1
    _shown(qtbot, strip, [1])
    assert _focused(quick_window) == "readerKeys"
    _press(window, Qt.Key.Key_Left)
    assert vm.property("viewIndex") == 2
    _shown(qtbot, strip, [2])
    assert_quiet(quick_window)


def test_another_chapter_from_a_focused_retry_gives_the_focus_to_the_page(
        qtbot, make_paged, declared_png, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    window = _active(qtbot, quick_window)
    # Chapter 1's first page fails; chapter 2 is downloaded too.
    vm = make_paged("single", special={0: declared_png(800, 1200)}, second=True).vm
    _page, _strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _row(vm, 0).get("pageState") == "failed", timeout=10_000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    # Through the bar (with Next) to the page's Retry.
    for _ in range(12):
        _press(window, Qt.Key.Key_Tab)
        if _focused(quick_window) == "pageRetry":
            break
    assert _focused(quick_window) == "pageRetry"
    # N opens chapter 2: the Retry goes with chapter 1's page.
    _press(window, Qt.Key.Key_N)
    qtbot.waitUntil(lambda: vm.property("chapterText") == "Chapter 2", timeout=10_000)
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    assert vm.property("viewIndex") == 0
    _press(window, Qt.Key.Key_Left)
    assert vm.property("viewIndex") == 1
    assert_quiet(quick_window)


def test_the_bars_controls_are_named_for_assistive_tech(qtbot, make_paged, quick_window, find,
                                                        named_items, assert_quiet):
    make_paged("single")
    page, _strip = _open(qtbot, quick_window, find)
    assert _accessible(find(page, "readerBack")).property("name") == "Back to series"
    # The layouts are radio buttons; the current one says so.
    for mode in MODES:
        (button,) = named_items(page, f"layout_{mode}")
        tip = button.property("toolTip")
        assert tip
        expected = f"{tip}, current layout" if mode == "single" else tip
        assert _accessible(button).property("description") == expected
    zoom = _accessible(find(page, "readerZoomLabel"))
    assert zoom.property("name") == "Zoom"
    assert zoom.property("description") == find(page, "readerZoomText").property("text")
    field = _accessible(find(page, "readerPageField"))
    assert field.property("name") == "Go to page"
    assert field.property("description")
    assert_quiet(quick_window)
