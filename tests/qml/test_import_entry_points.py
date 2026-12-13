"""Where "Import a list" opens from (S38: ST29, FR08, D9, D10) at 1100 x
750 in the dark theme: the Import row of Settings → Trackers, with or
without a connected account, and the third card of the empty shelf,
which no longer opens the Trackers tab."""

from __future__ import annotations

import pytest

from .import_fakes import importer  # noqa: F401
from .test_edit_series_dialog import wait_dialog
from .test_library_home import _click as _click_at
from .test_library_home import _one, home, library_data, new_counts, page  # noqa: F401
from .test_library_shelf import _activate, _click
from .test_settings_general import _focused, _right
from .test_settings_trackers import open_tab, trackers  # noqa: F401


# 15
def test_the_settings_row_opens_the_import(qtbot, importer, trackers,  # noqa: F811
                                           quick_window, find, reveal, assert_quiet):
    page = open_tab(qtbot, quick_window, find)
    row = find(page, "trackersImportRow")
    assert row.property("visible") is True
    assert find(row, "settingLabel").property("text") == "Import a list"
    assert find(row, "settingHint").property("text") == (
        "Bring in your AniList or MyAnimeList reading list and match each series to a "
        "source.")
    button = find(page, "trackerImport")
    assert button.property("text") == "Import…"
    qtbot.waitUntil(lambda: abs(_right(button) - 1047) <= 2, timeout=2000)
    _activate(qtbot, quick_window)
    reveal(button)
    _click(quick_window, button)
    dialog = wait_dialog(qtbot, quick_window, find, "importLoader", "importDialog")
    assert quick_window.services.dialogs.kind == "import"
    assert importer.vm.property("step") == "reading"
    _click(quick_window, find(dialog, "importCancel"))
    qtbot.waitUntil(lambda: quick_window.services.dialogs.kind == "", timeout=2000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerImport", timeout=2000)
    assert_quiet(quick_window)


def test_without_a_connected_account_it_opens_on_connect(qtbot, importer, trackers,  # noqa: F811
                                                         quick_window, find, reveal,
                                                         assert_quiet):
    importer.accounts.blocks.clear()
    page = open_tab(qtbot, quick_window, find)
    button = find(page, "trackerImport")
    _activate(qtbot, quick_window)
    reveal(button)
    _click(quick_window, button)
    dialog = wait_dialog(qtbot, quick_window, find, "importLoader", "importDialog")
    assert importer.vm.property("step") == "connect"
    assert find(dialog, "importConnect").property("text") == "Connect AniList"
    assert importer.service.calls == []
    assert_quiet(quick_window)


@pytest.mark.parametrize("library_data", [[]])
def test_the_empty_shelf_card_opens_the_import(qtbot, importer, page, quick_window,  # noqa: F811
                                               find, named_items, assert_quiet):
    nav = quick_window.services.nav
    cards = sorted(named_items(page, "firstLaunchCard"), key=lambda c: c.property("x"))
    _activate(qtbot, quick_window)
    _click_at(quick_window, _one(named_items, cards[2], "firstLaunchButton"))
    wait_dialog(qtbot, quick_window, find, "importLoader", "importDialog")
    assert quick_window.services.dialogs.kind == "import"
    assert nav.page == "library"
    assert_quiet(quick_window)
