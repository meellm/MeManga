"""The series page at 1100 x 750: "Make primary" on the sources card, "Mark all read"
in the chapters header with its Undo, "Swap with primary" in the edit
dialog, and a removal undone from the library page. The undo offer runs
over a toast recorder (its action is the toast's "Undo")."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import chapters, install
from .test_edit_series_dialog import editing, open_edit  # noqa: F401  (fixture)
from .test_library_shelf import _activate, _click
from .test_library_tools import _cards, tools  # noqa: F401  (fixture)

DEX = "https://mangadex.org/title/abc/berserk"
PILL = "https://mangapill.com/manga/2/berserk"
LIBRARY = [
    {"title": "Berserk", "status": "reading", "mode": "manual",
     "sources": [{"url": DEX, "source": "mangadex.org"},
                 {"url": PILL, "source": "mangapill.com"}], "fallback_delay_days": 2},
]


class Toasts:
    """Records each toast with its action and on_close."""

    def __init__(self):
        self.shown = []

    def show(self, text, kind="info", action_label="", action=None, on_close=None):
        self.shown.append(SimpleNamespace(text=text, kind=kind, label=action_label,
                                          action=action, on_close=on_close))

    def act(self):
        last = self.shown[-1]
        last.on_close = None
        last.action()


def _with_undo(controller):
    from memanga.gui.quick.seams.primary_swap import PrimarySwap
    from memanga.gui.quick.seams.undo import Undo

    toasts = Toasts()
    controller.undo = Undo(toasts)
    controller.primary_swap = PrimarySwap(controller)
    controller.trackers = None
    return toasts


@pytest.fixture
def series(quick_services, tmp_path):
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters("Berserk", chapters(*range(1, 13)))
    made = install(quick_services, state, LIBRARY)
    made.undo_toasts = _with_undo(made.controller)
    yield made
    made.vm.close()


@pytest.fixture
def page(qtbot, series, quick_window, find):
    series.nav.openDetail("Berserk")
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    found = find(quick_window.window, "page_detail")
    header = find(found, "chaptersHeader")
    qtbot.waitUntil(lambda: header.property("width") > 0, timeout=2000)
    return found


def _box(item):
    from PySide6.QtCore import QPointF

    point = item.mapToScene(QPointF(0, 0))
    return point.x(), point.y(), item.property("width"), item.property("height")


def test_make_primary_swaps_the_card(qtbot, series, page, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    link = find(page, "sourcesMakePrimary")
    assert (link.property("visible"), link.property("text")) == (True, "Make primary")
    card = find(page, "sourcesCard")
    cx, _cy, cw, _ch = _box(card)
    lx, ly, lw, lh = _box(link)
    assert lx + lw == pytest.approx(cx + cw - 18, abs=1)
    label = find(page, "backupLabel")
    _bx, by, _bw, bh = _box(label)
    assert ly + lh / 2 == pytest.approx(by + bh / 2, abs=1)  # on the label's line
    _click(quick_window, link)
    qtbot.waitUntil(lambda: find(page, "primaryDomain").property("text") == "mangapill.com",
                    timeout=2000)
    assert find(page, "backupDomain").property("text") == "mangadex.org"
    # The swap is offered with Undo, through the undo toasts.
    toast = series.undo_toasts.shown[-1]
    assert (toast.text, toast.kind, toast.label) == (
        "mangapill.com is now the primary source", "success", "Undo")
    assert find(page, "sourcesMakePrimary").property("visible") is True
    series.undo_toasts.act()
    qtbot.waitUntil(lambda: find(page, "primaryDomain").property("text") == "mangadex.org",
                    timeout=2000)
    assert find(page, "backupDomain").property("text") == "mangapill.com"
    restored = series.undo_toasts.shown[-1]
    assert (restored.text, restored.kind) == ("Primary source restored.", "success")
    assert_quiet(quick_window)


def test_mark_all_read_updates_the_rows_and_undo_brings_them_back(
        qtbot, series, page, quick_window, find, assert_quiet):
    chapters_vm = series.vm.chapters
    pill = find(page, "markAllRead")
    assert (pill.property("visible"), pill.property("enabled")) == (True, True)
    assert chapters_vm.property("unreadText") == "12 unread"
    _click(quick_window, pill)
    qtbot.waitUntil(lambda: chapters_vm.property("unreadText") == "0 unread", timeout=2000)
    assert pill.property("enabled") is False
    toast = series.undo_toasts.shown[-1]
    assert (toast.text, toast.label) == ("All chapters marked read", "Undo")
    series.undo_toasts.act()
    qtbot.waitUntil(lambda: chapters_vm.property("unreadText") == "12 unread", timeout=2000)
    assert pill.property("enabled") is True
    assert series.undo_toasts.shown[-1].text == "12 chapters are unread again."
    assert_quiet(quick_window)


def test_mark_all_read_is_disabled_when_all_are_read(qtbot, series, page, quick_window, find,
                                                     assert_quiet):
    for n in range(1, 13):
        series.controller.state.mark_chapter_read("Berserk", str(n))
    series.vm.chapters.refresh()
    pill = find(page, "markAllRead")
    qtbot.waitUntil(lambda: pill.property("enabled") is False, timeout=2000)
    assert pill.property("visible") is True
    assert_quiet(quick_window)


def test_the_header_pills_keep_their_measures(qtbot, series, page, quick_window, find,
                                               assert_quiet):
    mark = find(page, "markAllRead")
    sort = find(page, "chapterSort")
    download = find(page, "downloadRange")
    mx, my, mw, mh = _box(mark)
    sx, sy, _sw, sh = _box(sort)
    dx, dy, dw, dh = _box(download)
    assert mh == pytest.approx(31, abs=2)
    assert mx + mw == pytest.approx(sx - 8, abs=1)
    assert dx + dw == pytest.approx(mx - 8, abs=1)
    assert my == pytest.approx(sy, abs=1) and dy == pytest.approx(sy, abs=1)
    assert mark.property("text") == "Mark all read"
    assert_quiet(quick_window)


def test_swap_with_primary_exchanges_the_two_fields(qtbot, editing, quick_window, find,
                                                    assert_quiet):
    editing.controller.config.entry("Berserk")["sources"].append(
        {"url": PILL, "source": "mangapill.com"})
    _activate(qtbot, quick_window)
    dialog = open_edit(qtbot, quick_window, find, editing)
    swap = find(dialog, "editSwap")
    assert (swap.property("visible"), swap.property("text")) == (True, "Swap with primary")
    row, delay = find(dialog, "editDelayRow"), find(dialog, "editDelay")

    def placed():
        # As in the design's wrapping row: at the row's end beside the
        # days, or first on the next line when the row is too narrow (the
        # 520 px dialog's row is, with these fonts).
        rx, _ry, rw, _rh = _box(row)
        sx, sy, sw, _sh = _box(swap)
        _dx, dy, _dw, dh = _box(delay)
        if sy >= dy + dh:
            return sx == pytest.approx(rx, abs=1)
        return sx + sw == pytest.approx(rx + rw, abs=1)

    qtbot.waitUntil(placed, timeout=2000)
    _click(quick_window, swap)
    primary, backup = find(dialog, "editPrimary"), find(dialog, "editBackup")
    qtbot.waitUntil(lambda: primary.property("text") == PILL, timeout=2000)
    assert backup.property("text") == DEX
    assert [s["url"] for s in editing.controller.config.entry("Berserk")["sources"]] == [
        DEX, PILL]  # written only by "Save changes"
    assert_quiet(quick_window)


def test_remove_then_undo_shows_the_series_again(qtbot, tools, quick_window, find,
                                                 named_items, tmp_path, assert_quiet):
    from memanga.gui.quick.viewmodels.remove import RemoveSeriesViewModel

    controller = tools.controller
    undo_toasts = _with_undo(controller)
    trash = SimpleNamespace(trash_name=lambda: "Trash", move_to_trash=lambda path: None)
    # The dialog has its own tests: here only its view-model removes.
    dialogs = SimpleNamespace(open=lambda kind, on_close=None: 1, accept=lambda serial: None)
    remover = RemoveSeriesViewModel(controller, quick_window.services.nav, dialogs,
                                    trash=trash)
    library = find(quick_window.window, "page_library")
    grid = find(library, "shelfGrid")
    qtbot.waitUntil(lambda: grid.property("width") > 0, timeout=2000)
    before = [c.property("title") for c in _cards(named_items, library)]
    assert "Berserk" in before
    try:
        remover.open("Berserk")
        assert remover.remove() is True
        controller.events.poll()
        qtbot.waitUntil(lambda: "Berserk" not in [c.property("title") for c in
                                                  _cards(named_items, library)], timeout=3000)
        assert undo_toasts.shown[-1].text == "Removed 'Berserk'."
        undo_toasts.act()
        controller.events.poll()
        qtbot.waitUntil(lambda: [c.property("title") for c in
                                 _cards(named_items, library)] == before, timeout=3000)
        assert undo_toasts.shown[-1].text == "Restored 'Berserk'."
    finally:
        remover.close()
    assert_quiet(quick_window)
