"""The Downloads page's history (S19b) at 1100 x 750, light, over the real
view-model with a fake state: the boxes of the header, the day headers
and the rows, a failed row's tint and Retry, a saved row's Read, the
Kindle tag, the filter, the retry buttons while a retry runs, "Show all",
the empty history and the Tab order."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from .series_fakes import Config
from .test_downloads_page import Worker
from .test_library_shelf import _activate, _click, _key, _scene

TITLE = "Berserk"


class State:
    """The state calls of the history: ``history`` newest first, failed
    records by title and chapter, downloaded chapters by title."""

    def __init__(self):
        self.history = []
        self.failed = {}
        self.downloaded = {}

    def get(self, key, default=None):
        return default

    def get_download_history(self, limit=50):
        return [dict(entry) for entry in self.history[:limit]]

    def get_all_failed_chapters(self):
        return {title: dict(chapters) for title, chapters in self.failed.items()}

    def get_downloaded_chapters(self, title):
        return list(self.downloaded.get(title, []))

    def is_chapter_downloaded(self, title, chapter):
        return chapter in self.downloaded.get(title, [])


class HistoryWorker(Worker):
    def __init__(self):
        super().__init__()
        self.checks = []

    def check_updates(self, manga, state, config, **kwargs):
        self.checks.append(([m["title"] for m in manga], kwargs))


@pytest.fixture
def history(quick_services):
    """The Downloads view-model over a fake controller with the services'
    nav, installed before the page is built."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.downloads import DownloadsViewModel

    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [{"title": TITLE, "source": "mangadex.org"}]}),
        state=State(), events=EventBus(), worker=HistoryWorker(),
        admission=SimpleNamespace(retry_pending=False),
        network=SimpleNamespace(is_online=True),
        toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.downloads.close()
    vm = DownloadsViewModel(controller, dialogs=quick_services.dialogs, nav=quick_services.nav)
    quick_services.downloads = vm
    made = SimpleNamespace(vm=vm, history=vm.history, controller=controller,
                           state=controller.state, worker=controller.worker, toasts=toasts)
    yield made
    vm.close()


def _saved(state, chapter, when, kindle=False):
    state.history.append({"title": TITLE, "chapter": chapter, "format": "pdf", "size_mb": 14.0,
                          "kindle_sent": kindle, "timestamp": when.isoformat()})
    state.downloaded.setdefault(TITLE, []).append(chapter)


def _failed(state, chapter, when):
    state.failed.setdefault(TITLE, {})[chapter] = {
        "failed_at": when.isoformat(), "source": "mangadex.org", "error": "HTTP 503"}


def _two_days(state):
    now = datetime.now()
    _saved(state, "12", now, kindle=True)
    _saved(state, "11", now - timedelta(seconds=1))
    _failed(state, "10", now - timedelta(days=1))


def _open(qtbot, quick_window, find):
    quick_window.services.nav.go("downloads")
    page = find(quick_window.window, "page_downloads")
    header = find(page, "historyHeader")
    qtbot.waitUntil(lambda: header.property("width") > 0, timeout=2000)
    return page


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _visible(named_items, item, name):
    shown = [i for i in named_items(item, name) if i.property("visible")]
    return sorted(shown, key=lambda i: _scene(i).y())


def _rows(qtbot, named_items, page, count):
    qtbot.waitUntil(lambda: len(_visible(named_items, page, "historyRow")) == count,
                    timeout=2000)
    return _visible(named_items, page, "historyRow")


def _one(named_items, item, name):
    (found,) = _visible(named_items, item, name)
    return found


# 21
def test_layout_follows_the_prototype(qtbot, history, quick_window, find, named_items,
                                      assert_quiet):
    _two_days(history.state)
    page = _open(qtbot, quick_window, find)
    rows = _rows(qtbot, named_items, page, 3)
    card, header = find(page, "downloadsCard"), find(page, "historyHeader")

    def placed():
        cx, cy, _cw, ch = _box(card)
        hx, hy, hw, hh = _box(header)
        days = _visible(named_items, page, "historyDay")
        rs = _visible(named_items, page, "historyRow")
        if len(days) != 2 or len(rs) != 3:
            return False
        d0, d1 = _box(days[0]), _box(days[1])
        r0, r1, r2 = (_box(r) for r in rs)
        return all(abs(a - b) <= 1 for a, b in (
            (hy, cy + ch + 36), (d0[1], hy + hh + 6 + 18), (r0[1], d0[1] + d0[3] + 6),
            (r1[1], r0[1] + 62 + 3), (d1[1], r1[1] + 62 + 18), (r2[1], d1[1] + d1[3] + 6)))

    # The columns place their rows on their next polish.
    qtbot.waitUntil(placed, timeout=2000)
    assert _box(header)[0] == pytest.approx(90, abs=1)
    assert header.property("width") == pytest.approx(920, abs=1)
    day = _visible(named_items, page, "historyDay")[0]
    line = _one(named_items, day, "historyDayLine")
    assert _box(line)[0] + line.property("width") == pytest.approx(1010, abs=1)
    assert _one(named_items, day, "historyDayText").property("text") == "Today"
    row = rows[0]
    x, y, width, height = _box(row)
    assert (x, width, height) == pytest.approx((90, 920, 62), abs=1)
    assert _box(_one(named_items, row, "historyCover")) == pytest.approx(
        (102, y + 9, 30, 44), abs=1)
    assert _box(_one(named_items, row, "historyText"))[0] == pytest.approx(146, abs=1)
    tx, _ty, tw, _th = _box(_one(named_items, row, "historyTime"))
    assert (tx, tw) == pytest.approx((852, 44), abs=1)
    kx, _ky, kw, _kh = _box(_one(named_items, row, "historyKindle"))
    assert kx + kw == pytest.approx(838, abs=1)
    rx, _ry, rw, _rh = _box(_one(named_items, row, "historyRead"))
    assert rx + rw == pytest.approx(998, abs=1)
    ox, _oy, ow, _oh = _box(find(page, "historyOpenFolder"))
    assert ox + ow == pytest.approx(1010, abs=1)
    ex, _ey, ew, _eh = _box(find(page, "historyRetry"))
    assert ex + ew == pytest.approx(ox - 14, abs=1)
    assert find(page, "historyHeading").property("text") == "History"
    assert_quiet(quick_window)


# 22
def test_a_failed_row_is_tinted_and_offers_retry(qtbot, history, quick_window, find,
                                                 named_items, assert_quiet):
    _failed(history.state, "10", datetime.now())
    page = _open(qtbot, quick_window, find)
    (row,) = _rows(qtbot, named_items, page, 1)
    assert row.property("failed") is True
    assert _one(named_items, row, "historyStatus").property("text") == "Failed"
    assert _one(named_items, row, "historyMeta").property("text") == (
        " · mangadex.org: HTTP 503")
    assert _visible(named_items, row, "historyRead") == []
    retry = _one(named_items, row, "historyRowRetry")
    _activate(qtbot, quick_window)
    _click(quick_window, retry)
    assert history.worker.checks == [([TITLE], {"force": True, "queue_all": True,
                                                "only_failed": True})]
    assert_quiet(quick_window)


def test_a_saved_row_offers_read(qtbot, history, quick_window, find, named_items,
                                 assert_quiet):
    _saved(history.state, "12", datetime.now())
    page = _open(qtbot, quick_window, find)
    (row,) = _rows(qtbot, named_items, page, 1)
    assert row.property("failed") is False
    assert _one(named_items, row, "historyMeta").property("text") == " · PDF · 14 MB"
    assert _visible(named_items, row, "historyRowRetry") == []
    _activate(qtbot, quick_window)
    _click(quick_window, _one(named_items, row, "historyRead"))
    nav = quick_window.services.nav
    assert (nav.property("page"), nav.property("chapter")) == ("reader", "12")
    assert_quiet(quick_window)


# 23
def test_the_kindle_tag_shows_only_for_sent_chapters(qtbot, history, quick_window, find,
                                                     named_items, assert_quiet):
    _two_days(history.state)
    page = _open(qtbot, quick_window, find)
    rows = _rows(qtbot, named_items, page, 3)
    assert [len(_visible(named_items, r, "historyKindle")) for r in rows] == [1, 0, 0]
    assert_quiet(quick_window)


# 24
def test_the_filter_switches_the_list(qtbot, history, quick_window, find, named_items,
                                      assert_quiet):
    _two_days(history.state)
    page = _open(qtbot, quick_window, find)
    _rows(qtbot, named_items, page, 3)
    segments = sorted(named_items(find(page, "historyFilter"), "segment"),
                      key=lambda s: _scene(s).x())
    assert [s.property("text") for s in segments] == ["All", "Failed 1"]
    _activate(qtbot, quick_window)
    _click(quick_window, segments[1])
    (row,) = _rows(qtbot, named_items, page, 1)
    assert row.property("failed") is True
    assert history.history.property("filter") == "failed"
    assert_quiet(quick_window)


# 25
def test_retry_buttons_disable_while_a_retry_runs(qtbot, history, quick_window, find,
                                                  named_items, assert_quiet):
    _failed(history.state, "10", datetime.now())
    page = _open(qtbot, quick_window, find)
    (row,) = _rows(qtbot, named_items, page, 1)
    retry = find(page, "historyRetry")
    assert retry.property("text") == "Retry 1 failed"
    _activate(qtbot, quick_window)
    _click(quick_window, retry)
    assert history.controller.admission.retry_pending is True
    row_retry = _one(named_items, row, "historyRowRetry")
    qtbot.waitUntil(lambda: retry.property("enabled") is False
                    and row_retry.property("enabled") is False, timeout=2000)
    assert history.toasts == [("Checking failed chapters…", "info")]
    assert_quiet(quick_window)


# 26
def test_show_all_expands(qtbot, history, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    now = datetime.now()
    for n in range(60):
        _saved(history.state, str(100 - n), now - timedelta(seconds=n))
    page = _open(qtbot, quick_window, find)
    _rows(qtbot, named_items, page, 50)
    more = find(page, "historyMore")
    assert find(page, "historyMoreText").property("text") == "Showing the latest 50 ·"
    assert more.property("text") == "Show all 60"
    _activate(qtbot, quick_window)
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Return)
    _rows(qtbot, named_items, page, 60)
    assert more.property("text") == "Show fewer"
    assert_quiet(quick_window)


# 27
def test_empty_history(qtbot, history, quick_window, find, named_items, assert_quiet):
    page = _open(qtbot, quick_window, find)
    empty = find(page, "historyEmpty")
    qtbot.waitUntil(lambda: empty.property("visible") is True, timeout=2000)
    assert empty.property("text") == "No download history yet"
    assert _visible(named_items, page, "historyRow") == []
    assert find(page, "historyRetry").property("visible") is False
    assert find(page, "historyMoreLine").property("visible") is False
    assert_quiet(quick_window)


# 28
def test_keyboard_reaches_the_history_controls(qtbot, history, quick_window, find,
                                               named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _two_days(history.state)
    for n in range(60):
        _saved(history.state, str(200 + n), datetime.now() - timedelta(days=3, seconds=n))
    page = _open(qtbot, quick_window, find)
    _rows(qtbot, named_items, page, 50)
    _activate(qtbot, quick_window)
    selected = [s for s in named_items(find(page, "historyFilter"), "segment")
                if s.property("text") == "All"][0]
    selected.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = [quick_window.window.activeFocusItem().objectName()]
    for _ in range(4):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(quick_window.window.activeFocusItem().objectName())
    assert seen == ["segment", "historyRetry", "historyOpenFolder", "historyRead",
                    "historyRead"]
    assert_quiet(quick_window)


def test_the_tab_walk_closes_over_the_history(qtbot, history, quick_window, find,
                                              named_items, tab_walk, assert_quiet):
    _two_days(history.state)
    page = _open(qtbot, quick_window, find)
    _rows(qtbot, named_items, page, 3)
    _activate(qtbot, quick_window)
    selected = [s for s in named_items(find(page, "historyFilter"), "segment")
                if s.property("text") == "All"][0]
    names = tab_walk(quick_window, selected)
    assert names[0] == "segment"
    assert "historyRetry" in names and "historyRead" in names
    assert_quiet(quick_window)
