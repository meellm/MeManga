"""The reader opens a chapter: its own top bar at the top of the window
(the title bar hidden), Back and Esc, the focus, the credit strip, the
message body (the pages once open) and the reader palette."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from .series_fakes import Config

GROUP_A = "0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b"
LONG = "The Extraordinarily Long Adventures of a Series Whose Title Never Ends " * 3
LIBRARY = [
    {"title": "Berserk", "status": "reading", "source": "mangadex.org",
     "url": "https://mangadex.org/title/berserk"},
    {"title": "Akira", "status": "reading", "source": "mock.test",
     "url": "https://mock.test/akira"},
    {"title": LONG.strip(), "status": "reading", "source": "mock.test",
     "url": "https://mock.test/long"},
]
PROBE = """import QtQuick
import MeManga.Theme
Item {
    property string bg: Theme.palette.bg
    property string readerBg: Theme.palette.readerBg
    property string darkReaderBg: Theme.darkPalette.readerBg
}
"""


@pytest.fixture
def reader(quick_services, tmp_path, make_cbz):
    """A ReaderViewModel over a library of three series. Berserk and Akira
    have chapter 1 on disk (Berserk's from a MangaDex group); the long
    title has nothing on disk (short paths on every system)."""
    from memanga.state import State
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel

    config = Config({"manga": [dict(m) for m in LIBRARY]})
    config.download_dir = str(tmp_path / "downloads")
    state = State(config_dir=tmp_path / "state")
    for manga in LIBRARY[:2]:
        folder = Path(config.download_dir) / manga["title"]
        folder.mkdir(parents=True)
        cbz = make_cbz(pages=3, name=f"{len(manga['title'])}.cbz")
        (folder / f"{manga['title']} - Chapter 1.cbz").write_bytes(cbz.read_bytes())
        state.add_downloaded_chapter(manga["title"], "1")
    state.set_available_chapters("Berserk", [{
        "number": "1", "title": "", "source": "mangadex.org", "source_url": "",
        "url": "https://mangadex.org/chapter/1", "group_ids": [GROUP_A],
        "group_names": ["Group A"]}])
    controller = SimpleNamespace(config=config, state=state)
    quick_services.reader.close()
    vm = ReaderViewModel(controller, quick_services.nav, appearance=quick_services.appearance)
    quick_services.reader = vm
    yield SimpleNamespace(vm=vm, nav=quick_services.nav, state=state)
    vm.close()


def _page(qtbot, quick_window, find, title="Berserk", chapter="1", state="open"):
    quick_window.services.nav.openReader(title, chapter)
    vm = quick_window.services.reader
    qtbot.waitUntil(lambda: vm.property("state") == state, timeout=10_000)
    page = find(quick_window.window, "page_reader")
    bar = find(page, "readerTopBar")
    qtbot.waitUntil(lambda: bar.property("width") > 0, timeout=2000)
    return page


def _scene(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0))


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _key(quick_window, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key, Qt.KeyboardModifier.NoModifier)


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _focused(quick_window):
    item = quick_window.window.activeFocusItem()
    return item.objectName() if item is not None else ""


def _changes(nav):
    seen = []
    nav.changed.connect(lambda: seen.append(nav.page))
    return seen


# 27
def test_the_reader_takes_the_top_of_the_window(qtbot, reader, quick_window, find,
                                                assert_quiet):
    window = quick_window.window
    title_bar = find(window, "titleBar")
    usual = title_bar.property("height")
    assert usual == pytest.approx(54)
    page = _page(qtbot, quick_window, find)
    assert title_bar.property("visible") is False
    assert title_bar.property("height") == 0
    assert _scene(find(page, "readerTopBar")).y() == pytest.approx(0)
    assert _box(page) == pytest.approx((0, 0, 1100, 750))
    reader.nav.back()
    assert (reader.nav.page, reader.nav.mangaKey) == ("detail", "Berserk")
    assert title_bar.property("visible") is True
    assert title_bar.property("height") == pytest.approx(usual)
    assert_quiet(quick_window)


# 28
def test_top_bar_metrics(qtbot, reader, quick_window, find, assert_quiet):
    page = _page(qtbot, quick_window, find)
    bar = find(page, "readerTopBar")
    assert _box(bar) == pytest.approx((0, 0, 1100, 54), abs=1)
    line = find(bar, "readerTopBarLine")
    assert _box(line) == pytest.approx((0, 53, 1100, 1), abs=1)
    back = find(bar, "readerBack")
    x, y, width, height = _box(back)
    assert x == pytest.approx(14, abs=1)
    assert height == pytest.approx(29, abs=2)
    assert y + height / 2 == pytest.approx(53 / 2, abs=1)
    assert back.property("leftPadding") == 12 and back.property("topPadding") == 6
    block = find(bar, "readerTitleBlock")
    assert _scene(block).x() == pytest.approx(x + width + 6, abs=1)
    assert block.property("leftPadding") == 6
    title = find(bar, "readerTitle")
    chapter = find(bar, "readerChapter")
    assert title.property("text") == "Berserk"
    assert chapter.property("text") == "· Chapter 1"
    assert title.property("font").pixelSize() == 14
    assert chapter.property("font").pixelSize() == 13
    assert _scene(chapter).x() == pytest.approx(_scene(title).x() + title.property("width") + 8,
                                                abs=1)
    title_base = _scene(title).y() + title.property("baselineOffset")
    chapter_base = _scene(chapter).y() + chapter.property("baselineOffset")
    assert chapter_base == pytest.approx(title_base, abs=1)
    assert_quiet(quick_window)


def test_a_long_title_elides_and_the_chapter_stays_whole(qtbot, reader, quick_window, find,
                                                         assert_quiet):
    window = quick_window.window
    window.resize(900, 750)
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(900), timeout=2000)
    page = _page(qtbot, quick_window, find, title=LONG.strip(), state="failed")
    bar = find(page, "readerTopBar")
    block = find(bar, "readerTitleBlock")
    title = find(bar, "readerTitle")
    chapter = find(bar, "readerChapter")
    assert title.property("truncated") is True
    assert chapter.property("width") == pytest.approx(chapter.property("implicitWidth"))
    end = _scene(chapter).x() + chapter.property("width")
    assert end <= _scene(block).x() + block.property("width") - 6 + 1
    assert reader.vm.property("titleTip") == f"{LONG.strip()} · Chapter 1"
    assert_quiet(quick_window)


# 29
def test_back_by_click_and_by_escape(qtbot, reader, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    page = _page(qtbot, quick_window, find)
    seen = _changes(reader.nav)
    _click(quick_window, find(page, "readerBack"))
    assert seen == ["detail"]
    assert reader.nav.mangaKey == "Berserk"
    _page(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    seen.clear()
    _key(quick_window, Qt.Key.Key_Escape)
    assert seen == ["detail"]
    assert_quiet(quick_window)


# 30
def test_focus_and_tab_order(qtbot, reader, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _page(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerBack", timeout=2000)
    _key(quick_window, Qt.Key.Key_Escape)
    assert reader.nav.page == "detail"
    assert_quiet(quick_window)


# 31
def test_a_missing_chapter_says_so_centred(qtbot, reader, quick_window, find, assert_quiet):
    page = _page(qtbot, quick_window, find, chapter="2", state="failed")
    message = find(page, "readerMessage")
    body = find(page, "readerBody")
    assert message.property("visible") is True
    assert message.property("text").startswith("Could not load chapter 2 images.\n\n")
    assert message.property("width") == pytest.approx(560)
    mx, my, mw, mh = _box(message)
    bx, by, bw, bh = _box(body)
    assert mx + mw / 2 == pytest.approx(bx + bw / 2, abs=1)
    assert my + mh / 2 == pytest.approx(by + bh / 2, abs=1)
    assert message.property("font").pixelSize() == 13
    assert reader.vm.property("pageName") == "Chapter 2, could not be opened"
    assert find(page, "readerKeys").property("activeFocusOnTab") is True
    assert_quiet(quick_window)


# 32
def test_the_credit_strip(qtbot, reader, quick_window, find, assert_quiet):
    from shiboken6 import isValid

    page = _page(qtbot, quick_window, find)
    credit = find(page, "readerCredit")
    body = find(page, "readerBody")
    assert credit.property("visible") is True
    assert _box(credit) == pytest.approx((0, 54, 1100, 28), abs=1)
    text = find(page, "readerCreditText")
    assert text.property("text") == "MangaDex · Group A"
    assert text.property("leftPadding") == 22
    assert text.property("font").pixelSize() == 12
    # An ordinary credit line is one label over the whole strip.
    assert find(page, "readerCreditTail").property("visible") is False
    assert text.property("width") == pytest.approx(credit.property("width"))
    assert text.property("rightPadding") == 22
    assert _scene(body).y() == pytest.approx(82, abs=1)
    # The strip starts on a later turn of the event loop; leaving before
    # that would run its start on a strip that is going away.
    loader = find(page, "readerStripLoader")
    qtbot.waitUntil(lambda: loader.property("item") is not None
                    and loader.property("item").property("ready") is True, timeout=2000)
    reader.nav.back()
    # The page left is deleted on a later turn of the event loop; until
    # then it would be found in place of the new one.
    qtbot.waitUntil(lambda: not isValid(page), timeout=2000)
    page = _page(qtbot, quick_window, find, title="Akira")
    credit = find(page, "readerCredit")
    body = find(page, "readerBody")
    assert credit.property("visible") is False
    assert _scene(body).y() == pytest.approx(54, abs=1)
    assert body.property("height") == pytest.approx(704 - 54, abs=1)  # to the bottom bar
    assert_quiet(quick_window)


# 33
def test_the_opened_chapter_shows_its_pages(qtbot, reader, quick_window, find, assert_quiet):
    page = _page(qtbot, quick_window, find, title="Akira")
    assert reader.vm.property("pageCount") == 3
    assert find(page, "readerMessage").property("visible") is False
    loader = find(page, "readerStripLoader")
    # The strip is loaded (Loader.status is an enum Python cannot read).
    qtbot.waitUntil(lambda: loader.property("item") is not None, timeout=2000)
    assert reader.vm.property("pageName") == "Chapter 1, page 1 of 3"
    assert reader.state.get_reading_progress("Akira")["last_chapter"] == "1"
    assert_quiet(quick_window)


# 34
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_colours(qtbot, reader, quick_window, find, make_item, theme, assert_quiet):
    quick_window.services.appearance.setTheme(theme)
    probe = make_item(PROBE)
    page = _page(qtbot, quick_window, find)
    bar = find(page, "readerTopBar")
    background = find(page, "readerBackground")
    assert bar.property("color").name().lower() == probe.property("bg").lower()
    assert background.property("color").name().lower() == probe.property("readerBg").lower()
    assert probe.property("bg").lower() != probe.property("readerBg").lower()
    assert_quiet(quick_window)


# S30 18
def test_always_dark_gives_the_reader_the_dark_palette_in_the_light_theme(
        qtbot, reader, quick_window, find, make_item, assert_quiet):
    appearance = quick_window.services.appearance
    appearance.setTheme("light")
    appearance.setReaderBackground("dark")
    try:
        probe = make_item(PROBE)
        page = _page(qtbot, quick_window, find)
        background = find(page, "readerBackground")
        assert probe.property("readerBg").lower() != probe.property("darkReaderBg").lower()
        assert background.property("color").name().lower() == probe.property(
            "darkReaderBg").lower()
        appearance.setReaderBackground("theme")
        qtbot.waitUntil(lambda: background.property("color").name().lower()
                        == probe.property("readerBg").lower(), timeout=2000)
        assert_quiet(quick_window)
    finally:
        appearance.setReaderBackground("theme")
