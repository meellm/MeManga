"""The reader's single-page and two-page layouts: the layout buttons in
the top bar (place, tab order, Space and Return), a view's pages in the
1100 x 696 body (440 x 660 at 18 px padding; a pair touching, the lower
page on the right under right to left), the turn keys on a focused
button, back to the strip at the same page, a resize, a reopened
chapter at its saved view, and a turn showing what was decoded ahead."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from .series_fakes import Config
from .test_reader_strip import (LIBRARY, PAGES, TITLE, _box, _cbz, _focused, _item, _items,
                                _open, _until_sharp)

MODES = ("continuous", "single", "double")
BODY_TOP = 54  # the bar's height; no credit line
FITTED = (440, 660)  # an 800 x 1200 page fitted to the 1100 x 696 body
PROBE = """import QtQuick
import MeManga.Theme
Item {
    property string line: Theme.palette.line
    property string accent: Theme.palette.accent
    property string ink2: Theme.palette.ink2
}
"""


def _wide_png():
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (1600, 1200), (90, 90, 90)).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def make_paged(quick_services, tmp_path, monkeypatch):
    """make_paged(mode, page=None, wide=None): the reader over chapter 1
    of the test series (page ``wide`` 1600 x 1200), its layout ``mode``
    stored for the series and, with ``page``, a saved place there; the
    decodes queued are recorded in ``queued`` as (page, width,
    height)."""
    from memanga.gui.pages import reader_pages
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel
    from memanga.state import State

    made = []
    queued = []
    real_request = reader_pages.PageLoader.request

    def request(self, index, ref, width, height):
        taken = real_request(self, index, ref, width, height)
        if taken:
            queued.append((index, width, height))
        return taken

    monkeypatch.setattr(reader_pages.PageLoader, "request", request)

    def make(mode="continuous", page=None, wide=None):
        config = Config({"manga": [dict(m, reader_mode=mode) for m in LIBRARY]})
        config.save_later = lambda: None
        config.download_dir = str(tmp_path / "downloads")
        state = State(config_dir=tmp_path / "state")
        folder = Path(config.download_dir) / TITLE
        folder.mkdir(parents=True)
        special = {wide: _wide_png()} if wide is not None else None
        _cbz(folder / f"{TITLE} - Chapter 1.cbz", special)
        state.add_downloaded_chapter(TITLE, "1")
        if page is not None:
            state.set_reader_position(TITLE, "1", mode=mode, page_index=page,
                                      page_count=PAGES)
        controller = SimpleNamespace(config=config, state=state)
        quick_services.reader.close()
        vm = ReaderViewModel(controller, quick_services.nav)
        quick_services.reader = vm
        made.append(vm)
        return SimpleNamespace(vm=vm, config=config, state=state, queued=queued)

    yield make
    for vm in made:
        vm.close()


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


# 24
def test_the_layout_buttons_sit_at_the_bars_right(qtbot, make_paged, quick_window, find,
                                                 named_items, make_item, assert_quiet):
    probe = make_item(PROBE)
    make_paged()
    page, _strip = _open(qtbot, quick_window, find)
    group = find(page, "readerLayouts")
    assert _box(group) == pytest.approx((974, 10, 112, 34), abs=1)
    for i, mode in enumerate(MODES):
        (button,) = named_items(page, f"layout_{mode}")
        assert _box(button) == pytest.approx((977 + 36 * i, 13, 34, 28), abs=1)
    title = find(page, "readerTitleBlock")
    assert _box(title)[0] + title.property("width") == pytest.approx(974 - 6, abs=1)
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
    assert _box(_item(strip, 0)) == _page_box(0, 330)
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
    assert _box(_item(strip, 2)) == _page_box(2, 110)
    assert _box(_item(strip, 1)) == _page_box(1, 550)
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
    assert _box(_item(strip, 0)) == _page_box(0, 330)
    with qtbot.waitSignal(reader.vm.geometryChanged, timeout=3000):
        quick_window.window.resize(900, 750)
    qtbot.waitUntil(lambda: strip.property("contentWidth") == pytest.approx(900), timeout=2000)
    assert _box(_item(strip, 0)) == _page_box(0, 230)
    assert_quiet(quick_window)


# 29
def test_a_paged_chapter_reopens_at_its_saved_view(qtbot, make_paged, quick_window, find,
                                                   assert_quiet):
    reader = make_paged("single", page=5)
    _page, strip = _open(qtbot, quick_window, find)
    assert reader.vm.property("viewIndex") == 5
    _shown(qtbot, strip, [5])
    assert _box(_item(strip, 5)) == _page_box(5, 330)
    _until_sharp(qtbot, reader.vm, 5)
    assert 0 not in [page for page, _w, _h in reader.queued]
    assert_quiet(quick_window)


def test_a_wide_page_is_alone_in_double(qtbot, make_paged, quick_window, find, assert_quiet):
    reader = make_paged("double", page=3, wide=3)
    _page, strip = _open(qtbot, quick_window, find)
    assert reader.vm.property("viewIndex") == 2  # (0), (1, 2), (3)
    _shown(qtbot, strip, [3])
    assert _box(_item(strip, 3)) == pytest.approx((110, BODY_TOP + 18, 880, 660), abs=1)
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
