"""The series page's "Download chapters" dialog in the window: the header
pill, the fields and their defaults, typing, the quick picks, skipping
chapters on this device, the dialog's metrics, and Enter, Esc and the
buttons."""

from __future__ import annotations

import pytest

from .series_fakes import chapters, install
from .test_chapter_list import _activate, _click, _key, _scene

LIBRARY = [
    {"title": "Berserk", "status": "reading",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}]},
]
QUEUED = [str(n) for n in range(21, 38)]


@pytest.fixture
def series(quick_services, tmp_path):
    """Berserk with 40 listed chapters: 1-20 read, 38-40 on disk."""
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters("Berserk", chapters(*range(1, 41)))
    for n in range(1, 21):
        state.mark_chapter_read("Berserk", str(n))
    for n in (38, 39, 40):
        state.add_downloaded_chapter("Berserk", str(n))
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


def _flush():
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def _open(qtbot, quick_window, find, page):
    """Clicks the header pill; returns the dialog once it is open."""
    from PySide6.QtCore import QObject

    _click(quick_window, find(page, "downloadRange"))
    loader = find(quick_window.window, "rangeLoader")

    def ready():
        if loader.property("item") is None:
            return False
        popup = loader.findChild(QObject, "downloadRangeDialog")
        return popup is not None and popup.property("opened") is True

    qtbot.waitUntil(ready, timeout=2000)
    _flush()
    return loader.findChild(QObject, "downloadRangeDialog")


def _closed(qtbot, quick_window):
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)
    _flush()


def _type(quick_window, text):
    """Types ``text`` (lower-case letters, digits, "-", ".") into the focused
    item (each character's code is its Qt.Key).

    PySide 6.8 binds QTest.keyClicks for widgets only; keyClick on a window
    with a Qt.Key sends the key's character as the event text.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    for char in text:
        assert char.isdigit() or char in "-." or "a" <= char <= "z", char
        QTest.keyClick(quick_window.window, Qt.Key(ord(char.upper())))


def _clear_field(qtbot, quick_window, field):
    from PySide6.QtCore import QMetaObject, Qt

    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    QMetaObject.invokeMethod(field, "selectAll")
    _key(quick_window, Qt.Key.Key_Backspace)


def _right(item):
    return _scene(item).x() + item.property("width")


def _bottom(item):
    return _scene(item).y() + item.property("height")


# 15
def test_the_header_pill_opens_the_dialog(qtbot, page, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    pill = find(page, "downloadRange")
    sort = find(page, "chapterSort")
    assert pill.property("text") == "Download from chapter…"
    # S23: "Mark all read" sits between the two pills.
    mark = find(page, "markAllRead")
    assert _scene(mark).x() - _right(pill) == pytest.approx(8, abs=1)
    assert _scene(sort).x() - _right(mark) == pytest.approx(8, abs=1)
    assert _scene(pill).y() == pytest.approx(_scene(sort).y(), abs=1)
    dialog = _open(qtbot, quick_window, find, page)
    assert find(dialog, "dialogTitle").property("text") == "Download chapters"
    assert quick_window.services.dialogs.kind == "downloadRange"
    assert_quiet(quick_window)


# 16
def test_the_fields_open_with_the_defaults(qtbot, page, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    source = find(dialog, "fromFieldInput")
    target = find(dialog, "toFieldInput")
    assert (source.property("text"), target.property("text")) == ("21", "40")
    qtbot.waitUntil(lambda: source.property("activeFocus") is True, timeout=2000)
    assert source.property("selectedText") == "21"
    assert find(dialog, "rangeAccept").property("text") == "Download 17"
    assert find(dialog, "rangeNoteText").property("text") == "17 chapters will be queued."
    assert_quiet(quick_window)


# 17
def test_typing_updates_the_preview(qtbot, page, series, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    source = find(dialog, "fromFieldInput")
    qtbot.waitUntil(lambda: source.property("activeFocus") is True, timeout=2000)
    _type(quick_window, "5")
    accept = find(dialog, "rangeAccept")
    qtbot.waitUntil(lambda: accept.property("text") == "Download 33", timeout=2000)
    assert source.property("text") == "5"
    assert series.vm._chapters._range.property("count") == 33
    assert find(dialog, "rangeNoteText").property("text") == "33 chapters will be queued."

    _clear_field(qtbot, quick_window, find(dialog, "toFieldInput"))
    qtbot.waitUntil(lambda: accept.property("enabled") is False, timeout=2000)
    assert accept.property("text") == "Download"
    assert find(dialog, "rangeNoteText").property("text") == "Enter a range between 1 and 40."
    assert_quiet(quick_window)


# 18
def test_quick_picks(qtbot, page, quick_window, find, named_items, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    flow = find(dialog, "quickPicks")
    picks = sorted((p for key in ("unread", "latest", "all")
                    for p in named_items(flow, "quick_" + key)), key=lambda p: _scene(p).x())
    assert [p.property("text") for p in picks] == ["All unread", "Latest 10", "Everything"]
    for left, right in zip(picks, picks[1:]):
        assert _scene(right).x() - _right(left) == pytest.approx(8, abs=1)
    _click(quick_window, picks[2])
    source = find(dialog, "fromFieldInput")
    qtbot.waitUntil(lambda: source.property("text") == "1", timeout=2000)
    assert find(dialog, "toFieldInput").property("text") == "40"
    assert find(dialog, "rangeAccept").property("text") == "Download 37"
    assert_quiet(quick_window)


# 19
def test_the_check_box_skips_chapters_on_this_device(qtbot, page, series, quick_window, find,
                                                     assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    box = find(dialog, "skipExisting")
    assert box.property("checked") is True
    _click(quick_window, box)
    accept = find(dialog, "rangeAccept")
    qtbot.waitUntil(lambda: accept.property("text") == "Download 20", timeout=2000)
    assert series.vm._chapters._range.property("skip") is False
    assert box.property("checked") is False
    assert_quiet(quick_window)


# 20
def test_metrics(qtbot, page, quick_window, find, named_items, assert_quiet):
    dialog = _open(qtbot, quick_window, find, page)
    panel = find(dialog, "dialogPanel")
    assert panel.property("width") == pytest.approx(540, abs=1)
    left = _scene(panel).x() + 28
    right = _right(panel) - 28
    source, target = find(dialog, "fromField"), find(dialog, "toField")
    assert _scene(source).x() == pytest.approx(left, abs=1)
    assert source.property("width") == pytest.approx((right - left - 14) / 2, abs=1)
    assert _scene(target).x() - _right(source) == pytest.approx(14, abs=1)
    assert _right(target) == pytest.approx(right, abs=1)
    field = find(dialog, "fromFieldInput")
    label = source.childItems()[0]
    assert _scene(field).y() - _bottom(label) == pytest.approx(6, abs=1)
    assert field.property("height") == pytest.approx(field.property("contentHeight") + 24, abs=2)
    assert (field.property("leftPadding"), field.property("radius")) == (16, 14)

    flow = find(dialog, "quickPicks")
    box = find(dialog, "skipExisting")
    note = find(dialog, "rangeNote")
    assert _scene(flow).y() - _bottom(source) == pytest.approx(14, abs=1)
    assert _scene(box).y() - _bottom(flow) == pytest.approx(14, abs=1)
    assert _scene(note).y() - _bottom(box) == pytest.approx(14, abs=1)
    pick = named_items(flow, "quick_all")[0]
    assert (pick.property("topPadding"), pick.property("leftPadding")) == (6, 13)
    text = find(dialog, "rangeNoteText")
    assert note.property("width") == pytest.approx(right - left, abs=1)
    assert note.property("height") == pytest.approx(text.property("implicitHeight") + 22, abs=1)
    assert (note.property("radius"), _scene(text).x() - _scene(note).x()) == (14, 14)

    cancel, accept = find(dialog, "rangeCancel"), find(dialog, "rangeAccept")
    assert _right(accept) == pytest.approx(right, abs=1)
    assert _scene(accept).x() - _right(cancel) == pytest.approx(10, abs=1)
    assert (accept.property("topPadding"), accept.property("leftPadding")) == (11, 22)
    assert (cancel.property("topPadding"), cancel.property("leftPadding")) == (11, 20)
    assert _scene(cancel).y() > _bottom(note)
    assert_quiet(quick_window)


# 21
def test_enter_queues_and_closes(qtbot, page, series, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    source = find(dialog, "fromFieldInput")
    qtbot.waitUntil(lambda: source.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    _closed(qtbot, quick_window)
    worker = series.controller.worker
    assert worker.downloads == [("Berserk", n) for n in QUEUED]
    assert series.controller.batches.ended == [("Berserk", [f"Berserk:{n}" for n in QUEUED])]
    assert series.toasts[-1] == ("Queued 17 chapter(s).", "info")
    model = series.vm._chapters._model
    qtbot.waitUntil(lambda: model.byKey("37")["busyText"] == "Queued", timeout=2000)
    assert series.nav.page == "detail"
    assert_quiet(quick_window)


def test_enter_does_nothing_while_nothing_can_be_queued(qtbot, page, series, quick_window,
                                                        find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    _clear_field(qtbot, quick_window, find(dialog, "toFieldInput"))
    accept = find(dialog, "rangeAccept")
    qtbot.waitUntil(lambda: accept.property("enabled") is False, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    assert quick_window.services.dialogs.depth == 1
    assert series.controller.worker.downloads == []

    _key(quick_window, Qt.Key.Key_Escape)
    _closed(qtbot, quick_window)
    assert series.controller.worker.downloads == []
    assert series.controller.batches.ended == []
    assert series.vm._chapters._range.is_open is False
    assert_quiet(quick_window)


# 22
def test_letters_cannot_be_typed(qtbot, page, series, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    source = find(dialog, "fromFieldInput")
    qtbot.waitUntil(lambda: source.property("activeFocus") is True, timeout=2000)
    _type(quick_window, "ab-")
    assert source.property("text") == "21"
    _type(quick_window, "1.5x")
    assert source.property("text") == "1.5"
    assert_quiet(quick_window)


def test_a_reversed_range_says_so(qtbot, page, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    source = find(dialog, "fromFieldInput")
    qtbot.waitUntil(lambda: source.property("activeFocus") is True, timeout=2000)
    _type(quick_window, "45")  # replaces the selected "21"; the last is 40
    note = find(dialog, "rangeNoteText")
    qtbot.waitUntil(lambda: note.property("text")
                    == "The first chapter must not be after the last.", timeout=2000)
    assert find(dialog, "rangeAccept").property("enabled") is False
    assert_quiet(quick_window)


def test_a_field_ring_fits_inside_the_scrolling_body(qtbot, page, quick_window, find,
                                                      assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    source = find(dialog, "fromFieldInput")
    qtbot.waitUntil(lambda: source.property("activeFocus") is True, timeout=2000)
    body = find(dialog, "dialogBody")
    ring = find(source, "focusRing")
    assert body.property("clip") is True
    assert ring.property("visible") is True
    left, top = _scene(ring).x(), _scene(ring).y()
    assert left >= _scene(body).x() - 0.5
    assert top >= _scene(body).y() - 0.5
    assert _right(ring) <= _right(body) + 0.5
    assert _bottom(ring) <= _bottom(body) + 0.5
    # The content did not move: the field starts at the panel's padding.
    panel = find(dialog, "dialogPanel")
    assert _scene(find(dialog, "fromField")).x() == pytest.approx(_scene(panel).x() + 28, abs=1)
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_dialog(qtbot, page, quick_window, find, dialog_walk,
                                          assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, page)
    source = find(dialog, "fromFieldInput")
    qtbot.waitUntil(lambda: source.property("activeFocus") is True, timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "fromFieldInput"
    assert "toFieldInput" in names and "rangeAccept" in names
    assert_quiet(quick_window)
