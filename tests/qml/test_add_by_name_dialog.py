"""The "Add manga" dialog's "Find it for me" mode at 1100 x 750 over the
real view-model and a fake name seam: the hint, the matches and their
keys, the placeholder rows, the pick card and its boxes, "Change",
"Choose the sources myself", and the no-match box with its link."""

from __future__ import annotations

import pytest

from .test_add_manga_dialog import (BACKUP, PRIMARY, _box, _group, _segments, _type,
                                    _wait_open, adding)  # noqa: F401  (fixture)
from .test_download_range import _flush
from .test_library_shelf import _activate, _click, _key, _scene

ROW_META = "290 chapters · found on 9 sources"


def _open(qtbot, quick_window, find, adding):
    adding.vm.open()
    dialog = _wait_open(qtbot, quick_window, find)
    field = find(dialog, "addName")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    return dialog


def _one(named_items, item, name):
    """The one shown item called ``name`` (a switched-out mode may linger
    until it is deleted)."""
    found = [c for c in named_items(item, name) if c.property("visible")]
    assert len(found) == 1, (name, found)
    return found[0]


def _rows(qtbot, named_items, dialog, count=3):
    qtbot.waitUntil(lambda: len(named_items(dialog, "matchRow")) == count, timeout=2000)
    _flush()
    return sorted(named_items(dialog, "matchRow"), key=lambda r: _scene(r).y())


def _typed(qtbot, quick_window, named_items, dialog, text, count=3):
    _type(quick_window, text)
    matches = _one_soon(qtbot, named_items, dialog, "addMatches")
    assert matches.property("visible") is True
    return _rows(qtbot, named_items, dialog, count)


def _one_soon(qtbot, named_items, item, name):
    qtbot.waitUntil(lambda: any(c.property("visible") for c in named_items(item, name)),
                    timeout=2000)
    return _one(named_items, item, name)


def _focused(quick_window):
    """The focused item's name; the matches list answers for its rows (a
    list keeps the focus itself or gives it to its current row)."""
    item = quick_window.window.activeFocusItem()
    if item.objectName() == "matchRow":
        return "addMatches"
    return item.objectName()


def _picked(qtbot, quick_window, named_items, dialog):
    rows = _typed(qtbot, quick_window, named_items, dialog, "blue")
    _click(quick_window, rows[0])
    card = _one_soon(qtbot, named_items, dialog, "addPickCard")
    qtbot.waitUntil(lambda: _one(named_items, card, "pickChooseMyself") is not None,
                    timeout=2000)
    return card


def test_the_name_mode_starts_with_the_hint(qtbot, adding, quick_window, find, named_items,
                                            assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    find_it, _link = _segments(named_items, find(dialog, "addMode"))
    assert find_it.property("selected") is True
    field = find(dialog, "addName")
    assert _box(field)[0::2] == pytest.approx((308, 484), abs=1)
    assert field.property("font").pixelSize() == 15
    assert field.property("placeholderText") == "Type a manga name…"
    hint = _one(named_items, dialog, "addNameHint")
    assert hint.property("text").startswith("MeManga looks the title up on every source")
    assert _scene(hint).y() - (_scene(field).y() + field.property("height")) == \
        pytest.approx(12, abs=1)
    assert find(dialog, "addConfirm").property("enabled") is False
    assert_quiet(quick_window)


def test_typing_shows_the_matches(qtbot, adding, quick_window, find, named_items,
                                  assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    rows = _typed(qtbot, quick_window, named_items, dialog, "blue")
    assert adding.by_name.lookups == ["blue"]
    assert [h for h in named_items(dialog, "addNameHint") if h.property("visible")] == []
    for row in rows:
        assert _box(row)[0::2] == pytest.approx((308, 484), abs=1)
        assert row.property("height") == pytest.approx(62, abs=1)
    assert [r.property("title") for r in rows] == ["Blue Lock", "Kept", "Blue Box"]
    assert rows[0].property("metaText") == ROW_META
    kept = rows[1]
    assert (kept.property("inLibrary"), kept.property("metaText")) == (
        True, "Already in your library")
    assert kept.property("enabled") is False
    assert _scene(rows[1]).y() - (_scene(rows[0]).y() + 62) == pytest.approx(2, abs=1)
    cover = _one(named_items, rows[0], "matchCover")
    assert (cover.property("width"), cover.property("height")) == (32, 46)
    assert _scene(cover).x() - _scene(rows[0]).x() == pytest.approx(10, abs=1)
    assert_quiet(quick_window)


def test_placeholder_rows_while_looking_up(qtbot, adding, quick_window, find, named_items,
                                           assert_quiet):
    _activate(qtbot, quick_window)
    adding.by_name.hold = True
    dialog = _open(qtbot, quick_window, find, adding)
    _type(quick_window, "blue")
    waiting = _one_soon(qtbot, named_items, dialog, "addNameSearching")
    assert waiting.property("height") == pytest.approx(3 * 62 + 2 * 2, abs=1)
    adding.by_name.release()
    _rows(qtbot, named_items, dialog)
    qtbot.waitUntil(lambda: waiting.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


def test_the_keys_walk_the_matches_and_pick(qtbot, adding, quick_window, find, named_items,
                                            assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    _typed(qtbot, quick_window, named_items, dialog, "blue")
    matches = _one(named_items, dialog, "addMatches")
    seen = []
    for key in (Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Up,
                Qt.Key.Key_Up, Qt.Key.Key_Down):
        _key(quick_window, key)
        seen.append((_focused(quick_window), matches.property("currentIndex")))
    # The row already in the library (index 1) is skipped.
    assert seen == [("addMatches", 0), ("addMatches", 2), ("addMatches", 2),
                    ("addMatches", 0), ("addName", 0), ("addMatches", 0)]
    _key(quick_window, Qt.Key.Key_Return)
    _one_soon(qtbot, named_items, dialog, "addPickCard")
    assert _focused(quick_window) == "addName"
    confirm = find(dialog, "addConfirm")
    qtbot.waitUntil(lambda: confirm.property("enabled") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)
    entry = adding.config.get("manga")[-1]
    assert entry["title"] == "Blue Lock"
    assert entry["sources"] == [{"url": PRIMARY, "source": "mangadex.org"},
                                {"url": BACKUP, "source": "weebcentral.com"}]
    assert_quiet(quick_window)


def test_the_pick_card_follows_the_prototype(qtbot, adding, quick_window, find, named_items,
                                             assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    card = _picked(qtbot, quick_window, named_items, dialog)
    x, y, width, _height = _box(card)
    assert (x, width) == pytest.approx((308, 484), abs=1)
    assert card.property("radius") == 20
    cover = _one(named_items, card, "pickCover")
    assert _box(cover) == pytest.approx((x + 16, y + 14, 40, 58), abs=1)
    assert _one(named_items, card, "pickTitle").property("text") == "Blue Lock"
    assert _one(named_items, card, "pickMeta").property("text") == ROW_META
    change = _one(named_items, card, "pickChange")
    assert _scene(change).x() + change.property("width") == pytest.approx(x + width - 16,
                                                                          abs=1)
    primary = _one(named_items, card, "pickPrimary")
    backup = _one(named_items, card, "pickBackup")
    # The row places the two sources on its next polish.
    qtbot.waitUntil(lambda: _scene(backup).x() > _scene(primary).x(), timeout=2000)
    assert primary.property("width") == pytest.approx(217, abs=1)
    assert _scene(backup).x() - _scene(primary).x() == pytest.approx(217 + 18, abs=1)
    assert _scene(backup).y() == pytest.approx(_scene(primary).y(), abs=1)
    assert _one(named_items, primary, "sourceSite").property("text") == "mangadex.org"
    assert _one(named_items, backup, "sourceSite").property("text") == "weebcentral.com"
    assert _one(named_items, primary, "sourceReason").property("text") == \
        "Most complete · updates first"
    assert find(dialog, "addConfirm").property("enabled") is True
    assert_quiet(quick_window)


def test_the_sources_shimmer_while_picked(qtbot, adding, quick_window, find, named_items,
                                         assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    rows = _typed(qtbot, quick_window, named_items, dialog, "blue")
    adding.by_name.hold = True
    _click(quick_window, rows[2])
    card = _one_soon(qtbot, named_items, dialog, "addPickCard")
    primary = _one(named_items, card, "pickPrimary")
    assert _one(named_items, primary, "sourceShimmer") is not None
    assert [c for c in named_items(card, "pickChooseMyself") if c.property("visible")] == []
    assert find(dialog, "addConfirm").property("enabled") is False
    adding.by_name.release()
    qtbot.waitUntil(lambda: [c for c in named_items(primary, "sourceSite")
                             if c.property("visible")] != [], timeout=2000)
    assert _one(named_items, card, "pickTitle").property("text") == "Blue Box"
    assert_quiet(quick_window)


def test_change_goes_back_to_the_matches(qtbot, adding, quick_window, find, named_items,
                                         assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    card = _picked(qtbot, quick_window, named_items, dialog)
    _click(quick_window, _one(named_items, card, "pickChange"))
    _one_soon(qtbot, named_items, dialog, "addMatches")
    qtbot.waitUntil(lambda: card.property("visible") is False, timeout=2000)
    assert _focused(quick_window) == "addName"
    assert find(dialog, "addConfirm").property("enabled") is False
    assert_quiet(quick_window)


def test_choose_the_sources_myself_fills_the_link(qtbot, adding, quick_window, find,
                                                  named_items, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    card = _picked(qtbot, quick_window, named_items, dialog)
    _click(quick_window, _one(named_items, card, "pickChooseMyself"))
    qtbot.waitUntil(lambda: adding.vm.property("mode") == "link", timeout=2000)
    _flush()
    url = _one_soon(qtbot, named_items, dialog, "addUrl")
    qtbot.waitUntil(lambda: url.property("activeFocus") is True, timeout=2000)
    assert url.property("text") == PRIMARY
    assert _one(named_items, dialog, "addTitle").property("text") == "Blue Lock"
    assert _one(named_items, dialog, "addBackupUrl").property("text") == BACKUP
    find_it, _link = _segments(named_items, find(dialog, "addMode"))
    _click(quick_window, find_it)
    qtbot.waitUntil(lambda: adding.vm.property("mode") == "name", timeout=2000)
    _flush()
    card = _one_soon(qtbot, named_items, dialog, "addPickCard")
    assert _one(named_items, card, "pickTitle").property("text") == "Blue Lock"
    assert_quiet(quick_window)


def test_no_match_offers_a_link(qtbot, adding, quick_window, find, named_items,
                                assert_quiet):
    _activate(qtbot, quick_window)
    adding.by_name.matches = []
    dialog = _open(qtbot, quick_window, find, adding)
    _type(quick_window, "zzz")
    box = _one_soon(qtbot, named_items, dialog, "addNoMatch")
    assert box.property("radius") == 14
    assert _one(named_items, box, "addNoMatchText").property("text") == (
        "No series found under that name. Try another spelling, or")
    assert _box(box)[0::2] == pytest.approx((308, 484), abs=1)
    _click(quick_window, _one(named_items, box, "addNoMatchLink"))
    qtbot.waitUntil(lambda: adding.vm.property("mode") == "link", timeout=2000)
    _flush()
    url = _one_soon(qtbot, named_items, dialog, "addUrl")
    qtbot.waitUntil(lambda: url.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


def test_the_no_match_box_says_why_the_search_could_not_answer(qtbot, adding, quick_window,
                                                               find, named_items,
                                                               assert_quiet):
    from .test_library_shelf import _accessible

    _activate(qtbot, quick_window)
    adding.by_name.matches = []
    adding.by_name.problem = "You are offline. Nothing was searched."
    dialog = _open(qtbot, quick_window, find, adding)
    _type(quick_window, "zzz")
    box = _one_soon(qtbot, named_items, dialog, "addNoMatch")
    assert _one(named_items, box, "addNoMatchText").property("text") == (
        "You are offline. Nothing was searched. Or")
    assert _accessible(box).property("name") == "You are offline. Nothing was searched."
    # The link stays.
    assert _one(named_items, box, "addNoMatchLink").property("visible") is True
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_name_dialog(qtbot, adding, quick_window, find, dialog_walk,
                                               assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    # Nothing picked yet, so "Add to library" is off; a segmented
    # control's stop is its selected segment.
    assert dialog_walk(quick_window, dialog) == [
        "addName", "addChapter", "segment", "addCancel", "dialogClose", "segment"]
    # The walk ends on its last stop (Shift+Tab from the first).
    assert _group(quick_window.window.activeFocusItem()) == "addMode"
    assert_quiet(quick_window)
