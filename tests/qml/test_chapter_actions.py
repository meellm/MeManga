"""The chapter list's filter chips and row actions on the series page:
the chips and their keys, the download circle, Retry, Send, a crowded
action slot, the keyboard path to a row's buttons, and the chapter menu."""

from __future__ import annotations

import pytest

from .series_fakes import chapters, install
from .test_chapter_list import (PITCH, _activate, _click, _key, _key_at, _one, _rows,
                                _scene, _show_row)
from .test_library_tools import Menu, _signal_spy, _wait_closed

LIBRARY = [
    {"title": "Berserk", "status": "reading",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}]},
]
LONG_TITLE = "The Black Swordsman Returns to the Old Fortress Under a Red Moon Again"


@pytest.fixture
def series(quick_services, tmp_path):
    """Berserk with 40 chapters: 40 on disk, 39 being read, 38 partial and
    not sent to Kindle (with a long title), 37 failed, 36 on disk and not
    sent, the rest only listed."""
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    entries = chapters(*range(1, 41))
    entries[37]["title"] = LONG_TITLE  # chapter 38
    state.set_available_chapters("Berserk", entries)
    for n in ("40", "39", "38", "36"):
        state.add_downloaded_chapter("Berserk", n)
    state.set_reading_progress("Berserk", "39")
    state.add_partial_chapter("Berserk", "38", failed_pages=[4], total_pages=20)
    state.add_failed_chapter("Berserk", "37", "mangadex.org", "HTTP 500")
    for n in ("38", "36"):
        state.failures.add_undelivered("Berserk", n, f"Berserk {n}.epub", "SMTP refused")
    made = install(quick_services, state, LIBRARY)
    yield made
    made.vm.close()


@pytest.fixture
def page(qtbot, series, quick_window, find):
    series.nav.openDetail("Berserk")
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    found = find(quick_window.window, "page_detail")
    main = find(found, "detailMain")
    qtbot.waitUntil(lambda: main.property("width") > 0, timeout=2000)
    return found


def _chips(named_items, page):
    return sorted(named_items(page, "chapterChip"), key=lambda c: _scene(c).x())


# 34
def test_chips(qtbot, page, series, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    chips = _chips(named_items, page)
    assert [c.property("text") for c in chips] == ["All", "Downloaded", "Partial",
                                                   "Not downloaded", "Unread"]
    assert [c.property("count") for c in chips] == ["40", "4", "1", "36", "40"]
    assert [c.property("selected") for c in chips] == [True, False, False, False, False]
    flow = find(page, "chapterChips")
    frame = find(page, "chapterList")
    assert _scene(frame).y() - (_scene(flow).y() + flow.property("height")) == \
        pytest.approx(10, abs=1)

    _activate(qtbot, quick_window)
    scroller = find(page, "pageScroller")
    scroller.setProperty("contentY", min(scroller.property("maxContentY"),
                                         frame.property("frameTop") - 200))
    qtbot.waitUntil(lambda: _scene(chips[1]).y() > _scene(scroller).y(), timeout=2000)
    _click(quick_window, chips[1])
    chapters_vm = series.vm._chapters
    assert chapters_vm.property("filter") == "downloaded"
    qtbot.waitUntil(lambda: chips[1].property("selected") is True, timeout=2000)
    qtbot.waitUntil(lambda: frame.property("count") == 4, timeout=2000)
    assert find(page, "chaptersFooter").property("visible") is False

    chips[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Right)
    assert chips[1].property("activeFocus") is True
    _key(quick_window, Qt.Key.Key_Right)
    assert chips[2].property("activeFocus") is True
    _key(quick_window, Qt.Key.Key_Left)
    assert chips[1].property("activeFocus") is True
    assert_quiet(quick_window)


# 35
def test_download_circle(qtbot, page, series, quick_window, find, named_items, assert_quiet):
    _activate(qtbot, quick_window)
    row = _show_row(qtbot, series, find, page, 5)  # chapter 35, not downloaded
    button = _one(named_items, row, "chapterDownload")
    assert (button.property("width"), button.property("height")) == (34, 34)
    assert _scene(button).x() == pytest.approx(1023, abs=1)
    _click(quick_window, button)
    assert series.controller.worker.downloads == [("Berserk", "35")]
    assert series.nav.page == "detail"
    busy = _one(named_items, row, "chapterBusy")
    qtbot.waitUntil(lambda: busy.property("visible") is True, timeout=2000)
    assert busy.property("text") == "Queued"
    assert button.property("visible") is False
    assert series.toasts[-1] == ("Queued Chapter 35", "info")
    assert_quiet(quick_window)


# 36
def test_retry_on_failed_and_partial_rows(qtbot, page, series, quick_window, find, named_items,
                                          assert_quiet):
    _activate(qtbot, quick_window)
    failed = _show_row(qtbot, series, find, page, 3)  # chapter 37
    retry = _one(named_items, failed, "chapterRetry")
    assert retry.property("visible") is True
    assert _scene(retry).x() + retry.property("width") == pytest.approx(1057, abs=1)
    assert _one(named_items, failed, "chapterChevron").property("visible") is False
    _click(quick_window, retry)
    assert series.controller.worker.downloads == [("Berserk", "37")]

    partial = _show_row(qtbot, series, find, page, 2)  # chapter 38
    assert _one(named_items, partial, "chapterRetry").property("visible") is True
    chevron = _one(named_items, partial, "chapterChevron")
    assert chevron.property("visible") is True
    assert _scene(chevron).x() + 34 == pytest.approx(1057, abs=1)
    _click(quick_window, _one(named_items, partial, "chapterTexts"))
    qtbot.waitUntil(lambda: series.nav.page == "reader", timeout=2000)
    assert series.nav.chapter == "38"
    assert_quiet(quick_window)


# 37
def test_send_pill(qtbot, page, series, quick_window, find, named_items, assert_quiet):
    row = _show_row(qtbot, series, find, page, 4)  # chapter 36
    send = _one(named_items, row, "chapterSend")
    assert send.property("visible") is True
    assert send.property("enabled") is True
    assert send.property("text") == "Send"

    chapters_vm = series.vm._chapters
    chapters_vm._resends.add(("Berserk", "36"))
    chapters_vm.refresh()
    qtbot.waitUntil(lambda: send.property("text") == "Sending…", timeout=2000)
    assert send.property("enabled") is False
    assert_quiet(quick_window)


# 38
def test_a_crowded_slot_elides_the_title(qtbot, page, series, quick_window, find, named_items,
                                         assert_quiet):
    row = _show_row(qtbot, series, find, page, 2)  # chapter 38: Send, Retry, chevron
    slot = _one(named_items, row, "chapterActions")
    assert slot.property("width") > 124
    assert _scene(slot).x() + slot.property("width") == pytest.approx(1057, abs=1)
    title = _one(named_items, row, "chapterTitle")
    assert title.property("truncated") is True
    right = _scene(title).x() + title.property("width")
    date = _one(named_items, row, "chapterDate")
    limit = _scene(date).x() if date.property("visible") else _scene(slot).x()
    assert right <= limit - 12 + 1
    assert_quiet(quick_window)


# 39
def test_keyboard_reaches_the_current_rows_buttons(qtbot, page, series, quick_window, find,
                                                   named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    view = find(page, "chapterRows")
    chips = _chips(named_items, page)
    chips[-1].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: view.property("activeFocus") is True, timeout=2000)
    for _ in range(6):
        _key(quick_window, Qt.Key.Key_Down)
    assert view.property("currentIndex") == 6  # chapter 34, not downloaded
    assert _key_at(series, 6) == "34"

    # Enter on a row that is not on disk downloads it.
    _key(quick_window, Qt.Key.Key_Return)
    assert series.controller.worker.downloads == [("Berserk", "34")]

    # Tab goes to the current row's button only: chapter 33's Download.
    _key(quick_window, Qt.Key.Key_Down)
    name = "chapterRow_33"
    qtbot.waitUntil(lambda: name in _rows(view), timeout=2000)
    row = _rows(view)[name]
    button = _one(named_items, row, "chapterDownload")
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: button.property("activeFocus") is True, timeout=2000)
    assert row.property("ringOn") is False  # the button has its own
    others = [b for r in _rows(view).values() if r is not row
              for b in named_items(r, "chapterDownload")]
    assert others and all(b.property("activeFocusOnTab") is False for b in others)

    # The button turns into "Queued": focus goes back to the list there.
    _key(quick_window, Qt.Key.Key_Return)
    assert series.controller.worker.downloads == [("Berserk", "34"), ("Berserk", "33")]
    try:
        qtbot.waitUntil(lambda: button.property("activeFocus") is False, timeout=2000)
    except qtbot.TimeoutError:
        focus = quick_window.window.activeFocusItem()
        raise AssertionError(
            f"focusItem={focus.objectName() if focus else None} "
            f"button={button.objectName()} visible={button.property('visible')}") from None
    assert view.property("activeFocus") is True
    assert view.property("currentIndex") == 7
    frame = find(page, "chapterList")
    scroller = find(page, "pageScroller")
    top = frame.property("frameTop") + 7 * PITCH
    assert scroller.property("contentY") <= top
    assert_quiet(quick_window)


def _labels(menu):
    """The menu's shown texts, top to bottom, "-" for a separator."""
    return [row.property("text") if row.objectName() else "-" for row in menu._shown_rows()]


def test_right_click_opens_the_chapter_menu(qtbot, page, series, quick_window, find,
                                            assert_quiet):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    _activate(qtbot, quick_window)
    menu = Menu(page, "chapterMenu")
    frame = find(page, "chapterList")

    def open_on(row):
        QTest.mouseClick(quick_window.window, Qt.MouseButton.RightButton,
                         Qt.KeyboardModifier.NoModifier,
                         row.mapToScene(QPointF(60, 20)).toPoint())
        menu.wait_open(qtbot, quick_window.window)

    row = _show_row(qtbot, series, find, page, 2)  # chapter 38: partial, not sent
    open_on(row)
    assert series.nav.page == "detail"
    assert menu.menu.property("parent") == frame
    assert menu.menu.property("x") == pytest.approx(60, abs=1)
    assert menu.menu.property("y") == pytest.approx(2 * PITCH + 20, abs=1)
    assert _labels(menu) == ["Read", "-", "Mark as read", "Mark previous as read", "-",
                             "Retry download", "Send to Kindle again"]
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)

    row = _show_row(qtbot, series, find, page, 5)  # chapter 35: only listed
    open_on(row)
    assert _labels(menu) == ["Mark as read", "Mark previous as read", "-", "Download"]
    _click(quick_window, menu._shown_rows()[0])
    _wait_closed(qtbot, menu, quick_window.window)
    assert series.controller.state.get_read_chapters("Berserk") == ["35"]
    assert row.property("mark") == "read"
    assert_quiet(quick_window)


@pytest.mark.parametrize("keys", ["menu", "shift+f10"])
def test_keys_open_the_chapter_menu_of_the_current_row(qtbot, page, series, quick_window, find,
                                                       assert_quiet, keys):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "chapterMenu")
    view = find(page, "chapterRows")
    _show_row(qtbot, series, find, page, 1)
    view.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Down)  # chapter 39, being read
    row = _rows(view)["chapterRow_39"]
    qtbot.waitUntil(lambda: row.property("ringOn") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_F10)  # without Shift: nothing
    assert not menu.opened
    if keys == "menu":
        _key(quick_window, Qt.Key.Key_Menu)
    else:
        _key(quick_window, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    menu.wait_open(qtbot, quick_window.window)
    assert (menu.menu.property("x"), menu.menu.property("y")) == (
        pytest.approx(12, abs=1), pytest.approx(PITCH + 12, abs=1))
    assert _labels(menu) == ["Read", "-", "Mark as read", "Mark previous as read"]
    focus = quick_window.window.activeFocusItem()
    assert focus.property("text") == "Read"
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: view.property("activeFocus") is True, timeout=2000)
    assert view.property("currentIndex") == 1
    row = _rows(view)["chapterRow_39"]
    qtbot.waitUntil(lambda: row.property("ringOn") is True, timeout=2000)
    assert_quiet(quick_window)


def test_shift_f10_opens_the_chapter_menu_once_through_its_shortcut(
        qtbot, page, series, quick_window, find, named_items, assert_quiet):
    # On Windows the key reaches the window only while a shortcut for it is
    # enabled: one is, while the list has the keys, and the list's own key
    # handler no longer sees the key.
    from PySide6.QtCore import QCoreApplication, QObject, Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "chapterMenu")
    view = find(page, "chapterRows")
    frame = find(page, "chapterList")
    shortcut = page.findChild(QObject, "chapterMenuShortcut")
    assert shortcut is not None
    chips = sorted(named_items(page, "chapterChip"), key=lambda c: _scene(c).x())
    chips[-1].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert shortcut.property("enabled") is False
    _key(quick_window, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    QCoreApplication.processEvents()
    assert menu.menu.property("visible") is False

    _show_row(qtbot, series, find, page, 1)
    view.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert shortcut.property("enabled") is True
    requested = _signal_spy(frame, "menuRequested")
    opened = _signal_spy(menu.menu, "opened")
    _key(quick_window, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    menu.wait_open(qtbot, quick_window.window)
    assert (requested.count(), opened.count()) == (1, 1)
    assert shortcut.property("enabled") is False  # the menu has the keys
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: view.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)
