"""The "Import a list" dialog (S38: TR07, D1-D8, D11) at 1100 x 750 in
the dark theme, over the import view-model with a fake tracker service
and the engine's session over invented lists: the width, the account
switch, each step's body and footer, the rows and their keys, the filter
and its menus, a long list, Enter that never imports, the tab order and
closing while the import runs."""

from __future__ import annotations

import pytest

from .import_fakes import LINKED, NEW, Wrapped, importer, many  # noqa: F401
from .test_edit_series_dialog import wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene, _type
from .test_library_tools import Menu, _wait_closed
from .test_settings_general import _focused, _right, _settled

FOOTER = ("importReadAgain", "importBack", "importCancel", "importPrimary", "importDone")
AUTOS = [(NEW, "Blue Lock", 7, "mangadex.org")]


def _step(qtbot, dialog, step):
    from PySide6.QtCore import QObject

    qtbot.waitUntil(lambda: dialog.findChild(QObject, "importStep_" + step) is not None,
                    timeout=2000)
    return dialog.findChild(QObject, "importStep_" + step)


def _open(qtbot, quick_window, find, made, session=None):
    """The dialog on the review of the plan."""
    made.vm.open()
    dialog = wait_dialog(qtbot, quick_window, find, "importLoader", "importDialog")
    made.read(session)
    _settled(qtbot, _step(qtbot, dialog, "review"))
    return dialog


def _place(quick_window):
    """Where the focus is; a row of the list counts as the list (the list
    hands its focus to its current row)."""
    name = _focused(quick_window)
    return "importList" if name.startswith("importRow_") else name


def _shown(dialog, find):
    return [name for name in FOOTER if find(dialog, name).isVisible()]


def _row(named_items, dialog, made, key):
    index = made.vm.rows.rowOf(key)
    (row,) = named_items(dialog, f"importRow_{index}")
    return row


def _edit_button(named_items, dialog, made, key):
    (found,) = named_items(dialog, f"importRowEdit_{made.vm.rows.rowOf(key)}")
    return found


def _list(named_items, dialog):
    (found,) = named_items(dialog, "importList")
    return found


def _post(made, step, code=None, **data):
    rid = made.service.last("import_fetch")[-1]
    made.service.post(rid, step, kind="import", code=code, **data)
    made.deliver()


# 1
def test_the_dialog_is_720_wide_and_narrower_in_a_small_window(qtbot, importer,  # noqa: F811
                                                               quick_window, find,
                                                               assert_quiet):
    from PySide6.QtCore import QSize

    dialog = _open(qtbot, quick_window, find, importer)
    assert dialog.property("width") == pytest.approx(720, abs=0.5)
    assert find(dialog, "dialogTitle").property("text") == "Import a list"
    window = quick_window.window
    window.resize(QSize(700, 750))
    qtbot.waitUntil(lambda: window.width() == 700, timeout=2000)
    qtbot.waitUntil(lambda: abs(dialog.property("width") - 668) <= 0.5, timeout=2000)
    assert_quiet(quick_window)


# 2
def test_the_account_switch(qtbot, importer, quick_window, find, named_items,  # noqa: F811
                            assert_quiet):
    dialog = _open(qtbot, quick_window, find, importer)
    switch = find(dialog, "importAccounts")
    segments = named_items(switch, "segment")
    assert [s.property("text") for s in segments] == ["AniList", "MyAnimeList"]
    assert switch.property("height") == pytest.approx(41, abs=2)
    importer.accounts.blocks["mal"] = importer.accounts.blocks["anilist"]
    importer.vm.setFilter("", "all", "any")  # a publish: the accounts are read again
    qtbot.waitUntil(lambda: len(named_items(switch, "segment")) == 3, timeout=2000)
    _activate(qtbot, quick_window)
    mal = next(s for s in named_items(switch, "segment") if s.property("text") == "MyAnimeList")
    _click(quick_window, mal)
    qtbot.waitUntil(lambda: importer.vm.property("account") == "mal", timeout=2000)
    assert importer.service.last("import_fetch")[1] == ["mal"]
    assert_quiet(quick_window)


# 3
def test_each_step_and_its_footer(qtbot, importer, quick_window, find,  # noqa: F811
                                  assert_quiet):
    importer.vm.open()
    dialog = wait_dialog(qtbot, quick_window, find, "importLoader", "importDialog")
    _step(qtbot, dialog, "reading")
    assert _shown(dialog, find) == ["importCancel"]
    importer.read(Wrapped(importer.session, auto_rows=lambda: AUTOS))
    _step(qtbot, dialog, "review")
    assert _shown(dialog, find) == ["importReadAgain", "importCancel", "importPrimary"]
    assert find(dialog, "importPrimary").property("text") == importer.vm.property("primaryLabel")
    assert find(dialog, "importNote").property("text") == importer.vm.property("note")
    importer.vm.edit(NEW)
    _step(qtbot, dialog, "edit")
    assert _shown(dialog, find) == ["importBack"]
    assert find(dialog, "importAccounts").isVisible() is False
    importer.vm.backToList()
    importer.vm.primary()
    _step(qtbot, dialog, "confirm")
    assert _shown(dialog, find) == ["importBack", "importCancel", "importPrimary"]
    assert find(dialog, "importPrimary").property("text") == "Import"
    qtbot.waitUntil(lambda: _focused(quick_window) == "importBack", timeout=2000)
    importer.vm.backToList()
    importer.vm.toggle(NEW)
    importer.vm.readAgain()
    _step(qtbot, dialog, "discard")
    assert _shown(dialog, find) == ["importReadAgain", "importBack"]
    importer.vm.backToList()
    importer.vm.primary()
    importer.vm.importNow()
    _step(qtbot, dialog, "importing")
    assert _shown(dialog, find) == []
    _post(importer, "done", added=["Blue Lock"], linked=[], auto_download=[], ahead=0)
    _step(qtbot, dialog, "result")
    assert _shown(dialog, find) == ["importDone"]
    assert find(dialog, "resultSummary").property("text") != ""
    assert_quiet(quick_window)


def test_the_steps_that_only_say_something(qtbot, importer, quick_window, find,  # noqa: F811
                                           assert_quiet):
    importer.vm.open()
    dialog = wait_dialog(qtbot, quick_window, find, "importLoader", "importDialog")
    _post(importer, "failed", code="unreachable", provider="anilist", error="Timeout")
    _step(qtbot, dialog, "failed")
    assert _shown(dialog, find) == ["importReadAgain", "importCancel"]
    assert find(dialog, "importCancel").property("text") == "Close"
    assert find(dialog, "importText").property("text") == importer.vm.property("text")
    importer.vm.readAgain()
    importer.read(Wrapped(importer.session, size=0))
    _step(qtbot, dialog, "empty")
    assert _shown(dialog, find) == ["importReadAgain", "importCancel"]
    importer.vm.setAccount("mal")  # not connected
    _step(qtbot, dialog, "connect")
    assert _shown(dialog, find) == ["importCancel"]
    connect = find(dialog, "importConnect")
    assert connect.property("text") == "Connect MyAnimeList"
    _activate(qtbot, quick_window)
    _click(quick_window, connect)
    qtbot.waitUntil(lambda: importer.trackers.connects == ["mal"], timeout=2000)
    assert_quiet(quick_window)


def test_without_anything_to_import_the_primary_is_absent(qtbot, importer,  # noqa: F811
                                                          quick_window, find, assert_quiet):
    session = Wrapped(importer.session, refreshed_series=lambda: 0,
                      totals=lambda: dict(importer.session.totals(), add=0, link=0))
    dialog = _open(qtbot, quick_window, find, importer, session)
    assert _shown(dialog, find) == ["importReadAgain", "importCancel"]
    assert find(dialog, "importNote").property("text") == "Nothing to import."
    assert_quiet(quick_window)


# 4
def test_row_geometry(qtbot, importer, quick_window, find, named_items, assert_quiet):  # noqa: F811
    dialog = _open(qtbot, quick_window, find, importer)
    row = _row(named_items, dialog, importer, NEW)
    assert row.property("height") == pytest.approx(60, abs=2)
    (tick,) = named_items(row, "importTick")
    (cover,) = named_items(row, "importCover")
    (source,) = named_items(row, "importRowSource")
    (title,) = named_items(row, "importRowTitle")
    edit = _edit_button(named_items, dialog, importer, NEW)
    assert (tick.property("width"), tick.property("height")) == (16, 16)
    assert (cover.property("width"), cover.property("height")) == (30, 44)
    assert _scene(row).x() == pytest.approx(218, abs=2)
    assert _scene(tick).x() == pytest.approx(228, abs=2)
    assert _scene(cover).x() == pytest.approx(256, abs=2)
    assert _scene(title).x() == pytest.approx(298, abs=2)
    assert _right(source) <= _scene(edit).x()
    assert (edit.property("width"), edit.property("height")) == (28, 28)
    assert source.property("text") == "No source found"
    assert_quiet(quick_window)


# 5
def test_a_click_and_space_tick_and_return_and_the_pencil_open(qtbot, importer,  # noqa: F811
                                                               quick_window, find,
                                                               named_items, assert_quiet):
    from PySide6.QtCore import Qt

    dialog = _open(qtbot, quick_window, find, importer)
    _activate(qtbot, quick_window)
    row = _row(named_items, dialog, importer, NEW)
    _click(quick_window, row)
    qtbot.waitUntil(lambda: importer.session.view(NEW).select is False, timeout=2000)
    listing = _list(named_items, dialog)
    assert listing.property("currentIndex") == importer.vm.rows.rowOf(NEW)
    assert listing.property("activeFocus") is True
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: importer.session.view(NEW).select is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: importer.vm.property("step") == "edit", timeout=2000)
    assert importer.vm.editor.property("key") == NEW
    importer.vm.backToList()
    _settled(qtbot, _step(qtbot, dialog, "review"))
    _click(quick_window, _edit_button(named_items, dialog, importer, NEW))
    qtbot.waitUntil(lambda: importer.vm.property("step") == "edit", timeout=2000)
    assert importer.session.view(NEW).select is True  # the pencil ticks nothing
    assert_quiet(quick_window)


# 6
def test_a_row_without_a_box_is_dimmed_and_opens(qtbot, importer, quick_window, find,  # noqa: F811
                                                 named_items, assert_quiet):
    dialog = _open(qtbot, quick_window, find, importer)
    row = _row(named_items, dialog, importer, LINKED)
    assert row.property("opacity") == pytest.approx(0.55, abs=0.01)
    (tick,) = named_items(row, "importTick")
    assert tick.isVisible() is False
    _activate(qtbot, quick_window)
    _click(quick_window, row)
    qtbot.waitUntil(lambda: importer.vm.property("step") == "edit", timeout=2000)
    assert importer.vm.editor.property("key") == LINKED
    assert_quiet(quick_window)


# 7
def test_the_filter_applies_after_the_pause(qtbot, importer, quick_window, find,  # noqa: F811
                                            assert_quiet):
    dialog = _open(qtbot, quick_window, find, importer)
    field = find(dialog, "importFilter")
    assert field.property("placeholderText") == "Title contains…"
    _activate(qtbot, quick_window)
    _click(quick_window, field)
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    _type(quick_window, "blue")
    qtbot.waitUntil(lambda: importer.vm.property("filterText") == "blue", timeout=2000)
    assert (importer.vm.property("show"), importer.vm.property("status")) == ("all", "any")
    assert importer.vm.rows.shown_keys() == [NEW]
    assert find(dialog, "importShowing").property("text") == importer.vm.property("showing")
    assert_quiet(quick_window)


# 8
@pytest.mark.parametrize(("name", "choices", "pick", "check"), [
    ("importShow", "showChoices", 1, lambda vm, c: vm.property("show") == c[1]["value"]),
    ("importStatus", "statusChoices", 1, lambda vm, c: vm.property("status") == c[1]["value"]),
    ("importSort", "sortChoices", 2, lambda vm, c: vm.property("sort") == 2),
])
def test_each_choice_menu(qtbot, importer, quick_window, find, name, choices,  # noqa: F811
                          pick, check, assert_quiet):
    dialog = _open(qtbot, quick_window, find, importer)
    listed = importer.vm.property(choices)
    texts = [c if isinstance(c, str) else c["text"] for c in listed]
    pill = find(dialog, name + "Pill")
    assert pill.property("text") in texts
    _activate(qtbot, quick_window)
    _click(quick_window, pill)
    menu = Menu(dialog, name + "Menu")
    menu.wait_open(qtbot, quick_window.window)
    rows = menu._shown_rows()
    assert [r.property("text") for r in rows] == texts
    assert [r.property("radio") for r in rows] == [True] * len(texts)
    _click(quick_window, rows[pick])
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: check(importer.vm, listed), timeout=2000)
    qtbot.waitUntil(lambda: pill.property("text") == texts[pick], timeout=2000)
    assert_quiet(quick_window)


# 9, 10
def test_a_long_list_scrolls_and_follows_the_asked_row(qtbot, many, quick_window, find,  # noqa: F811
                                                       named_items, assert_quiet):
    from PySide6.QtCore import Qt

    dialog = _open(qtbot, quick_window, find, many)
    listing = _list(named_items, dialog)
    assert listing.property("height") >= 320 - 0.5
    assert listing.property("contentHeight") > listing.property("height")
    keys = many.vm.rows.shown_keys()
    many.vm.currentKeyRequested.emit(keys[-1])
    qtbot.waitUntil(lambda: listing.property("currentIndex") == len(keys) - 1, timeout=2000)
    qtbot.waitUntil(lambda: listing.property("contentY") > 0, timeout=2000)
    listing.forceActiveFocus()
    _activate(qtbot, quick_window)
    _key(quick_window, Qt.Key.Key_Home)
    qtbot.waitUntil(lambda: listing.property("currentIndex") == 0, timeout=2000)
    qtbot.waitUntil(lambda: listing.property("contentY") <= 0.5, timeout=2000)
    _key(quick_window, Qt.Key.Key_PageDown)
    qtbot.waitUntil(lambda: listing.property("currentIndex") > 1, timeout=2000)
    assert_quiet(quick_window)


# 11
def test_enter_on_arrival_never_imports(qtbot, importer, quick_window, find,  # noqa: F811
                                        assert_quiet):
    from PySide6.QtCore import Qt

    _open(qtbot, quick_window, find, importer,
          Wrapped(importer.session, auto_rows=lambda: AUTOS))
    _activate(qtbot, quick_window)
    qtbot.waitUntil(lambda: _place(quick_window) == "importList", timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    importer.vm.backToList()
    importer.vm.primary()
    qtbot.waitUntil(lambda: _focused(quick_window) == "importBack", timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    assert importer.vm.property("step") in ("confirm", "review")
    assert not [c for c in importer.service.calls if c[0] == "import_apply"]
    assert_quiet(quick_window)


# 12
def test_the_tab_order_on_the_review(qtbot, importer, quick_window, find,  # noqa: F811
                                     named_items, assert_quiet):
    from PySide6.QtCore import Qt

    dialog = _open(qtbot, quick_window, find, importer)
    _activate(qtbot, quick_window)
    segments = named_items(find(dialog, "importAccounts"), "segment")
    segments[0].forceActiveFocus()
    seen = []
    for _ in range(11):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_place(quick_window))
    assert seen == ["importFilter", "importShowPill", "importStatusPill", "importSortPill",
                    "importSelectShown", "importUnselectShown", "importUnselectAll",
                    "importList", "importReadAgain", "importCancel", "importPrimary"]
    assert_quiet(quick_window)


# 14
def test_the_close_button_while_importing_asks_and_the_dialog_stays(  # noqa: F811
        qtbot, importer, quick_window, find, assert_quiet):
    dialog = _open(qtbot, quick_window, find, importer)
    importer.vm.primary()
    _step(qtbot, dialog, "importing")
    assert find(dialog, "importProgress").property("indeterminate") is True
    _activate(qtbot, quick_window)
    _click(quick_window, find(dialog, "dialogClose"))
    qtbot.wait(100)
    assert dialog.property("opened") is True
    assert importer.vm.property("step") == "importing"
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_review(qtbot, importer, quick_window, find,  # noqa: F811
                                          named_items, dialog_walk, assert_quiet):
    dialog = _open(qtbot, quick_window, find, importer)
    _activate(qtbot, quick_window)
    segments = named_items(find(dialog, "importAccounts"), "segment")
    segments[0].forceActiveFocus()
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "segment"
    assert names[1:3] == ["importFilter", "importShowPill"]
    assert "importPrimary" in names
    assert_quiet(quick_window)
