"""The reader's continuous strip: page items for the kept range only, the
stand-in until a page's pixels are in memory, the pixels themselves
(looked up on the interface thread, tiled when tall), scrolling, focus,
a resize holding the position, and the stand-in colours. Then the place
in the chapter (restored, saved, cleared) and failed pages with Retry."""

from __future__ import annotations

import io
import logging
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from .conftest import wait_for_reader_strip
from .series_fakes import Config

TITLE = "Akira"
LIBRARY = [{"title": TITLE, "status": "reading", "source": "mock.test",
            "url": "https://mock.test/akira"}]
PAGES = 13  # twelve 800 x 1200 pages, then one 800 x 12000
TALL = 12
COLOURS = [(40 + 15 * i, 200 - 10 * i, 90 + 8 * i) for i in range(PAGES)]
GATE_S = 10.0
PROBE = """import QtQuick
import MeManga.Theme
Item {
    property string pg1: Theme.palette.pg1
}
"""


def _cbz(path: Path, special: dict | None = None) -> None:
    """The test chapter; ``special`` replaces pages by index with bytes."""
    from PIL import Image

    special = special or {}
    with zipfile.ZipFile(path, "w") as archive:
        for i, colour in enumerate(COLOURS):
            if i in special:
                archive.writestr(f"page{i:03d}.png", special[i])
                continue
            size = (800, 12000) if i == TALL else (800, 1200)
            buffer = io.BytesIO()
            Image.new("RGB", size, colour).save(buffer, "PNG")
            archive.writestr(f"page{i:03d}.png", buffer.getvalue())


class Gate:
    """Page decodes wait here until ``release()`` (at most GATE_S)."""

    def __init__(self, monkeypatch):
        from memanga.gui.quick.reader import page_files

        self._real = page_files.render_page
        self._event = threading.Event()
        monkeypatch.setattr(page_files, "render_page", self._render)

    def _render(self, *args, **kwargs):
        self._event.wait(GATE_S)
        return self._real(*args, **kwargs)

    def release(self):
        self._event.set()


@pytest.fixture
def make_reader(quick_services, tmp_path, monkeypatch):
    """make_reader(special=None): the reader over one series whose chapter
    1 is the test CBZ; the page lookups record their thread and the page
    requests their index (``requested``)."""
    from memanga.gui.quick.reader import page_files
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel
    from memanga.state import State

    made = []
    requested = []
    real_request = page_files.PageLoader.request

    def request(self, index, ref, width, height):
        requested.append(index)
        return real_request(self, index, ref, width, height)

    monkeypatch.setattr(page_files.PageLoader, "request", request)

    def make(special=None):
        config = Config({"manga": [dict(m) for m in LIBRARY]})
        config.download_dir = str(tmp_path / "downloads")
        state = State(config_dir=tmp_path / "state")
        folder = Path(config.download_dir) / TITLE
        folder.mkdir(parents=True)
        _cbz(folder / f"{TITLE} - Chapter 1.cbz", special)
        state.add_downloaded_chapter(TITLE, "1")
        controller = SimpleNamespace(config=config, state=state)
        quick_services.reader.close()
        vm = ReaderViewModel(controller, quick_services.nav)
        quick_services.reader = vm
        threads = []
        lookup = vm.page_image

        def recording(id):  # noqa: A002 (the provider's id)
            threads.append(threading.current_thread())
            return lookup(id)

        vm.page_image = recording
        made.append(vm)
        return SimpleNamespace(vm=vm, nav=quick_services.nav, threads=threads, state=state,
                               requested=requested)

    yield make
    for vm in made:
        vm.close()


@pytest.fixture
def strip_reader(make_reader):
    return make_reader()


def _open(qtbot, quick_window, find):
    quick_window.services.nav.openReader(TITLE, "1")
    vm = quick_window.services.reader
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    page = find(quick_window.window, "page_reader")
    qtbot.waitUntil(lambda: _visual(page, "readerStrip") is not None, timeout=2000)
    strip = _visual(page, "readerStrip")
    qtbot.waitUntil(lambda: vm.window.count > 0, timeout=2000)
    wait_for_reader_strip(qtbot, page)
    return page, strip


def _visual(item, name):
    """The first item called ``name`` below ``item`` in the visual tree."""
    for child in item.childItems():
        if child.objectName() == name:
            return child
        found = _visual(child, name)
        if found is not None:
            return found
    return None


def _row(vm, page):
    index = vm.window.rowOf(str(page))
    return vm.window.get(index) if index >= 0 else {}


def _until_sharp(qtbot, vm, page, timeout=10_000):
    qtbot.waitUntil(lambda: _row(vm, page).get("pageState") == "sharp", timeout=timeout)


def _scene(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0))


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _items(strip):
    content = strip.property("contentItem")
    return [c for c in content.childItems() if c.objectName().startswith("readerPage_")]


def _item(strip, page):
    return next((c for c in _items(strip) if c.objectName() == f"readerPage_{page}"), None)


def _pixel(quick_window, item, x, y):
    from PySide6.QtCore import QPointF

    grab = quick_window.window.grabWindow()
    ratio = grab.devicePixelRatio()
    point = item.mapToScene(QPointF(x + 0.5, y + 0.5))
    colour = grab.pixelColor(int(point.x() * ratio), int(point.y() * ratio))
    return colour.red(), colour.green(), colour.blue()


def _close(actual, expected, tolerance=3):
    return all(abs(a - e) <= tolerance for a, e in zip(actual, expected))


# 30
def test_the_strip_is_shown_and_pages_are_looked_up_on_the_interface_thread(
        qtbot, strip_reader, quick_window, find, assert_quiet):
    page, strip = _open(qtbot, quick_window, find)
    assert strip.property("visible") is True
    _until_sharp(qtbot, strip_reader.vm, 0)
    qtbot.waitUntil(lambda: len(strip_reader.threads) > 0, timeout=5000)
    assert set(strip_reader.threads) == {threading.main_thread()}
    assert find(page, "readerMessage").property("visible") is False
    assert_quiet(quick_window)


# 31
def test_geometry(qtbot, strip_reader, quick_window, find, assert_quiet):
    vm = strip_reader.vm
    page, strip = _open(qtbot, quick_window, find)
    assert _box(strip) == pytest.approx((0, 54, 1100, 650), abs=1)
    first = _item(strip, 0)
    assert _box(first) == pytest.approx((190, 54, 720, 1080), abs=1)
    assert first.property("y") == pytest.approx(0)
    assert strip.property("contentWidth") == pytest.approx(vm.property("contentWidth"))
    assert strip.property("contentHeight") == pytest.approx(vm.property("contentHeight"))
    # The pages, then the end panel ("You are caught up") 32 px under the
    # last page, then the 40 px bottom margin.
    assert vm.property("stripEnd") == 12 * 1080 + 10800
    panel = find(page, "endPanelStrip")
    qtbot.waitUntil(lambda: panel.property("visible") is True, timeout=2000)
    qtbot.waitUntil(lambda: vm.property("contentHeight") == pytest.approx(
        12 * 1080 + 10800 + 32 + panel.property("height") + 40, abs=1), timeout=2000)
    assert len(_items(strip)) == vm.window.count == 5 < PAGES
    assert _row(vm, 0)["label"] == "Page 1"
    assert_quiet(quick_window)


# 32
def test_pixels_reach_the_screen(qtbot, strip_reader, quick_window, find, assert_quiet):
    vm = strip_reader.vm
    _page, strip = _open(qtbot, quick_window, find)
    _until_sharp(qtbot, vm, 0)
    first = _item(strip, 0)
    qtbot.waitUntil(lambda: _close(_pixel(quick_window, first, 360, 540), COLOURS[0]),
                    timeout=5000)
    assert_quiet(quick_window)


# 33
def test_a_page_shows_its_stand_in_until_its_pixels_arrive(qtbot, strip_reader, quick_window,
                                                          find, monkeypatch, assert_quiet):
    gate = Gate(monkeypatch)
    try:
        _page, strip = _open(qtbot, quick_window, find)
        first = _item(strip, 0)
        stand_in = _visual(first, "pageStandIn")
        text = _visual(first, "pageStandInText")
        assert stand_in.property("visible") is True
        assert text.property("text") == "Page 1"
        assert text.property("font").pixelSize() == 13
        assert _box(text) == pytest.approx((198, 62, 704, 1064), abs=1)
        assert _row(strip_reader.vm, 0)["pageState"] == "empty"
    finally:
        gate.release()
    _until_sharp(qtbot, strip_reader.vm, 0)
    qtbot.waitUntil(lambda: stand_in.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


# 34
def test_scrolling_moves_the_kept_items(qtbot, strip_reader, quick_window, find, assert_quiet):
    vm = strip_reader.vm
    _page, strip = _open(qtbot, quick_window, find)
    strip.setProperty("contentY", 6 * 1080)
    qtbot.waitUntil(lambda: vm.window.rowOf("6") >= 0 and vm.window.rowOf("0") < 0,
                    timeout=2000)
    assert _item(strip, 6) is not None
    _until_sharp(qtbot, vm, 6)
    strip.setProperty("contentY", 0)
    qtbot.waitUntil(lambda: vm.window.rowOf("0") >= 0, timeout=2000)
    assert _item(strip, 0) is not None
    assert vm.window.count < PAGES
    assert_quiet(quick_window)


# 35
def test_a_tall_page_is_sharp_over_its_whole_height(qtbot, strip_reader, quick_window, find,
                                                    named_items, assert_quiet):
    vm = strip_reader.vm
    _page, strip = _open(qtbot, quick_window, find)
    strip.setProperty("contentY", TALL * 1080)
    _until_sharp(qtbot, vm, TALL)
    tall = _item(strip, TALL)
    assert tall.property("height") == pytest.approx(10800)
    qtbot.waitUntil(lambda: len(named_items(tall, "pageTile")) == 3, timeout=2000)
    tiles = sorted(named_items(tall, "pageTile"), key=lambda t: t.property("y"))
    assert tiles[0].property("y") == pytest.approx(0, abs=1)
    for before, after in zip(tiles, tiles[1:]):
        assert before.property("y") + before.property("height") == pytest.approx(
            after.property("y"), abs=1)
    last = tiles[-1]
    assert last.property("y") + last.property("height") == pytest.approx(10800, abs=1)
    assert all(t.property("width") == pytest.approx(720) for t in tiles)
    assert_quiet(quick_window)


# 36
def test_focus_escape_and_leaving_while_pages_decode(qtbot, strip_reader, quick_window, find,
                                                    monkeypatch, caplog, assert_quiet):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    gate = Gate(monkeypatch)
    try:
        _page, strip = _open(qtbot, quick_window, find)
        qtbot.waitUntil(lambda: window.activeFocusItem() is not None
                        and window.activeFocusItem().objectName() == "readerKeys",
                        timeout=2000)
        centre = strip.mapToScene(QPointF(550, 300)).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         centre)
        assert window.activeFocusItem().objectName() == "readerKeys"
        with caplog.at_level(logging.WARNING):
            QTest.keyClick(window, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
            assert strip_reader.nav.page == "detail"
    finally:
        gate.release()
    qtbot.waitUntil(lambda: strip_reader.vm.window.count == 0, timeout=2000)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert_quiet(quick_window)


# 37 (the window is at least 900 wide, where the medium column is still
# 720: a resize re-centres the pages and keeps the position; a change of
# column, held after the debounce, is a unit test of the page window)
def test_a_resize_keeps_the_page_at_the_top(qtbot, strip_reader, quick_window, find,
                                            assert_quiet):
    vm = strip_reader.vm
    window = quick_window.window
    _page, strip = _open(qtbot, quick_window, find)
    strip.setProperty("contentY", 3 * 1080)
    with qtbot.waitSignal(vm.geometryChanged, timeout=3000):
        window.resize(900, 750)
    qtbot.waitUntil(lambda: strip.property("width") == pytest.approx(900), timeout=2000)
    assert strip.property("contentWidth") == pytest.approx(900)
    assert strip.property("contentY") == pytest.approx(3 * 1080, abs=1)
    third = _item(strip, 3)
    assert third is not None
    assert third.property("y") == pytest.approx(strip.property("contentY"), abs=1)
    assert _box(third)[0] == pytest.approx(90, abs=1)
    assert third.property("width") == pytest.approx(720)
    assert_quiet(quick_window)


# 38
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_stand_in_colours(qtbot, strip_reader, quick_window, find, make_item, monkeypatch,
                          theme, assert_quiet):
    quick_window.services.appearance.setTheme(theme)
    probe = make_item(PROBE)
    gate = Gate(monkeypatch)
    try:
        _page, strip = _open(qtbot, quick_window, find)
        first = _item(strip, 0)
        base = _visual(first, "pageStandInBase")
        assert base.property("color").name().lower() == probe.property("pg1").lower()
        bands = _visual(first, "pageStandInBands")
        assert bands.property("source").toString().startswith(
            "image://pagefill/" + probe.property("pg1").lower().lstrip("#"))
    finally:
        gate.release()
    assert_quiet(quick_window)


# ── The place in the chapter, failed pages ─────────────────────

def _focused(quick_window):
    item = quick_window.window.activeFocusItem()
    return item.objectName() if item is not None else ""


# 21
def test_a_chapter_reopens_where_it_was_left(qtbot, make_reader, quick_window, find,
                                             assert_quiet):
    reader = make_reader()
    reader.state.set_reader_position(TITLE, "1", mode="continuous", page_index=6,
                                     page_offset=0.0, page_count=PAGES)
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(6 * 1080, abs=1),
                    timeout=2000)
    sixth = _item(strip, 6)
    assert sixth is not None
    assert sixth.property("y") == pytest.approx(strip.property("contentY"), abs=1)
    _until_sharp(qtbot, reader.vm, 6)
    assert 0 not in reader.requested
    assert_quiet(quick_window)


# 22
def test_the_place_is_saved_on_leaving_and_cleared_at_the_top(qtbot, make_reader, quick_window,
                                                              find, assert_quiet):
    from shiboken6 import isValid

    reader = make_reader()
    page, strip = _open(qtbot, quick_window, find)
    strip.setProperty("contentY", 3 * 1080 + 540)  # as the user
    reader.nav.back()
    record = reader.state.get_reader_position(TITLE, "1")
    assert (record["mode"], record["page_index"], record["page_count"]) == (
        "continuous", 3, PAGES)
    assert record["page_offset"] == pytest.approx(0.5, abs=0.01)
    # The page left is deleted on a later turn of the event loop; until
    # then it would be found in place of the new one.
    qtbot.waitUntil(lambda: not isValid(page), timeout=2000)
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(3 * 1080 + 540, abs=1),
                    timeout=2000)
    strip.setProperty("contentY", 0)
    reader.nav.back()
    assert reader.state.get_reader_position(TITLE, "1") is None
    assert_quiet(quick_window)


# The bar's controls left to right, then the page's Retry button.
TAB_ORDER = ["readerBack", "layout_continuous", "layout_single", "layout_double", "readerView",
             "readerZoomOut", "readerZoomIn", "readerFullscreen", "pageRetry"]


def _tab_to_retry(quick_window):
    """Tab from the page through the bar to the failed page's Retry,
    checking the order on the way."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    visited = []
    for _ in range(len(TAB_ORDER)):
        QTest.keyClick(quick_window.window, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
        visited.append(_focused(quick_window))
        if visited[-1] == "pageRetry":
            break
    assert visited == TAB_ORDER


def _failing(make_reader, declared_png):
    # Page 3: a header with no pixels behind it (fails to decode);
    # page 4: a header over the pixel limit (never decoded).
    return make_reader({2: declared_png(800, 1200), 3: declared_png(70000, 70000)})


# 23
def test_a_failed_page_says_so_and_retries(qtbot, make_reader, declared_png, quick_window, find,
                                           named_items, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    reader = _failing(make_reader, declared_png)
    vm = reader.vm
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _row(vm, 2).get("pageState") == "failed", timeout=10_000)
    third = _item(strip, 2)
    qtbot.waitUntil(lambda: len(named_items(third, "pageRetry")) == 1, timeout=2000)
    (text,) = named_items(third, "pageFailureText")
    (button,) = named_items(third, "pageRetry")
    assert text.property("text") == "Page 3 couldn't be loaded."
    assert text.property("font").pixelSize() == 13
    assert button.property("visible") is True
    bottom = button.property("y") + button.property("height")
    assert bottom == pytest.approx(third.property("height") - 8, abs=1)
    fourth = _item(strip, 3)
    (large,) = named_items(fourth, "pageFailureText")
    assert large.property("text") == "Page 4 is too large to show (70000 x 70000 pixels)."
    assert not [b for b in named_items(fourth, "pageRetry") if b.property("visible")]
    # Tab reaches Retry after the bar.
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _tab_to_retry(quick_window)
    before = reader.requested.count(2)
    QTest.keyClick(window, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    assert reader.requested.count(2) == before + 1
    # 24: it fails again; focus is on the page, nothing else took it.
    qtbot.waitUntil(lambda: _row(vm, 2).get("pageState") == "failed", timeout=10_000)
    assert _focused(quick_window) == "readerKeys"
    # R retries the failed pages on screen: bring page 3 into view.
    strip.setProperty("contentY", 2 * 1080)
    before = reader.requested.count(2)
    QTest.keyClick(window, Qt.Key.Key_R, Qt.KeyboardModifier.NoModifier)
    assert reader.requested.count(2) == before + 1
    assert 3 not in reader.requested
    qtbot.waitUntil(lambda: _row(vm, 2).get("pageState") == "failed", timeout=10_000)
    assert_quiet(quick_window)


def test_reading_keys_on_a_retry_button_read(qtbot, make_reader, declared_png, quick_window,
                                             find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from memanga.gui.quick.reader.turning import smart_step

    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    vm = _failing(make_reader, declared_png).vm
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _row(vm, 2).get("pageState") == "failed", timeout=10_000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _tab_to_retry(quick_window)
    before = strip.property("contentY")
    step = smart_step(strip.property("height"))  # 552 in the 650 px body
    QTest.keyClick(window, Qt.Key.Key_PageDown, Qt.KeyboardModifier.NoModifier)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(before + step, abs=1),
                    timeout=2000)
    assert _focused(quick_window) == "pageRetry"
    assert_quiet(quick_window)


def test_a_retry_scrolled_out_of_the_kept_pages_gives_the_focus_to_the_page(
        qtbot, make_reader, declared_png, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    vm = _failing(make_reader, declared_png).vm
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _row(vm, 2).get("pageState") == "failed", timeout=10_000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _tab_to_retry(quick_window)
    # End: page 3 leaves the kept range and its item goes away.
    QTest.keyClick(window, Qt.Key.Key_End, Qt.KeyboardModifier.NoModifier)
    qtbot.waitUntil(lambda: _item(strip, 2) is None, timeout=2000)
    assert strip.property("contentY") > 0
    assert _focused(quick_window) == "readerKeys"
    QTest.keyClick(window, Qt.Key.Key_Home, Qt.KeyboardModifier.NoModifier)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(0, abs=1),
                    timeout=2000)
    assert_quiet(quick_window)


# A page that can't be read at all (no image header) keeps its
# place in the chapter and fails there, with Retry.
def test_an_unreadable_page_keeps_its_place_and_fails(qtbot, make_reader, quick_window, find,
                                                      named_items, assert_quiet):
    vm = make_reader({2: b"not an image"}).vm
    _page, strip = _open(qtbot, quick_window, find)
    assert len(vm._session.pages) == PAGES
    qtbot.waitUntil(lambda: _row(vm, 2).get("pageState") == "failed", timeout=10_000)
    third = None

    def failed():
        nonlocal third
        third = _item(strip, 2)
        return third is not None and len(named_items(third, "pageRetry")) == 1

    qtbot.waitUntil(failed, timeout=2000)
    (text,) = named_items(third, "pageFailureText")
    (button,) = named_items(third, "pageRetry")
    assert text.property("text") == "Page 3 couldn't be loaded."
    assert button.property("visible") is True
    assert _row(vm, 3).get("pageState") != "failed"
    assert_quiet(quick_window)
