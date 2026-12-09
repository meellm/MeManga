"""The scraper updates card and the "Scrapers updated" dialog (S24) at
1100 x 750, light, over the real view-models with the fake seam: the card
against the prototype, checking and updating, the summary dialog and its
ways to close, a switch in the dialog and the keyboard."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from .test_download_range import _bottom, _flush, _right
from .test_edit_series_dialog import wait_depth, wait_dialog
from .test_library_shelf import _activate, _click, _key, _scene
from .test_sources_page import sourcing  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 9, 12, 0)
FIXED = ["mangadex.org", "toonily.me"]
ADDED = [{"domain": "comick.io", "language": "English"},
         {"domain": "lectormanga.es", "language": "Spanish"}]
CATALOG = [SimpleNamespace(domain="comick.io", aliases=(), default_enabled=False),
           SimpleNamespace(domain="lectormanga.es", aliases=(), default_enabled=False)]


@pytest.fixture
def updating(quick_services, sourcing):  # noqa: F811  (the fixture above)
    """The scraper updates view-model over the fake seam and the Sources
    page's fake controller, installed before the page is built."""
    from memanga.gui.quick.seams.scraper_updates import FakeScraperUpdates
    from memanga.gui.quick.viewmodels.scraper_updates import ScraperUpdatesViewModel

    sourcing.controller.config.values["sources.disabled"] = ["comick.io", "lectormanga.es"]
    sourcing.vm.reload()
    seam = FakeScraperUpdates(FIXED, ADDED, NOW - timedelta(days=6))
    seam.answered_at = NOW
    quick_services.scraper_updates.close()
    vm = ScraperUpdatesViewModel(sourcing.controller, seam, quick_services.dialogs,
                                 sourcing.vm, catalog=lambda: CATALOG, now=lambda: NOW)
    quick_services.scraper_updates = vm
    made = SimpleNamespace(vm=vm, seam=seam, sourcing=sourcing)
    yield made
    vm.close()


@pytest.fixture
def page(qtbot, updating, quick_window, find):
    quick_window.services.nav.go("sources")
    found = find(quick_window.window, "page_sources")
    card = find(found, "scraperCard")
    qtbot.waitUntil(lambda: card.property("width") > 0, timeout=2000)
    return found


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _shown(page, find):
    return [name for name in ("scraperChanges", "scraperCheck", "scraperUpdate")
            if find(page, name).property("visible")]


def _placed(qtbot, page, find):
    """Waits until the card's buttons are laid out in their row, and the
    row has the width of the buttons now shown (it is laid out again
    after one hides or shows)."""
    def placed():
        shown = [find(page, name) for name in _shown(page, find)]
        boxes = [(b.property("x"), b.property("width")) for b in shown]
        width = sum(w for _x, w in boxes) + 10 * max(0, len(boxes) - 1)
        row = find(page, "scraperButtons").property("width")
        return row == pytest.approx(width, abs=0.5) and all(
            after[0] >= before[0] + before[1] for before, after in zip(boxes, boxes[1:]))

    qtbot.waitUntil(placed, timeout=2000)


def _open_summary(qtbot, quick_window, find, updating):
    updating.vm.check()
    updating.vm.update()
    return wait_dialog(qtbot, quick_window, find, "scrapersLoader", "scraperSummary")


# 47
def test_the_card_follows_the_prototype(qtbot, page, quick_window, find, assert_quiet):
    _placed(qtbot, page, find)
    counts = find(page, "sourcesCounts")
    card = find(page, "scraperCard")
    cx, cy, cwidth, cheight = _box(card)
    assert (cx, cwidth) == pytest.approx((33, 1034), abs=1)
    assert cy == pytest.approx(_bottom(counts) + 22, abs=1)
    assert cheight == pytest.approx(74, abs=4)
    title = find(page, "scraperTitle")
    assert title.property("text") == "Scraper updates"
    assert title.property("font").pixelSize() == 14
    assert _scene(title).x() == pytest.approx(55, abs=1)
    status = find(page, "scraperStatus")
    assert status.property("text") == "Last checked 6 days ago"
    assert status.property("tone") == "ink2"
    assert _scene(status).y() - _bottom(title) == pytest.approx(3, abs=1)
    assert _shown(page, find) == ["scraperCheck"]
    check = find(page, "scraperCheck")
    assert _right(check) == pytest.approx(1045, abs=1)
    assert check.property("height") == pytest.approx(36, abs=3)
    assert _scene(find(page, "sourcesActiveTitle")).y() == pytest.approx(cy + cheight + 30,
                                                                         abs=2)
    assert_quiet(quick_window)


# 48
def test_check_then_update_then_what_changed(qtbot, page, updating, quick_window, find,
                                             assert_quiet):
    _activate(qtbot, quick_window)
    updating.seam.hold = True
    _click(quick_window, find(page, "scraperCheck"))
    status = find(page, "scraperStatus")
    qtbot.waitUntil(lambda: status.property("text") == "Checking for scraper updates…",
                    timeout=2000)
    assert _shown(page, find) == []
    updating.seam.release()
    qtbot.waitUntil(lambda: _shown(page, find) == ["scraperUpdate"], timeout=2000)
    assert status.property("text") == "4 updates available · 2 fixes, 2 new sources"
    assert status.property("tone") == "amber"
    update = find(page, "scraperUpdate")
    assert update.property("variant") == "primary"
    _placed(qtbot, page, find)
    assert _right(update) == pytest.approx(1045, abs=1)
    _click(quick_window, update)
    qtbot.waitUntil(lambda: status.property("text") == "Updating 4 scrapers…", timeout=2000)
    updating.seam.release()
    dialog = wait_dialog(qtbot, quick_window, find, "scrapersLoader", "scraperSummary")
    _click(quick_window, find(dialog, "scraperDone"))
    wait_depth(qtbot, quick_window, 0)
    qtbot.waitUntil(lambda: _shown(page, find) == ["scraperChanges", "scraperCheck"],
                    timeout=2000)
    assert status.property("text") == "Updated just now · 2 fixed, 2 added"
    _placed(qtbot, page, find)
    changes, check = find(page, "scraperChanges"), find(page, "scraperCheck")
    assert _scene(check).x() - _right(changes) == pytest.approx(10, abs=1)
    _click(quick_window, changes)
    wait_dialog(qtbot, quick_window, find, "scrapersLoader", "scraperSummary")
    assert quick_window.services.dialogs.kind == "scrapers"
    assert_quiet(quick_window)


# 49
def test_the_summary_dialog_follows_the_prototype(qtbot, page, updating, quick_window, find,
                                                  named_items, assert_quiet):
    dialog = _open_summary(qtbot, quick_window, find, updating)
    panel = find(dialog, "dialogPanel")
    assert _scene(panel).x() == pytest.approx(290, abs=1)
    assert panel.property("width") == pytest.approx(520, abs=1)
    assert find(dialog, "dialogTitle").property("text") == "Scrapers updated"
    assert find(dialog, "dialogTitle").property("px") == pytest.approx(32)
    text = find(dialog, "scraperSummaryText")
    assert text.property("text") == "4 scrapers were updated."
    assert (_scene(text).x(), text.property("width")) == pytest.approx((318, 464), abs=1)
    assert find(dialog, "scraperFixedLabel").property("text") == "Fixed · 2"
    fixed_card = find(dialog, "scraperFixedCard")
    assert fixed_card.property("width") == pytest.approx(464, abs=1)
    rows = sorted(named_items(fixed_card, "fixedRow"), key=lambda r: _scene(r).y())
    assert [r.property("domain") for r in rows] == FIXED
    assert [r.property("note") for r in rows] == ["In your library", ""]
    assert _scene(rows[0]).x() == pytest.approx(334, abs=1)
    assert rows[0].property("height") == pytest.approx(38, abs=3)
    assert find(dialog, "scraperAddedLabel").property("text") == "New sources · 2"
    include = find(dialog, "scraperIncludeLabel")
    assert include.property("text") == "Include in search"
    added = sorted(named_items(find(dialog, "scraperAddedCard"), "addedRow"),
                   key=lambda r: _scene(r).y())
    assert [r.property("domain") for r in added] == ["comick.io", "lectormanga.es"]
    assert added[0].property("height") == pytest.approx(41, abs=3)
    toggle = named_items(added[0], "addedToggle")[0]
    assert (toggle.property("width"), toggle.property("height")) == (36, 22)
    assert toggle.property("checked") is False
    done = find(dialog, "scraperDone")
    assert _right(done) == pytest.approx(782, abs=1)
    assert done.property("variant") == "primary"
    qtbot.waitUntil(lambda: done.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


@pytest.mark.parametrize("how", ["done", "enter", "escape"])
def test_the_summary_closes_with_done_enter_and_escape(qtbot, page, updating, quick_window,
                                                       find, assert_quiet, how):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open_summary(qtbot, quick_window, find, updating)
    done = find(dialog, "scraperDone")
    qtbot.waitUntil(lambda: done.property("activeFocus") is True, timeout=2000)
    if how == "done":
        _click(quick_window, done)
    elif how == "enter":
        _key(quick_window, Qt.Key.Key_Return)
    else:
        _key(quick_window, Qt.Key.Key_Escape)
    wait_depth(qtbot, quick_window, 0)
    _flush()
    assert_quiet(quick_window)


# 50
def test_a_switch_in_the_dialog_changes_the_count_line(qtbot, page, updating, quick_window,
                                                       find, named_items, assert_quiet):
    _activate(qtbot, quick_window)
    counts = find(page, "sourcesCounts")
    assert counts.property("text") == "246 scrapers / 311 domains · 12 included in search"
    dialog = _open_summary(qtbot, quick_window, find, updating)
    added = sorted(named_items(find(dialog, "scraperAddedCard"), "addedRow"),
                   key=lambda r: _scene(r).y())
    toggle = named_items(added[0], "addedToggle")[0]
    _click(quick_window, toggle)
    qtbot.waitUntil(lambda: toggle.property("checked") is True, timeout=2000)
    config = updating.sourcing.controller.config
    assert config.values["sources.disabled"] == ["lectormanga.es"]
    qtbot.waitUntil(lambda: counts.property("text")
                    == "246 scrapers / 311 domains · 13 included in search", timeout=2000)
    # The row stays (the switch keeps the focus).
    assert added[0].property("domain") == "comick.io"
    assert toggle.property("activeFocus") is True
    assert_quiet(quick_window)


# 51
def test_keyboard_reaches_the_card_buttons(qtbot, page, updating, quick_window, find,
                                           assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    check = find(page, "scraperCheck")
    check.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    recheck = find(page, "sourcesRecheckAll")
    qtbot.waitUntil(lambda: recheck.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: check.property("activeFocus") is True, timeout=2000)
    # Check leaves with the focus; "Update now" takes it when it comes.
    updating.seam.hold = True
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: check.property("visible") is False, timeout=2000)
    updating.seam.release()
    update = find(page, "scraperUpdate")
    qtbot.waitUntil(lambda: update.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_summary(qtbot, page, updating, quick_window, find,
                                           dialog_walk, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open_summary(qtbot, quick_window, find, updating)
    done = find(dialog, "scraperDone")
    qtbot.waitUntil(lambda: done.property("activeFocus") is True, timeout=2000)
    names = dialog_walk(quick_window, dialog)
    assert names[0] == "scraperDone"
    assert_quiet(quick_window)
