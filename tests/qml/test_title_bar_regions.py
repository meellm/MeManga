"""The bars as the system's caption (S46, Windows): each shown bar tells
the chrome its bottom edge, the box of each of its controls (the
wordmark and the reader's title are left to the caption) and the
maximise button's box, again after the window is resized; the drag
area and the frame parts of S45 take nothing; the maximise button shows
the hover and press the chrome reports. A stand-in chrome records each
``setBar``."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_library_shelf import _activate, _laid_out, _resize, _scene
from .test_reader_strip import _open
from .test_title_bar_chrome import _drag, _gap_after_brand
from .test_window_buttons import FakeChrome, _box

TITLE_ITEMS = ("tabBar", "statusIndicator", "bellButton", "addButton", "windowMinimize",
               "windowClose")
READER_ITEMS = ("readerBack", "readerPrev", "readerNext", "readerView", "readerFullscreen",
                "windowMinimize", "windowClose")


@pytest.fixture
def system(quick_services):
    """The stand-in chrome with the bar as the system's caption."""
    quick_services.chrome = FakeChrome(custom=True, system=True)
    return quick_services.chrome


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


def _shown(item):
    return item.property("visible") and item.property("width") > 0


def _approx(box):
    return pytest.approx(tuple(box), abs=1)


def _near(box, want):
    return len(box) == len(want) and all(abs(a - b) <= 1 for a, b in zip(box, want))


def _reported(chrome, boxes, max_box):
    """Whether the last ``setBar`` gave exactly ``boxes`` and ``max_box``
    (within a pixel)."""
    if not chrome.bars:
        return False
    _bottom, got, got_max = chrome.bars[-1]
    return (len(got) == len(boxes) and all(_near(a, b) for a, b in zip(got, boxes))
            and _near(got_max, max_box))


# S46 12
def test_the_title_bar_reports_its_controls_and_again_after_a_resize(qtbot, system,
                                                                     quick_window, find,
                                                                     assert_quiet):
    window = quick_window.window
    _laid_out(quick_window)
    for width in (window.width(), window.width() + 200):
        if width != window.width():
            # The window's own width changes at once; the bars follow when
            # the resize event reaches the content item.
            _resize(qtbot, quick_window, width, window.height())
        _laid_out(quick_window)
        items = [find(window, name) for name in TITLE_ITEMS]
        want = [_box(item) for item in items if _shown(item)]
        assert len(want) >= 5
        assert _box(find(window, "windowMaximize")) == _approx((width - 88, 0, 44, 54))
        qtbot.waitUntil(lambda w=want, x=width: _reported(system, w, (x - 88, 0, 44, 54)),
                        timeout=3000)
        bottom, boxes, _max = system.bars[-1]
        assert bottom == pytest.approx(54, abs=0.5)
        brand = find(window, "brand")
        assert all(abs(box[0] - _scene(brand).x()) > 1 for box in boxes)
    assert_quiet(quick_window)


def test_the_reader_bar_reports_its_controls(qtbot, system, make_view, quick_window, find,
                                             named_items, assert_quiet):
    make_view("continuous")
    page, _strip = _open(qtbot, quick_window, find)
    bar = find(page, "readerTopBar")
    _laid_out(quick_window)
    width = quick_window.window.width()
    shown = []
    for name in READER_ITEMS:
        found = named_items(bar, name)
        if found and _shown(found[0]):
            shown.append(_box(found[0]))
    assert len(shown) >= 5

    def has_all():
        if not system.bars:
            return False
        _bottom, got, got_max = system.bars[-1]
        return (all(any(_near(box, want) for box in got) for want in shown)
                and _near(got_max, (width - 88, 0, 44, 54)))

    qtbot.waitUntil(has_all, timeout=3000)
    bottom, boxes, _max = system.bars[-1]
    assert bottom == pytest.approx(54, abs=0.5)
    (title,) = named_items(bar, "readerTitleBlock")
    assert all(abs(box[0] - _scene(title).x()) > 1 for box in boxes)
    assert_quiet(quick_window)


# S46 13
def test_under_the_system_caption_the_drag_area_takes_nothing(qtbot, system, quick_window,
                                                              find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    _activate(qtbot, quick_window)
    _laid_out(quick_window)
    assert not window.flags() & Qt.WindowType.FramelessWindowHint
    assert find(window, "titleDrag").property("enabled") is False
    assert find(window, "resizeBorders").property("visible") is False
    assert find(window, "windowEdge").property("visible") is False
    assert find(window, "windowButtons").property("visible") is True
    start = _gap_after_brand(find, window)
    _drag(window, start, 6)
    QTest.mouseDClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    assert "move" not in system.calls and "toggleMaximize" not in system.calls
    assert_quiet(quick_window)


def test_the_maximise_button_shows_the_system_s_hover_and_press(qtbot, system, quick_window,
                                                                find, named_items,
                                                                assert_quiet):
    window = quick_window.window
    _laid_out(quick_window)
    maximize = find(window, "windowMaximize")
    assert maximize.property("systemArea") is True
    assert maximize.property("hoverEnabled") is False
    assert find(window, "windowMinimize").property("systemArea") is False
    (fill,) = named_items(maximize, "windowButtonFill")
    assert fill.property("visible") is False
    system.set_max(hovered=True)
    qtbot.waitUntil(lambda: fill.property("visible") is True, timeout=2000)
    assert fill.property("opacity") == pytest.approx(1)
    system.set_max(hovered=True, pressed=True)
    qtbot.waitUntil(lambda: fill.property("opacity") == pytest.approx(0.8), timeout=2000)
    (tips,) = named_items(maximize, "toolTipLoader")
    assert tips.property("active") is False
    system.set_max()
    qtbot.waitUntil(lambda: fill.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)
