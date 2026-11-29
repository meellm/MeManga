"""The import table's model and filter over a 2,000-row session.

Qt objects only: no window, no view, no widget. The plan is the engine's,
built from list objects in memory (no request); the library is made here
by a helper. Titles and ids are invented.
"""

from __future__ import annotations

from collections import Counter

import pytest
from PySide6.QtCore import Qt

from memanga.gui import tracker_import as ti
from memanga.gui import tracker_import_texts as tx
from memanga.gui.components import tracker_import_model as tm
from memanga.trackers.model import ANILIST, MAL

from test_trackers_importer import NOW, SOURCE, Library, fetched, item
from test_trackers_importer import _guards  # noqa: F401  (autouse fixture)

ROWS = 2000
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked
ROLES = (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.CheckStateRole,
         Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole,
         tm.KEY_ROLE, tm.SORT_ROLE)


def big_library(root, n=ROWS):
    """A library and lists giving ``n`` rows of every kind: in the
    library, skipped, dropped, novels, needing a choice, suggested links,
    merged rows whose lists disagree, pairs of new rows sharing a title,
    and new reading rows (some at progress 0)."""
    manga, items = [], []
    for i in range(n):
        media_id = 100_000 + i
        kind = i % 50
        if kind == 0:
            manga.append({"title": f"Linked {i}", "sources": [],
                          "trackers": {"anilist": {"id": media_id}}})
            items.append(item(ANILIST, media_id, titles=(f"Linked {i}",)))
        elif kind == 1:
            items.append(item(ANILIST, media_id, "HIATUS", titles=(f"Odd {i}",)))
        elif kind == 2:
            items.append(item(ANILIST, media_id, "DROPPED", 10, titles=(f"Gone {i}",)))
        elif kind == 3:
            items.append(item(ANILIST, media_id, "CURRENT", 4, fmt="NOVEL",
                              titles=(f"Novel {i}",)))
        elif kind == 4:
            manga += [{"title": f"Pair {i}", "sources": []},
                      {"title": f"pair-{i}", "sources": []}]
            items.append(item(ANILIST, media_id, titles=(f"Pair {i}",)))
        elif kind == 5:
            manga.append({"title": f"Match {i}", "sources": []})
            items.append(item(ANILIST, media_id, "CURRENT", 7, titles=(f"Match {i}!",)))
        elif kind == 6:
            items.append(item(ANILIST, media_id, "CURRENT", 9, titles=(f"Both {i}",),
                              mal_id=media_id, updated_at=200))
            items.append(item(MAL, media_id, "dropped", 9, titles=(f"Both {i}",),
                              updated_at=100))
        elif i % 200 in (7, 8):
            items.append(item(ANILIST, media_id, "CURRENT", 3, titles=(f"Twin {i // 200}",)))
        else:
            items.append(item(ANILIST, media_id, "CURRENT", i % 30,
                              titles=(f"Series {i:04d}",)))
    lib = Library(root, manga)
    return lib, fetched(*items)


class Counting:
    """The session, counting the views asked of it."""

    def __init__(self, session):
        self.session = session
        self.asked = Counter()

    def keys(self):
        return self.session.keys()

    def view(self, key):
        self.asked[key] += 1
        return self.session.view(key)

    def __getattr__(self, name):
        return getattr(self.session, name)


@pytest.fixture
def table(qapp, tmp_path):
    lib, lists = big_library(tmp_path)
    session = ti.make_session(lib.config, lib.state, lists, NOW)
    counting = Counting(session)
    model = tm.ImportTableModel(counting)
    proxy = tm.ImportFilterProxy()
    proxy.setSourceModel(model)
    edited = []
    model.edited.connect(edited.append)
    return session, counting, model, proxy, edited


def all_views(session):
    return {key: session.view(key) for key in session.keys()}


def first(model, test):
    return next(row for row in range(model.rowCount()) if test(model.view(row)))


def check(model, row, column):
    return model.data(model.index(row, column), Qt.ItemDataRole.CheckStateRole)


def flags(model, row, column):
    return model.flags(model.index(row, column))


def test_2000_rows_answer_every_role_from_the_cached_views(table):
    session, counting, model, _proxy, _edited = table
    assert (model.rowCount(), model.columnCount()) == (ROWS, tm.COLUMNS)
    for row in range(ROWS):
        for column in range(tm.COLUMNS):
            index = model.index(row, column)
            for role in ROLES:
                model.data(index, role)
            model.flags(index)
    assert len(counting.asked) == ROWS and set(counting.asked.values()) == {1}
    matches = Counter(model.view(row).match for row in range(ROWS))
    assert set(matches) == {"new", "suggested", "linked", "needs_choice",
                            "title_in_use", "skipped"}
    assert sum(1 for r in range(ROWS) if model.view(r).dropped) == 40
    assert sum(1 for r in range(ROWS) if model.view(r).conflict) == 40
    assert sum(1 for r in range(ROWS) if model.view(r).novel) == 40
    for row in range(0, ROWS, 97):  # asking again asks the session nothing
        model.data(model.index(row, tm.COL_RESULT))
    assert set(counting.asked.values()) == {1}


def test_defaults_no_source_and_no_auto_download_on_any_row(table):
    _session, _counting, model, _proxy, _edited = table
    sides = set()
    for row in range(ROWS):
        v = model.view(row)
        # A row that ends at a series the library has (linked, or linked to
        # one) changes no source there: "Not changed". Every other row: "None".
        keeps = v.match == "linked" or v.link_to is not None
        sides.add(keeps)
        assert model.data(model.index(row, tm.COL_SOURCE)) == (
            "Not changed" if keeps else "None"), (v.key, v.match)
        assert check(model, row, tm.COL_AUTO) != CHECKED
        assert v.auto != ti.AUTO_ON
        if v.match == "linked":
            auto = model.index(row, tm.COL_AUTO)
            assert model.data(auto) == "Not changed"
            assert model.data(auto, Qt.ItemDataRole.CheckStateRole) is None
            assert not model.flags(auto) & Qt.ItemFlag.ItemIsUserCheckable
    assert sides == {True, False}  # the fixture holds rows of both kinds


def test_check_boxes_by_state(table):
    session, _counting, model, _proxy, edited = table
    by_state = {}
    for row in range(ROWS):
        v = model.view(row)
        by_state.setdefault((v.match in ("linked", "skipped"), v.auto), row)
    for (fixed, auto), row in by_state.items():
        has_import = flags(model, row, tm.COL_IMPORT) & Qt.ItemFlag.ItemIsUserCheckable
        assert bool(has_import) is not fixed
        assert (check(model, row, tm.COL_IMPORT) is None) is fixed
        auto_flags = flags(model, row, tm.COL_AUTO)
        if auto in (ti.AUTO_MANUAL_ONLY, ti.AUTO_ABSENT):
            assert check(model, row, tm.COL_AUTO) is None
            assert not auto_flags & Qt.ItemFlag.ItemIsUserCheckable
        elif auto == ti.AUTO_BLOCKED:
            # Checkable and enabled: the engine refuses it, with its reason.
            assert check(model, row, tm.COL_AUTO) == UNCHECKED
            assert auto_flags & Qt.ItemFlag.ItemIsUserCheckable
            assert auto_flags & Qt.ItemFlag.ItemIsEnabled
            view = model.view(row)
            assert model.data(model.index(row, tm.COL_AUTO)) == tx.auto_cell_text(view)
            assert tx.auto_cell_text(view) in ("Not imported", "No source yet",
                                               "No progress yet", "Not available")
            before = session.view(view.key)
            edited.clear()
            assert model.setData(model.index(row, tm.COL_AUTO), CHECKED,
                                 Qt.ItemDataRole.CheckStateRole) is False
            [refused] = edited
            assert (refused.ok, refused.code) == (False, view.auto_issue)
            assert session.view(view.key) == before
            assert check(model, row, tm.COL_AUTO) == UNCHECKED
            edited.clear()
    assert {auto for _fixed, auto in by_state} >= {
        ti.AUTO_MANUAL_ONLY, ti.AUTO_ABSENT, ti.AUTO_BLOCKED}

    dropped = first(model, lambda v: v.dropped)
    key = model.key(dropped)
    assert session.set_source(key, SOURCE).ok
    model.refresh([key])
    assert model.view(dropped).auto == ti.AUTO_MANUAL_ONLY
    before = session.view(key)
    assert model.setData(model.index(dropped, tm.COL_AUTO), CHECKED,
                         Qt.ItemDataRole.CheckStateRole) is False
    assert session.view(key) == before and edited == []

    reading = first(model, lambda v: v.auto == ti.AUTO_BLOCKED
                    and v.auto_issue == "auto_no_source" and v.progress >= 1)
    key = model.key(reading)
    assert session.set_source(key, SOURCE).ok
    model.refresh([key])
    assert model.view(reading).auto == ti.AUTO_OFF
    auto_flags = flags(model, reading, tm.COL_AUTO)
    assert auto_flags & Qt.ItemFlag.ItemIsEnabled and auto_flags & Qt.ItemFlag.ItemIsUserCheckable
    assert check(model, reading, tm.COL_AUTO) == UNCHECKED


def _tick(proxy, row, column, on):
    index = proxy.index(row, column)
    return proxy.setData(index, CHECKED if on else UNCHECKED,
                         Qt.ItemDataRole.CheckStateRole)


def test_a_row_is_its_key_under_sort_and_filter(table):
    session, _counting, model, proxy, edited = table
    for column, order in ((tm.COL_TITLE, Qt.SortOrder.DescendingOrder),
                          (tm.COL_RESULT, Qt.SortOrder.AscendingOrder)):
        proxy.sort(column, order)
        # Shown: selected rows that read as "reading"; each may be unticked.
        proxy.set_filter(show="selected", status="reading")
        assert proxy.rowCount() > 3
        index = proxy.index(3, tm.COL_IMPORT)
        key = proxy.source_key(index)
        assert proxy.data(index, tm.KEY_ROLE) == key
        was = proxy.data(index, Qt.ItemDataRole.CheckStateRole) == CHECKED
        before = all_views(session)
        edited.clear()
        assert _tick(proxy, 3, tm.COL_IMPORT, not was) is True
        after = all_views(session)
        assert {k for k in after if after[k] != before[k]} == {key}
        assert after[key].select is (not was)
        [result] = edited
        assert (result.ok, result.key, result.changed) == (True, key, (key,))
        assert proxy.source_key(proxy.index(3, tm.COL_IMPORT)) == key


def test_the_filter_is_frozen_until_it_is_set_again(table):
    session, _counting, model, proxy, _edited = table
    proxy.set_filter(show="selected")
    shown = proxy.shown_keys()
    assert shown and all(session.view(k).select for k in shown)
    hidden = proxy.hidden()
    assert hidden["rows"] == ROWS - len(shown) and hidden["selected"] == 0
    key = shown[0]
    assert _tick(proxy, 0, tm.COL_IMPORT, False) is True
    assert proxy.shown_keys() == shown  # still shown, now unticked
    assert proxy.data(proxy.index(0, tm.COL_IMPORT), Qt.ItemDataRole.CheckStateRole) \
        == UNCHECKED
    novel = model.key(first(model, lambda v: v.novel))
    assert session.set_selected(novel, True).ok
    model.refresh([novel])
    assert proxy.hidden()["selected"] == 1  # a hidden row was selected elsewhere
    assert proxy.hidden()["needs_choice"] == sum(
        1 for r in range(ROWS) if tm.needs_choice(model.view(r)))
    proxy.set_filter(show="selected")
    now = proxy.shown_keys()
    assert key not in now and novel in now


def test_an_edit_never_moves_a_row_and_ties_keep_the_plan_order(table):
    _session, _counting, model, proxy, _edited = table
    proxy.set_filter(show="not_selected")
    proxy.sort(tm.COL_IMPORT, Qt.SortOrder.AscendingOrder)
    order = proxy.shown_keys()
    ticked = 0
    for row in range(proxy.rowCount()):
        if ticked == 10:
            break
        if _tick(proxy, row, tm.COL_IMPORT, True):
            ticked += 1
    assert ticked == 10
    assert proxy.shown_keys() == order
    for direction in (Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder):
        proxy.set_filter()
        proxy.sort(tm.COL_IMPORT, direction)
        rows = [model.row_of(k) for k in proxy.shown_keys()]
        values = [model.data(model.index(r, tm.COL_IMPORT), tm.SORT_ROLE) for r in rows]
        groups = {}
        for value, row in zip(values, rows):
            groups.setdefault(value, []).append(row)
        assert all(g == sorted(g) for g in groups.values())  # plan order in each tie
        assert values == sorted(values, reverse=direction == Qt.SortOrder.DescendingOrder)


def test_a_source_enables_auto_download_and_unselecting_turns_it_off(table):
    session, _counting, model, _proxy, edited = table
    row = first(model, lambda v: v.auto == ti.AUTO_BLOCKED
                and v.auto_issue == "auto_no_source" and v.progress >= 1)
    key = model.key(row)
    assert session.set_source(key, SOURCE).ok
    model.refresh([key])
    assert flags(model, row, tm.COL_AUTO) & Qt.ItemFlag.ItemIsEnabled
    assert model.setData(model.index(row, tm.COL_AUTO), CHECKED,
                         Qt.ItemDataRole.CheckStateRole) is True
    assert (model.view(row).auto, check(model, row, tm.COL_AUTO)) == (ti.AUTO_ON, CHECKED)
    assert model.setData(model.index(row, tm.COL_IMPORT), UNCHECKED,
                         Qt.ItemDataRole.CheckStateRole) is True
    assert edited[-1].auto_off is True
    assert model.view(row).auto_download is False
    assert model.setData(model.index(row, tm.COL_IMPORT), CHECKED.value,
                         Qt.ItemDataRole.CheckStateRole) is True
    assert (model.view(row).select, model.view(row).auto_download) == (True, False)
    assert check(model, row, tm.COL_AUTO) == UNCHECKED


def test_every_cell_has_a_sentence_and_the_headers_have_text(table):
    session, _counting, model, _proxy, _edited = table
    kinds = {}
    for row in range(ROWS):
        v = model.view(row)
        kinds.setdefault((v.match, v.auto, v.dropped, v.conflict, v.novel), row)
    for row in kinds.values():
        v = model.view(row)
        for column in range(tm.COLUMNS):
            sentence = model.data(model.index(row, column),
                                  Qt.ItemDataRole.AccessibleTextRole)
            assert isinstance(sentence, str) and len(sentence.split()) >= 2
            if v.title:
                assert v.title in sentence, (column, sentence)
        if v.match == "linked":
            source = model.data(model.index(row, tm.COL_SOURCE),
                                Qt.ItemDataRole.AccessibleTextRole)
            auto = model.data(model.index(row, tm.COL_AUTO),
                              Qt.ItemDataRole.AccessibleTextRole)
            assert source.endswith("Not changed") and auto.endswith("not changed.")
        if v.auto == ti.AUTO_BLOCKED:
            sentence = model.data(model.index(row, tm.COL_AUTO),
                                  Qt.ItemDataRole.AccessibleTextRole)
            assert tx.AUTO_ISSUES[v.auto_issue] in sentence
            tip = model.data(model.index(row, tm.COL_AUTO), Qt.ItemDataRole.ToolTipRole)
            assert tip == tx.AUTO_ISSUES[v.auto_issue]
    for section in range(tm.COLUMNS):
        for role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            assert model.headerData(section, Qt.Orientation.Horizontal, role) == \
                tx.HEADERS[section]


def test_a_bulk_edit_is_one_model_reset(table):
    session, _counting, model, _proxy, _edited = table
    resets, changes = [], []
    model.modelReset.connect(lambda: resets.append(1))
    model.dataChanged.connect(lambda *a: changes.append(a))
    result = session.select_many(session.keys(), False)
    assert result.ok and len(result.changed) > 1000
    model.reset()
    assert (len(resets), changes) == (1, [])
    for row in range(ROWS):
        assert model.view(row) == session.view(model.key(row))
    assert not any(model.view(row).select for row in range(ROWS))


def test_a_sort_stays_when_the_filter_is_narrowed_and_widened(table):
    _session, _counting, model, proxy, _edited = table

    def expected(rows):
        # By title, descending; equal titles keep the plan order.
        value = {r: model.data(model.index(r, tm.COL_TITLE), tm.SORT_ROLE) for r in rows}
        return [model.key(r) for r in sorted(rows, key=lambda r: (value[r], -r),
                                              reverse=True)]

    proxy.sort(tm.COL_TITLE, Qt.SortOrder.DescendingOrder)
    proxy.set_filter(text="series 1")
    narrowed = proxy.shown_keys()
    assert 0 < len(narrowed) < ROWS
    assert narrowed == expected([model.row_of(k) for k in narrowed])
    proxy.set_filter()
    assert proxy.shown_keys() == expected(range(ROWS))
    assert (proxy.sortColumn(), proxy.sortOrder()) == (tm.COL_TITLE,
                                                        Qt.SortOrder.DescendingOrder)



def test_refresh_all_is_one_change_and_keeps_the_order(table):
    _session, counting, model, proxy, _edited = table
    proxy.sort(tm.COL_TITLE, Qt.SortOrder.DescendingOrder)
    proxy.set_filter(show="selected")
    order = proxy.shown_keys()
    changes, resets = [], []
    model.dataChanged.connect(lambda first, last, roles: changes.append(
        (first.row(), first.column(), last.row(), last.column(), list(roles))))
    model.modelReset.connect(lambda: resets.append(1))
    before = dict(counting.asked)
    model.refresh_all()
    assert changes == [(0, 0, ROWS - 1, tm.COLUMNS - 1, [])] and resets == []
    for row in range(ROWS):
        model.data(model.index(row, tm.COL_TITLE))
        model.data(model.index(row, tm.COL_RESULT))
    # Every view was asked again, once, at its next use.
    assert all(counting.asked[k] == before.get(k, 0) + 1 for k in model._keys)
    assert proxy.shown_keys() == order


def test_cached_sort_values_equal_fresh_ones(table):
    session, _counting, model, _proxy, _edited = table

    def all_equal():
        for row in range(ROWS):
            view = session.view(model.key(row))
            for column in range(tm.COLUMNS):
                assert model.sort_value(row, column) == model._sort_value(view, column), (
                    row, column)
    all_equal()
    row = first(model, lambda v: v.auto == ti.AUTO_BLOCKED
                and v.auto_issue == "auto_no_source" and v.progress >= 1)
    key = model.key(row)
    assert session.set_source(key, SOURCE).ok
    model.refresh([key])
    assert model.sort_value(row, tm.COL_SOURCE) == "mangadex.org"
    all_equal()
    assert session.set_title(key, "Zzz Renamed").ok
    model.refresh_all()
    assert model.sort_value(row, tm.COL_TITLE) == "zzz renamed"
    all_equal()
    assert session.select_many(session.keys(), False).ok
    model.reset()
    all_equal()


def test_the_view_sets_its_columns_once_the_header_has_them(table):
    """The widths and modes reach the six sections, after the source model
    gave the header its sections, and again after a new model. The
    table's headers outlive forced collections at each of those points:
    their wrappers are the table's own, and stay valid."""
    import gc

    import shiboken6
    from PySide6.QtWidgets import QHeaderView

    from memanga.gui.components.tracker_import_dialog import ImportTableView

    _session, counting, model, _proxy, _edited = table
    view = ImportTableView()

    def headers_intact():
        gc.collect()  # on this (the Qt) thread, as the automatic collector runs
        assert shiboken6.isValid(view.hheader) and shiboken6.isValid(view.vheader)
        assert view.horizontalHeader() is view.hheader
        assert view.verticalHeader() is view.vheader
    headers_intact()  # right after the table was built
    proxy = tm.ImportFilterProxy(view)
    view.set_proxy(proxy)
    header = view.hheader
    assert header.count() == 0
    view.set_columns()  # no section yet: nothing to set, nothing touched
    assert header.count() == 0
    headers_intact()

    def columns():
        return ([header.sectionResizeMode(c) for c in range(tm.COLUMNS)],
                [header.sectionSize(c) for c in (0, 2, 4, 5)])
    expected = ([QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Stretch,
                 QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Stretch,
                 QHeaderView.ResizeMode.Interactive, QHeaderView.ResizeMode.Interactive],
                [64, 240, 150, 150])
    for _ in range(2):  # a first read, then a new read with a new model
        proxy.setSourceModel(None)
        assert header.count() == 0
        proxy.setSourceModel(tm.ImportTableModel(counting, view))
        headers_intact()  # after the 2,000-row model was attached
        assert header.count() == tm.COLUMNS
        view.set_columns()
        assert columns() == expected
        assert view.vheader.count() == ROWS
    assert header.sortIndicatorSection() == -1 and view.isSortingEnabled()
    view.sortByColumn(1, Qt.SortOrder.AscendingOrder)  # the header still sorts
    headers_intact()
    assert header.sortIndicatorSection() == 1 and proxy.sortColumn() == 1
    view.deleteLater()
