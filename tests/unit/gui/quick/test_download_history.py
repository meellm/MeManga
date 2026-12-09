"""The Downloads page's history: saved chapters and failed records in one
list by day, the filter, the 50-row collapse, the retries, "Read", "Open
folder" and when the state is read. Ported from the widget tests
`tests/unit/gui/pages/test_downloads_page.py::test_history_shows_kindle_and_deletion_status`
and `::test_retry_failed_button_follows_the_records`."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

import pytest

from memanga.gui.quick.core.nav import Nav
from memanga.gui.quick.viewmodels.download_history import (
    COLLAPSED, EVENTS, OFFLINE_TOAST, RETRY_TOAST, DownloadHistoryViewModel, day_label,
    failed_meta, failed_records, merged, saved_meta)
from memanga.gui.quick.viewmodels.downloads import DownloadsViewModel

NOW = datetime(2026, 12, 9, 15, 0)


@pytest.fixture
def nav(qapp):
    return Nav()


@pytest.fixture
def vm(controller, nav, caplog):
    made = DownloadHistoryViewModel(controller, nav)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        yield made
    made.close()
    # Handlers and slots swallow errors: none may have happened.
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def _library(controller, *titles):
    controller.config.set("manga", [{"title": t, "source": "x.test", "url": f"https://x.test/{t}"}
                                    for t in titles])


def _rows(vm):
    model = vm.rows
    return [model.get(i) for i in range(model.count)]


def _toasts(controller):
    return list(controller.toasts.shown)


def _publish(controller, name, **data):
    controller.events.publish(name, data)
    controller.events.poll()


def _counting(monkeypatch, state):
    """Counts the history reads."""
    reads = []
    original = state.get_download_history

    def counted(limit=50):
        reads.append(limit)
        return original(limit)

    monkeypatch.setattr(state, "get_download_history", counted)
    return reads


def _saved(title, chapter, when, **extra):
    return {"title": title, "chapter": chapter, "format": "pdf", "size_mb": 3.0,
            "timestamp": when.isoformat(), **extra}


# 1
def test_merged_is_newest_first_across_both_kinds():
    saved = [_saved("A", "1", NOW), _saved("B", "2", NOW - timedelta(hours=2)),
             _saved("D", "4", NOW - timedelta(hours=1))]
    failed = {"C": {"3": {"failed_at": (NOW - timedelta(hours=1)).isoformat()}}}
    rows = merged(saved, failed, NOW)
    assert [(r["kind"], r["title"]) for r in rows] == [
        ("saved", "A"), ("saved", "D"), ("failed", "C"), ("saved", "B")]
    assert rows[0]["timeText"] == "15:00" and rows[0]["dayText"] == "Today"


# 2
def test_failed_records_of_removed_series_are_left_out(controller):
    _library(controller, "M")
    controller.state.add_failed_chapter("M", "2", "x.test", "boom")
    controller.state.add_failed_chapter("Gone", "1", "x.test", "boom")
    records = failed_records(controller.config, controller.state)
    assert list(records) == ["M"] and list(records["M"]) == ["2"]


# 3
def test_day_labels():
    today = date(2026, 12, 9)
    assert day_label(today, today) == "Today"
    assert day_label(date(2026, 12, 8), today) == "Yesterday"
    assert day_label(date(2026, 12, 7), today) == "Mon 7 Dec"
    assert day_label(date(2025, 12, 7), today) == "Sun 7 Dec 2025"
    rows = merged([{"title": "Z", "chapter": "1", "timestamp": "not a time"},
                   _saved("A", "1", NOW)], {}, NOW)
    assert [r["title"] for r in rows] == ["A", "Z"]
    assert (rows[1]["dayText"], rows[1]["timeText"]) == ("Earlier", "")


# 4
def test_saved_meta():
    assert saved_meta({"format": "pdf", "size_mb": 14.2}) == "PDF · 14 MB"
    assert saved_meta({"format": "epub", "size_mb": 0.4}) == "EPUB · under 1 MB"
    assert saved_meta({"format": "cbz"}) == "CBZ"
    assert saved_meta({"format": "pdf", "size_mb": 14, "partial": True}) == (
        "PDF · 14 MB · pages missing")
    assert saved_meta({"format": "pdf", "size_mb": 14, "deleted_after_send": True}) == (
        "PDF · 14 MB · local copy deleted")


# 5
def test_failed_meta():
    assert failed_meta({"source": "x.test", "error": "HTTP 503"}) == "x.test: HTTP 503"
    assert failed_meta({"error": "HTTP 503"}) == "HTTP 503"
    long = failed_meta({"error": "word " * 40})
    assert len(long) <= 60 and long.endswith("…")
    assert failed_meta({}) == "Unknown error"


# 6 (test_history_shows_kindle_and_deletion_status)
def test_history_shows_kindle_and_deletion_status(vm, controller):
    _library(controller, "Kept", "Sent", "Gone")
    state = controller.state
    state.add_download_history("Kept", "1", "pdf", "/x/k.pdf", 1.0)
    state.add_download_history("Sent", "2", "pdf", "/x/s.pdf", 1.0, True)
    state.add_download_history("Gone", "3", "pdf", "/x/g.pdf", 1.0, True,
                               deleted_after_send=True)
    for title, chapter in (("Kept", "1"), ("Sent", "2"), ("Gone", "3")):
        state.add_downloaded_chapter(title, chapter)
    vm.activate()
    rows = {r["title"]: r for r in _rows(vm)}
    assert [rows[t]["kindle"] for t in ("Kept", "Sent", "Gone")] == [False, True, True]
    assert rows["Gone"]["metaText"].endswith("local copy deleted")
    assert [rows[t]["canRead"] for t in ("Kept", "Sent", "Gone")] == [True, True, False]
    assert {r["statusText"] for r in rows.values()} == {"Saved"}


# 7 (test_retry_failed_button_follows_the_records)
def test_retry_failed_button_follows_the_records(vm, controller, qtbot):
    vm.activate()
    assert vm.property("failedCount") == 0
    _library(controller, "M", "N")
    state = controller.state
    state.add_failed_chapter("M", "2", "x.test", "boom")
    state.add_failed_chapter("M", "7", "x.test", "boom")
    state.add_failed_chapter("Gone", "1", "x.test", "boom")  # not in the library
    vm._refresh()
    assert vm.property("failedCount") == 2
    assert vm.property("retryLabel") == "Retry 2 failed"
    vm.retryFailed()
    vm.retryFailed()  # a second press while it runs does nothing
    [(manga_list, _state, _config, kw)] = controller.worker.checks
    assert [m["title"] for m in manga_list] == ["M"]
    assert (kw["only_failed"], kw["queue_all"], kw["force"]) == (True, True, True)
    assert vm.property("retryBusy") is True
    assert _toasts(controller) == [(RETRY_TOAST, "info")]
    # The check ends (here: with an error) and the retry is offered again.
    _publish(controller, "check_complete", results=[], errors=1, queue_all=True,
             retry_failed=True)
    qtbot.waitUntil(lambda: vm.property("retryBusy") is False, timeout=2000)


# 8
def test_retry_row_checks_only_its_series(vm, controller):
    _library(controller, "M", "N")
    controller.state.add_failed_chapter("M", "2", "x.test", "boom")
    controller.state.add_failed_chapter("N", "5", "x.test", "boom")
    vm.activate()
    (row,) = [r for r in _rows(vm) if r["title"] == "N"]
    vm.retryRow(row["rowKey"])
    [(manga_list, _state, _config, kw)] = controller.worker.checks
    assert [m["title"] for m in manga_list] == ["N"]
    assert kw["only_failed"] is True
    assert _toasts(controller) == [("Checking the failed chapters of N…", "info")]
    vm.retryRow(row["rowKey"])  # one retry at a time
    assert len(controller.worker.checks) == 1


# 9
def test_retry_offline_says_so_and_checks_nothing(vm, controller):
    _library(controller, "M")
    controller.state.add_failed_chapter("M", "2", "x.test", "boom")
    controller.network.is_online = False
    vm.activate()
    vm.retryFailed()
    assert controller.worker.checks == []
    assert _toasts(controller) == [(OFFLINE_TOAST, "warning")]
    assert vm.property("retryBusy") is False


# 10
def test_can_read_needs_the_series_the_record_and_the_copy(vm, controller):
    _library(controller, "Kept")
    state = controller.state
    state.add_download_history("Kept", "1", "pdf", "/x/1.pdf", 1.0)
    state.add_download_history("Kept", "2", "pdf", "/x/2.pdf", 1.0)
    state.add_download_history("Away", "1", "pdf", "/x/a.pdf", 1.0)
    state.add_downloaded_chapter("Kept", "1")
    state.add_downloaded_chapter("Away", "1")
    vm.activate()
    can = {(r["title"], r["chapter"]): r["canRead"] for r in _rows(vm)}
    assert can == {("Kept", "1"): True, ("Kept", "2"): False, ("Away", "1"): False}


# 11
def test_read_opens_the_reader(vm, controller, nav):
    _library(controller, "Kept")
    controller.state.add_download_history("Kept", "12", "pdf", "/x/12.pdf", 1.0)
    controller.state.add_downloaded_chapter("Kept", "12")
    vm.activate()
    (row,) = _rows(vm)
    vm.read(row["rowKey"])
    assert (nav.page, nav.mangaKey, nav.chapter) == ("reader", "Kept", "12")


def test_read_does_nothing_once_the_copy_is_gone(vm, controller, nav):
    _library(controller, "Kept")
    controller.state.add_download_history("Kept", "12", "pdf", "/x/12.pdf", 1.0)
    controller.state.add_downloaded_chapter("Kept", "12")
    vm.activate()
    (row,) = _rows(vm)
    controller.state.remove_downloaded_chapter("Kept", "12")
    vm.read(row["rowKey"])
    assert nav.page == "library"


# 12
def test_filter_failed_shows_only_failed_and_counts(vm, controller):
    _library(controller, "M")
    vm.activate()
    vm.setFilter("failed")
    assert vm.property("filters")[1]["label"] == "Failed"
    assert vm.property("emptyText") == "Nothing here."
    controller.state.add_download_history("M", "1", "pdf", "/x/1.pdf", 1.0)
    controller.state.add_failed_chapter("M", "2", "x.test", "boom")
    controller.state.add_failed_chapter("M", "3", "x.test", "boom")
    vm._refresh()
    assert vm.property("filter") == "failed"
    assert [r["kind"] for r in _rows(vm)] == ["failed", "failed"]
    assert vm.property("filters") == [{"value": "all", "label": "All"},
                                      {"value": "failed", "label": "Failed 2"}]
    assert vm.property("emptyText") == ""
    assert {r["tone"] for r in _rows(vm)} == {"red"}
    vm.setFilter("all")
    assert vm.property("total") == 3


# 13
def test_collapsed_shows_fifty_and_says_so(vm, controller):
    _library(controller, "M")
    for n in range(60):
        controller.state.add_download_history("M", str(n), "pdf", "/x/m.pdf", 1.0)
    vm.activate()
    assert vm.rows.count == COLLAPSED
    assert vm.property("total") == 60
    assert vm.property("moreText") == "Showing the latest 50 ·"
    assert vm.property("moreLink") == "Show all 60"


def test_toggle_all(vm, controller):
    _library(controller, "M")
    for n in range(60):
        controller.state.add_download_history("M", str(n), "pdf", "/x/m.pdf", 1.0)
    vm.activate()
    vm.toggleAll()
    assert vm.rows.count == 60 and vm.property("collapsed") is False
    assert (vm.property("moreText"), vm.property("moreLink")) == (
        "Showing all 60 ·", "Show fewer")
    vm.toggleAll()
    assert vm.rows.count == COLLAPSED


def test_changing_the_filter_collapses_again(vm, controller):
    _library(controller, "M")
    for n in range(60):
        controller.state.add_download_history("M", str(n), "pdf", "/x/m.pdf", 1.0)
    vm.activate()
    vm.toggleAll()
    vm.setFilter("failed")
    vm.setFilter("all")
    assert vm.rows.count == COLLAPSED and vm.property("collapsed") is True


# 14
def test_starts_day_follows_the_shown_rows(vm, controller, monkeypatch):
    _library(controller, "M")
    now = datetime.now()
    yesterday = now - timedelta(days=1)
    saved = [_saved("M", "4", now), _saved("M", "3", now - timedelta(seconds=1)),
             _saved("M", "2", yesterday)]
    failed = {"M": {"1": {"failed_at": (yesterday - timedelta(seconds=1)).isoformat(),
                          "source": "x.test", "error": "boom"}}}
    monkeypatch.setattr(controller.state, "get_download_history", lambda limit=50: saved)
    monkeypatch.setattr(controller.state, "get_all_failed_chapters", lambda: failed)
    vm.activate()
    assert [(r["chapter"], r["startsDay"], r["dayText"]) for r in _rows(vm)] == [
        ("4", True, "Today"), ("3", False, "Today"), ("2", True, "Yesterday"),
        ("1", False, "Yesterday")]
    vm.setFilter("failed")
    assert [(r["chapter"], r["startsDay"]) for r in _rows(vm)] == [("1", True)]


# 15
def test_events_elsewhere_only_mark_it_stale(vm, controller, monkeypatch):
    reads = _counting(monkeypatch, controller.state)
    _publish(controller, "download_complete", task_id="M:1", title="M", chapter="1")
    assert reads == [] and not vm._timer.isActive()
    vm.activate()
    assert len(reads) == 1
    vm.deactivate()
    vm.activate()  # nothing new: no read
    assert len(reads) == 1


# 16
def test_many_events_cost_one_refresh(vm, controller, monkeypatch, qtbot):
    vm.activate()
    reads = _counting(monkeypatch, controller.state)
    for name in ("download_complete", "download_error", "library_updated",
                 "kindle_resend_done", "chapter_removed"):
        _publish(controller, name, task_id="M:1", title="M", chapter="1", error="boom")
    assert reads == []
    qtbot.waitUntil(lambda: len(reads) == 1 and not vm._timer.isActive(), timeout=2000)


# 17
def test_an_equal_refresh_does_not_reset_the_model(vm, controller):
    _library(controller, "M")
    controller.state.add_download_history("M", "1", "pdf", "/x/1.pdf", 1.0)
    vm.activate()
    resets = []
    vm.rows.modelReset.connect(lambda: resets.append(1))
    vm._refresh()
    assert resets == [] and vm.rows.count == 1


# 18
def test_open_folder_failure_toasts(vm, controller, monkeypatch):
    from memanga.gui import _subprocess

    opened = []
    monkeypatch.setattr(_subprocess, "open_in_file_manager",
                        lambda folder: opened.append(folder) or False)
    vm.openFolder()
    assert opened == [controller.config.download_dir]
    assert _toasts(controller) == [("Couldn't open the download folder", "error")]


def test_open_folder_success_says_nothing(vm, controller, monkeypatch):
    from memanga.gui import _subprocess

    monkeypatch.setattr(_subprocess, "open_in_file_manager", lambda folder: True)
    vm.openFolder()
    assert _toasts(controller) == []


# 19
def test_close_drops_subscriptions(vm, controller, monkeypatch, event_bus):
    vm.activate()
    vm.close()
    for name in EVENTS:
        assert all(getattr(h, "__self__", None) is not vm
                   for h in event_bus._subscribers.get(name, []))
    reads = _counting(monkeypatch, controller.state)
    _publish(controller, "download_complete", task_id="M:1", title="M", chapter="1")
    assert not vm._timer.isActive() and reads == []


def test_the_downloads_view_model_owns_and_closes_it(controller, nav, monkeypatch):
    reads = _counting(monkeypatch, controller.state)
    owner = DownloadsViewModel(controller, nav=nav)
    history = owner.history
    assert isinstance(history, DownloadHistoryViewModel)
    assert reads == []
    nav.go("downloads")
    assert len(reads) == 1
    nav.go("library")
    owner.close()
    assert history._subscriptions == []
    nav.go("downloads")  # the hooks are gone
    assert len(reads) == 1


# 20
def test_empty_history_text(vm):
    vm.activate()
    assert vm.property("total") == 0
    assert vm.property("emptyText") == "No download history yet"
    assert (vm.property("moreText"), vm.property("moreLink")) == ("", "")
