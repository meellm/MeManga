"""Import from trackers in the real window, offscreen (six windows).

The providers are the engine tests' fake at the requests boundary, guarded
so that every request comes from the tracker thread; tokens live in an
in-memory keyring with the same guard. The source search is a fake at
``get_scraper``. After the fixture's one normal show of the main window,
the tests send keys and clicks only: they never activate a window or set
the focus. Ids, titles and tokens are invented.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
import requests

from memanga.gui import tracker_import_texts as tx
from memanga.gui import tracker_service as ts
from memanga.gui import tracker_texts as tt
from memanga.trackers.model import ANILIST, MAL, PROVIDERS
from memanga.trackers.tokens import Tokens

from test_trackers_sync import (
    ACCOUNT_IDS,
    ACCOUNT_NAME,
    ANILIST_TOKEN,
    CIDS,
    MAL_CLIENT,
    MAL_TOKENS,
)

from ..test_tracker_import_requests import (
    BOTH, FRESH, GONE, KEPT, LIBRARY, NOVEL_A, NOVEL_B, READ_ALONG, SUGGESTED, TWICE,
    lists, put,
)
from ..test_tracker_sync_requests import GuardedKeyring, GuardedTrackers
from .test_tracker_dialogs import labels_whole
from .test_tracker_import_model import big_library

MANGAPILL = "mangapill.com"
FRIEND_URL = "https://mangapill.com/manga/4040/read-along"


class Sources:
    """Fake scrapers for the chooser's sweep: ``hits[domain]`` is a list
    of ``(title, url)``; a domain in ``failing`` raises; a domain with a
    gate waits for it. Every search is recorded."""

    def __init__(self):
        self.hits = {MANGAPILL: [("Read Along", FRIEND_URL)]}
        self.failing = set()
        self.gates = {}
        self.searched = []
        self.enabled = [MANGAPILL]

    def scraper(self, domain):
        outer = self

        class Fake:
            def search(self, query):
                outer.searched.append((domain, query))
                gate = outer.gates.get(domain)
                if gate is not None:
                    gate.wait(10)
                if domain in outer.failing:
                    raise RuntimeError("the source is down")
                return [SimpleNamespace(title=title, url=url, cover_url=None,
                                        description=None)
                        for title, url in outer.hits.get(domain, [])]
        return Fake()


@pytest.fixture
def import_home(request, isolated_home, monkeypatch):
    """Both trackers connected; the import requests' library and lists
    (every kind of row), or ("big") the 2,000-row library whose lists are
    handed over by the test; a fake source sweep. Listed before
    ``app_window`` so the window reads it."""
    from memanga import scrapers, search
    from memanga.config import Config
    from memanga.state import State
    from memanga.trackers import http, tokens
    from memanga.trackers.tokens import TokenStore

    monkeypatch.setattr(ts, "START_DELAY_MS", 10 ** 8)  # no start drain
    root = isolated_home / ".config" / "memanga"
    kind = getattr(request, "param", "base")
    big = small = None
    manga = [dict(m) for m in LIBRARY]
    if kind == "big":
        for name in ("big", "small"):
            (isolated_home / name).mkdir()
        big_lib, big = big_library(isolated_home / "big")
        _small_lib, small = big_library(isolated_home / "small", n=20)
        manga = big_lib.config.get("manga")
    config = Config(config_dir=root)
    for key in ("gui.network_check", "gui.auto_check", "gui.mangadex_cover_fallback",
                "gui.search_chapter_counts"):
        config.set(key, False)
    config.set("trackers.mal.client_id", MAL_CLIENT)
    config.set("manga", manga)
    config.save()
    state = State(config_dir=root)
    for provider in PROVIDERS:
        state.trackers.connect_account(provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                                       connection_id=CIDS[provider], auth_state="ok")
    state.save()
    keyring = GuardedKeyring()
    monkeypatch.setattr(tokens, "_system_keyring", lambda: keyring)
    store = TokenStore(root)
    store.save(ANILIST, CIDS[ANILIST], Tokens(ANILIST_TOKEN))
    store.save(MAL, CIDS[MAL], MAL_TOKENS)
    keyring.strict = True
    fake = GuardedTrackers()
    home = SimpleNamespace(root=root, fake=fake, keyring=keyring, sources=Sources(),
                           big=big, small=small)
    if kind == "base":
        lists(lambda *_manga: home)  # the fake's lists, through the shared helper
    monkeypatch.setattr(requests, "Session",
                        lambda: SimpleNamespace(request=fake.request, close=lambda: None))
    monkeypatch.setattr(http, "_shared", {})
    monkeypatch.setattr(scrapers, "get_scraper", home.sources.scraper)
    monkeypatch.setattr(search, "compute_search_sources",
                        lambda config: list(home.sources.enabled))
    yield home
    fake.gate.set()
    keyring.gate.set()
    for gate in home.sources.gates.values():
        gate.set()


@pytest.fixture(autouse=True)
def _no_dialog_outlives_its_test(import_home, app_window, qtbot):
    """A test that fails half-way leaves its dialogs open; close them
    before the window goes, so the next test starts with none (a failed
    test must not carry its windows into the next one's setup)."""
    yield
    close_left_dialogs(qtbot)


def close_left_dialogs(qtbot):
    from PySide6.QtWidgets import QApplication

    from memanga.gui.components.source_chooser import SourceChooserDialog
    from memanga.gui.components.tracker_import_dialog import TrackerImportDialog

    for kind in (SourceChooserDialog, TrackerImportDialog):
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, kind) and widget.isVisible():
                widget._importing = False
                widget.reject()
    qtbot.wait(50)


# ── Helpers ─────────────────────────────────────────────────────────────

def files(home):
    return {n: (home.root / n).read_bytes() for n in ("config.yaml", "state.json")}


def check_threads(home):
    assert home.fake.violations == [] and home.keyring.violations == []


def show_window(window, qtbot, size=None):
    """The fixture's one normal show and activation of the main window."""
    from PySide6.QtWidgets import QApplication

    if size is not None:
        window.resize(*size)
    window.show()
    window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is window, timeout=5000)


def click(widget, pos=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    if pos is None:
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
    else:
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, pos)


def key(widget, which, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(widget, which, modifier or Qt.KeyboardModifier.NoModifier)


def focused():
    from PySide6.QtWidgets import QApplication
    return QApplication.focusWidget()


def tab_to(target, qtbot, *, back=False, limit=300):
    """Tab (or Shift+Tab) from the focused widget until ``target`` has
    the focus."""
    from PySide6.QtCore import Qt

    for _ in range(limit):
        if target.hasFocus():
            return
        modifier = Qt.KeyboardModifier.ShiftModifier if back else None
        key(focused() or target.window(), Qt.Key.Key_Tab, modifier)
        qtbot.wait(5)
    assert target.hasFocus(), target.accessibleName()


def box_point(dialog, box, where):
    """A point a user would press on a check box, from the style at run
    time: the centre of its indicator, or a point inside its label text.
    Asserted before it is used: the rectangle is real, the point is in the
    box and in its visible part, and the box itself accepts a press there."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QStyle, QStyleOptionButton

    dialog._edit_page.ensureWidgetVisible(box)  # the user's scroll
    option = QStyleOptionButton()
    box.initStyleOption(option)
    if where == "indicator":
        rect = box.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator,
                                          option, box)
        point = rect.center()
    else:
        rect = box.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents,
                                          option, box)
        point = QPoint(rect.left() + 4, rect.center().y())
    assert not rect.isEmpty() and box.rect().contains(point), (
        f"{where} point outside the box", rect, point, box.rect())
    assert box.visibleRegion().contains(point), (f"{where} point not visible", point)
    assert box.hitButton(point), (f"the box does not take a press on its {where}",
                                  rect, point)
    return point


def open_dialog(window, qtbot):
    page = window._pages["settings"]
    page._switch_tab("trackers")
    page._refresh_trackers()
    page._open_tracker_import()
    dialog = page._tracker_dialog
    assert dialog is not None
    return page, dialog


def to_review(dialog, qtbot):
    if dialog._step == "start":
        click(dialog.read_lists_btn)
    qtbot.waitUntil(lambda: dialog._step == "review", timeout=10000)


def proxy_row(dialog, row_key):
    model = dialog.proxy.sourceModel()
    index = dialog.proxy.mapFromSource(model.index(model.row_of(row_key), 0))
    return index.row()


def cell(dialog, row_key, column):
    return dialog.proxy.index(proxy_row(dialog, row_key), column)


def check_state(dialog, row_key, column):
    from PySide6.QtCore import Qt
    return dialog.proxy.data(cell(dialog, row_key, column), Qt.ItemDataRole.CheckStateRole)


def indicator(dialog, row_key, column):
    """A point on the check indicator of a box cell: the standard style
    draws it at the left of the cell, vertically centred."""
    from PySide6.QtCore import QPoint

    index = cell(dialog, row_key, column)
    dialog.table.scrollTo(index)
    rect = dialog.table.visualRect(index)
    return QPoint(rect.left() + 11, rect.center().y())


def plan_row(dialog, row_key):
    return dialog._session._plan.row(row_key)


def fields(dialog, row_key):
    row = plan_row(dialog, row_key)
    return (row.select, row.title, row.link_to, row.follow, row.source_url,
            row.auto_download)


def visible_tops():
    from PySide6.QtWidgets import QApplication
    return {w for w in QApplication.topLevelWidgets() if w.isVisible()}


def named(widget):
    text = widget.text() if hasattr(widget, "text") else ""
    return bool(widget.accessibleName() or text)


# ── By keyboard from the tab to Review and out ──────────────────────────

def test_from_the_tab_by_keyboard_to_a_review_and_out(import_home, app_window, qtbot):
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtWidgets import QApplication, QPushButton

    # The row on both lists gets many other titles on AniList (none holds
    # "read" or a library title, so the row count and the filter below are
    # as they were).
    import_home.fake.extra[(ANILIST, 30010)]["synonyms"] = [
        f"Other Name {n:02}" for n in range(1, 13)]
    show_window(app_window, qtbot, size=(900, 600))
    app_window.show_page("settings")
    page = app_window._pages["settings"]
    page._switch_tab("trackers")
    page._refresh_trackers()
    button = page._tracker_import_btn
    state = app_window.app_state
    # Off with no connection and while another tracker dialog is open.
    blocks = {p: state.trackers.get_account(p) for p in PROVIDERS}
    for provider in PROVIDERS:
        state.trackers.disconnect(provider)
    page._refresh_trackers()
    assert not button.isEnabled()
    assert page._tracker_import_hint.text() == tt.SYNC_NEEDS_CONNECTION
    for provider in PROVIDERS:
        state.trackers.connect_account(provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                                       connection_id=CIDS[provider], auth_state="ok")
    state.save()
    page._tracker_dialog = object()
    page._refresh_trackers()
    assert not button.isEnabled() and page._tracker_import_hint.text() == tt.BUSY_TEXT
    page._tracker_dialog = None
    page._refresh_trackers()
    assert button.isEnabled() and page._tracker_import_hint.isHidden()
    assert {p: state.trackers.get_account(p)["connection_id"] for p in PROVIDERS} == {
        p: blocks[p]["connection_id"] for p in PROVIDERS}
    before = files(import_home)

    tab_to(button, qtbot)
    key(button, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: page._tracker_dialog is not None, timeout=5000)
    dialog = page._tracker_dialog
    qtbot.waitUntil(lambda: QApplication.activeWindow() is dialog, timeout=5000)
    assert dialog._step == "start"
    assert all(dialog._provider_boxes[p].isChecked() for p in PROVIDERS)
    assert dialog.cancel_btn.isDefault() and focused() is dialog.cancel_btn
    tab_to(dialog.read_lists_btn, qtbot, back=True)
    key(dialog.read_lists_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: dialog._step == "review", timeout=10000)
    qtbot.waitUntil(lambda: focused() is dialog.table, timeout=5000)
    assert QApplication.activeWindow() is dialog
    assert not any(b.isDefault() for b in dialog.findChildren(QPushButton) if b.isVisible())
    assert dialog.table.currentIndex().row() == 0
    proxy = dialog.proxy
    assert proxy.rowCount() == 10
    for row in range(proxy.rowCount()):
        v = dialog._model.view(dialog._model.row_of(proxy.source_key(proxy.index(row, 0))))
        # A row that ends at a library series changes no source there.
        keeps = v.match == "linked" or v.link_to is not None
        assert proxy.data(proxy.index(row, 4)) == ("Not changed" if keeps else "None")
        assert proxy.data(proxy.index(row, 5), Qt.ItemDataRole.CheckStateRole) != \
            Qt.CheckState.Checked
    assert check_state(dialog, GONE, 5) is None  # the dropped row: no box
    # The column widths and modes reached the header's sections.
    from PySide6.QtWidgets import QHeaderView
    header = dialog.table.hheader
    assert [header.sectionResizeMode(c) for c in range(6)] == [
        QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Stretch,
        QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Stretch,
        QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Interactive]
    assert [header.sectionSize(c) for c in (0, 2, 4, 5)] == [64, 240, 150, 150]
    assert header.sectionSize(1) > 0 and header.sectionSize(3) > 0

    # Enter in the filter field applies it, and imports nothing.
    tab_to(dialog.filter_text, qtbot, back=True)
    from PySide6.QtTest import QTest
    QTest.keyClicks(dialog.filter_text, "read")
    assert proxy.rowCount() == 10 and not dialog.pending_line.isHidden()
    key(dialog.filter_text, Qt.Key.Key_Return)
    assert proxy.rowCount() == 1 and dialog._step == "review"
    assert dialog.showing.text() == "Showing 1 of 10 rows."
    assert import_home.fake.writes() == []

    # A queued automatic tracker job waits while the request is open.
    svc = app_window.trackers
    finished = []
    app_window.events.subscribe(ts.EVENT_FINISHED, finished.append)
    assert svc.request_drain("timer") is True
    qtbot.wait(300)
    assert any(job[0] == ts.DRAIN_ALL for job in svc._jobs) and finished == []

    # The smallest window: the panel fits, every label is whole, Tab
    # follows the screen, and every control has a name.
    panel = QRect(dialog.panel.mapToGlobal(QPoint(0, 0)), dialog.panel.size())
    window = QRect(app_window.mapToGlobal(QPoint(0, 0)), app_window.size())
    assert window.contains(panel), (panel, window)
    labels_whole(dialog, qtbot)
    # The filter bar at 900 × 600: the field is wide enough for its
    # placeholder, no list is squeezed, nothing overlaps, and the table
    # keeps at least three rows.
    field, combos = dialog.filter_text, (dialog.show_box, dialog.status_box, dialog.sort_box)
    body = dialog._body_w
    m = dialog.body_layout.contentsMargins()
    inner = body.rect().adjusted(m.left(), m.top(), -m.right(), -m.bottom())
    rows_shown = dialog.table.viewport().height() / dialog.table.rowHeight(0)
    print(f"\nfilter field {field.width()} px; lists "
          f"{[box.width() for box in combos]} px; table {rows_shown:.1f} rows")
    assert field.width() >= 240
    assert field.fontMetrics().horizontalAdvance(field.placeholderText()) + 24 <= \
        field.width()
    assert all(box.width() >= box.sizeHint().width() for box in combos), [
        (box.width(), box.sizeHint().width()) for box in combos]
    placed = [QRect(w.mapTo(body, QPoint(0, 0)), w.size())
              for w in (field, *combos, dialog.apply_btn, dialog.clear_btn)]
    assert all(inner.contains(r) for r in placed), (inner, placed)
    assert not any(a.intersects(b) for n, a in enumerate(placed) for b in placed[n + 1:])
    assert rows_shown >= 3

    def tab_stop(w):
        return (dialog.isAncestorOf(w) and w.isVisible()
                and w.focusPolicy().value & Qt.FocusPolicy.TabFocus.value)
    order, w = [], dialog._close_btn
    for _ in range(400):
        if tab_stop(w) and w not in order:
            order.append(w)
        w = w.nextInFocusChain()
        if w is dialog._close_btn:
            break
    assert order == [dialog._close_btn, dialog.filter_text, dialog.show_box,
                     dialog.status_box, dialog.sort_box, dialog.apply_btn, dialog.clear_btn,
                     dialog.table, dialog.edit_btn, dialog.choose_btn,
                     dialog.select_shown_btn, dialog.unselect_shown_btn,
                     dialog.unselect_all_btn, dialog.review_again_btn,
                     dialog.continue_btn, dialog.cancel_btn]
    assert all(named(w) for w in order)

    # Edit row of the row on two lists: the tracker lines come first and
    # are visible without scrolling; the titles follow. Nothing is edited.
    click(dialog.clear_btn)
    assert dialog.table.select_key(BOTH)
    key(dialog.table, Qt.Key.Key_Return)
    assert dialog._step == "edit"
    facts = dialog.edit_facts
    lines = [facts.item(i).text() for i in range(facts.count())]
    assert lines[0].startswith("AniList: ") and lines[1].startswith("MyAnimeList: ")
    assert lines[2].startswith("Title on the list: ") and len(lines) > 8
    for row in (0, 1):
        assert facts.viewport().rect().contains(facts.visualItemRect(facts.item(row)))
    assert facts.verticalScrollBar().value() == 0
    page_view = dialog._edit_page.viewport()
    assert dialog._edit_page.verticalScrollBar().value() == 0
    assert page_view.rect().contains(QRect(facts.mapTo(page_view, QPoint(0, 0)),
                                           facts.size()))
    labels_whole(dialog, qtbot)
    click(dialog.back_list_btn)
    assert dialog._step == "review"

    key(focused(), Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    qtbot.waitUntil(lambda: bool(finished), timeout=10000)  # the held drain ran
    qtbot.waitUntil(lambda: not svc.busy, timeout=10000)
    assert svc._active is None
    assert files(import_home) == before
    assert import_home.fake.writes() == []
    check_threads(import_home)


# ── 2,000 rows: structure counters and the timing report ────────────────

TARGETS = {  # step: (target, ceiling) in seconds
    "a": (1.5, 20), "b": (0.5, 10), "c": (0.15, 5), "d": (1.5, 20),
    "e": (1.5, 20), "f": (3.0, 30), "g": (1.5, 20), "h": (0.5, 10),
}
STEPS = {
    "a": "read to first paint", "b": "scroll to the end", "c": "one box toggle",
    "d": "Apply with a text filter", "e": "a header sort", "f": "Select shown",
    "g": "a rename under a filter", "h": "Continue…",
}


@pytest.mark.parametrize("import_home", ["big"], indirect=True)
def test_2000_rows_in_the_window(import_home, app_window, qtbot, monkeypatch, capsys):
    from collections import Counter

    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QHeaderView, QWidget

    from memanga.gui import tracker_import as ti
    from memanga.gui.components import tracker_import_model as tm
    from memanga.trackers import importer

    counts, asked = Counter(), Counter()
    real_problem, real_view = importer.Plan.problem, ti.ImportSession.view
    real_filter = tm.ImportFilterProxy.set_filter

    inside = {"problem": 0.0}  # seconds spent in the rule check, for the split

    def problem(self):
        counts["problem"] += 1
        start = time.monotonic()
        try:
            return real_problem(self)
        finally:
            inside["problem"] += time.monotonic() - start

    def view(self, row_key):
        asked[row_key] += 1
        return real_view(self, row_key)

    def set_filter(self, *args, **kwargs):
        counts["filter"] += 1
        return real_filter(self, *args, **kwargs)
    monkeypatch.setattr(importer.Plan, "problem", problem)
    monkeypatch.setattr(ti.ImportSession, "view", view)
    monkeypatch.setattr(tm.ImportFilterProxy, "set_filter", set_filter)
    current = {"lists": import_home.big}
    monkeypatch.setattr(importer, "fetch_lists", lambda *a, **k: current["lists"])

    times = {}

    def timed(step, action):
        start = time.monotonic()
        action()
        QApplication.processEvents()
        times[step] = time.monotonic() - start

    import gc

    import shiboken6

    def headers_intact():
        # A collection on the Qt thread, as the automatic collector runs:
        # the table's header wrappers are its own and stay valid.
        gc.collect()
        table = dialog.table
        assert shiboken6.isValid(table.hheader) and shiboken6.isValid(table.vheader)
        assert table.horizontalHeader() is table.hheader
        assert table.verticalHeader() is table.vheader

    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    qtbot.waitUntil(lambda: QApplication.activeWindow() is dialog, timeout=5000)
    headers_intact()  # the table is built, no model yet

    def read():
        click(dialog.read_lists_btn)
        qtbot.waitUntil(lambda: dialog._step == "review", timeout=60000)
    timed("a", read)
    headers_intact()  # the 2,000-row model is attached
    table, proxy = dialog.table, dialog.proxy
    model = dialog._model
    resets = []
    model.modelReset.connect(lambda: resets.append(1))
    assert proxy.rowCount() == 2000

    # 1. No widget per row.
    children = len(table.findChildren(QWidget))
    for row in (0, 1, 2, 999, 1999):
        for column in range(6):
            index = proxy.index(row, column)
            assert table.indexWidget(index) is None
            assert not table.isPersistentEditorOpen(index)
    # 2. Fixed, equal row heights; nothing sized to its contents.
    vertical, header = table.vheader, table.hheader
    assert vertical.sectionResizeMode(0) == QHeaderView.ResizeMode.Fixed
    assert table.rowHeight(0) == table.rowHeight(1999)
    assert all(header.sectionResizeMode(c) != QHeaderView.ResizeMode.ResizeToContents
               for c in range(6))
    assert [header.sectionResizeMode(c) for c in (1, 3)] == [
        QHeaderView.ResizeMode.Stretch] * 2
    assert [header.sectionSize(c) for c in (0, 2, 4, 5)] == [64, 240, 150, 150]
    # 3. Opening and painting ask for a screen of rows, not the list.
    assert len(asked) < 300, len(asked)

    ctrl = Qt.KeyboardModifier.ControlModifier

    def moved(which, step=None, modifier=None):
        # In a table, Ctrl+Home and Ctrl+End go to the first and last row.
        seen = set(asked)
        if step is None:
            key(table, which, modifier)
            QApplication.processEvents()
        else:
            timed(step, lambda: key(table, which, modifier))
        assert len(set(asked) - seen) < 300
    moved(Qt.Key.Key_End, "b", ctrl)
    assert table.currentIndex().row() == 1999
    moved(Qt.Key.Key_Home, None, ctrl)
    for _ in range(10):
        moved(Qt.Key.Key_PageDown)
    moved(Qt.Key.Key_Home, None, ctrl)
    # 4. One box toggle (row 2 has an Import box: rows 0 and 1 are in the
    # library and skipped).
    key(table, Qt.Key.Key_Down)
    key(table, Qt.Key.Key_Down)
    QApplication.processEvents()
    toggled = table.current_key()
    was = plan_row(dialog, toggled).select
    problems, views, scroll = counts["problem"], sum(asked.values()), \
        table.verticalScrollBar().value()
    checked_before = inside["problem"]
    timed("c", lambda: key(table, Qt.Key.Key_Space))
    toggle_check = inside["problem"] - checked_before
    assert plan_row(dialog, toggled).select is (not was)
    assert counts["problem"] == problems + 1
    assert sum(asked.values()) == views + 1
    assert resets == [] and table.verticalScrollBar().value() == scroll
    # 5. Select shown over all rows: one rule check, one reset.
    problems = counts["problem"]
    timed("f", lambda: click(dialog.select_shown_btn))
    assert counts["problem"] == problems + 1 and len(resets) == 1
    # 6. Typing applies nothing; Apply (Enter) filters once.
    filters = counts["filter"]
    QTest.keyClicks(dialog.filter_text, "series 001")
    assert counts["filter"] == filters
    timed("d", lambda: key(dialog.filter_text, Qt.Key.Key_Return))
    assert counts["filter"] == filters + 1
    assert 0 < proxy.rowCount() < 2000
    # A header sort, a rename under the filter, then 8. the toggled proxy
    # row changes the right key.
    x = header.sectionViewportPosition(1) + header.sectionSize(1) // 2
    timed("e", lambda: click(header.viewport(), QPoint(x, header.height() // 2)))
    assert proxy.sortColumn() == 1
    key(table, Qt.Key.Key_Home, ctrl)
    key(table, Qt.Key.Key_Down)
    renamed = table.current_key()
    key(table, Qt.Key.Key_Return)
    assert dialog._step == "edit" and dialog._key == renamed
    dialog.edit_title.clear()
    QTest.keyClicks(dialog.edit_title, "Series 0010 renamed")
    timed("g", lambda: key(dialog.edit_title, Qt.Key.Key_Return))
    assert plan_row(dialog, renamed).title == "Series 0010 renamed"
    click(dialog.back_list_btn)
    assert dialog._step == "review" and table.current_key() == renamed
    key(table, Qt.Key.Key_Home, ctrl)
    key(table, Qt.Key.Key_Down)
    key(table, Qt.Key.Key_Down)
    target = table.current_key()
    assert target == proxy.source_key(proxy.index(2, 0))
    before = plan_row(dialog, target).select
    key(table, Qt.Key.Key_Space)
    assert plan_row(dialog, target).select is (not before)
    # 7. Continue…: one rule check.
    problems = counts["problem"]
    timed("h", lambda: click(dialog.continue_btn))
    assert counts["problem"] == problems + 1 and dialog._step == "confirm"
    click(dialog.back_btn)

    # The same view with a 20-row list has as many child widgets.
    current["lists"] = import_home.small
    click(dialog.review_again_btn)
    assert dialog._step == "discard"
    click(dialog.read_again_btn)
    qtbot.waitUntil(lambda: dialog._step == "review", timeout=20000)
    headers_intact()  # after Read again, with a new model
    assert dialog.proxy.rowCount() == 20
    assert len(table.findChildren(QWidget)) == children
    assert [header.sectionSize(c) for c in (0, 2, 4, 5)] == [64, 240, 150, 150]
    key(table, Qt.Key.Key_End, ctrl)  # the keys still move by rows
    assert table.currentIndex().row() == 19

    with capsys.disabled():
        print("\nP1 timings at 2,000 rows (target reported, ceiling asserted):")
        for step in sorted(TARGETS):
            target, ceiling = TARGETS[step]
            verdict = "met" if times[step] <= target else "missed"
            print(f"  ({step}) {STEPS[step]}: {times[step]:.3f} s, target {target} s "
                  f"{verdict}, ceiling {ceiling} s")
            if step == "c":  # where the toggle's time goes; printed, not asserted
                print(f"  (c) split: rule check {toggle_check:.3f} s, everything else "
                      f"{times['c'] - toggle_check:.3f} s")
    for step, (_target, ceiling) in TARGETS.items():
        assert times[step] < ceiling, (step, times[step])
    dialog.reject()
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)


# ── The table: keys, clicks, the filter, the sort and the bulk buttons ──

def test_the_table_toggles_once_and_filters_only_on_apply(import_home, app_window, qtbot):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    to_review(dialog, qtbot)
    qtbot.waitUntil(lambda: focused() is dialog.table, timeout=5000)
    table, proxy = dialog.table, dialog.proxy
    assert table.current_key() == READ_ALONG

    # Space on Title toggles Import, once.
    key(table, Qt.Key.Key_Space)
    assert plan_row(dialog, READ_ALONG).select is False
    key(table, Qt.Key.Key_Space)
    assert plan_row(dialog, READ_ALONG).select is True
    # A blocked box: ticking it reaches the engine, which refuses it.
    before = fields(dialog, READ_ALONG)
    assert dialog._model.data(dialog._model.index(0, 5)) == "No source yet"
    for _ in range(5):
        key(table, Qt.Key.Key_Right)
    assert table.currentIndex().column() == 5
    key(table, Qt.Key.Key_Space)
    assert fields(dialog, READ_ALONG) == before
    assert check_state(dialog, READ_ALONG, 5) == Qt.CheckState.Unchecked
    assert dialog.message.text() == tx.AUTO_ISSUES["auto_no_source"]
    click(table.viewport(), indicator(dialog, READ_ALONG, 5))  # and by a click
    assert fields(dialog, READ_ALONG) == before
    assert dialog.message.text() == tx.AUTO_ISSUES["auto_no_source"]
    # With a source the same box toggles once by Space and once by a click.
    assert dialog._session.set_source(READ_ALONG, "https://mangadex.org/title/abc/x").ok
    dialog._model.refresh([READ_ALONG])
    key(table, Qt.Key.Key_Space)
    assert plan_row(dialog, READ_ALONG).auto_download is True
    click(table.viewport(), indicator(dialog, READ_ALONG, 5))
    assert plan_row(dialog, READ_ALONG).auto_download is False
    click(table.viewport(), indicator(dialog, FRESH, 0))
    assert plan_row(dialog, FRESH).select is False
    click(table.viewport(), indicator(dialog, FRESH, 0))
    assert plan_row(dialog, FRESH).select is True
    # Tab leaves the table.
    key(table, Qt.Key.Key_Tab)
    assert focused() is not table and dialog.isAncestorOf(focused())

    # Typing changes no shown row until Apply.
    tab_to(dialog.filter_text, qtbot, back=True)
    QTest.keyClicks(dialog.filter_text, "zzz")
    assert proxy.rowCount() == 10
    assert dialog.pending_line.text() == tx.FILTER_PENDING
    dialog.filter_text.clear()
    dialog.show_box.setCurrentIndex(dialog.show_box.findData("selected"))
    click(dialog.apply_btn)
    shown = proxy.shown_keys()
    assert shown and all(plan_row(dialog, k).select for k in shown)
    assert dialog.hidden_line.text() == tx.hidden_text(proxy.hidden())
    assert dialog.pending_line.isHidden()
    gone_row = proxy_row(dialog, GONE)
    click(table.viewport(), indicator(dialog, GONE, 0))  # untick a shown row
    assert plan_row(dialog, GONE).select is False
    assert proxy.shown_keys() == shown and proxy_row(dialog, GONE) == gone_row
    assert dialog.hidden_line.text() == tx.hidden_text(proxy.hidden())
    click(table.viewport(), indicator(dialog, GONE, 0))
    assert plan_row(dialog, GONE).select is True

    # A header click sorts, a third click goes back to plan order, and
    # the Sort list follows.
    dialog.show_box.setCurrentIndex(0)
    click(dialog.apply_btn)
    plan_order = proxy.shown_keys()
    header = table.hheader
    at = QPoint(header.sectionViewportPosition(1) + header.sectionSize(1) // 2,
                header.height() // 2)
    click(header.viewport(), at)
    assert dialog.sort_box.currentText() == "Title A–Z"
    titles = [proxy.data(proxy.index(r, 1), Qt.ItemDataRole.DisplayRole).casefold()
              for r in range(proxy.rowCount())]
    assert titles == sorted(titles)
    click(header.viewport(), at)
    assert dialog.sort_box.currentText() == "Title Z–A"
    click(header.viewport(), at)
    assert dialog.sort_box.currentText() == "List order"
    assert proxy.shown_keys() == plan_order

    # After a sort and a filter, a toggled row is the right key.
    dialog.sort_box.setCurrentIndex(2)  # Title Z–A
    dialog.status_box.setCurrentIndex(dialog.status_box.findData("reading"))
    click(dialog.apply_btn)
    target = proxy.source_key(proxy.index(1, 0))
    before = {k: fields(dialog, k) for k in dialog._session.keys()}
    click(table.viewport(), indicator(dialog, target, 0))
    after = {k: fields(dialog, k) for k in dialog._session.keys()}
    assert {k for k in after if after[k] != before[k]} == {target}

    # The bulk buttons change exactly the stated rows and nothing else.
    click(dialog.clear_btn)
    before = {k: fields(dialog, k) for k in dialog._session.keys()}
    with_box = [k for k in proxy.shown_keys()
                if plan_row(dialog, k).match not in ("linked", "skipped")]
    click(dialog.unselect_all_btn)
    unselected = [k for k in with_box if before[k][0]]
    assert dialog.message.text().startswith(f"Unselected {len(unselected)}.")
    assert not any(plan_row(dialog, k).select for k in with_box)
    click(dialog.select_shown_btn)
    text = dialog.message.text()
    assert text.startswith("Selected ") and "could not be selected" in text
    for k in dialog._session.keys():
        now = fields(dialog, k)
        assert now[1:4] == before[k][1:4], k  # title, link, follow unchanged
        assert now[4] == before[k][4] and now[5] is False
    dialog.filter_text.setText("Novel")
    click(dialog.apply_btn)
    click(dialog.unselect_shown_btn)
    assert dialog.message.text() == "Unselected 2."
    assert not plan_row(dialog, NOVEL_A).select and not plan_row(dialog, NOVEL_B).select
    assert plan_row(dialog, FRESH).select
    assert QApplication.activeWindow() is dialog
    dialog.reject()
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    check_threads(import_home)


# ── Edit row: rename, link, follow, and refusals that name a row ────────

def test_edit_row_renames_links_and_follows(import_home, app_window, qtbot):
    from PySide6.QtCore import QModelIndex, QPersistentModelIndex, Qt
    from PySide6.QtTest import QTest

    # Two new rows with one title: both "title in use".
    put(import_home, ANILIST, 30040, "CURRENT", 2, title="Same Name")
    put(import_home, ANILIST, 30041, "CURRENT", 2, title="same name")
    first, second = "anilist:30040", "anilist:30041"
    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    to_review(dialog, qtbot)
    table, model = dialog.table, dialog._model
    assert plan_row(dialog, first).match == "title_in_use"
    resets = []
    model.modelReset.connect(lambda: resets.append(1))

    def edit(row_key):
        assert dialog.table.select_key(row_key)
        key(table, Qt.Key.Key_Return)
        assert dialog._step == "edit" and dialog._key == row_key

    # A title-in-use row renamed (Enter in the field) becomes selectable;
    # its neighbour is repainted, with no reset, selection and scroll kept.
    edit(first)
    assert dialog.edit_import_box.isChecked() is False
    neighbour = dialog.proxy.data(cell(dialog, second, 3))
    assert neighbour == tx.TITLE_IN_USE_TEXT
    scroll = table.verticalScrollBar().value()
    dialog.edit_title.clear()
    QTest.keyClicks(dialog.edit_title, "Same Name, Again")
    key(dialog.edit_title, Qt.Key.Key_Return)
    assert plan_row(dialog, first).title == "Same Name, Again"
    box = dialog.edit_import_box
    # Recorded, not asserted: does the box take a press in its middle?
    print(f"\nhitButton at the centre of 'Import this row': "
          f"{box.hitButton(box.rect().center())}")
    click(box, box_point(dialog, box, "indicator"))
    assert plan_row(dialog, first).select is True
    assert box.isChecked() is True
    assert focused() is box  # the click gave it the focus
    key(box, Qt.Key.Key_Space)
    assert plan_row(dialog, first).select is False and box.isChecked() is False
    key(box, Qt.Key.Key_Space)
    assert plan_row(dialog, first).select is True and box.isChecked() is True
    assert dialog.proxy.data(cell(dialog, second, 3)) == "New series · Reading"
    assert resets == [] and table.verticalScrollBar().value() == scroll
    click(dialog.back_list_btn)
    assert dialog._step == "review" and table.current_key() == first

    # Renaming onto a library title is refused with its sentence.
    edit(FRESH)
    before = fields(dialog, FRESH)
    dialog.edit_title.clear()
    QTest.keyClicks(dialog.edit_title, "Match Me")
    key(dialog.edit_title, Qt.Key.Key_Return)
    assert fields(dialog, FRESH) == before
    assert dialog.edit_message.text() == "That title is already in the library."
    click(dialog.back_list_btn)

    # A needs-choice row linked through Apply choice; the note is shown.
    edit(TWICE)
    items = [dialog.edit_links.item(i).text() for i in range(dialog.edit_links.count())]
    assert items[0] == "Add as a new series" and "Link to ‘twice-a’" in items
    assert dialog.link_note.text() == tx.LINK_NOTE
    assert not dialog.edit_links.isHidden() and not dialog.apply_link_btn.isHidden()
    assert not dialog.link_note.isHidden()
    dialog.edit_links.setCurrentRow(items.index("Link to ‘twice-a’"))
    assert plan_row(dialog, TWICE).link_to is None  # selecting changes nothing
    click(dialog.apply_link_btn)
    assert plan_row(dialog, TWICE).link_to == "twice-a"
    assert dialog.proxy.data(cell(dialog, TWICE, 4)) == "Not changed"
    assert not dialog.edit_links.isHidden()  # not a linked row: the list stays
    assert dialog.edit_links.currentItem().text() == "Link to ‘twice-a’"
    click(dialog.back_list_btn)

    # A suggested row has no "Add as a new series" item.
    edit(SUGGESTED)
    items = [dialog.edit_links.item(i).text() for i in range(dialog.edit_links.count())]
    assert items == ["Link to ‘Match Me’"]
    click(dialog.back_list_btn)

    # A conflict row re-followed to the dropped list loses auto-download.
    assert dialog._session.set_source(BOTH, "https://mangadex.org/title/abc/both").ok
    model.refresh([BOTH])
    edit(BOTH)
    click(dialog.edit_auto_box, box_point(dialog, dialog.edit_auto_box, "label"))
    assert plan_row(dialog, BOTH).auto_download is True
    assert dialog.edit_auto_box.isChecked() is True
    choices = [dialog.edit_follow.itemText(i) for i in range(dialog.edit_follow.count())]
    assert choices == ["Follow AniList (Reading, updated later)",
                       "Follow MyAnimeList (Dropped)"]
    dialog.edit_follow.setCurrentIndex(1)
    assert plan_row(dialog, BOTH).follow == ANILIST  # selecting changes nothing
    click(dialog.follow_btn)
    assert plan_row(dialog, BOTH).follow == MAL
    assert plan_row(dialog, BOTH).auto_download is False
    assert dialog.edit_message.text() == tx.AUTO_OFF_TEXT
    assert dialog.edit_auto_box.isHidden() and dialog.edit_dropped.text() == \
        tx.dropped_text(model.view(model.row_of(BOTH)))
    click(dialog.back_list_btn)

    # A refusal that names a hidden row clears the filter and selects it.
    assert dialog._session.set_title(NOVEL_B, "Novel One").ok
    assert dialog._session.set_selected(NOVEL_B, True).ok
    model.refresh_all()
    dialog.show_box.setCurrentIndex(dialog.show_box.findData("not_selected"))
    click(dialog.apply_btn)
    assert NOVEL_B not in dialog.proxy.shown_keys()
    click(table.viewport(), indicator(dialog, NOVEL_A, 0))
    assert plan_row(dialog, NOVEL_A).select is False
    assert dialog.message.text() == (
        "Two new series would get the same title or download folder. " + tx.MOVED_TEXT)
    assert dialog.proxy.rowCount() == 12 and table.current_key() == NOVEL_B
    assert dialog.show_box.currentData() == "all"

    held = [v for v in vars(dialog).values()
            if isinstance(v, (QModelIndex, QPersistentModelIndex))]
    assert held == []
    dialog.reject()
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    check_threads(import_home)


# ── A whole import: chooser, Confirm, Import by keyboard, Result ────────

def choose_through_the_chooser(dialog, qtbot, line=0):
    """From Edit row: Choose source…, one Search, the user's own pick, Use."""
    click(dialog.edit_choose_btn)
    qtbot.waitUntil(lambda: dialog._chooser is not None and dialog._chooser.isVisible(),
                    timeout=5000)
    chooser = dialog._chooser
    click(chooser.search_btn)
    qtbot.waitUntil(lambda: chooser._seq is None and chooser.results.count() > line,
                    timeout=10000)
    assert chooser.results.selectedItems() == [] and not chooser.use_btn.isEnabled()
    item = chooser.results.item(line)
    rect = chooser.results.visualItemRect(item)
    click(chooser.results.viewport(), rect.center())
    assert chooser.use_btn.isEnabled()
    click(chooser.use_btn)
    qtbot.waitUntil(lambda: dialog._chooser is None, timeout=5000)
    return chooser


def test_a_whole_import_writes_what_was_chosen_and_nothing_else(
        import_home, app_window, qtbot, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from memanga.state import State

    worker = app_window.worker
    spied = []
    for name in ("check_updates", "download_chapter", "count_chapters", "fetch_cover"):
        monkeypatch.setattr(worker, name, lambda *a, _n=name, **k: spied.append(_n))
    covers, updates = [], []
    app_window.events.subscribe("cover_fetch_request", covers.append)
    app_window.events.subscribe("library_updated", updates.append)
    svc = app_window.trackers
    queued = []
    real_enqueue = svc._enqueue

    def enqueue(kind, *args, **kwargs):
        queued.append(kind)
        return real_enqueue(kind, *args, **kwargs)
    monkeypatch.setattr(svc, "_enqueue", enqueue)

    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    to_review(dialog, qtbot)
    assert dialog._session.changes() == dict.fromkeys(dialog._session.changes(), 0)
    assert dialog.table.select_key(READ_ALONG)
    key(dialog.table, Qt.Key.Key_Return)
    choose_through_the_chooser(dialog, qtbot)
    assert plan_row(dialog, READ_ALONG).source_url == "https://mangapill.com/manga/4040/read-along"
    assert dialog.edit_source.text().endswith("read-along")
    # Keyboard only, from where the chooser's return left the focus.
    tab_to(dialog.edit_auto_box, qtbot)
    key(dialog.edit_auto_box, Qt.Key.Key_Space)
    assert plan_row(dialog, READ_ALONG).auto_download is True
    assert dialog.edit_auto_box.isChecked() is True
    assert dialog.edit_auto_reason.text() == tx.auto_on_text(40, "mangapill.com")
    click(dialog.back_list_btn)
    assert dialog.proxy.data(cell(dialog, READ_ALONG, 4)) == MANGAPILL
    click(dialog.continue_btn)
    assert dialog._step == "confirm"
    assert dialog.confirm_changes.text() == (
        "Your choices: source chosen for 1 · auto-download on for 1.")
    lines = [dialog.confirm_auto_list.item(i).text()
             for i in range(dialog.confirm_auto_list.count())]
    assert lines == ["Read Along: chapters after 40 from mangapill.com"]
    assert dialog.confirm_auto_heading.text() == "Auto-download (1):"
    assert dialog.confirm_risk.text() == tx.AUTO_RISK_TEXT
    assert dialog.confirm_sent.text() == tx.CONFIRM_NOTHING_SENT
    assert not dialog.import_btn.isDefault() and focused() is dialog.back_btn
    calls = len(import_home.fake.calls)
    tab_to(dialog.import_btn, qtbot)
    key(dialog.import_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: dialog._step == "result", timeout=10000)
    assert len(import_home.fake.calls) == calls  # Import made no request
    assert dialog.result_summary.text() == (
        "Added 5 · linked 1 · auto-download on for 1 · 1 already in the library "
        "refreshed.")
    auto_lines = [dialog.result_auto.item(i).text() for i in range(dialog.result_auto.count())]
    assert auto_lines == ["Read Along: auto-download on, chapters after 40"]
    assert dialog.result_auto_note.text() == tx.AUTO_RESULT_NOTE
    added = [dialog.result_added.item(i).text() for i in range(dialog.result_added.count())]
    assert "Read Along · Reading · read to 40" in added and "Gone · Plan to read · read to 10" \
        in added
    assert dialog.result_no_source.text() == tx.NO_SOURCE_NOTE
    assert dialog.result_sent.text() == tx.RESULT_NOTHING_SENT
    assert dialog.close_done_btn.isDefault()

    config = app_window.config
    entries = {e["title"]: e for e in config.get("manga")}
    opted = entries["Read Along"]
    assert (opted["mode"], opted["status"]) == ("auto", "reading")
    assert opted["sources"] == [{"url": "https://mangapill.com/manga/4040/read-along",
                                 "source": MANGAPILL}]
    on_disk = State(config_dir=import_home.root)
    assert on_disk.get_last_chapter("Read Along") == "40"
    assert on_disk.library.get_read_elsewhere_upto("Read Along") == 40
    assert on_disk.get_downloaded_chapters("Read Along") == []
    for title in ("Fresh Start", "Gone", "Elsewhere Too"):
        assert (entries[title]["sources"], entries[title]["mode"]) == ([], "manual")
        assert on_disk.get_last_chapter(title) is None
    assert entries["Gone"]["status"] == "plan"
    assert import_home.fake.writes() == []
    assert all(c.method in ("GET", "POST") for c in import_home.fake.calls)
    assert '"pending"' not in (import_home.root / "state.json").read_text(encoding="utf-8")
    qtbot.wait(200)
    assert spied == [] and covers == []
    assert not any(kind in (ts.FINISH, ts.DRAIN_ALL) for kind in queued)
    assert ts.IMPORT_FETCH in queued and ts.IMPORT_APPLY in queued
    assert [u for u in updates if u.get("action") == "tracker_import"] == [
        {"action": "tracker_import"}]
    assert QApplication.activeWindow() is dialog
    key(dialog.close_done_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    qtbot.waitUntil(lambda: page._tracker_facts is not None, timeout=10000)

    # A second read in the same window. The series added from both lists
    # is now linked on both, so it has two rows: the counts the app calls
    # "already in the library" are library series, not rows. Nothing is
    # selected to add or link (the two novels and the needs-choice row are
    # unselected by default), so no Unselect all is needed first.
    before_second = files(import_home)
    page, dialog = open_dialog(app_window, qtbot)
    qtbot.waitUntil(lambda: QApplication.activeWindow() is dialog, timeout=5000)
    to_review(dialog, qtbot)
    linked = [row for row in dialog._session._plan.rows if row.match == "linked"]
    series_count = len({row.candidates[0] for row in linked})
    assert len(linked) > series_count  # "Both" counts twice as rows
    assert dialog._session.refreshed_series() == series_count
    total = dialog._model.rowCount()
    assert dialog.showing.text() == f"Showing {total} of {total} rows."
    assert dialog.totals_line.text().endswith(f" · {series_count} already in the library.")
    # A row already in the library: its cells say nothing changes there,
    # and Edit row offers no choice for it.
    assert plan_row(dialog, KEPT).match == "linked"
    assert dialog.proxy.data(cell(dialog, KEPT, 4)) == "Not changed"
    assert dialog.proxy.data(cell(dialog, KEPT, 5)) == "Not changed"
    assert dialog.table.select_key(KEPT)
    key(dialog.table, Qt.Key.Key_Return)
    assert dialog._step == "edit"
    assert dialog.edit_links.isHidden() and dialog.apply_link_btn.isHidden()
    assert dialog.link_note.text() == tx.LINKED_NOTE and not dialog.link_note.isHidden()
    for hidden in (dialog.edit_import_box, dialog.edit_title, dialog.set_title_btn,
                   dialog.edit_source, dialog.edit_choose_btn, dialog.remove_source_btn,
                   dialog.edit_auto_box):
        assert hidden.isHidden(), hidden.accessibleName()
    assert focused() is dialog.back_list_btn
    labels_whole(dialog, qtbot)
    click(dialog.back_list_btn)
    assert dialog._step == "review"
    assert dialog._session.edited is False
    assert dialog._session.changes() == dict.fromkeys(dialog._session.changes(), 0)
    calls = len(import_home.fake.calls)
    click(dialog.continue_btn)
    assert dialog._step == "confirm"
    assert dialog.confirm_refresh.text() == tx.refresh_only_text(series_count)
    assert dialog.confirm_changes.isHidden()
    tab_to(dialog.import_btn, qtbot)
    key(dialog.import_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: dialog._step == "result", timeout=10000)
    assert len(import_home.fake.calls) == calls  # Import made no request
    assert dialog.result_summary.text().endswith(
        f" · {series_count} already in the library refreshed.")
    assert dialog.result_auto.isHidden() and dialog.result_auto_note.isHidden()
    assert import_home.fake.writes() == []
    assert files(import_home)["config.yaml"] == before_second["config.yaml"]
    key(dialog.close_done_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    check_threads(import_home)


# ── Endings: cancel, failures, refusals, closing during Import ──────────

def test_every_ending_leaves_the_files_and_the_service_as_they_should_be(
        import_home, app_window, qtbot, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from memanga.state import State

    show_window(app_window, qtbot)
    svc = app_window.trackers
    before = files(import_home)

    def closed(page):
        qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
        qtbot.waitUntil(lambda: svc._active is None and not svc.busy, timeout=10000)

    # Cancel during a blocked read: the next tracker is never read.
    fake = import_home.fake
    fake.gate.clear()
    fake.started.clear()
    page, dialog = open_dialog(app_window, qtbot)
    click(dialog.read_lists_btn)
    assert fake.started.wait(5)
    rid = dialog._rid
    click(dialog.cancel_btn)
    fake.gate.set()
    closed(page)
    qtbot.wait(300)
    assert {c.provider for c in fake.calls} == {ANILIST}
    assert rid not in page._tracker_receivers and svc.take(rid) == []
    assert files(import_home) == before

    # A read that fails: its sentence, Read again and Close.
    fake.script(ANILIST, "viewer", requests.ConnectionError("offline"))
    page, dialog = open_dialog(app_window, qtbot)
    click(dialog.read_lists_btn)
    qtbot.waitUntil(lambda: dialog._step == "failed", timeout=10000)
    assert dialog.status.text() == "AniList could not be reached. Nothing was changed."
    assert not dialog.read_again_btn.isHidden() and dialog.close_done_btn.isDefault()
    click(dialog.close_done_btn)
    closed(page)

    # Read again with edits asks first; the new read keeps no choice.
    page, dialog = open_dialog(app_window, qtbot)
    to_review(dialog, qtbot)
    first = dialog._session
    click(dialog.table.viewport(), indicator(dialog, FRESH, 0))
    assert plan_row(dialog, FRESH).select is False
    click(dialog.review_again_btn)
    assert dialog._step == "discard" and dialog.status.text() == tx.DISCARD_TEXT
    assert dialog.back_list_btn.isDefault()
    click(dialog.read_again_btn)
    qtbot.waitUntil(lambda: dialog._step == "review", timeout=10000)
    assert dialog._session is not first and plan_row(dialog, FRESH).select is True
    dialog.reject()
    closed(page)
    assert files(import_home) == before

    # The library changed after the read: refused; only a new read helps.
    page, dialog = open_dialog(app_window, qtbot)
    to_review(dialog, qtbot)
    manga = app_window.config.get("manga")
    app_window.config.set("manga", manga + [{"title": "Added Later", "sources": []}])
    click(dialog.continue_btn)
    assert dialog._step == "confirm"
    click(dialog.import_btn)
    qtbot.waitUntil(lambda: dialog._step == "refused", timeout=10000)
    assert dialog.status.text() == tx.refused_import_text("library")
    shown = {b for b in dialog._foot_buttons if not b.isHidden()}
    assert shown == {dialog.read_again_btn, dialog.close_done_btn}
    assert files(import_home) == before
    app_window.config.set("manga", manga)
    click(dialog.close_done_btn)
    closed(page)

    # A refusal an edit cures: back to the list with its row, then Import.
    page, dialog = open_dialog(app_window, qtbot)
    to_review(dialog, qtbot)
    click(dialog.continue_btn)
    assert dialog._step == "confirm"
    # Only a plan changed outside the session can hold this (as in the
    # engine-level cure test); Continue… would have caught it.
    dialog._session._plan.set_title(FRESH, "Read Along")
    click(dialog.import_btn)
    qtbot.waitUntil(lambda: dialog._step == "refused", timeout=10000)
    assert dialog.status.text() == (
        "Two new series would get the same title or download folder.")
    assert not dialog.back_list_btn.isHidden() and dialog.close_done_btn.isHidden()
    click(dialog.back_list_btn)
    assert dialog._step == "review" and dialog.table.current_key() == FRESH
    key(dialog.table, Qt.Key.Key_Return)
    dialog.edit_title.clear()
    QTest.keyClicks(dialog.edit_title, "Fresh Start, Again")
    key(dialog.edit_title, Qt.Key.Key_Return)
    click(dialog.back_list_btn)
    click(dialog.continue_btn)
    click(dialog.import_btn)
    qtbot.waitUntil(lambda: dialog._step == "result", timeout=10000)
    assert "Fresh Start, Again" in [e["title"] for e in app_window.config.get("manga")]
    click(dialog.close_done_btn)
    closed(page)

    # Esc, the close button and a click outside do nothing during Import.
    page, dialog = open_dialog(app_window, qtbot)
    to_review(dialog, qtbot)
    click(dialog.continue_btn)
    entered, release = threading.Event(), threading.Event()
    real = State.save

    def slow_save(self):
        entered.set()
        assert release.wait(10)
        real(self)
    monkeypatch.setattr(State, "save", slow_save)
    # In the app a flush that falls into an Import waits for the state lock
    # and goes on when the Import ends. Here the Import is held until this
    # test thread releases it, so a flush on this thread could never let it
    # end: the timer is stopped for this block only.
    app_window._flush_timer.stop()
    click(dialog.import_btn)
    assert entered.wait(5)
    qtbot.waitUntil(lambda: dialog._step == "importing", timeout=5000)
    key(dialog, Qt.Key.Key_Escape)
    click(dialog._close_btn)
    click(dialog, QPoint(4, 4))  # outside the panel
    qtbot.wait(100)
    assert dialog.isVisible() and dialog._step == "importing"
    assert not dialog._close_btn.isEnabled()
    release.set()
    qtbot.waitUntil(lambda: dialog._step == "result", timeout=10000)
    monkeypatch.setattr(State, "save", real)
    app_window._flush_timer.start(5000)
    click(dialog.close_done_btn)
    closed(page)
    check_threads(import_home)
