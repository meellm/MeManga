"""The reader's continuous strip: page items for the kept range only, the
stand-in until a page's pixels are in memory, the pixels themselves
(looked up on the interface thread, tiled when tall), scrolling, focus,
a resize holding the position, and the stand-in colours."""

from __future__ import annotations

import io
import logging
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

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


def _cbz(path: Path) -> None:
    from PIL import Image

    with zipfile.ZipFile(path, "w") as archive:
        for i, colour in enumerate(COLOURS):
            size = (800, 12000) if i == TALL else (800, 1200)
            buffer = io.BytesIO()
            Image.new("RGB", size, colour).save(buffer, "PNG")
            archive.writestr(f"page{i:03d}.png", buffer.getvalue())


class Gate:
    """Page decodes wait here until ``release()`` (at most GATE_S)."""

    def __init__(self, monkeypatch):
        from memanga.gui.pages import reader_pages

        self._real = reader_pages.render_page
        self._event = threading.Event()
        monkeypatch.setattr(reader_pages, "render_page", self._render)

    def _render(self, *args, **kwargs):
        self._event.wait(GATE_S)
        return self._real(*args, **kwargs)

    def release(self):
        self._event.set()


@pytest.fixture
def strip_reader(quick_services, tmp_path):
    """The reader over one series whose chapter 1 is the test CBZ; the page
    lookups record their thread."""
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel
    from memanga.state import State

    config = Config({"manga": [dict(m) for m in LIBRARY]})
    config.download_dir = str(tmp_path / "downloads")
    state = State(config_dir=tmp_path / "state")
    folder = Path(config.download_dir) / TITLE
    folder.mkdir(parents=True)
    _cbz(folder / f"{TITLE} - Chapter 1.cbz")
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
    yield SimpleNamespace(vm=vm, nav=quick_services.nav, threads=threads)
    vm.close()


def _open(qtbot, quick_window, find):
    quick_window.services.nav.openReader(TITLE, "1")
    vm = quick_window.services.reader
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    page = find(quick_window.window, "page_reader")
    qtbot.waitUntil(lambda: _visual(page, "readerStrip") is not None, timeout=2000)
    strip = _visual(page, "readerStrip")
    qtbot.waitUntil(lambda: vm.window.count > 0, timeout=2000)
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
    assert _box(strip) == pytest.approx((0, 54, 1100, 696), abs=1)
    first = _item(strip, 0)
    assert _box(first) == pytest.approx((190, 54, 720, 1080), abs=1)
    assert first.property("y") == pytest.approx(0)
    assert strip.property("contentWidth") == pytest.approx(vm.property("contentWidth"))
    assert strip.property("contentHeight") == pytest.approx(vm.property("contentHeight"))
    assert vm.property("contentHeight") == 12 * 1080 + 10800 + 40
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
