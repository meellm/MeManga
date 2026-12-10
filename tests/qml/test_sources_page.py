"""The Sources page (S24) at 1100 x 750, light, over the real view-model
with a fake controller: the layout against the prototype, the rows'
health through a probe, the row menu with exclude and recheck, "Recheck
all" while it runs, the empty card and the Tab order."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from .test_library_shelf import _activate, _click, _key, _scene
from .test_library_tools import Menu, _wait_closed
from .test_shell_status import _bus, fake_shell  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 9, 12, 0)


class Config:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        pass


class Worker:
    def __init__(self):
        self.pings = []

    def ping_sources(self, domains, state):
        self.pings.append(list(domains))


class State:
    def __init__(self):
        self.health = {
            "mangadex.org": {"status": "ok", "latency_ms": 240,
                             "last_success": "2026-12-09T11:56:00"},
        }

    def get_all_source_health(self):
        return {domain: dict(record) for domain, record in self.health.items()}


@pytest.fixture
def sourcing(quick_services, monkeypatch):
    """The view-model over a fake controller, installed before the page is
    built; ``send(event, **data)`` delivers an event and refreshes."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core import source_list
    from memanga.gui.quick.viewmodels.sources import SourcesViewModel

    monkeypatch.setattr(source_list, "counts", lambda config, catalog: (
        246, 311, 14 - len(source_list.disabled(config))))
    events = EventBus()
    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [
            {"title": "Berserk", "sources": [
                {"source": "mangadex.org", "url": "https://mangadex.org/title/1"},
                {"source": "mangapill.com", "url": "https://mangapill.com/manga/1"}]},
            {"title": "Akira", "source": "mangadex.org"}], "sources.disabled": []}),
        state=State(), events=events, worker=Worker(), closing=False,
        network=SimpleNamespace(is_online=True),
        toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.sources.close()
    # Empty unless a test fills it before the page is first shown.
    catalog = []
    vm = SourcesViewModel(controller, quick_services.nav, catalog=lambda: list(catalog),
                          now=lambda: NOW)
    quick_services.sources = vm

    def send(event, **data):
        events.publish(event, data)
        events.poll()
        vm.refresh()

    made = SimpleNamespace(vm=vm, controller=controller, toasts=toasts, send=send,
                           catalog=catalog)
    yield made
    vm.close()


@pytest.fixture
def page(qtbot, sourcing, quick_window, find, named_items):
    quick_window.services.nav.go("sources")
    found = find(quick_window.window, "page_sources")
    card = find(found, "sourcesActiveCard")
    qtbot.waitUntil(lambda: card.property("width") > 0
                    and len(named_items(found, "sourceRow")) == 2, timeout=2000)
    return found


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _rows(named_items, page):
    return sorted(named_items(page, "sourceRow"), key=lambda r: _scene(r).y())


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _focused(quick_window):
    return quick_window.window.activeFocusItem()


# 25
def test_layout_follows_the_prototype(page, quick_window, find, named_items, assert_quiet):
    heading = find(page, "sourcesHeading")
    assert heading.property("text") == "Sources"
    assert heading.property("font").pixelSize() == 60
    assert _scene(heading).x() == pytest.approx(33, abs=1)
    counts = find(page, "sourcesCounts")
    assert counts.property("text") == "246 scrapers / 311 domains · 14 included in search"
    cx, cy, _w, cheight = _box(counts)
    assert (cx, cy) == pytest.approx((33, 160), abs=2)
    assert counts.property("font").pixelSize() == 14
    title = find(page, "sourcesActiveTitle")
    tx, ty, _w, _h = _box(title)
    _sx, scy, _w, scheight = _box(find(page, "scraperCard"))
    assert scy == pytest.approx(cy + cheight + 22, abs=1)
    assert (tx, ty) == pytest.approx((33, scy + scheight + 30), abs=2)
    assert title.property("font").pixelSize() == 28
    sub = find(page, "sourcesActiveSub")
    assert sub.property("text") == "Used by manga in your library"
    sx, sy, _w, sheight = _box(sub)
    recheck = find(page, "sourcesRecheckAll")
    rx, ry, rwidth, rheight = _box(recheck)
    assert rx + rwidth == pytest.approx(1067, abs=1)
    assert rheight == pytest.approx(31, abs=3)
    assert ry + rheight == pytest.approx(sy + sheight, abs=1)
    kx, ky, kwidth, _h = _box(find(page, "sourcesActiveCard"))
    assert (kx, kwidth) == pytest.approx((33, 1034), abs=1)
    assert ky == pytest.approx(sy + sheight + 12, abs=1)
    first, second = _rows(named_items, page)
    fx, fy, fwidth, fheight = _box(first)
    assert (fx, fy, fwidth) == pytest.approx((53, ky + 6, 994), abs=1)
    # 13 above and below the 28 px "more" button, and the line under it.
    assert fheight == pytest.approx(55, abs=1)
    assert second.property("last") is True
    dot = _one(named_items, first, "rowDot")
    assert _box(dot)[0] == pytest.approx(53, abs=1)
    assert (dot.property("width"), dot.property("height")) == (8, 8)
    assert _box(_one(named_items, first, "rowDomain"))[0] == pytest.approx(77, abs=1)
    more = _one(named_items, first, "rowMore")
    mx, _my, mwidth, mheight = _box(more)
    assert (mx + mwidth, mwidth, mheight) == pytest.approx((1047, 28, 28), abs=1)
    checked = _one(named_items, first, "rowChecked")
    assert checked.property("text") == "checked 4 min ago"
    chx, _y, chwidth, _h = _box(checked)
    assert chx + chwidth == pytest.approx(mx - 16, abs=1)
    health = _one(named_items, first, "rowHealth")
    hx, _y, hwidth, _h = _box(health)
    assert (hx + hwidth, hwidth) == pytest.approx((chx - 16, 200), abs=1)
    used = _one(named_items, first, "rowUsed")
    ux, _y, uwidth, _h = _box(used)
    assert (ux + uwidth, uwidth) == pytest.approx((hx - 16, 110), abs=1)
    assert used.property("text") == "2 manga"
    assert_quiet(quick_window)


# 26
def test_rows_show_their_health(qtbot, page, sourcing, quick_window, named_items,
                                assert_quiet):
    first, second = _rows(named_items, page)
    assert _one(named_items, first, "rowDot").property("tone") == "accent"
    label = _one(named_items, first, "rowHealth").property("contentItem")
    assert label.property("text") == "Working · 240 ms"
    assert label.property("tone") == "ink2"
    assert _one(named_items, second, "rowDot").property("tone") == "ink3"
    assert _one(named_items, second, "rowChecked").property("text") == ""
    sourcing.vm.recheck("mangapill.com")
    assert second.property("busy") is True
    # Without motion the dot does not pulse.
    assert _one(named_items, second, "rowDot").property("opacity") == 1
    sourcing.controller.state.health["mangapill.com"] = {
        "status": "error", "last_error": "2026-12-09T11:59:30", "last_error_msg": "HTTP 503"}
    sourcing.send("sources_health_updated", count=1)
    qtbot.waitUntil(lambda: _one(named_items, second, "rowDot").property("tone") == "red",
                    timeout=2000)
    label = _one(named_items, second, "rowHealth").property("contentItem")
    assert label.property("text") == "Failing"
    assert label.property("tone") == "red"
    assert second.property("healthDetail") == "HTTP 503"
    assert _one(named_items, second, "rowChecked").property("text") == "checked just now"
    assert second.property("busy") is False
    assert_quiet(quick_window)


# 27
def test_the_more_button_opens_the_menu_and_focus_returns(qtbot, page, quick_window,
                                                          named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "sourceMenu")
    first = _rows(named_items, page)[0]
    more = _one(named_items, first, "rowMore")
    _click(quick_window, more)
    menu.wait_open(qtbot, quick_window.window)
    assert menu.shown() == ["menuRecheck", "menuExclude"]
    assert menu.rows(named_items, "menuRecheck")[0].property("text") == "Recheck mangadex.org"
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: more.property("activeFocus") is True, timeout=2000)
    # From the keyboard: the first item is current, and focus comes back.
    _key(quick_window, Qt.Key.Key_Down)
    menu.wait_open(qtbot, quick_window.window)
    assert _focused(quick_window).objectName() == "menuRecheck"
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: more.property("activeFocus") is True, timeout=2000)
    assert more.property("visualFocus") is True
    assert_quiet(quick_window)


# 28
def test_exclude_marks_the_row_and_the_menu_item_changes(qtbot, page, sourcing, quick_window,
                                                         find, named_items, assert_quiet):
    _activate(qtbot, quick_window)
    menu = Menu(page, "sourceMenu")
    second = _rows(named_items, page)[1]
    excluded = _one(named_items, second, "rowExcluded")
    assert excluded.property("visible") is False
    height = second.property("height")
    _click(quick_window, _one(named_items, second, "rowMore"))
    menu.wait_open(qtbot, quick_window.window)
    (item,) = menu.rows(named_items, "menuExclude")
    assert item.property("text") == "Exclude from search"
    _click(quick_window, item)
    _wait_closed(qtbot, menu, quick_window.window)
    assert sourcing.controller.config.values["sources.disabled"] == ["mangapill.com"]
    assert sourcing.toasts[-1] == ("mangapill.com is excluded from search", "info")
    qtbot.waitUntil(lambda: excluded.property("visible") is True, timeout=2000)
    assert excluded.property("text") == "Excluded from search"
    # The line grows the domain column past the button; the row follows
    # once the column is laid out again.
    column = _one(named_items, second, "rowDomainColumn")
    qtbot.waitUntil(lambda: second.property("height") > height, timeout=2000)
    assert second.property("height") == pytest.approx(13 + column.property("height") + 13,
                                                      abs=1)
    assert find(page, "sourcesCounts").property("text") \
        == "246 scrapers / 311 domains · 13 included in search"
    _click(quick_window, _one(named_items, second, "rowMore"))
    menu.wait_open(qtbot, quick_window.window)
    assert menu.rows(named_items, "menuExclude")[0].property("text") == "Include in search"
    _click(quick_window, menu.rows(named_items, "menuRecheck")[0])
    _wait_closed(qtbot, menu, quick_window.window)
    assert sourcing.controller.worker.pings == [["mangapill.com"]]
    assert_quiet(quick_window)


# 29
def test_recheck_all_disables_itself_while_running(qtbot, page, sourcing, quick_window, find,
                                                   assert_quiet):
    _activate(qtbot, quick_window)
    button = find(page, "sourcesRecheckAll")
    assert button.property("text") == "Recheck all"
    assert button.property("enabled") is True
    _click(quick_window, button)
    assert sourcing.controller.worker.pings == [["mangadex.org", "mangapill.com"]]
    assert sourcing.toasts == [("Checking 2 source(s)…", "info")]
    qtbot.waitUntil(lambda: button.property("enabled") is False, timeout=2000)
    assert button.property("text") == "Rechecking…"
    sourcing.send("sources_health_updated", count=2)
    qtbot.waitUntil(lambda: button.property("enabled") is True, timeout=2000)
    assert button.property("text") == "Recheck all"
    assert_quiet(quick_window)


# 30
def test_empty_active_card(qtbot, page, sourcing, quick_window, find, named_items,
                           assert_quiet):
    sourcing.controller.config.values["manga"] = []
    sourcing.vm.reload()
    qtbot.waitUntil(lambda: not named_items(page, "sourceRow"), timeout=2000)
    empty = find(page, "sourcesActiveEmpty")
    assert empty.property("visible") is True
    assert empty.property("text") == "No active sources yet. Add a manga to get started."
    card = find(page, "sourcesActiveCard")
    # The card's column is laid out again after the rows go.
    qtbot.waitUntil(lambda: card.property("height") == pytest.approx(
        empty.property("height") + 40 + 12, abs=1), timeout=2000)
    ex, ey, ewidth, eheight = _box(empty)
    kx, ky, kwidth, kheight = _box(card)
    assert ex + ewidth / 2 == pytest.approx(kx + kwidth / 2, abs=1)
    assert kheight == pytest.approx(eheight + 40 + 12, abs=1)
    assert find(page, "sourcesRecheckAll").property("enabled") is False
    assert_quiet(quick_window)


# 31
def test_keyboard_reaches_every_control(qtbot, page, quick_window, find, named_items,
                                        assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    recheck = find(page, "sourcesRecheckAll")
    recheck.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    order = [recheck] + [_one(named_items, row, "rowMore") for row in _rows(named_items, page)]
    for before, after in zip(order, order[1:]):
        assert before.property("activeFocus") is True
        _key(quick_window, Qt.Key.Key_Tab)
        qtbot.waitUntil(lambda after=after: after.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


def test_the_first_control_taking_the_keys_keeps_the_page_at_the_top(qtbot, page,
                                                                    quick_window, find,
                                                                    named_items, assert_quiet):
    # The page host hands the keys to the page's first control when it is
    # shown. The grid holds that control; it scrolls to its current tile
    # only when it has the keys itself.
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    scroller, grid = find(page, "pageScroller"), find(page, "sourcesGrid")
    assert scroller.property("contentY") == pytest.approx(0)
    find(page, "sourcesRecheckAll").forceActiveFocus(Qt.FocusReason.OtherFocusReason)
    qtbot.waitUntil(lambda: grid.property("activeFocus") is True, timeout=2000)
    assert scroller.property("contentY") == pytest.approx(0)
    assert grid.property("ownsKeys") is False
    assert not any(tile.property("current") for tile in named_items(grid, "sourceTile"))
    # The grid takes the keys through its tab stop, after the language
    # pill. (Asking the grid itself for the focus would give it back to
    # the header control that holds its scope's focus.)
    find(page, "sourcesLanguage").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: grid.property("ownsKeys") is True, timeout=2000)
    assert_quiet(quick_window)


@pytest.fixture
def tiles(sourcing):
    """Sixty supported sources, so the grid has tiles below its header."""
    sourcing.catalog.extend(SimpleNamespace(domain=f"source{i:02}.example") for i in range(60))
    return sourcing


def _grow_the_top(qtbot, tiles, named_items, page, grid):
    # A third source in the library adds a row to the card at the top: the
    # grid's header grows after it was laid out, as it does when the page
    # first fills in.
    height = grid.property("headerItem").property("height")
    tiles.controller.config.values["manga"].append({"title": "Pluto", "source": "comick.io"})
    tiles.vm.refresh()
    qtbot.waitUntil(lambda: len(named_items(page, "sourceRow")) == 3, timeout=2000)
    qtbot.waitUntil(lambda: grid.property("headerItem").property("height") > height,
                    timeout=2000)


def test_the_page_stays_at_its_top_while_its_top_grows(qtbot, tiles, page, quick_window, find,
                                                       named_items, assert_quiet):
    # A grid whose header grows keeps its tiles still and moves the header
    # up: the page opened scrolled down by what its top grew. At its top,
    # the page keeps its top in view.
    scroller, grid = find(page, "pageScroller"), find(page, "sourcesGrid")
    qtbot.waitUntil(lambda: grid.property("count") == 60, timeout=2000)
    assert scroller.property("contentY") == pytest.approx(0)
    _grow_the_top(qtbot, tiles, named_items, page, grid)
    qtbot.wait(50)
    assert scroller.property("contentY") == pytest.approx(0)
    assert find(page, "sourcesHeading").mapToItem(scroller, 0, 0).y() >= 0
    assert_quiet(quick_window)


def test_scrolled_to_the_tiles_the_tiles_stay_while_the_top_grows(qtbot, tiles, page,
                                                                  quick_window, find,
                                                                  named_items, assert_quiet):
    scroller, grid = find(page, "pageScroller"), find(page, "sourcesGrid")
    qtbot.waitUntil(lambda: grid.property("count") == 60, timeout=2000)
    header = grid.property("headerItem").property("height")
    grid.setProperty("contentY", grid.property("originY") + header + 140)
    qtbot.waitUntil(lambda: any(tile.property("domain") == "source12.example"
                                for tile in named_items(grid, "sourceTile")), timeout=2000)
    (tile,) = [t for t in named_items(grid, "sourceTile")
               if t.property("domain") == "source12.example"]
    y = tile.mapToItem(scroller, 0, 0).y()
    _grow_the_top(qtbot, tiles, named_items, page, grid)
    qtbot.wait(50)
    assert tile.mapToItem(scroller, 0, 0).y() == pytest.approx(y)
    assert_quiet(quick_window)


@pytest.mark.parametrize("width", [1100, 700])
def test_the_rows_line_up_when_one_has_no_checked_time(qtbot, page, quick_window, named_items,
                                                       assert_quiet, width):
    # mangapill.com was never checked: no checked time. Its texts still
    # stand where the checked row's do.
    from .test_library_shelf import _resize

    _resize(qtbot, quick_window, width)
    rows = _rows(named_items, page)
    (checked,) = [r for r in rows if _one(named_items, r, "rowChecked").property("text")]
    (never,) = [r for r in rows if not _one(named_items, r, "rowChecked").property("text")]
    for name in ("rowUsed", "rowHealth"):
        qtbot.waitUntil(lambda name=name: _scene(_one(named_items, checked, name)).x()
                        == pytest.approx(_scene(_one(named_items, never, name)).x()),
                        timeout=2000)
    assert_quiet(quick_window)


def test_offline_turns_recheck_off_and_says_why(fake_shell, sourcing, page, quick_window,
                                                find, assert_quiet):
    # As every check and download action: off while offline, with the
    # reason the banner gives.
    from .test_library_shelf import _accessible

    recheck = find(page, "sourcesRecheckAll")
    assert recheck.property("enabled") is True
    fake_shell.controller.events.publish("network_offline", {})
    _bus(fake_shell)
    assert recheck.property("enabled") is False
    assert _accessible(recheck).property("description") == (
        "You're offline. Checks and downloads are paused.")
    fake_shell.controller.events.publish("network_online", {})
    _bus(fake_shell)
    assert recheck.property("enabled") is True
    assert_quiet(quick_window)


def test_the_tab_walk_closes(qtbot, page, quick_window, find, tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    names = tab_walk(quick_window, find(page, "sourcesRecheckAll"))
    assert names[:3] == ["sourcesRecheckAll", "rowMore", "rowMore"]
    # The grid holds the controls above it; its stop still follows them.
    assert names.count("sourcesGrid") == 1
    assert names.index("sourcesGrid") == names.index("sourcesLanguage") + 1
    assert_quiet(quick_window)


def test_the_row_names_itself_for_assistive_technology(page, named_items):
    from .test_library_shelf import _accessible

    first, second = _rows(named_items, page)
    assert _accessible(first).property("name") \
        == "mangadex.org, 2 manga, Working · 240 ms, checked 4 min ago"
    assert _accessible(second).property("name") == "mangapill.com, 1 manga, Not checked yet"
    more = _one(named_items, first, "rowMore")
    assert more.property("label") == "More actions for mangadex.org"
