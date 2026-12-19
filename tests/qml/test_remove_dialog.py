"""The "Remove series" dialog at 1100 x 750 over the real view-model
with fake controllers and a fake trash: the series page button and the
library card menu, the design's boxes, Cancel first, the two boxes,
the removal and the focus afterwards, also once the shelf is rebuilt."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import install
from .test_download_range import _bottom, _flush, _right
from .test_edit_series_dialog import wait_depth, wait_dialog
from .test_library_shelf import SIGNAL_WAIT_MS, _activate, _click, _key, _scene
from .test_library_tools import (Menu, _cards, _list_view, _wait_closed,
                                 tools)  # noqa: F401  (fixture)

LONG = ("The Extraordinarily Long and Winding Chronicle of a Swordsman Who Never "
        "Stopped Travelling")
LIBRARY = [
    {"title": "Berserk", "status": "reading", "mode": "manual",
     "sources": [{"url": "https://mangadex.org/title/abc/berserk", "source": "mangadex.org"}]},
    {"title": "Bare", "status": "plan", "sources": []},
    {"title": LONG, "status": "plan", "sources": []},
]


class Trash:
    """Records the folders it is given and moves them into ``bin``."""

    def __init__(self, folder):
        self.moved = []
        self.bin = folder
        folder.mkdir()

    @staticmethod
    def trash_name():
        return "Trash"

    def move_to_trash(self, path):
        self.moved.append(path)
        path.rename(self.bin / path.name)
        return str(self.bin / path.name)


def _install_remove(quick_services, controller, trash):
    from memanga.gui.quick.viewmodels.remove import RemoveSeriesViewModel

    quick_services.remove_series.close()
    vm = RemoveSeriesViewModel(controller, quick_services.nav, quick_services.dialogs,
                               trash=trash)
    quick_services.remove_series = vm
    return vm


@pytest.fixture
def removing(quick_services, tmp_path):
    """The series page and the remove view-model over one fake controller;
    "Berserk" has one downloaded chapter in its folder."""
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    state.add_downloaded_chapter("Berserk", "1")
    series = install(quick_services, state, LIBRARY)
    downloads = tmp_path / "dl"
    (downloads / "Berserk").mkdir(parents=True)
    (downloads / "Berserk" / "Chapter 1.pdf").write_bytes(b"pdf")
    series.controller.config.download_dir = str(downloads)
    trash = Trash(tmp_path / "bin")
    vm = _install_remove(quick_services, series.controller, trash)
    yield SimpleNamespace(vm=vm, series=series, trash=trash, downloads=downloads)
    vm.close()
    series.vm.close()


def _open_page(qtbot, quick_window, find, removing, title="Berserk"):
    removing.series.nav.openDetail(title)
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    page = find(quick_window.window, "page_detail")
    side = find(page, "detailSide")
    qtbot.waitUntil(lambda: side.property("width") > 0, timeout=2000)
    return page


@pytest.fixture
def page(qtbot, removing, quick_window, find):
    return _open_page(qtbot, quick_window, find, removing)


def _open(qtbot, quick_window, find, removing, title="Berserk"):
    removing.vm.open(title)
    return wait_dialog(qtbot, quick_window, find, "removeLoader", "removeDialog")


def _titles(removing):
    return [m["title"] for m in removing.series.controller.config.get("manga")]


# 22
def test_the_page_button_opens_it(qtbot, removing, page, quick_window, find, assert_quiet):
    button = find(page, "detailRemove")
    assert button.property("text") == "Remove"
    _click(quick_window, button)
    dialog = wait_dialog(qtbot, quick_window, find, "removeLoader", "removeDialog")
    assert find(dialog, "dialogTitle").property("text") == "Remove Berserk?"
    assert find(dialog, "removeQuestion").property("text") == (
        "Berserk leaves your library. Your tracker accounts are not changed.")
    assert_quiet(quick_window)


@pytest.fixture
def from_library(quick_services, tools, tmp_path):
    """The remove view-model over the library page's fake controller,
    installed before the window is built."""
    tools.controller.config.download_dir = str(tmp_path / "none")
    vm = _install_remove(quick_services, tools.controller, Trash(tmp_path / "bin"))
    yield tools
    vm.close()


def test_the_menu_item_opens_it_and_focus_returns_to_the_card(
        qtbot, from_library, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    tools = from_library
    library = find(quick_window.window, "page_library")
    grid = find(library, "shelfGrid")
    qtbot.waitUntil(lambda: grid.property("width") > 0, timeout=2000)
    _activate(qtbot, quick_window)
    menu = Menu(library, "cardMenu")
    card = _cards(named_items, library)[1]  # Berserk
    card.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Menu)
    menu.wait_open(qtbot, quick_window.window)
    (remove,) = named_items(menu.list, "menuRemove")
    _click(quick_window, remove)
    dialog = wait_dialog(qtbot, quick_window, find, "removeLoader", "removeDialog")
    _wait_closed(qtbot, menu, quick_window.window)
    assert find(dialog, "dialogTitle").property("text") == "Remove Berserk?"
    cancel = find(dialog, "removeCancel")
    qtbot.waitUntil(lambda: cancel.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Escape)
    wait_depth(qtbot, quick_window, 0)
    qtbot.waitUntil(lambda: card.property("activeFocus") is True, timeout=2000)
    assert [m["title"] for m in tools.controller.config.get("manga")][1] == "Berserk"
    assert_quiet(quick_window)


# 23
def test_the_panel_keeps_its_measures(qtbot, removing, page, quick_window, find,
                                         assert_quiet):
    dialog = _open(qtbot, quick_window, find, removing)
    panel = find(dialog, "dialogPanel")
    assert _scene(panel).x() == pytest.approx(290, abs=1)
    assert panel.property("width") == pytest.approx(520, abs=1)
    top = _scene(panel).y()
    assert top + panel.property("height") / 2 == pytest.approx(375, abs=1)
    assert find(dialog, "dialogTitle").property("px") == pytest.approx(32)
    for name in ("removeQuestion", "removeEffects", "removeFilesBox", "removePurgeBox"):
        item = find(dialog, name)
        assert (_scene(item).x(), item.property("width")) == pytest.approx((318, 464),
                                                                           abs=1), name
    question, effects = find(dialog, "removeQuestion"), find(dialog, "removeEffects")
    assert question.property("lineHeight") == pytest.approx(22.5)
    assert _scene(effects).y() - _bottom(question) == pytest.approx(8, abs=1)
    files, purge = find(dialog, "removeFilesBox"), find(dialog, "removePurgeBox")
    assert files.property("height") == pytest.approx(42, abs=3)
    assert _scene(purge).y() - _bottom(files) == pytest.approx(8, abs=1)
    box = find(purge, "optionBox")
    label = find(purge, "optionLabel")
    assert _scene(box).x() == pytest.approx(332, abs=1)
    assert _scene(label).x() + label.property("leftPadding") == pytest.approx(358, abs=1)
    cancel, confirm = find(dialog, "removeCancel"), find(dialog, "removeConfirm")
    assert _right(confirm) == pytest.approx(782, abs=1)
    assert _scene(confirm).x() - _right(cancel) == pytest.approx(10, abs=1)
    assert confirm.property("height") == pytest.approx(40, abs=3)
    assert confirm.property("variant") == "danger"
    assert_quiet(quick_window)


# 24
def test_cancel_has_the_focus_and_return_does_not_remove(qtbot, removing, page, quick_window,
                                                         find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, removing)
    cancel = find(dialog, "removeCancel")
    qtbot.waitUntil(lambda: cancel.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    wait_depth(qtbot, quick_window, 0)
    assert _titles(removing) == ["Berserk", "Bare", LONG]
    assert removing.trash.moved == []
    assert_quiet(quick_window)


# 25
def test_the_boxes_toggle_by_click_and_space_and_change_the_text(
        qtbot, removing, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, removing)
    effects = find(dialog, "removeEffects")
    files, purge = find(dialog, "removeFilesBox"), find(dialog, "removePurgeBox")
    assert files.property("text") == "Also delete 1 downloaded chapter from this device"
    assert (files.property("checked"), purge.property("checked")) == (False, False)
    _click(quick_window, purge)
    qtbot.waitUntil(lambda: removing.vm.property("purge") is True, timeout=2000)
    assert purge.property("checked") is True
    assert "are deleted. This can't be undone." in effects.property("text")
    files.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: files.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: removing.vm.property("deleteFiles") is True, timeout=2000)
    assert effects.property("text").endswith("Its downloaded files are moved to the Trash.")
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: removing.vm.property("deleteFiles") is False, timeout=2000)
    assert _titles(removing) == ["Berserk", "Bare", LONG]
    assert_quiet(quick_window)


# 26
def test_no_files_box_without_downloads(qtbot, removing, page, quick_window, find,
                                        assert_quiet):
    dialog = _open(qtbot, quick_window, find, removing, "Bare")
    assert find(dialog, "removeFilesBox").property("visible") is False
    assert find(dialog, "removePurgeBox").property("visible") is True
    assert_quiet(quick_window)


# 27
def test_remove_closes_and_shows_the_library(qtbot, removing, page, quick_window, find,
                                             assert_quiet):
    dialog = _open(qtbot, quick_window, find, removing)
    _click(quick_window, find(dialog, "removeFilesBox"))
    qtbot.waitUntil(lambda: removing.vm.property("deleteFiles") is True, timeout=2000)
    _click(quick_window, find(dialog, "removeConfirm"))
    wait_depth(qtbot, quick_window, 0)
    assert quick_window.services.nav.page == "library"
    assert _titles(removing) == ["Bare", LONG]
    assert removing.trash.moved == [removing.downloads / "Berserk"]
    assert removing.series.toasts[-1] == (
        "Removed 'Berserk'. Its files are in the Trash; its history was kept.", "success")
    assert_quiet(quick_window)


# 28
def test_esc_closes_and_focus_returns(qtbot, removing, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    button = find(page, "detailRemove")
    _click(quick_window, button)
    wait_dialog(qtbot, quick_window, find, "removeLoader", "removeDialog")
    _key(quick_window, Qt.Key.Key_Escape)
    wait_depth(qtbot, quick_window, 0)
    qtbot.waitUntil(lambda: button.property("activeFocus") is True, timeout=2000)
    assert _titles(removing) == ["Berserk", "Bare", LONG]
    assert_quiet(quick_window)


# 29
def test_edit_and_remove_share_the_row_equally(qtbot, removing, page, quick_window, find,
                                               assert_quiet):
    side = find(page, "detailSide")
    edit, remove = find(page, "detailEdit"), find(page, "detailRemove")
    half = (side.property("width") - 8) / 2
    assert edit.property("width") == pytest.approx(half, abs=1)
    assert remove.property("width") == pytest.approx(half, abs=1)
    assert _scene(remove).x() - _right(edit) == pytest.approx(8, abs=1)
    assert _scene(edit).y() == pytest.approx(_scene(remove).y(), abs=1)
    assert remove.property("height") == pytest.approx(35, abs=3)
    assert remove.property("variant") == "dangerSoft"
    assert_quiet(quick_window)


# 30
def test_a_long_title_wraps_in_the_heading(qtbot, removing, page, quick_window, find,
                                           assert_quiet):
    dialog = _open(qtbot, quick_window, find, removing, LONG)
    heading = find(dialog, "dialogTitle")
    assert heading.property("text") == f"Remove {LONG}?"
    assert heading.property("lineCount") > 1
    assert find(dialog, "dialogPanel").property("width") == pytest.approx(520, abs=1)
    _flush()
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_dialog(qtbot, removing, page, quick_window, find,
                                          dialog_walk, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, removing)
    cancel = find(dialog, "removeCancel")
    qtbot.waitUntil(lambda: cancel.property("activeFocus") is True, timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "removeCancel"
    assert "dialogClose" in names
    assert_quiet(quick_window)


# ── the focus after the shelf is rebuilt ────────────────────────────

def _remove_from_menu(qtbot, quick_window, find, named_items, library, item):
    """Removes ``item``'s series through its menu (opened with the Menu
    key) and the dialog. The library's refresh has not run yet: the bus
    is not polled, so the card is still there and has the focus back."""
    from PySide6.QtCore import Qt

    menu = Menu(library, "cardMenu")
    item.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Menu)
    menu.wait_open(qtbot, quick_window.window)
    (remove,) = named_items(menu.list, "menuRemove")
    _click(quick_window, remove)
    dialog = wait_dialog(qtbot, quick_window, find, "removeLoader", "removeDialog")
    _wait_closed(qtbot, menu, quick_window.window)
    _click(quick_window, find(dialog, "removeConfirm"))
    wait_depth(qtbot, quick_window, 0)
    qtbot.waitUntil(lambda: item.property("activeFocus") is True, timeout=2000)


def _refresh_from_the_bus(qtbot, tools):
    """Hands the removal's event to the library, then waits for its own
    delayed refresh to rebuild the shelf."""
    with qtbot.waitSignal(tools.vm.model.modelReset, timeout=SIGNAL_WAIT_MS):
        tools.controller.events.poll()


def _focused_key(quick_window):
    item = quick_window.window.activeFocusItem()
    return item.property("key") if item is not None else None


@pytest.mark.parametrize("view", ["grid", "list"])
def test_removing_a_series_moves_the_focus_to_the_first_card(
        qtbot, from_library, quick_window, find, named_items, assert_quiet, view):
    tools = from_library
    library = find(quick_window.window, "page_library")
    qtbot.waitUntil(lambda: find(library, "shelfGrid").property("width") > 0, timeout=2000)
    _activate(qtbot, quick_window)
    items = (_list_view(qtbot, tools, named_items, library) if view == "list"
             else _cards(named_items, library))
    _remove_from_menu(qtbot, quick_window, find, named_items, library, items[1])  # Berserk
    _refresh_from_the_bus(qtbot, tools)
    qtbot.waitUntil(lambda: _focused_key(quick_window) == "Akira", timeout=2000)
    focused = quick_window.window.activeFocusItem()
    assert focused.objectName() == ("shelfRow" if view == "list" else "shelfCard")
    assert focused.property("visualFocus") is True
    assert "Berserk" not in [m["title"] for m in tools.controller.config.get("manga")]
    assert_quiet(quick_window)


def test_removing_the_only_series_of_a_filter_moves_the_focus_to_all(
        qtbot, from_library, quick_window, find, named_items, assert_quiet):
    tools = from_library
    library = find(quick_window.window, "page_library")
    qtbot.waitUntil(lambda: find(library, "shelfGrid").property("width") > 0, timeout=2000)
    _activate(qtbot, quick_window)
    tools.vm.setStatusFilter("plan")
    qtbot.waitUntil(lambda: [c.property("key") for c in _cards(named_items, library)] == [
        "Akira"], timeout=2000)
    _remove_from_menu(qtbot, quick_window, find, named_items, library,
                      _cards(named_items, library)[0])
    _refresh_from_the_bus(qtbot, tools)
    qtbot.waitUntil(lambda: quick_window.window.activeFocusItem() is not None
                    and quick_window.window.activeFocusItem().objectName() == "shelfChip",
                    timeout=2000)
    assert quick_window.window.activeFocusItem().property("text") == "All"
    assert_quiet(quick_window)


def test_removing_the_last_series_moves_the_focus_to_add_manga(
        qtbot, from_library, quick_window, find, named_items, assert_quiet):
    tools = from_library
    library = find(quick_window.window, "page_library")
    qtbot.waitUntil(lambda: find(library, "shelfGrid").property("width") > 0, timeout=2000)
    _activate(qtbot, quick_window)
    del tools.controller.config.values["manga"][1:]  # Akira alone
    with qtbot.waitSignal(tools.vm.model.modelReset, timeout=SIGNAL_WAIT_MS):
        tools.vm.refresh()
    (card,) = _cards(named_items, library)
    _remove_from_menu(qtbot, quick_window, find, named_items, library, card)
    _refresh_from_the_bus(qtbot, tools)
    qtbot.waitUntil(lambda: quick_window.window.activeFocusItem() is not None
                    and quick_window.window.activeFocusItem().objectName()
                    == "firstLaunchButton", timeout=2000)
    focused = quick_window.window.activeFocusItem()
    assert focused.property("text") == "Add manga"
    assert focused.property("visualFocus") is True
    assert find(library, "firstLaunch").property("visible") is True
    assert_quiet(quick_window)


def test_a_rebuild_keeps_the_focus_on_the_same_series_without_scrolling(
        qtbot, from_library, quick_window, find, named_items, assert_quiet):
    # The focused card is partly below the fold: a rebuild that gave the
    # focus back with a Tab reason would scroll the page to it.
    from PySide6.QtCore import Qt

    tools = from_library
    window = quick_window.window
    window.resize(900, 600)  # the window's minimum size
    qtbot.waitUntil(lambda: window.contentItem().height() == pytest.approx(600), timeout=2000)
    library = find(window, "page_library")
    qtbot.waitUntil(lambda: find(library, "shelfGrid").property("width") > 0, timeout=2000)
    _flush()
    _activate(qtbot, quick_window)
    scroller = find(library, "pageScroller")
    _cards(named_items, library)[2].forceActiveFocus(Qt.FocusReason.TabFocusReason)  # Claymore
    _flush()
    # The guard: a card reached with Tab was out of view, so the page
    # scrolled to it.
    assert scroller.property("contentY") > 0
    scroller.setProperty("contentY", 0)
    _flush()
    tools.controller.config.values["manga"].append({"title": "Bakuman", "status": "plan"})
    with qtbot.waitSignal(tools.vm.model.modelReset, timeout=SIGNAL_WAIT_MS):
        tools.vm.refresh()
    qtbot.waitUntil(lambda: _focused_key(quick_window) == "Claymore", timeout=2000)
    focused = quick_window.window.activeFocusItem()
    assert focused.property("index") == 3  # Bakuman sorts before it
    assert focused.property("visualFocus") is True
    _flush()
    assert scroller.property("contentY") == pytest.approx(0)
    assert_quiet(quick_window)


def test_a_rebuild_leaves_the_focus_in_the_filter_field(
        qtbot, from_library, quick_window, find, named_items, assert_quiet):
    tools = from_library
    library = find(quick_window.window, "page_library")
    qtbot.waitUntil(lambda: find(library, "shelfGrid").property("width") > 0, timeout=2000)
    _activate(qtbot, quick_window)
    field = find(library, "shelfFilter")
    field.forceActiveFocus()
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    tools.controller.config.values["manga"].append({"title": "Bakuman", "status": "plan"})
    with qtbot.waitSignal(tools.vm.model.modelReset, timeout=SIGNAL_WAIT_MS):
        tools.vm.refresh()
    _flush()
    assert field.property("activeFocus") is True
    assert_quiet(quick_window)
