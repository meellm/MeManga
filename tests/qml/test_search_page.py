"""The Search page at 1100 x 750, light, over the real view-model
with a fake worker: the top block, searching by Return and by the button,
the busy and finished states, the result rows, "In library", Ctrl+K and
Ctrl+F, offline, the Sources pill, Tab order, a streamed row keeping
focus, and dark at 900 x 600; the Language pill and its panel, the
recent chips and the failure panel."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .conftest import reported_check
from .series_fakes import Config
from .test_library_shelf import (_accessible, _activate, _click, _key, _laid_out, _one,
                                 _resize, _scene, _type)

LIBRARY_URL = "https://mangadex.org/title/kept"
CODES = ("en", "es", "fr", "de", "it", "pt", "tr", "ru", "id", "vi", "th", "ar", "ja", "ko",
         "zh")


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


class Recent:
    """The state's recent searches."""

    def __init__(self):
        self.queries = []

    def add_search_query(self, query, limit=8):
        self.queries = ([query] + [q for q in self.queries if q != query])[:limit]

    def get_recent_searches(self, limit=8):
        return self.queries[:limit]


@pytest.fixture
def searching(quick_services):
    """The Search page's view-model over a fake controller, installed
    before the page is built; ``send(event, **data)`` delivers an event."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.search import SearchViewModel

    events = EventBus()
    config = Config({"manga": [{"title": "Kept", "url": LIBRARY_URL + "/"}]})
    config.set("gui.search_chapter_counts", False)
    toasts, copied = [], []
    controller = SimpleNamespace(config=config, events=events, worker=Worker(),
                                 network=SimpleNamespace(is_online=True), state=Recent(),
                                 toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.search.close()
    made = SimpleNamespace(controller=controller, worker=controller.worker, toasts=toasts,
                           copied=copied)

    def build(**kw):
        """A new view-model (``seams``, ``settings``) in place of the last."""
        if getattr(made, "vm", None) is not None:
            made.vm.close()
        made.vm = SearchViewModel(controller, quick_services.nav, clipboard=copied.append, **kw)
        quick_services.search = made.vm

    def send(event, **data):
        events.publish(event, data)
        events.poll()

    build()
    made.build, made.send = build, send
    yield made
    made.vm.close()


@pytest.fixture
def languages(request, searching, quick_services):
    """The view-model with a language seam: the first ``param`` (2) of the
    enabled sources get the first languages of CODES. More than the
    default selection holds switches every source on. Ask for it before
    ``page``."""
    from memanga.gui.quick.seams import Seams
    from quick_fakes import FakeLanguages
    from memanga.search import compute_search_sources

    count = getattr(request, "param", 2)
    config = searching.controller.config
    if len(compute_search_sources(config)) < count:
        config.set("sources.disabled", [])
    domains = compute_search_sources(config)
    assert len(domains) >= count
    table = dict(zip(domains, CODES[:count]))
    searching.build(seams=Seams(languages=FakeLanguages(table)),
                    settings=quick_services.settings)
    return table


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
def test_the_top_keeps_its_measures(page, quick_window, find, assert_quiet):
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
    below = top + text.property("height") + 12
    # The column places its newly shown items on its next polish.
    qtbot.waitUntil(lambda: abs(_box(bar)[1] - below) <= 1, timeout=2000)
    assert _box(text)[1] == pytest.approx(top, abs=1)
    assert _box(bar) == pytest.approx((90, below, 920, 5), abs=1)
    fill = find(bar, "barFill")
    assert fill.property("width") == pytest.approx(0, abs=0.5)
    searching.send("search_source_done", source="s", count=1, seq=searching.worker.seq)
    qtbot.waitUntil(lambda: fill.property("width") == pytest.approx(920 / 3, abs=1),
                    timeout=2000)
    assert_quiet(quick_window)


# 33
def test_rows_keep_their_measures(qtbot, page, searching, quick_window, find, named_items,
                                   assert_quiet):
    _results(searching, "Alpha", "Beta", "Gamma")
    summary = find(page, "searchSummary")
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 3, timeout=2000)
    pill = find(page, "sourcesPill")
    top = _box(pill)[1] + pill.property("height") + 32
    first = top + summary.property("height") + 12
    # The columns place the changed items on their next polish.
    qtbot.waitUntil(lambda: abs(_box(summary)[1] - top) <= 1
                    and abs(_box(_rows(named_items, page)[0])[1] - first) <= 1, timeout=2000)
    assert find(page, "searchHeadline").property("text") == "3 results"
    rows = _rows(named_items, page)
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


def test_the_tab_walk_closes_while_idle(qtbot, page, quick_window, find, tab_walk,
                                        assert_quiet):
    _activate(qtbot, quick_window)
    names = tab_walk(quick_window, find(page, "searchField"))
    assert names[:3] == ["searchField", "searchButton", "sourcesPill"]
    assert "resultAdd" not in names
    assert_quiet(quick_window)


def test_the_tab_walk_closes_over_results(qtbot, page, searching, quick_window, find,
                                          named_items, tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    _results(searching, "Alpha", "Beta")
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 2, timeout=2000)
    names = tab_walk(quick_window, find(page, "searchField"))
    assert names[:5] == ["searchField", "searchButton", "sourcesPill", "resultAdd",
                         "resultAdd"]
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


# ── The Language pill, the recent chips, the failure panel ──────────


def _panel(page):
    from PySide6.QtCore import QObject

    panel = page.findChild(QObject, "languagePanel")
    assert panel is not None
    return panel


def _open_panel(qtbot, quick_window, page, find):
    _click(quick_window, find(page, "languagePill"))
    panel = _panel(page)
    qtbot.waitUntil(lambda: panel.property("opened") is True, timeout=2000)
    return panel


def _shown(named_items, panel, name="languageRow"):
    rows = [r for r in named_items(panel.property("contentItem"), name)
            if r.property("visible")]
    return sorted(rows, key=lambda r: _scene(r).y())


def _failed(searching, *failures, complete=True):
    """A search with one result and ``failures`` as (source, error)."""
    seq = _results(searching, "Alpha", complete=False)
    for source, error in failures:
        searching.send("search_source_failed", source=source, error=error, seq=seq)
    if complete:
        searching.send("search_complete", query="query", seq=seq)
    return seq


# 27
def test_the_pills(languages, page, quick_window, find, assert_quiet):
    language, sources = find(page, "languagePill"), find(page, "sourcesPill")
    assert language.property("visible") is True
    x, y, width, height = _box(language)
    assert (x, y) == pytest.approx((90, 265), abs=1)
    assert height == pytest.approx(31, abs=2)
    assert _box(sources)[:2] == pytest.approx((x + width + 8, y), abs=1)
    assert find(language, "pillValue").property("text") == "All"
    assert find(language, "pillMark").property("font").pixelSize() == 10
    assert _accessible(language).property("name") == (
        "Language, All. Opens the language list.")
    assert_quiet(quick_window)


# 28
def test_the_language_panel_opens_under_the_pill(qtbot, languages, page, quick_window, find,
                                                  named_items, assert_quiet):
    _activate(qtbot, quick_window)
    panel = _open_panel(qtbot, quick_window, page, find)
    background = panel.property("background")
    assert _box(background)[:3] == pytest.approx((90, 307, 280), abs=1)
    (field,) = named_items(panel.property("contentItem"), "languageFind")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    fx, fy, fwidth, _fh = _box(field)
    assert (fx, fy, fwidth) == pytest.approx((102, 319, 256), abs=1)
    assert [r.property("label") for r in _shown(named_items, panel)] == ["English", "Spanish"]
    # The panel's fill reaches 12 px under its footer: nothing is drawn
    # straight over the page.
    _laid_out(quick_window)
    (footer,) = named_items(panel.property("contentItem"), "languageFooter")
    footer_bottom = _box(footer)[1] + _box(footer)[3]
    x, y, width, height = _box(background)
    assert height > 0
    assert y + height == pytest.approx(footer_bottom + 12, abs=1)
    (fill,) = named_items(background, "languagePanelFill")
    assert _box(fill) == pytest.approx((x, y, width, height), abs=1)
    assert_quiet(quick_window)


# 29
def test_ticking_keeps_the_panel_open_and_updates_the_pill(qtbot, languages, page,
                                                         quick_window, find, named_items,
                                                         accessibility, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    accessibility.start()
    panel = _open_panel(qtbot, quick_window, page, find)
    value = find(find(page, "languagePill"), "pillValue")
    english = _shown(named_items, panel)[0]
    _click(quick_window, english)
    qtbot.waitUntil(lambda: value.property("text") == "English", timeout=2000)
    assert panel.property("visible") is True
    assert english.property("ticked") is True
    assert reported_check(english) == (True, True)
    (field,) = named_items(panel.property("contentItem"), "languageFind")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Down)
    (rows,) = named_items(panel.property("contentItem"), "languageList")
    assert rows.property("activeFocus") is True and rows.property("currentIndex") == 0
    _key(quick_window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: value.property("text") == "All", timeout=2000)
    assert panel.property("visible") is True
    _key(quick_window, Qt.Key.Key_Up)
    assert field.property("activeFocus") is True
    assert_quiet(quick_window)


# 30
def test_the_find_field_filters_the_list(qtbot, languages, page, quick_window, find,
                                         named_items, assert_quiet):
    _activate(qtbot, quick_window)
    panel = _open_panel(qtbot, quick_window, page, find)
    (field,) = named_items(panel.property("contentItem"), "languageFind")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    _type(quick_window, "spa")
    qtbot.waitUntil(lambda: len(_shown(named_items, panel)) == 1, timeout=2000)
    assert _shown(named_items, panel)[0].property("label") == "Spanish"
    (none,) = named_items(panel.property("contentItem"), "languageNoMatch")
    assert none.property("visible") is False
    _type(quick_window, "zz")
    qtbot.waitUntil(lambda: none.property("visible") is True, timeout=2000)
    assert none.property("text") == "No language matches."
    assert_quiet(quick_window)


# 31
def test_esc_closes_and_returns_focus_to_the_pill(qtbot, languages, page, quick_window, find,
                                                  named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    pill = find(page, "languagePill")
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Space)
    panel = _panel(page)
    qtbot.waitUntil(lambda: panel.property("opened") is True, timeout=2000)
    (field,) = named_items(panel.property("contentItem"), "languageFind")
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: panel.property("visible") is False, timeout=2000)
    qtbot.waitUntil(lambda: pill.property("activeFocus") is True, timeout=2000)
    _click(quick_window, pill)
    qtbot.waitUntil(lambda: panel.property("opened") is True, timeout=2000)
    _click(quick_window, pill)
    qtbot.waitUntil(lambda: panel.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


# 32
@pytest.mark.parametrize("languages", [15], indirect=True)
def test_the_list_never_passes_232(qtbot, languages, page, quick_window, find, named_items,
                                   assert_quiet):
    _activate(qtbot, quick_window)
    panel = _open_panel(qtbot, quick_window, page, find)
    (rows,) = named_items(panel.property("contentItem"), "languageList")
    qtbot.waitUntil(lambda: rows.property("contentHeight") > 232, timeout=2000)
    assert rows.property("height") == pytest.approx(232, abs=0.5)
    row = _shown(named_items, panel)[0]
    assert row.property("width") == pytest.approx(256, abs=1)
    assert row.property("height") == pytest.approx(34, abs=2)
    assert_quiet(quick_window)


# 33
def test_recent_chips_show_when_idle_and_run(qtbot, page, searching, quick_window, find,
                                             named_items, assert_quiet):
    vm = searching.vm
    for query in ("alpha", "beta", "gamma"):
        vm.search(query)
    vm.edited("")
    chips = find(page, "recentChips")
    qtbot.waitUntil(lambda: chips.property("visible") is True, timeout=2000)
    shown = sorted(named_items(chips, "recentChip"), key=lambda c: _scene(c).x())
    assert [c.property("text") for c in shown] == ["gamma", "beta", "alpha"]
    message, label = find(page, "searchMessage"), find(page, "recentLabel")
    assert _box(message)[1] == pytest.approx(340, abs=1)
    label_y = _box(message)[1] + message.property("height") + 28
    chips_y = label_y + label.property("height") + 10
    qtbot.waitUntil(lambda: abs(_box(label)[1] - label_y) <= 1
                    and abs(_box(shown[0])[1] - chips_y) <= 1, timeout=2000)
    assert _accessible(shown[0]).property("name") == "Search for gamma again"
    _click(quick_window, shown[0])
    field = find(page, "searchField")
    assert field.property("text") == "gamma"
    assert vm.property("state") == "busy" and searching.worker.searches[-1] == "gamma"
    qtbot.waitUntil(lambda: chips.property("visible") is False, timeout=2000)
    assert_quiet(quick_window)


# 34
def test_the_failure_panel(qtbot, page, searching, quick_window, find, named_items,
                           assert_quiet):
    _failed(searching, ("a.com", "boom"), ("b.com", "Playwright missing: playwright install"))
    link = find(page, "searchFailed")
    qtbot.waitUntil(lambda: link.property("visible") is True, timeout=2000)
    assert link.property("text") == "2 failed · Failure details"
    assert _accessible(link).property("name") == "2 failed. Show failure details"
    _click(quick_window, link)
    panel = find(page, "failurePanel")
    qtbot.waitUntil(lambda: panel.property("visible") is True, timeout=2000)
    line = find(page, "searchSummaryLine")
    (result,) = [r for r in named_items(page, "resultRow") if r.property("visible")]

    def placed():
        _x, top, _w, tall = _box(panel)
        return (abs(top - (_box(line)[1] + line.property("height") + 12)) <= 1
                and abs(_box(result)[1] - (top + tall + 14)) <= 1)

    qtbot.waitUntil(placed, timeout=2000)
    x, y, width, height = _box(panel)
    assert (x, width) == pytest.approx((90, 920), abs=1)
    assert panel.property("radius") == pytest.approx(16)
    rows = sorted(named_items(panel, "failureRow"), key=lambda r: _scene(r).y())
    assert len(rows) == 2
    assert _box(rows[0])[:2] == pytest.approx((108, y + 14), abs=1)
    assert _box(rows[1])[1] - (_box(rows[0])[1] + rows[0].property("height")) == (
        pytest.approx(8, abs=0.5))
    assert [_one(named_items, r, "failureInstall").property("visible") for r in rows] == [
        False, True]
    assert _accessible(rows[0]).property("name") == "a.com: boom"
    _click(quick_window, _one(named_items, rows[1], "failureInstall"))
    assert quick_window.services.nav.page == "settings"
    assert_quiet(quick_window)


# 35
def test_copy_details_is_reachable_by_tab_and_activates_with_return(
        qtbot, page, searching, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _failed(searching, ("a.com", "boom"))
    link = find(page, "searchFailed")
    qtbot.waitUntil(lambda: link.property("visible") is True, timeout=2000)
    link.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Return)
    panel = find(page, "failurePanel")
    qtbot.waitUntil(lambda: panel.property("visible") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Tab)
    assert _focused_name(quick_window) == "failuresCopy"
    _key(quick_window, Qt.Key.Key_Return)
    assert searching.copied == ["a.com: boom"]
    assert searching.toasts == [("Failure details copied.", "info")]
    assert_quiet(quick_window)
