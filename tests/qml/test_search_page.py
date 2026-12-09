"""The Search page (S17) at 1100 x 750, light, over the real view-model
with a fake worker: the top block, searching by Return and by the button,
the busy and finished states, the result rows, "In library", Ctrl+K and
Ctrl+F, offline, the Sources pill, Tab order, a streamed row keeping
focus, and dark at 900 x 600."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import Config
from .test_library_shelf import _accessible, _activate, _click, _key, _resize, _scene, _type

LIBRARY_URL = "https://mangadex.org/title/kept"


class Worker:
    def __init__(self):
        self.searches = []
        self.counts = []
        self.seq = 0

    def search_manga(self, query, sources):
        self.searches.append(query)
        self.seq += 1
        return self.seq

    def count_chapters(self, source, url):
        self.counts.append(url)


@pytest.fixture
def searching(quick_services):
    """The Search page's view-model over a fake controller, installed
    before the page is built; ``send(event, **data)`` delivers an event."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.search import SearchViewModel

    events = EventBus()
    config = Config({"manga": [{"title": "Kept", "url": LIBRARY_URL + "/"}]})
    config.set("gui.search_chapter_counts", False)
    controller = SimpleNamespace(config=config, events=events, worker=Worker(),
                                 network=SimpleNamespace(is_online=True))
    quick_services.search.close()
    vm = SearchViewModel(controller, quick_services.nav)
    quick_services.search = vm

    def send(event, **data):
        events.publish(event, data)
        events.poll()

    yield SimpleNamespace(vm=vm, controller=controller, worker=controller.worker, send=send)
    vm.close()


@pytest.fixture
def page(qtbot, searching, quick_window, find):
    quick_window.services.nav.go("search")
    found = find(quick_window.window, "page_search")
    field = find(found, "searchField")
    qtbot.waitUntil(lambda: field.property("width") > 0, timeout=2000)
    return found


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _results(searching, *titles, source="mangadex.org", complete=True):
    """A search answered with ``titles``, finished unless ``complete`` is
    False."""
    vm = searching.vm
    vm.search("query")
    seq = searching.worker.seq
    searching.send("search_started", query="query", total_sources=3, seq=seq)
    for title in titles:
        url = LIBRARY_URL if title == "Kept" else f"https://{source}/title/{title}"
        searching.send("search_result", title=title, source=source, url=url, cover_url="",
                       description="", seq=seq)
    if complete:
        for _ in range(3):
            searching.send("search_source_done", source=source, count=1, seq=seq)
        searching.send("search_complete", query="query", seq=seq)
    return seq


def _rows(named_items, page):
    rows = [r for r in named_items(page, "resultRow") if r.property("visible")]
    return sorted(rows, key=lambda r: _scene(r).y())


def _focused_name(quick_window):
    item = quick_window.window.activeFocusItem()
    return item.objectName() if item is not None else ""


# 30
def test_the_top_follows_the_prototype(page, quick_window, find, assert_quiet):
    assert _box(find(page, "searchHeadingBox")) == pytest.approx((90, 90, 920, 60), abs=1)
    assert find(page, "searchHeading").property("font").pixelSize() == 60
    sub = find(page, "searchSubLine")
    assert _box(sub)[:2] == pytest.approx((90, 160), abs=1)
    assert sub.property("height") == pytest.approx(18, abs=2)
    field = find(page, "searchField")
    button = find(page, "searchButton")
    x, y, width, height = _box(field)
    assert (x, y) == pytest.approx((90, 200), abs=2)
    assert height == pytest.approx(51, abs=3)
    bx, by, bwidth, bheight = _box(button)
    assert bx + bwidth == pytest.approx(1010, abs=1)
    assert (by, bheight) == pytest.approx((y, height), abs=1)
    assert x + width + 10 == pytest.approx(bx, abs=1)
    pill = find(page, "sourcesPill")
    assert _box(pill)[:2] == pytest.approx((90, y + height + 14), abs=1)
    assert pill.property("height") == pytest.approx(31, abs=2)
    message = find(page, "searchMessage")
    assert _box(message)[1] == pytest.approx(_box(pill)[1] + pill.property("height") + 44, abs=1)
    assert message.property("text") == "Type a title and press Enter to search."
    assert_quiet(quick_window)


# 31 (test_accessibility_names.py::test_search_field_is_named)
def test_enter_searches_and_the_button_too(qtbot, page, searching, quick_window, find,
                                           assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    field = find(page, "searchField")
    assert _accessible(field).property("name") == "Search manga"
    searching.vm.requestFocus()
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    _type(quick_window, "berserk")
    _key(quick_window, Qt.Key.Key_Return)
    assert searching.worker.searches == ["berserk"]
    _click(quick_window, find(page, "searchButton"))
    assert searching.worker.searches == ["berserk", "berserk"]
    assert searching.vm.property("state") == "busy"
    assert_quiet(quick_window)


# 32
def test_the_busy_state(qtbot, page, searching, quick_window, find, assert_quiet):
    _results(searching, complete=False)
    text = find(page, "searchBusyText")
    bar = find(page, "searchProgress")
    qtbot.waitUntil(lambda: text.property("visible") is True, timeout=2000)
    pill = find(page, "sourcesPill")
    top = _box(pill)[1] + pill.property("height") + 44
    assert _box(text)[1] == pytest.approx(top, abs=1)
    assert _box(bar) == pytest.approx((90, top + text.property("height") + 12, 920, 5), abs=1)
    fill = find(bar, "barFill")
    assert fill.property("width") == pytest.approx(0, abs=0.5)
    searching.send("search_source_done", source="s", count=1, seq=searching.worker.seq)
    qtbot.waitUntil(lambda: fill.property("width") == pytest.approx(920 / 3, abs=1),
                    timeout=2000)
    assert_quiet(quick_window)


# 33
def test_rows_follow_the_prototype(qtbot, page, searching, quick_window, find, named_items,
                                   assert_quiet):
    _results(searching, "Alpha", "Beta", "Gamma")
    summary = find(page, "searchSummary")
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 3, timeout=2000)
    pill = find(page, "sourcesPill")
    top = _box(pill)[1] + pill.property("height") + 32
    assert _box(summary)[1] == pytest.approx(top, abs=1)
    assert find(page, "searchHeadline").property("text") == "3 results"
    rows = _rows(named_items, page)
    first = top + summary.property("height") + 12
    for i, row in enumerate(rows):
        assert _box(row) == pytest.approx((90, first + 110 * i, 920, 100), abs=1)
    row = rows[0]
    (cover,) = named_items(row, "resultCover")
    assert _box(cover) == pytest.approx((102, first + 12, 52, 76), abs=1)
    (title,) = named_items(row, "resultTitle")
    assert _scene(title).x() == pytest.approx(170, abs=1)
    assert title.property("text") == "Alpha"
    (add,) = named_items(row, "resultAdd")
    x, y, width, height = _box(add)
    assert x + width == pytest.approx(994, abs=1)
    assert height == pytest.approx(33, abs=2)
    assert y + height / 2 == pytest.approx(first + 50, abs=1)
    assert _accessible(add).property("name") == (
        "Add Alpha from mangadex.org to the library")
    assert_quiet(quick_window)


# 34
def test_a_long_title_elides_and_keeps_the_button(qtbot, page, searching, quick_window,
                                                  named_items, assert_quiet):
    _resize(qtbot, quick_window, 900, 600)
    _results(searching, "A very long title " * 8)
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 1, timeout=2000)
    (row,) = _rows(named_items, page)
    (title,) = named_items(row, "resultTitle")
    (add,) = named_items(row, "resultAdd")
    qtbot.waitUntil(lambda: title.property("truncated") is True, timeout=2000)
    rx, _ry, rwidth, _rh = _box(row)
    ax, _ay, awidth, _ah = _box(add)
    assert ax + awidth == pytest.approx(rx + rwidth - 16, abs=1)
    assert _scene(title).x() + title.property("width") <= ax - 15
    assert_quiet(quick_window)


# 35
def test_in_library_is_not_a_button(qtbot, page, searching, quick_window, find, named_items,
                                    assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _results(searching, "Kept", "Other")
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 2, timeout=2000)
    kept, other = _rows(named_items, page)
    assert named_items(kept, "resultAdd") == []
    assert len(named_items(kept, "resultInLibrary")) == 1
    assert _accessible(kept).property("name") == "Kept, mangadex.org, in your library"
    find(page, "sourcesPill").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    (add,) = named_items(other, "resultAdd")
    assert add.property("activeFocus") is True
    assert_quiet(quick_window)


# 36
def test_ctrl_k_from_the_library_focuses_the_field(qtbot, searching, quick_window, find,
                                                   assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    assert quick_window.services.nav.page == "library"
    _key(quick_window, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert quick_window.services.nav.page == "search"
    page = find(quick_window.window, "page_search")
    field = find(page, "searchField")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


def test_ctrl_f_focuses_the_field(qtbot, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    pill = find(page, "sourcesPill")
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    field = find(page, "searchField")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


# 37
def test_offline_disables_the_button(qtbot, page, searching, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    searching.send("network_offline")
    button = find(page, "searchButton")
    assert button.property("enabled") is False
    message = find(page, "searchMessage")
    assert message.property("text") == (
        "You're offline. Search resumes when the connection comes back.")
    field = find(page, "searchField")
    searching.vm.requestFocus()
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    _type(quick_window, "abc")
    assert field.property("text") == "abc"
    searching.send("network_online")
    assert button.property("enabled") is True
    assert_quiet(quick_window)


# 38
def test_the_sources_pill_opens_sources(qtbot, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    pill = find(page, "sourcesPill")
    _click(quick_window, pill)
    assert nav.page == "sources"
    nav.go("search")
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Return)
    assert nav.page == "sources"
    assert_quiet(quick_window)


# 39
def test_tab_order(qtbot, page, searching, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _results(searching, "Alpha", "Beta")
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 2, timeout=2000)
    first, second = (named_items(row, "resultAdd")[0] for row in _rows(named_items, page))
    find(page, "searchField").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = [_focused_name(quick_window)]
    for _ in range(4):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused_name(quick_window))
    assert seen == ["searchField", "searchButton", "sourcesPill", "resultAdd", "resultAdd"]
    assert second.property("activeFocus") is True and first.property("activeFocus") is False
    assert_quiet(quick_window)


# 40
def test_a_streamed_row_keeps_focus_on_the_focused_add(qtbot, page, searching, quick_window,
                                                       named_items, assert_quiet):
    from PySide6.QtCore import Qt

    from memanga.scrapers import POPULAR_SOURCES

    _activate(qtbot, quick_window)
    seq = _results(searching, "Alpha", "Beta", source="unranked.example", complete=False)
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 2, timeout=2000)
    (add,) = named_items(_rows(named_items, page)[1], "resultAdd")
    add.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    searching.send("search_result", title="Top", source=POPULAR_SOURCES[0],
                   url="https://top.example/1", cover_url="", description="", seq=seq)
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 3, timeout=2000)
    rows = _rows(named_items, page)
    assert [named_items(r, "resultTitle")[0].property("text") for r in rows] == [
        "Top", "Alpha", "Beta"]
    assert add.property("activeFocus") is True
    assert named_items(rows[2], "resultAdd")[0] == add
    _key(quick_window, Qt.Key.Key_Backtab)
    assert named_items(rows[1], "resultAdd")[0].property("activeFocus") is True
    assert_quiet(quick_window)


# 41
def test_dark_and_narrow_have_no_overlap(qtbot, page, searching, quick_window, find,
                                         assert_quiet):
    quick_window.services.appearance.setTheme("dark")
    _resize(qtbot, quick_window, 900, 600)
    heading = find(page, "searchHeading")
    qtbot.waitUntil(lambda: heading.property("font").pixelSize() == 50, timeout=2000)
    names = ("searchHeadingBox", "searchSubLine", "searchBar", "searchPills", "searchMessage")
    boxes = [_box(find(page, name)) for name in names]
    for (_x, y, _w, height), (_x2, next_y, _w2, _h2) in zip(boxes, boxes[1:]):
        assert y + height <= next_y + 0.5
    field, button = find(page, "searchField"), find(page, "searchButton")
    assert _box(field)[0] + _box(field)[2] <= _box(button)[0]
    quick_window.services.appearance.setTheme("light")
    assert_quiet(quick_window)
