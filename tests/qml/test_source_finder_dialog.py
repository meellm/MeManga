"""The "Find a source" dialog (S21) on top of "Edit series", at 1100 x 750:
it opens over the edit dialog, a result fills the field it was opened
for, Esc closes one dialog at a time with focus going back, and the
results take the arrow keys and Enter."""

from __future__ import annotations

import pytest

from .test_download_range import _flush
from .test_edit_series_dialog import (  # noqa: F401  (fixtures)
    DEX, PILL, editing, open_edit, page, wait_depth, wait_dialog)
from .test_library_shelf import _activate, _click, _key, _scene

OTHER = "https://mangapill.com/manga/7/berserk-deluxe"


def _results(editing, *rows):
    """Answers the running search with ``rows`` of (title, source, url)."""
    finder = editing.vm.finder
    seq = finder._seq
    events = editing.controller.events
    for title, source, url in rows:
        events.publish("source_choice_result",
                       {"seq": seq, "title": title, "source": source, "url": url})
    events.publish("source_choice_complete", {"seq": seq})
    events.poll()


def _rows(named_items, dialog, find):
    view = find(dialog, "finderResults")
    return sorted(named_items(view, "foundRow"), key=lambda r: _scene(r).y())


def _open_finder(qtbot, quick_window, find, dialog, link="editPrimaryFind"):
    _click(quick_window, find(dialog, link))
    return wait_dialog(qtbot, quick_window, find, "finderLoader", "finderDialog")


# 33
def test_find_opens_the_finder_on_top_and_a_result_fills_the_field(
        qtbot, editing, page, quick_window, find, named_items, assert_quiet):
    dialog = open_edit(qtbot, quick_window, find, editing)
    finder = _open_finder(qtbot, quick_window, find, dialog)
    dialogs = quick_window.services.dialogs
    assert (dialogs.kind, dialogs.depth) == ("finder", 2)
    assert find(quick_window.window, "editLoader").property("item") is not None
    assert dialog.property("visible") is True
    assert find(finder, "dialogTitle").property("text") == "Find a source"
    panel = find(finder, "dialogPanel")
    assert (_scene(panel).x(), panel.property("width")) == pytest.approx((270, 560), abs=1)
    query = find(finder, "finderQuery")
    assert query.property("text") == "Berserk"
    assert editing.searches == []  # nothing searched on opening
    _click(quick_window, find(finder, "finderSearch"))
    assert editing.searches == [("Berserk", "source_choice")]
    _results(editing, ("Berserk", "mangapill.com", PILL),
             ("Berserk Deluxe", "mangapill.com", OTHER))
    qtbot.waitUntil(lambda: len(_rows(named_items, finder, find)) == 2, timeout=2000)
    first, _second = _rows(named_items, finder, find)
    assert first.property("height") == pytest.approx(52, abs=1)
    assert first.property("width") == pytest.approx(504, abs=1)
    assert _scene(first).x() == pytest.approx(298, abs=1)
    _click(quick_window, first)
    wait_depth(qtbot, quick_window, 1)
    assert dialogs.kind == "edit"
    assert find(dialog, "editPrimary").property("text") == PILL
    assert editing.vm.property("primary") == PILL
    assert find(dialog, "editSave").property("enabled") is True
    assert_quiet(quick_window)


def test_the_backup_link_fills_the_backup_field(qtbot, editing, page, quick_window, find,
                                                named_items, assert_quiet):
    dialog = open_edit(qtbot, quick_window, find, editing, backup=True)
    finder = _open_finder(qtbot, quick_window, find, dialog, "editBackupFind")
    _click(quick_window, find(finder, "finderSearch"))
    _results(editing, ("Berserk", "mangapill.com", PILL))
    qtbot.waitUntil(lambda: len(_rows(named_items, finder, find)) == 1, timeout=2000)
    _click(quick_window, _rows(named_items, finder, find)[0])
    wait_depth(qtbot, quick_window, 1)
    assert find(dialog, "editBackup").property("text") == PILL
    assert find(dialog, "editPrimary").property("text") == DEX
    assert_quiet(quick_window)


# 34 (ported: test_by_keyboard_and_back_to_the_control_that_opened_it)
def test_esc_closes_the_finder_then_the_edit_dialog(qtbot, editing, page, quick_window, find,
                                                    assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    change = find(page, "sourcesChange")
    _click(quick_window, change)
    dialog = wait_dialog(qtbot, quick_window, find, "editLoader", "editDialog")
    link = find(dialog, "editPrimaryFind")
    link.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: link.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    finder = wait_dialog(qtbot, quick_window, find, "finderLoader", "finderDialog")
    query = find(finder, "finderQuery")
    qtbot.waitUntil(lambda: query.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Escape)
    wait_depth(qtbot, quick_window, 1)
    qtbot.waitUntil(lambda: link.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Escape)
    wait_depth(qtbot, quick_window, 0)
    qtbot.waitUntil(lambda: change.property("activeFocus") is True, timeout=2000)
    assert editing.controller.config.entry("Berserk")["sources"] == [
        {"url": DEX, "source": "mangadex.org"}]
    assert_quiet(quick_window)


# 36
def test_results_take_arrow_keys_and_return(qtbot, editing, page, quick_window, find,
                                            named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = open_edit(qtbot, quick_window, find, editing)
    finder = _open_finder(qtbot, quick_window, find, dialog)
    query = find(finder, "finderQuery")
    qtbot.waitUntil(lambda: query.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)  # Enter in the field searches
    assert len(editing.searches) == 1
    _results(editing, ("Berserk", "mangapill.com", PILL),
             ("Berserk Deluxe", "mangapill.com", OTHER))
    view = find(finder, "finderResults")
    qtbot.waitUntil(lambda: view.property("count") == 2, timeout=2000)
    # Shown from the model's count, without waiting for the view's layout.
    assert view.property("visible") is True
    _flush()
    seen = []
    for _ in range(2):
        _key(quick_window, Qt.Key.Key_Tab)
        # The list keeps the focus itself or gives it to its current row.
        seen.append("finderResults" if view.property("activeFocus")
                    else quick_window.window.activeFocusItem().objectName())
    assert seen == ["finderSearch", "finderResults"]
    assert view.property("currentIndex") == 0
    _key(quick_window, Qt.Key.Key_Down)
    assert view.property("currentIndex") == 1
    _key(quick_window, Qt.Key.Key_Up)
    _key(quick_window, Qt.Key.Key_Down)
    _key(quick_window, Qt.Key.Key_Return)
    wait_depth(qtbot, quick_window, 1)
    assert find(dialog, "editPrimary").property("text") == OTHER
    assert_quiet(quick_window)


def test_stop_ends_the_search(qtbot, editing, page, quick_window, find, assert_quiet):
    dialog = open_edit(qtbot, quick_window, find, editing)
    finder = _open_finder(qtbot, quick_window, find, dialog)
    _click(quick_window, find(finder, "finderSearch"))
    stop = find(finder, "finderStop")
    qtbot.waitUntil(lambda: stop.property("text") == "Stop", timeout=2000)
    _click(quick_window, stop)
    assert editing.cancels == ["source_choice"]
    message = find(finder, "finderMessage")
    qtbot.waitUntil(lambda: message.property("text") == "The search was stopped.",
                    timeout=2000)
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_finder(qtbot, editing, page, quick_window, find, dialog_walk,
                                          assert_quiet):
    _activate(qtbot, quick_window)
    dialog = open_edit(qtbot, quick_window, find, editing)
    finder = _open_finder(qtbot, quick_window, find, dialog)
    assert "dialogClose" in dialog_walk(quick_window, finder)
    assert_quiet(quick_window)
