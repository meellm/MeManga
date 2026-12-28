"""The grid of every supported source on the Sources page at
1100 x 750, light, over the real view-model with a fake controller and a
catalogue of 125 scrapers: the layout against the design, only the
visible tiles built, the filter and Ctrl+F, the switches, the language
menu, the keys in the grid, the adult link and a narrow window."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from .test_library_shelf import (_accessible, _activate, _click, _key, _resize, _scene, _type,
                                 _wait_for)
from .test_library_tools import Menu, _wait_closed
from .test_sources_page import Config, State, Worker

NOW = datetime(2026, 12, 9, 12, 0)
NOTE = ("Sources that serve adult content are listed separately and stay off until you "
        "switch them on.")


def _info(domain, *, language="en", nsfw=False, searchable=True):
    return SimpleNamespace(domain=domain, aliases=(), language=language, nsfw=nsfw,
                           searchable=searchable, default_enabled=True)


CATALOG = ([_info(f"src{n:03d}.example", language=("en", "es", "ja")[n % 3])
            for n in range(120)]
           + [_info("mangadex.org"), _info("lectormanga.es", language="es"),
              _info("template.site", searchable=False),
              _info("adultone.net", nsfw=True), _info("adulttwo.net", nsfw=True, language="ja")])
SHOWN = sum(1 for info in CATALOG if not info.nsfw)


@pytest.fixture
def sourcing(quick_services, monkeypatch):
    """The view-model over a fake controller and CATALOG, installed before
    the page is built; every scraper but the adult ones is on."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core import source_list
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    monkeypatch.setattr(source_list, "counts", lambda config, catalog: (
        246, 311, 200 - len(source_list.disabled(config))))
    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [{"title": "Akira", "source": "mangadex.org"}],
                       "sources.disabled": []}),
        state=State(), events=EventBus(), worker=Worker(), closing=False,
        network=SimpleNamespace(is_online=True),
        toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.sources.close()
    vm = SourcesViewModel(controller, quick_services.nav, catalog=lambda: list(CATALOG),
                          now=lambda: NOW)
    quick_services.sources = vm
    yield SimpleNamespace(vm=vm, controller=controller, toasts=toasts)
    vm.close()


@pytest.fixture
def page(qtbot, sourcing, quick_window, find):
    quick_window.services.nav.go("sources")
    found = find(quick_window.window, "page_sources")
    grid = find(found, "sourcesGrid")
    qtbot.waitUntil(lambda: grid.property("width") > 0 and grid.property("count") == SHOWN,
                    timeout=2000)
    return found


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _tiles(named_items, page):
    """The built, shown tiles, in reading order."""
    tiles = [t for t in named_items(page, "sourceTile") if t.property("visible")]
    return sorted(tiles, key=lambda t: (_scene(t).y(), _scene(t).x()))


def _by_index(named_items, page, index):
    return next(t for t in _tiles(named_items, page) if t.property("index") == index)


def _scroll_to(qtbot, grid, offset):
    """Scrolls the page ``offset`` px below its top (within bounds)."""
    origin = grid.property("originY")
    bottom = max(0.0, grid.property("contentHeight") - grid.property("height"))
    target = origin + max(0.0, min(bottom, offset))
    grid.setProperty("contentY", target)
    qtbot.waitUntil(lambda: grid.property("contentY") == pytest.approx(target, abs=0.5),
                    timeout=2000)


def _show_grid_top(qtbot, page, find):
    """Scrolls so that the grid's heading is near the top of the window."""
    grid = find(page, "sourcesGrid")
    header = find(page, "supportedHeader")
    _scroll_to(qtbot, grid, header.mapToItem(grid.property("contentItem"), 0, 0).y()
               - grid.property("originY") - 40)


def _show_footer(qtbot, page, find):
    grid = find(page, "sourcesGrid")
    _scroll_to(qtbot, grid, grid.property("contentHeight"))


def _focused_text(quick_window):
    focused = quick_window.window.activeFocusItem()
    return focused.property("text") if focused is not None else None


def _inside_window(item, height=750):
    _x, y, _w, h = _box(item)
    return y >= 0 and y + h <= height


# Waits after a key press, on the signals that carry the change (the grid's
# count reads its model live; a scroll moves the grid's content item).

def _wait_count(qtbot, grid, sourcing, count):
    model = sourcing.vm.supported
    _wait_for(qtbot, lambda: grid.property("count") == count,
              model.countChanged, model.modelReset, model.rowsInserted, model.rowsRemoved)


def _wait_inside_window(qtbot, grid, item):
    _wait_for(qtbot, lambda: _inside_window(item),
              grid.property("contentItem").yChanged, item.yChanged)


def _wait_switch(qtbot, sourcing, tile, on):
    _wait_for(qtbot, lambda: tile.property("on") is on, sourcing.vm.supported.dataChanged)


def _wait_active_focus(qtbot, item):
    _wait_for(qtbot, lambda: item.property("activeFocus") is True, item.activeFocusChanged)


# 21
def test_the_grid_keeps_its_measures(qtbot, page, quick_window, find, named_items,
                                        assert_quiet):
    grid = find(page, "sourcesGrid")
    assert grid.property("columns") == 4
    assert grid.property("cellWidth") == pytest.approx(261, abs=0.5)
    _show_grid_top(qtbot, page, find)
    _cx, cy, _cw, cheight = _box(find(page, "sourcesActiveCard"))
    title = find(page, "supportedTitle")
    assert title.property("text") == "All supported"
    assert title.property("font").pixelSize() == 28
    tx, ty, _w, _h = _box(title)
    assert (tx, ty) == pytest.approx((33, cy + cheight + 34), abs=2)
    sx, sy, _w, sheight = _box(find(page, "supportedSub"))
    field = find(page, "sourcesFilter")
    fx, fy, fwidth, fheight = _box(field)
    assert fwidth == pytest.approx(260, abs=0.5)
    assert fheight == pytest.approx(35, abs=3)
    assert fy + fheight == pytest.approx(sy + sheight, abs=1)
    px, py, pwidth, pheight = _box(find(page, "sourcesLanguage"))
    assert px + pwidth == pytest.approx(1067, abs=1)
    assert px == pytest.approx(fx + fwidth + 12, abs=1)
    assert pheight == pytest.approx(35, abs=3)
    assert py + pheight == pytest.approx(fy + fheight, abs=1)
    first = _by_index(named_items, page, 0)
    x0, y0, w0, h0 = _box(first)
    assert (x0, w0, h0) == pytest.approx((33, 251, 60), abs=0.5)
    assert y0 == pytest.approx(fy + fheight + 12, abs=1)
    x1, y1, _w, _h = _box(_by_index(named_items, page, 1))
    assert (x1, y1) == pytest.approx((33 + 261, y0), abs=0.5)
    x3, _y, w3, _h = _box(_by_index(named_items, page, 3))
    assert x3 + w3 == pytest.approx(1067, abs=0.5)
    x4, y4, _w, _h = _box(_by_index(named_items, page, 4))
    assert (x4, y4) == pytest.approx((33, y0 + 70), abs=0.5)
    domain = _one(named_items, first, "tileDomain")
    assert _box(domain)[0] == pytest.approx(49, abs=1)
    assert domain.property("font").pixelSize() == 13
    assert _one(named_items, first, "tileSub").property("font").pixelSize() == 12
    toggle = _one(named_items, first, "sourceToggle")
    gx, _y, gwidth, gheight = _box(toggle)
    assert (gwidth, gheight) == pytest.approx((36, 22), abs=0.5)
    assert gx + gwidth == pytest.approx(x0 + w0 - 16, abs=1)
    assert_quiet(quick_window)


# 22
def test_only_visible_tiles_are_built(page, sourcing, find, named_items):
    assert sourcing.vm.supported.count == SHOWN
    built = named_items(page, "sourceTile")
    assert 0 < len(built) < SHOWN / 2


# 23
def test_typing_in_the_filter_narrows_the_grid(qtbot, page, sourcing, quick_window, find,
                                               named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    field = find(page, "sourcesFilter")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _type(quick_window, "lector")
    _wait_count(qtbot, grid, sourcing, 1)
    assert sourcing.vm.query == "lector"
    shown = find(page, "supportedShown")
    assert shown.property("text") == f"Showing 1 of {SHOWN} sources. {NOTE}"
    (tile,) = _tiles(named_items, page)
    assert tile.property("domain") == "lectormanga.es"
    # The foot line is 16 under the last row of tiles.
    _tx, ty, _w, theight = _box(tile)
    assert _box(shown)[1] == pytest.approx(ty + theight + 16, abs=1)
    _type(quick_window, "qq")
    _wait_count(qtbot, grid, sourcing, 0)
    empty = find(page, "supportedEmpty")
    assert empty.property("visible") is True
    assert empty.property("text") == 'No source matches "lectorqq".'
    assert_quiet(quick_window)


def test_esc_clears_the_filter(qtbot, page, sourcing, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    field = find(page, "sourcesFilter")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _type(quick_window, "mangadex")
    _wait_count(qtbot, grid, sourcing, 1)
    _key(quick_window, Qt.Key.Key_Escape)
    assert field.property("text") == ""
    # No wait for the filter's pause: an empty field shows every source at once.
    assert sourcing.vm.query == ""
    _wait_count(qtbot, grid, sourcing, SHOWN)
    assert field.property("activeFocus") is True
    assert quick_window.services.nav.page == "sources"
    assert_quiet(quick_window)


# 24
def test_ctrl_f_focuses_the_filter(qtbot, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    field = find(page, "sourcesFilter")
    _scroll_to(qtbot, grid, 1500)
    assert not _inside_window(field)
    _key(quick_window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    _wait_active_focus(qtbot, field)
    _wait_inside_window(qtbot, grid, field)
    assert_quiet(quick_window)


# 25
def test_a_click_on_a_switch_changes_it_and_the_count_line(qtbot, page, sourcing,
                                                          quick_window, find, named_items,
                                                          assert_quiet):
    _activate(qtbot, quick_window)
    _show_grid_top(qtbot, page, find)
    counts = find(page, "sourcesCounts")
    before = "246 scrapers / 311 domains · 198 included in search"
    assert counts.property("text") == before
    tile = next(t for t in _tiles(named_items, page)
                if t.property("canToggle") and t.property("domain").startswith("src"))
    domain = tile.property("domain")
    toggle = _one(named_items, tile, "sourceToggle")
    assert toggle.property("checked") is True
    _click(quick_window, toggle)
    _wait_switch(qtbot, sourcing, tile, False)
    assert toggle.property("checked") is False
    assert domain in sourcing.controller.config.values["sources.disabled"]
    assert counts.property("text") == "246 scrapers / 311 domains · 197 included in search"
    _click(quick_window, toggle)
    _wait_switch(qtbot, sourcing, tile, True)
    assert toggle.property("checked") is True
    assert domain not in sourcing.controller.config.values["sources.disabled"]
    assert counts.property("text") == before
    assert sourcing.toasts == []
    assert_quiet(quick_window)


def test_a_tile_is_named_by_its_domain(qtbot, page, sourcing, quick_window, find, named_items,
                                       assert_quiet):
    _activate(qtbot, quick_window)
    _show_grid_top(qtbot, page, find)
    tiles = _tiles(named_items, page)
    assert tiles
    for tile in tiles:
        name = _accessible(tile).property("name")
        assert name == tile.property("a11yName")
        assert name.startswith(tile.property("domain") + ", ")
    assert_quiet(quick_window)


# 26
def test_the_language_menu_filters_and_focus_returns(qtbot, page, sourcing, quick_window,
                                                     find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    pill = find(page, "sourcesLanguage")
    assert pill.property("text") == "Language: All"
    menu = Menu(page, "languageMenu")
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Down)
    menu.wait_open(qtbot, quick_window.window)
    rows = menu.rows(named_items, "menuLanguage")
    assert [r.property("text") for r in rows] == ["All languages", "English", "Japanese",
                                                  "Spanish"]
    assert rows[0].property("checked") is True
    assert rows[0].property("hint") == str(SHOWN)
    assert _focused_text(quick_window) == "All languages"
    _key(quick_window, Qt.Key.Key_Down)
    _wait_for(qtbot, lambda: _focused_text(quick_window) == "English",
              quick_window.window.activeFocusItemChanged)
    _key(quick_window, Qt.Key.Key_Return)
    _wait_closed(qtbot, menu, quick_window.window)
    english = sum(1 for info in CATALOG if info.language == "en" and not info.nsfw)
    _wait_count(qtbot, grid, sourcing, english)
    assert sourcing.vm.language == "en"
    assert pill.property("text") == "Language: English"
    _wait_active_focus(qtbot, pill)
    assert pill.property("visualFocus") is True
    # By the pointer: the menu opens on a click, and Esc leaves the choice.
    _click(quick_window, pill)
    menu.wait_open(qtbot, quick_window.window)
    assert menu.rows(named_items, "menuLanguage")[1].property("checked") is True
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    assert sourcing.vm.language == "en"
    assert_quiet(quick_window)


# 27
@pytest.mark.parametrize("engines", [1, 2])
def test_arrow_keys_and_space_work_in_the_grid(qtbot, page, sourcing, quick_window, find,
                                               assert_quiet, second_engine, engines):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    grid.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert grid.property("currentIndex") == 0
    _key(quick_window, Qt.Key.Key_Right)
    assert grid.property("currentIndex") == 1
    _key(quick_window, Qt.Key.Key_Down)
    assert grid.property("currentIndex") == 5
    for _ in range(6):
        _key(quick_window, Qt.Key.Key_Down)
    assert grid.property("currentIndex") == 29
    current = grid.property("currentItem")
    _wait_inside_window(qtbot, grid, current)
    assert current.property("current") is True
    assert current.property("canToggle") is True
    domain = current.property("domain")
    if engines == 2:
        second_engine()
    _key(quick_window, Qt.Key.Key_Space)
    _wait_switch(qtbot, sourcing, current, False)
    assert domain in sourcing.controller.config.values["sources.disabled"]
    _key(quick_window, Qt.Key.Key_Return)
    _wait_switch(qtbot, sourcing, current, True)
    assert domain not in sourcing.controller.config.values["sources.disabled"]
    assert grid.property("activeFocus") is True
    assert_quiet(quick_window)


@pytest.mark.parametrize("keys, index", [
    (["End"], SHOWN - 1),
    (["End", "End"], SHOWN - 1),
    (["End", "Home"], 0),
    (["PageDown"], None),
    (["PageDown", "PageUp"], 0),
    (["PageDown"] * 30, SHOWN - 1),
    (["PageUp"], 0),
])
def test_the_current_tile_goes_with_the_page_keys(qtbot, page, sourcing, quick_window, find,
                                                  assert_quiet, keys, index):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    grid.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    for key in keys:
        _key(quick_window, getattr(Qt.Key, f"Key_{key}"))
    at = grid.property("currentIndex")
    assert at == index if index is not None else at > 0 and at % grid.property("columns") == 0
    current = grid.property("currentItem")
    _wait_inside_window(qtbot, grid, current)
    assert current.property("current") is True
    before = current.property("on")
    _key(quick_window, Qt.Key.Key_Space)
    if current.property("canToggle"):
        _wait_switch(qtbot, sourcing, current, not before)
        assert current.property("domain") in sourcing.controller.config.values["sources.disabled"]
    assert grid.property("currentIndex") == at
    assert _inside_window(current)
    assert_quiet(quick_window)


@pytest.mark.parametrize("height", [750, 420])
def test_end_shows_the_foot_of_the_page_and_home_its_top(qtbot, page, sourcing, quick_window,
                                                         find, assert_quiet, height):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _resize(qtbot, quick_window, 1100, height)
    grid = find(page, "sourcesGrid")
    qtbot.waitUntil(lambda: grid.property("height") < height, timeout=2000)
    scroller = find(page, "pageScroller")
    grid.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_End)
    qtbot.waitUntil(lambda: scroller.property("contentY")
                    == pytest.approx(scroller.property("maxContentY"), abs=1), timeout=2000)
    assert _inside_window(find(page, "supportedShown"), height)
    _key(quick_window, Qt.Key.Key_Home)
    qtbot.waitUntil(lambda: scroller.property("contentY") == pytest.approx(0, abs=1),
                    timeout=2000)
    first = grid.property("currentItem")
    assert _inside_window(first, height) is (height == 750)
    _key(quick_window, Qt.Key.Key_Space)
    _wait_switch(qtbot, sourcing, first, False)
    _wait_for(qtbot, lambda: _inside_window(first, height),
              grid.property("contentItem").yChanged, first.yChanged)
    assert_quiet(quick_window)


@pytest.mark.parametrize("query, count", [("mangadex", 1), ("src00", 10)])
@pytest.mark.parametrize("key, foot", [("End", True), ("PageDown", True),
                                       ("Home", False), ("PageUp", False)])
def test_a_page_key_never_moves_the_page_the_other_way(qtbot, page, sourcing, quick_window, find,
                                                       assert_quiet, query, count, key, foot):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _resize(qtbot, quick_window, 1100, 420)
    grid = find(page, "sourcesGrid")
    scroller = find(page, "pageScroller")
    qtbot.waitUntil(lambda: grid.property("height") < 420, timeout=2000)
    sourcing.vm.setQuery(query)
    _wait_count(qtbot, grid, sourcing, count)
    grid.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    for _ in range(3):
        _key(quick_window, getattr(Qt.Key, f"Key_{key}"))
    end = scroller.property("maxContentY") if foot else 0
    qtbot.waitUntil(lambda: scroller.property("contentY") == pytest.approx(end, abs=1),
                    timeout=2000)
    assert grid.property("currentIndex") == (count - 1 if foot else 0)
    assert_quiet(quick_window)


def test_space_shows_the_tile_the_wheel_moved_away(qtbot, page, sourcing, quick_window, find,
                                                   assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    grid.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    current = grid.property("currentItem")
    _scroll_to(qtbot, grid, 1500)
    assert not _inside_window(current)
    _key(quick_window, Qt.Key.Key_Space)
    _wait_switch(qtbot, sourcing, current, False)
    _wait_inside_window(qtbot, grid, current)
    assert_quiet(quick_window)


def test_the_page_keys_only_scroll_while_a_control_has_the_focus(qtbot, page, quick_window,
                                                                 find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    scroller = find(page, "pageScroller")
    find(page, "sourcesLanguage").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_End)
    qtbot.waitUntil(lambda: scroller.property("contentY")
                    == pytest.approx(scroller.property("maxContentY"), abs=1), timeout=2000)
    assert grid.property("currentIndex") <= 0
    assert_quiet(quick_window)


def test_the_current_tile_is_reported_selected_and_focused(qtbot, page, quick_window, find,
                                                           named_items, assert_quiet):
    from PySide6.QtCore import Qt

    def reported():
        tiles = _tiles(named_items, page)
        assert all(_accessible(t).property("focusable") for t in tiles)
        assert all(_accessible(t).property("selectable") for t in tiles)
        return [t.property("index") for t in tiles
                if _accessible(t).property("selected") or _accessible(t).property("focused")]

    _activate(qtbot, quick_window)
    _show_grid_top(qtbot, page, find)
    assert reported() == []
    grid = find(page, "sourcesGrid")
    grid.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: reported() == [0], timeout=2000)
    current = grid.property("currentItem")
    assert (_accessible(current).property("selected"),
            _accessible(current).property("focused")) == (True, True)
    _key(quick_window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: reported() == [1], timeout=2000)
    assert_quiet(quick_window)


# 28
def test_the_adult_link_shows_and_hides_them(qtbot, page, sourcing, quick_window, find,
                                             named_items, assert_quiet):
    _activate(qtbot, quick_window)
    grid = find(page, "sourcesGrid")
    link = find(page, "sourcesAdultLink")
    assert link.property("text") == "Show adult sources"
    _show_footer(qtbot, page, find)
    _click(quick_window, link)
    qtbot.waitUntil(lambda: grid.property("count") == len(CATALOG), timeout=2000)
    assert link.property("text") == "Hide adult sources"
    assert find(page, "supportedShown").property("text") \
        == f"Showing {len(CATALOG)} of {len(CATALOG)} sources. {NOTE}"
    _show_footer(qtbot, page, find)
    last = _tiles(named_items, page)[-2:]
    assert [t.property("domain") for t in last] == ["adultone.net", "adulttwo.net"]
    assert all(t.property("on") is False for t in last)
    assert "18+" in last[0].property("subText")
    _show_footer(qtbot, page, find)
    _click(quick_window, link)
    qtbot.waitUntil(lambda: grid.property("count") == SHOWN, timeout=2000)
    assert link.property("text") == "Show adult sources"
    assert_quiet(quick_window)


# 29
def test_a_narrow_window_has_fewer_columns(qtbot, page, quick_window, find, named_items,
                                           assert_quiet):
    grid = find(page, "sourcesGrid")
    _resize(qtbot, quick_window, 900)
    qtbot.waitUntil(lambda: grid.property("columns") == 3, timeout=2000)
    width = grid.property("pageWidth")
    assert grid.property("cellWidth") == pytest.approx((width + 10) / 3, abs=0.5)
    _show_grid_top(qtbot, page, find)
    first = _by_index(named_items, page, 0)
    x0, y0, w0, _h = _box(first)
    assert w0 == pytest.approx(grid.property("cellWidth") - 10, abs=0.5)
    x3, y3, _w, _h = _box(_by_index(named_items, page, 3))
    assert (x3, y3) == pytest.approx((x0, y0 + 70), abs=0.5)
    x2, _y, w2, _h = _box(_by_index(named_items, page, 2))
    assert x2 + w2 == pytest.approx(x0 + width, abs=0.5)
    assert_quiet(quick_window)


# 30
def test_the_active_section_still_scrolls_with_the_page(qtbot, page, quick_window, find,
                                                       named_items, assert_quiet):
    grid = find(page, "sourcesGrid")
    heading = find(page, "sourcesHeading")
    card = find(page, "sourcesActiveCard")
    # From the page's top, once the active row is in and the header has
    # its final height.
    qtbot.waitUntil(lambda: len(named_items(page, "sourceRow")) == 1, timeout=2000)
    _scroll_to(qtbot, grid, 0)
    qtbot.waitUntil(lambda: _box(heading)[1] > 0, timeout=2000)
    heading_y = _box(heading)[1]
    card_y = _box(card)[1]
    _scroll_to(qtbot, grid, 100)
    assert _box(heading)[1] == pytest.approx(heading_y - 100, abs=0.5)
    assert _box(card)[1] == pytest.approx(card_y - 100, abs=0.5)
    assert find(page, "pageScroller").property("contentY") == pytest.approx(100, abs=0.5)
    _scroll_to(qtbot, grid, 0)
    assert _box(heading)[1] == pytest.approx(heading_y, abs=0.5)
    assert_quiet(quick_window)
