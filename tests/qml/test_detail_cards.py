"""The series page's cards: the sources card, the option cards (new
chapters, Kindle, reader layout) with their grid, "Check now" and the
page's tab order."""

from __future__ import annotations

import pytest

from .series_fakes import chapters, install

LIBRARY = [
    {"title": "Berserk", "status": "reading",
     "sources": [{"source": "mangadex.org"}, {"source": "mangakakalot.com"}],
     "fallback_delay_days": 1},
]


@pytest.fixture
def series(quick_services, tmp_path):
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters("Berserk", chapters(*range(1, 13)))
    made = install(quick_services, state, LIBRARY, delivery_mode="email",
                   kindle_email="reader")
    yield made
    made.vm.close()


@pytest.fixture
def page(qtbot, series, quick_window, find):
    series.nav.openDetail("Berserk")
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    found = find(quick_window.window, "page_detail")
    cards = find(found, "optionCards")
    qtbot.waitUntil(lambda: cards.property("width") > 0, timeout=2000)
    return found


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _scene_x(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0)).x()


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _resize(qtbot, quick_window, width, height=750):
    window = quick_window.window
    window.resize(width, height)
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(width), timeout=2000)


def _segments(named_items, control):
    return sorted(named_items(control, "segment"), key=lambda s: s.property("x"))


def _selected(named_items, control):
    return [s.property("text") for s in _segments(named_items, control)
            if s.property("selected")]


def _cards(find, page):
    return [find(page, name) for name in ("modeCard", "kindleCard", "layoutCard")]


# 34
def test_three_option_cards_at_1100(page, quick_window, find, assert_quiet):
    cards = _cards(find, page)
    assert [c.property("width") for c in cards] == [pytest.approx(240)] * 3
    assert [_scene_x(c) for c in cards] == [pytest.approx(x, abs=1) for x in (319, 573, 827)]
    assert len({c.property("y") for c in cards}) == 1
    heights = [c.property("height") for c in cards]
    assert heights == [max(c.property("implicitHeight") for c in cards)] * 3
    assert_quiet(quick_window)


def test_card_headings_wrap_instead_of_cutting(page, quick_window, find, assert_quiet):
    # 240 px cards: "New chapters" beside the Auto / Manual control takes
    # two lines, as in the design. The card's height follows its parts
    # (the app's hint is longer than the design's placeholder and wraps).
    heading = find(page, "modeHeading")
    assert heading.property("lineCount") == 2
    assert heading.property("truncated") is False
    control = find(page, "modeSegmented")
    assert (heading.property("width")
            == pytest.approx(find(page, "modeCard").property("width") - 36
                             - control.property("width") - 12))
    for name in ("kindleHeading", "layoutHeading"):
        assert find(page, name).property("truncated") is False
    hint = find(page, "modeHint")
    assert hint.property("truncated") is False
    header = max(heading.property("height"), control.property("height"))
    mode_height = 16 + header + 8 + hint.property("height") + 16
    assert find(page, "modeCard").property("implicitHeight") == pytest.approx(mode_height,
                                                                              abs=1)
    heights = [c.property("height") for c in _cards(find, page)]
    assert heights == [pytest.approx(max(heights))] * 3
    assert_quiet(quick_window)


def test_two_option_columns_at_900(qtbot, page, quick_window, find, assert_quiet):
    _resize(qtbot, quick_window, 900)
    grid = find(page, "optionCards")
    qtbot.waitUntil(lambda: grid.property("columns") == 2, timeout=2000)
    mode, kindle, layout = _cards(find, page)
    # The right column at 900: 846 - 250 - 36 = 560 at x 27 + 286 = 313
    # (the page padding is 3 %, 27 px), so two cells of (560 - 14) / 2.
    assert [c.property("width") for c in (mode, kindle, layout)] == [pytest.approx(273)] * 3
    assert _scene_x(kindle) == pytest.approx(313 + 273 + 14, abs=1)
    assert _scene_x(layout) == pytest.approx(313, abs=1)
    first_row = max(mode.property("implicitHeight"), kindle.property("implicitHeight"))
    assert mode.property("height") == kindle.property("height") == first_row
    assert layout.property("y") == pytest.approx(first_row + 14)
    assert layout.property("height") == layout.property("implicitHeight")
    assert_quiet(quick_window)


# 35
def test_mode_segmented_follows_the_view_model(page, quick_window, series, find, named_items,
                                               assert_quiet):
    control = find(page, "modeSegmented")
    assert _selected(named_items, control) == ["Auto"]
    segment = _segments(named_items, control)[0]
    assert (segment.property("leftPadding"), segment.property("topPadding")) == (13, 5)
    assert control.property("height") == pytest.approx(32, abs=2)
    config = series.controller.config
    config.fail = True
    _click(quick_window, _segments(named_items, control)[1])
    assert "mode" not in config.entry("Berserk")
    assert _selected(named_items, control) == ["Auto"]
    assert series.toasts[-1] == ("The mode was not changed (OSError).", "error")
    config.fail = False
    _click(quick_window, _segments(named_items, control)[1])
    assert config.entry("Berserk")["mode"] == "manual"
    assert _selected(named_items, control) == ["Manual"]
    assert find(page, "modeHint").property("text") == series.vm.property("modeHint")
    assert_quiet(quick_window)


# 36
def test_kindle_toggle(page, quick_window, series, find, assert_quiet):
    toggle = find(page, "kindleToggle")
    assert (toggle.property("width"), toggle.property("height")) == (36, 22)
    assert toggle.property("enabled") is True
    assert toggle.property("checked") is True
    note = find(page, "kindleNote")
    assert note.property("visible") is True
    assert note.property("text") == series.vm.property("kindle")["note"]
    config = series.controller.config
    _click(quick_window, toggle)
    assert config.entry("Berserk")["send_to_kindle"] is False
    assert toggle.property("checked") is False
    # A failed save: the switch goes back to the saved value.
    config.fail = True
    _click(quick_window, toggle)
    assert config.entry("Berserk")["send_to_kindle"] is False
    assert toggle.property("checked") is False
    assert series.toasts[-1] == ("Kindle delivery was not changed (OSError).", "error")
    assert_quiet(quick_window)


def test_kindle_without_delivery_links_to_settings(page, quick_window, series, find,
                                                   assert_quiet):
    series.controller.config.delivery_mode = "local"
    series.vm.refresh()
    toggle = find(page, "kindleToggle")
    assert (toggle.property("enabled"), toggle.property("checked")) == (False, False)
    link = find(page, "kindleSetUp")
    assert link.property("visible") is True
    assert link.property("text") == "Set up Kindle delivery"
    assert find(page, "kindleNote").property("visible") is False
    _click(quick_window, link)
    nav = series.nav
    assert (nav.page, nav.settingsTab) == ("settings", "kindle")
    assert_quiet(quick_window)


# 37
def test_layout_segmented(page, quick_window, series, find, named_items, assert_quiet):
    control = find(page, "layoutSegmented")
    assert control.property("width") == pytest.approx(204)
    segments = _segments(named_items, control)
    assert [s.property("text") for s in segments] == ["Scroll", "Single", "Spread"]
    assert [s.property("width") for s in segments] == [pytest.approx((204 - 6 - 4) / 3)] * 3
    assert _selected(named_items, control) == ["Scroll"]
    _click(quick_window, segments[2])
    assert series.controller.config.entry("Berserk")["reader_mode"] == "double"
    assert _selected(named_items, control) == ["Spread"]
    assert series.toasts[-1] == ("Reader layout: Two-up", "info")
    assert_quiet(quick_window)


# 38
def test_sources_card(page, quick_window, series, find, assert_quiet):
    card = find(page, "sourcesCard")
    assert card.property("width") == pytest.approx(250)
    assert find(page, "primaryDomain").property("text") == "mangadex.org"
    assert find(page, "primaryHealth").property("text") == "Not checked yet"
    assert find(page, "backupDomain").property("text") == "mangakakalot.com"
    assert find(page, "backupLine").property("text") == (
        "Takes over if the primary fails for 1 day in a row.")
    assert find(page, "noBackup").property("visible") is False

    entry = series.controller.config.entry("Berserk")
    entry["sources"] = [{"source": "a-very-long-source-domain-name-for-testing.example.org"}]
    series.vm.refresh()
    domain = find(page, "primaryDomain")
    assert domain.property("width") == pytest.approx(214)
    assert domain.property("truncated") is True
    assert find(page, "backupBlock").property("visible") is False
    no_backup = find(page, "noBackup")
    assert (no_backup.property("visible"), no_backup.property("text")) == (
        True, "No backup source.")
    assert_quiet(quick_window)


# 39
def test_check_now(page, quick_window, series, named_items, assert_quiet):
    link = _one(named_items, page, "checkNow")
    assert link.property("visible") is True
    assert link.property("text") == "Check now"
    _click(quick_window, link)
    assert series.controller.worker.checks == [(["Berserk"], {"force": True})]
    assert series.nav.page == "downloads"  # an Auto series follows its check
    assert link.property("text") == "Checking…"
    assert link.property("enabled") is False
    assert_quiet(quick_window)


# 40
def test_tab_order(qtbot, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    _activate(qtbot, quick_window)
    find(page, "backLink").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    order = []
    for _ in range(13):
        QTest.keyClick(quick_window.window, Qt.Key.Key_Tab)
        item = quick_window.window.activeFocusItem()
        name = item.objectName()
        order.append(item.property("text") if name == "segment" else name)
    # "Change", "Edit" and "Remove" follow the read button ("Add
    # one" is hidden while the series has a backup).
    assert order == ["readButton", "sourcesChange", "detailEdit", "detailRemove",
                     "statusPill_reading", "statusPill_plan", "statusPill_on-hold",
                     "statusPill_completed", "statusPill_dropped", "checkNow", "Auto",
                     "kindleToggle", "Scroll"]
    assert_quiet(quick_window)


def test_the_tab_walk_closes(qtbot, page, quick_window, find, tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    names = tab_walk(quick_window, find(page, "backLink"))
    assert names[:5] == ["backLink", "readButton", "sourcesChange", "detailEdit",
                         "detailRemove"]
    assert_quiet(quick_window)
