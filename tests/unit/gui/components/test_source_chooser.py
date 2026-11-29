"""The source chooser in the real window, offscreen (five windows).

It is opened from the import dialog's Edit row, so its parent is the real
one. The sweep is the worker's own, over fake scrapers; no test makes a
real request. After the main window's one normal show the tests send keys
and clicks only. Titles and addresses are invented.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.gui import tracker_import_texts as tx
from memanga.trackers.model import ANILIST, MAL

from ..test_tracker_import_requests import READ_ALONG, put
from .test_tracker_import_dialog import (  # noqa: F401  (fixtures)
    FRIEND_URL, MANGAPILL, _no_dialog_outlives_its_test, cell, check_threads, click,
    focused, import_home, key, open_dialog, plan_row, show_window, tab_to, to_review,
    visible_tops,
)

MERGED = "anilist:30050+mal:40050"
SOUSOU = "Sousou no Frieren"


@pytest.fixture
def two_titles(import_home):
    """A row on both lists under two titles."""
    put(import_home, ANILIST, 30050, "CURRENT", 5, title="Frieren Alt", mal_id=40050)
    put(import_home, MAL, 40050, "reading", 5, title=SOUSOU)
    return import_home


def spy(monkeypatch, worker, name):
    calls = []
    real = getattr(worker, name)

    def wrapper(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)
    monkeypatch.setattr(worker, name, wrapper)
    return calls


def edit_row(dialog, qtbot, row_key):
    from PySide6.QtCore import Qt

    to_review(dialog, qtbot)
    assert dialog.table.select_key(row_key)
    key(dialog.table, Qt.Key.Key_Return)
    assert dialog._step == "edit"


def open_chooser(dialog, qtbot):
    click(dialog.edit_choose_btn)
    qtbot.waitUntil(lambda: dialog._chooser is not None and dialog._chooser.isVisible(),
                    timeout=5000)
    return dialog._chooser


def finished_sweep(chooser, qtbot, timeout=10000):
    qtbot.waitUntil(lambda: chooser._seq is None, timeout=timeout)


def item_point(view, row):
    return view.visualItemRect(view.item(row)).center()


def test_one_hit_is_never_taken_for_the_user(two_titles, app_window, qtbot, monkeypatch):
    import threading

    from PySide6.QtCore import Qt

    home = two_titles
    home.sources.hits[MANGAPILL] = [(SOUSOU, "https://mangapill.com/manga/5035/x")]
    searches = spy(monkeypatch, app_window.worker, "search_manga")
    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    edit_row(dialog, qtbot, MERGED)
    chooser = open_chooser(dialog, qtbot)
    assert chooser.query.text() == "Frieren Alt"
    assert searches == [] and home.sources.searched == []
    # Picking the other title fills the field and searches nothing.
    assert [chooser.titles_list.item(i).text()
            for i in range(chooser.titles_list.count())] == [SOUSOU]
    click(chooser.titles_list.viewport(), item_point(chooser.titles_list, 0))
    click(chooser.use_title_btn)
    assert chooser.query.text() == SOUSOU and searches == []
    # One press, one sweep on its own channel; Search is off meanwhile.
    gate = home.sources.gates[MANGAPILL] = threading.Event()
    click(chooser.search_btn)
    assert len(searches) == 1
    args, kwargs = searches[0]
    assert args[0] == SOUSOU and kwargs == {"channel": "source_choice"}
    assert not chooser.search_btn.isEnabled() and chooser.stop_btn.isEnabled()
    gate.set()
    finished_sweep(chooser, qtbot)
    assert chooser.results.count() == 1
    assert chooser.results.selectedItems() == [] and not chooser.use_btn.isEnabled()
    assert chooser.search_btn.isEnabled()
    # Enter in the search field searches again, and takes nothing.
    key(chooser.query, Qt.Key.Key_Return)
    assert len(searches) == 2
    finished_sweep(chooser, qtbot)
    assert chooser.results.count() == 1 and chooser.results.selectedItems() == []
    assert chooser.isVisible() and home.sources.searched == [(MANGAPILL, SOUSOU)] * 2
    click(chooser.cancel_btn)
    qtbot.waitUntil(lambda: dialog._chooser is None, timeout=5000)
    assert plan_row(dialog, MERGED).source_url is None
    dialog.reject()
    check_threads(home)


def test_addresses_pass_the_engine_rule(import_home, app_window, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from memanga.downloader.sources import source_url_issue

    home = import_home
    home.sources.hits[MANGAPILL] = [("Read Along", "https://unsupported.invalid/read-along")]
    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    edit_row(dialog, qtbot, READ_ALONG)
    chooser = open_chooser(dialog, qtbot)
    # A result whose address fails the rule is refused; the dialog stays.
    click(chooser.search_btn)
    finished_sweep(chooser, qtbot)
    click(chooser.results.viewport(), item_point(chooser.results, 0))
    click(chooser.use_btn)
    assert chooser.isVisible()
    assert chooser.message.text() == tx.edit_refusal_text("source_unsupported")
    for address, code in (("ftp://mangapill.com/manga/1/x", "source_address"),
                          ("https://unsupported.invalid/x", "source_unsupported")):
        chooser.address.clear()
        QTest.keyClicks(chooser.address, address)
        click(chooser.use_address_btn)
        assert source_url_issue(address)[0] == code
        assert chooser.isVisible()
        assert chooser.message.text() == tx.edit_refusal_text(code)
    assert plan_row(dialog, READ_ALONG).source_url is None
    # A supported address reaches the session; the row shows its host.
    chooser.address.clear()
    QTest.keyClicks(chooser.address, FRIEND_URL)
    assert source_url_issue(FRIEND_URL) is None
    key(chooser.address, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: dialog._chooser is None, timeout=5000)
    assert plan_row(dialog, READ_ALONG).source_url == FRIEND_URL
    assert dialog.proxy.data(cell(dialog, READ_ALONG, 4)) == MANGAPILL
    assert dialog.edit_source.text() == f"Source: {FRIEND_URL}"
    dialog.reject()
    check_threads(home)


def test_failures_caps_and_late_events_change_nothing(import_home, app_window, qtbot,
                                                     monkeypatch):
    import threading

    home = import_home
    worker = app_window.worker
    cancels = spy(monkeypatch, worker, "cancel_search")
    counts = spy(monkeypatch, worker, "count_chapters")
    page_results = []
    app_window.events.subscribe("search_result", page_results.append)
    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    edit_row(dialog, qtbot, READ_ALONG)
    chooser = open_chooser(dialog, qtbot)

    # Offline, and no enabled source: nothing is searched.
    network = app_window.network
    app_window.network = SimpleNamespace(is_online=False)
    click(chooser.search_btn)
    assert chooser.message.text() == tx.OFFLINE_TEXT and home.sources.searched == []
    app_window.network = network
    enabled = home.sources.enabled
    home.sources.enabled = []
    click(chooser.search_btn)
    assert chooser.message.text() == tx.NO_SOURCES_TEXT and home.sources.searched == []
    # Some sources fail: counted.
    home.sources.enabled = [MANGAPILL, "mangadex.org"]
    home.sources.failing = {"mangadex.org"}
    click(chooser.search_btn)
    finished_sweep(chooser, qtbot)
    assert chooser.progress.text() == "2 of 2 sources · 1 results · 1 failed"
    home.sources.failing = set()

    # More than 5 of one source and more than 200 in all: capped, counted.
    domains = [f"source{n:02}.test" for n in range(45)]
    home.sources.enabled = [MANGAPILL] + domains
    home.sources.hits = {d: [("Read Along", f"https://{d}/{n}") for n in range(5)]
                         for d in domains}
    home.sources.hits[MANGAPILL] = [("Read Along", f"{FRIEND_URL}/{n}") for n in range(7)]
    click(chooser.search_btn)
    finished_sweep(chooser, qtbot, timeout=30000)
    assert chooser.results.count() == 200
    shown = [chooser.results.item(i).text() for i in range(200)]
    assert sum(MANGAPILL in line for line in shown) <= 5
    assert chooser.progress.text() == "46 of 46 sources · 200 results · 0 failed · 32 more not shown"
    assert chooser.results.selectedItems() == []

    # Stop: the sweep is cancelled on its channel; late events change nothing.
    home.sources.enabled = [MANGAPILL]
    home.sources.hits = {MANGAPILL: [("Read Along", FRIEND_URL)]}
    gate = home.sources.gates[MANGAPILL] = threading.Event()
    click(chooser.search_btn)
    old = chooser._seq
    click(chooser.stop_btn)
    assert cancels[-1] == (("source_choice",), {})
    assert chooser.message.text() == tx.STOPPED_TEXT and chooser._seq is None
    gate.set()
    for name in ("result", "source_done", "complete"):
        app_window.events.publish(f"source_choice_{name}", {
            "seq": old, "title": "Read Along", "url": FRIEND_URL, "source": MANGAPILL,
            "count": 1, "query": "Read Along"})
    qtbot.wait(300)
    assert chooser.results.count() == 0
    assert chooser.message.text() == tx.STOPPED_TEXT

    # Closing ends a running sweep and unsubscribes its handlers.
    gate.clear()
    click(chooser.search_btn)
    running = chooser._seq
    handlers = [handler for _event, handler in chooser._handlers]
    click(chooser.cancel_btn)
    qtbot.waitUntil(lambda: dialog._chooser is None, timeout=5000)
    assert cancels[-1] == (("source_choice",), {})
    subscribed = [cb for name, cbs in app_window.events._subscribers.items()
                  if name.startswith("source_choice_") for cb in cbs]
    assert not any(cb is handler for cb in subscribed for handler in handlers)
    app_window.events.publish("source_choice_result", {
        "seq": running, "title": "Read Along", "url": FRIEND_URL, "source": MANGAPILL})
    gate.set()
    qtbot.wait(300)
    assert page_results == [] and counts == []
    assert plan_row(dialog, READ_ALONG).source_url is None
    home.sources.enabled = enabled
    dialog.reject()
    check_threads(home)


def test_by_keyboard_and_back_to_the_control_that_opened_it(import_home, app_window,
                                                            qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    show_window(app_window, qtbot)
    page, dialog = open_dialog(app_window, qtbot)
    edit_row(dialog, qtbot, READ_ALONG)
    tab_to(dialog.edit_choose_btn, qtbot)
    key(dialog.edit_choose_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: dialog._chooser is not None, timeout=5000)
    chooser = dialog._chooser
    qtbot.waitUntil(lambda: QApplication.activeWindow() is chooser, timeout=5000)
    assert focused() is chooser.query
    key(chooser.query, Qt.Key.Key_Return)
    finished_sweep(chooser, qtbot)
    # Tab makes the only line current but selects nothing (nothing is
    # chosen for the user; Down cannot move past the last line); Space
    # selects it.
    tab_to(chooser.results, qtbot)
    assert chooser.results.currentRow() == 0
    assert chooser.results.selectedItems() == [] and not chooser.use_btn.isEnabled()
    key(chooser.results, Qt.Key.Key_Space)
    assert len(chooser.results.selectedItems()) == 1 and chooser.use_btn.isEnabled()
    tab_to(chooser.use_btn, qtbot)
    key(chooser.use_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: dialog._chooser is None, timeout=5000)
    qtbot.wait(200)
    assert plan_row(dialog, READ_ALONG).source_url == FRIEND_URL
    assert QApplication.activeWindow() is dialog
    assert focused() is dialog.edit_choose_btn
    key(dialog.edit_choose_btn, Qt.Key.Key_Tab)
    assert focused() is dialog.remove_source_btn
    key(dialog.remove_source_btn, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert focused() is dialog.edit_choose_btn
    # The same after Esc.
    key(dialog.edit_choose_btn, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: dialog._chooser is not None, timeout=5000)
    chooser = dialog._chooser
    qtbot.waitUntil(lambda: QApplication.activeWindow() is chooser, timeout=5000)
    key(focused(), Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: dialog._chooser is None, timeout=5000)
    qtbot.wait(200)
    assert QApplication.activeWindow() is dialog
    assert focused() is dialog.edit_choose_btn
    assert plan_row(dialog, READ_ALONG).source_url == FRIEND_URL
    dialog.reject()
    check_threads(import_home)


def test_no_stray_window_at_any_step(import_home, app_window, qtbot):
    from PySide6.QtWidgets import QApplication

    def tops_are(*expected):
        qtbot.wait(200)  # a stray window would take the activation meanwhile
        assert visible_tops() == set(expected)
        assert QApplication.activeWindow() is expected[-1]

    show_window(app_window, qtbot)
    fake = import_home.fake
    fake.gate.clear()
    fake.started.clear()
    page, dialog = open_dialog(app_window, qtbot)
    click(dialog.read_lists_btn)
    assert fake.started.wait(5)
    tops_are(app_window, dialog)  # Reading
    fake.gate.set()
    to_review(dialog, qtbot)
    tops_are(app_window, dialog)  # Review
    edit_row(dialog, qtbot, READ_ALONG)
    tops_are(app_window, dialog)  # Edit row
    chooser = open_chooser(dialog, qtbot)
    tops_are(app_window, dialog, chooser)  # chooser open
    click(chooser.cancel_btn)
    qtbot.waitUntil(lambda: dialog._chooser is None, timeout=5000)
    tops_are(app_window, dialog)  # chooser closed
    click(dialog.back_list_btn)
    click(dialog.review_again_btn)  # nothing edited: no question
    qtbot.waitUntil(lambda: dialog._step == "review", timeout=10000)
    tops_are(app_window, dialog)  # the second, asynchronous Review
    click(dialog.continue_btn)
    tops_are(app_window, dialog)  # Confirm
    click(dialog.import_btn)
    qtbot.waitUntil(lambda: dialog._step == "result", timeout=10000)
    tops_are(app_window, dialog)  # Result
    click(dialog.close_done_btn)
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=5000)
    # After Close no active window is asked for: offscreen there is no
    # window manager, so nothing hands the activation back to the main
    # window. What is asked: no window is left, nothing modal remains, and
    # no other window took the activation.
    qtbot.wait(200)
    assert visible_tops() == {app_window}
    assert QApplication.activeModalWidget() is None
    assert QApplication.activeWindow() in (None, app_window)
    assert app_window.isVisible() and app_window.isEnabled()
    check_threads(import_home)
