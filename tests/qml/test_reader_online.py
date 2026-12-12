"""A chapter read online in the engine at 1100 x 750 (RD51): the online
line in the credit line's place under the top bar, "Download this
chapter" after it (by Tab after the top bar's controls, and by click),
only the name eliding at the narrowest window, the strip hidden in
fullscreen, the sample chapter's pages drawn, and the strip's place and
size while a short last page arrives (no binding loop)."""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from .reader_fakes import write_pages
from .series_fakes import Config
from .test_reader_bottom_bar import TAB_ORDER, _key, _tab_until
from .test_reader_fullscreen import _chrome, _Clock, _poll
from .test_reader_open import _click, _focused
from .test_reader_strip import _box, _items, _row, _until_sharp
from .test_reader_zoom import _active

TITLE = "Online Series"
LIBRARY = [{"title": TITLE, "status": "reading", "source": "mangadex.org",
            "url": "https://mangadex.org/title/online-series"}]
# A MangaDex chapter: the strip keeps its credit. The head elides, the
# tail never does.
ONLINE_HEAD = "Reading online from MangaDex"
ONLINE_TAIL = " · not added to your downloads"


@pytest.fixture
def online_reader(quick_services, tmp_path, monkeypatch):
    """A reader over a series with chapter 1 listed, not on disk, and a
    fake seam answering with three sample pages. Queued downloads are
    recorded in ``asked``."""
    from memanga.gui.quick.seams.read_online import FakeReadOnline
    from memanga.gui.quick.viewmodels import reader_online
    from memanga.gui.quick.viewmodels.reader import ReaderViewModel
    from memanga.state import State

    config = Config({"manga": [dict(m) for m in LIBRARY]})
    config.save_later = lambda: None
    config.download_dir = str(tmp_path / "downloads")
    config.reader_click_zones = True
    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters(TITLE, [{
        "number": "1", "title": "", "source": "mangadex.org", "source_url": "",
        "url": "https://mangadex.org/chapter/1"}])
    folder = Path(tmp_path / "online" / "1")
    write_pages(folder, 3)
    seam = FakeReadOnline(folder)
    asked = []
    monkeypatch.setattr(reader_online, "request_chapter",
                        lambda c, manga, entry: asked.append(entry["number"]) or "")
    worker = SimpleNamespace(is_pending=lambda _task: False)
    controller = SimpleNamespace(config=config, state=state, worker=worker)
    poll = _poll()
    quick_services.reader.close()
    vm = ReaderViewModel(controller, quick_services.nav, chrome=_chrome(), clock=_Clock(),
                         fs_timer=poll, read_online=seam)
    quick_services.reader = vm
    yield SimpleNamespace(vm=vm, seam=seam, asked=asked, folder=folder)
    vm.close()


def _open(qtbot, quick_window, find):
    quick_window.services.nav.openReader(TITLE, "1")
    vm = quick_window.services.reader
    qtbot.waitUntil(lambda: vm.property("state") == "open", timeout=10_000)
    page = find(quick_window.window, "page_reader")
    bar = find(page, "readerTopBar")
    qtbot.waitUntil(lambda: bar.property("width") > 0, timeout=2000)
    return page


def test_the_online_strip(qtbot, online_reader, quick_window, find, assert_quiet):
    page = _open(qtbot, quick_window, find)
    credit = find(page, "readerCredit")
    assert credit.property("visible") is True
    assert _box(credit) == pytest.approx((0, 54, 1100, 28), abs=1)
    text = find(page, "readerCreditText")
    assert text.property("text") == ONLINE_HEAD
    assert text.property("font").pixelSize() == 12
    assert text.property("truncated") is False
    tx, _ty, tw, _th = _box(text)
    assert tx + text.property("leftPadding") == pytest.approx(22, abs=1)
    tail = find(page, "readerCreditTail")
    assert tail.property("visible") is True
    assert tail.property("text") == ONLINE_TAIL
    assert tail.property("font").pixelSize() == 12
    ax, ay, aw, ah = _box(tail)
    assert ax == pytest.approx(tx + tw, abs=1)  # right where the name ends
    assert ay + ah / 2 == pytest.approx(54 + 14, abs=1)
    link = find(page, "readerKeepChapter")
    assert link.property("visible") is True
    assert link.property("text") == "Download this chapter"
    assert link.property("px") == 12
    lx, ly, _lw, lh = _box(link)
    assert lx == pytest.approx(ax + aw + 14, abs=1)
    assert ly + lh / 2 == pytest.approx(54 + 14, abs=1)  # centred in the strip
    assert _box(find(page, "readerBody"))[1] == pytest.approx(82, abs=1)
    assert online_reader.seam.opens == [(TITLE, "1")]
    assert_quiet(quick_window)


def _resize(qtbot, quick_window, width, height=750):
    window = quick_window.window
    window.resize(width, height)
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(width), timeout=2000)


@pytest.mark.parametrize("where, cut", [("W" * 48, True), ("mangapill.com", False)],
                         ids=["wide-letters", "host"])
def test_only_the_name_elides_at_the_narrowest_window(qtbot, online_reader, quick_window,
                                                      find, monkeypatch, assert_quiet,
                                                      where, cut):
    from PySide6.QtGui import QFontMetricsF

    from memanga.gui.quick.viewmodels import reader_values

    monkeypatch.setattr(reader_values, "online_where", lambda _session: where)
    _resize(qtbot, quick_window, 900)
    page = _open(qtbot, quick_window, find)
    credit = find(page, "readerCredit")
    qtbot.waitUntil(lambda: credit.property("width") == pytest.approx(900), timeout=2000)
    text = find(page, "readerCreditText")
    tail = find(page, "readerCreditTail")
    link = find(page, "readerKeepChapter")
    assert text.property("text") == f"Reading online from {where}"
    cx, _cy, cw, _ch = _box(credit)
    tx, _ty, tw, _th = _box(text)
    ax, _ay, aw, _ah = _box(tail)
    lx, _ly, lw, _lh = _box(link)
    # The end of the sentence and the link are whole, inside the strip.
    assert tail.property("truncated") is False
    assert aw == pytest.approx(
        QFontMetricsF(tail.property("font")).horizontalAdvance(ONLINE_TAIL), abs=1)
    assert ax == pytest.approx(tx + tw, abs=1)
    assert cx <= ax and ax + aw <= cx + cw
    assert ax + aw + 14 <= lx + 1
    assert lx + lw <= cx + cw - 22 + 1
    # Only the name gives way; a name that fits looks as before.
    assert text.property("truncated") is cut
    if not cut:
        measure = QFontMetricsF(text.property("font")).horizontalAdvance(text.property("text"))
        assert tw == pytest.approx(math.ceil(measure) + 22, abs=1)
    assert_quiet(quick_window)


def test_the_link_by_tab_and_click(qtbot, online_reader, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    window = _active(qtbot, quick_window)
    page = _open(qtbot, quick_window, find)
    # The reader puts the keys on the page once it is shown.
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    visited = _tab_until(quick_window, "readerKeepChapter")
    last_bar = TAB_ORDER.index("readerFullscreen")
    assert visited == [*TAB_ORDER[:last_bar + 1], "readerKeepChapter"]
    _key(window, Qt.Key.Key_Return)
    assert online_reader.asked == ["1"]
    assert online_reader.vm.property("noticeText") == "Chapter 1 queued for download"
    _click(quick_window, find(page, "readerKeepChapter"))
    assert online_reader.asked == ["1", "1"]
    assert_quiet(quick_window)


def test_the_strip_is_hidden_in_fullscreen(qtbot, online_reader, quick_window, find,
                                           assert_quiet):
    page = _open(qtbot, quick_window, find)
    online_reader.vm.toggleFullscreen()
    qtbot.waitUntil(lambda: online_reader.vm.property("fullscreen") is True, timeout=2000)
    assert find(page, "readerCredit").property("visible") is False
    assert online_reader.vm.property("readOnline") is False
    online_reader.vm.toggleFullscreen()
    qtbot.waitUntil(lambda: online_reader.vm.property("fullscreen") is False, timeout=2000)
    assert find(page, "readerCredit").property("visible") is True
    assert find(page, "readerKeepChapter").property("visible") is True
    assert_quiet(quick_window)


def test_the_pages_render(qtbot, online_reader, quick_window, find, assert_quiet):
    _open(qtbot, quick_window, find)
    vm = online_reader.vm
    assert vm.property("pageCount") == 3
    qtbot.waitUntil(lambda: vm.window.count > 0, timeout=2000)
    _until_sharp(qtbot, vm, 1)
    assert_quiet(quick_window)


def test_the_first_page_shows_while_the_others_arrive(qtbot, online_reader, quick_window, find,
                                                      assert_quiet):
    seam, folder = online_reader.seam, online_reader.folder
    seam.hold = True
    quick_window.services.nav.openReader(TITLE, "1")
    vm = quick_window.services.reader
    assert vm.property("state") == "opening"
    seam.give_page(0, 3, folder / "001.jpg", 200, 300)
    assert vm.property("state") == "open" and vm.property("pageCount") == 3
    _until_sharp(qtbot, vm, 0)
    items = _items(find(quick_window.window, "readerStrip"))
    assert len(items) == 3  # 300 px each: all in the view
    for number in (1, 2):
        row = _row(vm, number)
        assert row["pageState"] == "empty" and row["message"] == ""
        assert row["a11yDescription"] == f"Page {number + 1} is loading"
    # Not read yet: no end panel, and the strip ends at the last slot.
    panel = find(quick_window.window, "endPanelStrip")
    assert panel.property("visible") is False and vm._window.tail == 0
    seam.release_pending()
    _until_sharp(qtbot, vm, 1)
    _until_sharp(qtbot, vm, 2)
    qtbot.waitUntil(lambda: panel.property("visible") is True and vm._window.tail > 32,
                    timeout=2000)
    assert_quiet(quick_window)


def _tall_then_short(qtbot, online_reader, quick_window, find):
    """The chapter opened with its two tall pages (200 x 1200) arrived and
    the short last one (200 x 300) still to come: it stands in tall, so
    its arrival shrinks the content."""
    from PySide6.QtGui import QColor, QImage

    seam, folder = online_reader.seam, online_reader.folder
    for number in (1, 2):
        image = QImage(200, 1200, QImage.Format.Format_RGB32)
        image.fill(QColor("#F4EFE6"))
        assert image.save(str(folder / f"{number:03d}.jpg"), "JPG")
    seam.hold = True
    quick_window.services.nav.openReader(TITLE, "1")
    vm = quick_window.services.reader
    seam.give_page(0, 3, folder / "001.jpg", 200, 1200)
    seam.give_page(1, 3, folder / "002.jpg", 200, 1200)
    _until_sharp(qtbot, vm, 0)
    strip = find(quick_window.window, "readerStrip")
    qtbot.waitUntil(lambda: strip.property("contentHeight") == vm.property("contentHeight")
                    > 2 * strip.property("height"), timeout=2000)
    return vm, seam, strip


def test_a_strip_at_its_bottom_stays_there_while_its_last_page_shrinks(
        qtbot, online_reader, quick_window, find, assert_quiet):
    vm, seam, strip = _tall_then_short(qtbot, online_reader, quick_window, find)
    strip.setProperty("contentY", strip.property("contentHeight") - strip.property("height"))
    before = strip.property("contentHeight")
    seam.release_pending()
    _until_sharp(qtbot, vm, 2)
    panel = find(quick_window.window, "endPanelStrip")
    qtbot.waitUntil(lambda: panel.property("visible") is True and vm._window.tail > 32,
                    timeout=2000)
    height = strip.property("contentHeight")
    assert height == vm.property("contentHeight")  # the view got the last size
    assert height < before + vm._window.tail  # the short page took its place
    assert panel.property("y") + panel.property("height") <= height  # the panel whole
    # At the new bottom, the panel in view.
    assert abs(strip.property("contentY") - (height - strip.property("height"))) <= 1
    assert_quiet(quick_window)  # no binding loop


def test_a_strip_in_the_middle_keeps_its_page_while_its_last_page_shrinks(
        qtbot, online_reader, quick_window, find, assert_quiet):
    vm, seam, strip = _tall_then_short(qtbot, online_reader, quick_window, find)
    middle = strip.property("height")  # inside the first, tall page
    strip.setProperty("contentY", middle)
    seam.release_pending()
    qtbot.waitUntil(lambda: not vm._window.pending, timeout=2000)  # the last page arrived
    assert strip.property("contentHeight") == vm.property("contentHeight")
    assert abs(strip.property("contentY") - middle) <= 1  # the page at the top stays
    assert_quiet(quick_window)
