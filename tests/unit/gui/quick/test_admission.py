"""What a finished check queues and the one toast that says so. Ported
from the widget tests of the same names
(`tests/unit/gui/pages/test_pages.py::TestDownloadsQueueing`,
`TestDownloadsPage::test_check_error_toast_is_short_and_redacted` and the
admission tests of `tests/unit/gui/pages/test_downloads_page.py`), against
the controller's `Admission` with a fake worker."""

from __future__ import annotations

import logging
import threading
import types

import pytest

from .conftest import email_on, read_on_a_thread


def _result(manga, *numbers):
    chapters = [
        types.SimpleNamespace(
            number=n, title="", url=f"https://x/c/{n}",
            source=manga.get("source", "x"), is_backup=False,
        )
        for n in numbers
    ]
    return {"manga": manga, "chapters": chapters, "all_chapters": chapters}


def _chapters(*numbers):
    return [types.SimpleNamespace(number=n, title="", url=f"https://x/c/{n}",
                                  source="x.test", is_backup=False)
            for n in numbers]


def _toasts(controller):
    return [text for text, _kind in controller.toasts.shown]


@pytest.fixture
def queued(controller):
    """The worker admits every chapter (returns its task id, as the real
    worker does) and records the chapter numbers asked for. As in the
    widget tests, no attempt id is known."""
    asked = []

    def download_chapter(**kw):
        asked.append(str(kw["chapter"].number))
        return f"{kw['manga']['title']}:{kw['chapter'].number}"

    controller.worker.download_chapter = download_chapter
    controller.worker.last_admitted_attempt = lambda task_id=None: None
    return asked


@pytest.fixture
def admitted(controller, event_bus):
    """The ``downloads_admitted`` payloads, in order."""
    seen = []
    event_bus.subscribe("downloads_admitted", seen.append)
    return seen


def _complete(controller, data):
    """As the bus delivers a check's end: the controller's own handling,
    then the admission."""
    controller.on_check_complete(data)


# ── TestDownloadsQueueing ───────────────────────────────────────────

def test_explicit_download_queues_manual_manga(controller, sample_manga, queued):
    assert sample_manga.get("mode") == "manual"
    _complete(controller, {"results": [_result(sample_manga, "1", "2")],
                           "queue_all": True})
    assert queued == ["1", "2"]


def test_a_download_all_cancelled_while_listing_queues_nothing(controller, sample_manga,
                                                              queued):
    # "Cancel all" came while it was listing: its chapters stay unqueued
    # and nothing claims a download.
    _complete(controller, {"results": [_result(sample_manga, "1", "2")],
                           "queue_all": True, "cancelled": True})
    assert queued == []
    assert _toasts(controller) == []


def test_queued_jobs_carry_shared_email_settings(controller, sample_manga):
    # Issue #296: one settings object per job when email delivery
    # applies; None for a manga that opted out (#341). The password is
    # read on the download thread when a chapter is sent.
    from memanga.email_settings import EmailSettings
    cfg = controller.config
    cfg.set("delivery.mode", "email")
    cfg.set("email.kindle_email", "reader@example.com")
    cfg.set("email.sender_email", "sender@example.com")
    opted_out = {**sample_manga, "title": "Opted Out", "send_to_kindle": False}
    queued = {}
    controller.worker.download_chapter = (
        lambda **kw: queued.__setitem__(kw["manga"]["title"], kw["kindle_cfg"]))
    _complete(controller, {"results": [_result(sample_manga, "1"),
                                       _result(opted_out, "1")],
                           "queue_all": True})
    assert queued == {
        sample_manga["title"]: EmailSettings(
            kindle_email="reader@example.com",
            sender_email="sender@example.com",
            smtp_timeout=60, max_email_mb=25, app_password=None),
        "Opted Out": None,
    }


def test_admission_reads_no_keyring(controller, sample_manga, keyring_reads):
    email_on(controller.config)
    other = {**sample_manga, "title": "Other"}
    asked = []
    controller.worker.download_chapter = lambda **kw: asked.append(kw)
    _complete(controller, {"results": [_result(sample_manga, "1", "2"),
                                       _result(other, "1")],
                           "queue_all": True})
    assert keyring_reads == []
    assert len(asked) == 3
    assert all(kw["kindle_cfg"].app_password is None for kw in asked)
    # One reader for the request, read by the thread that sends.
    assert all(kw["app_password"] is asked[0]["app_password"] for kw in asked)
    read_on_a_thread(asked[0]["app_password"], keyring_reads)


def test_queued_jobs_stay_local_without_email_delivery(controller, sample_manga):
    controller.config.set("email.kindle_email", "reader@example.com")
    assert controller.config.delivery_mode == "local"
    queued = []
    controller.worker.download_chapter = lambda **kw: queued.append(kw["kindle_cfg"])
    _complete(controller, {"results": [_result(sample_manga, "1")], "queue_all": True})
    assert queued == [None]


@pytest.mark.parametrize("queue_all", [True, False])
def test_only_explicit_requests_are_marked_explicit(controller, sample_manga, queue_all):
    manga = {**sample_manga, "mode": "auto"}
    explicit = []
    controller.worker.download_chapter = lambda **kw: explicit.append(kw.get("explicit"))
    _complete(controller, {"results": [_result(manga, "1", "2")], "queue_all": queue_all})
    assert explicit == [queue_all, queue_all]


def test_background_sweep_does_not_queue_manual_manga(controller, sample_manga, queued):
    # No queue_all flag: background-sweep semantics; manual manga is
    # surfaced, not queued.
    _complete(controller, {"results": [_result(sample_manga, "1", "2")]})
    assert queued == []


def test_background_sweep_queues_entry_without_mode(controller, sample_manga, queued):
    # Issue #341: shared policy; an older entry with no mode is auto.
    manga = {k: v for k, v in sample_manga.items() if k != "mode"}
    controller.config.set("manga", [manga])
    _complete(controller, {"results": [_result(manga, "1", "2")]})
    assert queued == ["1", "2"]


def test_correlated_check_complete_does_not_toast_manual_results(controller, sample_manga):
    _complete(controller, {"results": [_result(sample_manga, "1", "2")],
                           "request_id": f"{sample_manga['title']}:1"})
    assert controller.toasts.shown == []
    _complete(controller, {"results": [_result(sample_manga, "1", "2")]})
    assert len(controller.toasts.shown) == 1


def test_explicit_download_skips_already_downloaded(controller, sample_manga, queued):
    controller.state.add_downloaded_chapter(sample_manga["title"], "1")
    _complete(controller, {"results": [_result(sample_manga, "1", "2")],
                           "queue_all": True})
    # Chapter 1 is already on disk; only 2 is queued.
    assert queued == ["2"]


@pytest.mark.parametrize("redownload, expected", [
    (True, ["1", "2"]),
    # A background sweep can't ask for saved chapters.
    (False, ["2"]),
])
def test_redownload_request_queues_saved_chapters(controller, sample_manga, queued,
                                                  redownload, expected):
    title = sample_manga["title"]
    controller.state.add_downloaded_chapter(title, "1")
    _complete(controller, {"results": [_result(sample_manga, "1", "2")],
                           "queue_all": True, "redownload": redownload})
    assert queued == expected
    # Queueing again changes no record; the new copy will.
    assert controller.state.is_chapter_downloaded(title, "1")


def test_redownload_flag_needs_an_explicit_request(controller, sample_manga, queued):
    manga = {**sample_manga, "mode": "auto"}
    controller.state.add_downloaded_chapter(manga["title"], "1")
    _complete(controller, {"results": [_result(manga, "1", "2")], "redownload": True})
    assert queued == ["2"]


def test_large_explicit_request_admits_each_missing_chapter_once(controller, sample_manga):
    # 300 listed, 2 saved: every other chapter reaches the worker once.
    title = sample_manga["title"]
    numbers = ["0", "Extra"] + [str(n) for n in range(1, 299)]
    for saved in ("0", "150"):
        controller.state.add_downloaded_chapter(title, saved)
    task_ids = []
    controller.worker.download_chapter = (
        lambda **kw: task_ids.append(f"{kw['manga']['title']}:{kw['chapter'].number}"))
    _complete(controller, {"results": [_result(sample_manga, *numbers)],
                           "queue_all": True})
    assert len(task_ids) == len(set(task_ids)) == 298
    assert f"{title}:Extra" in task_ids
    assert f"{title}:0" not in task_ids and f"{title}:150" not in task_ids


def _done(title, number, task_id=None):
    return {"task_id": task_id or f"{title}:{number}", "title": title,
            "chapter": number, "path": ""}


def test_auto_badge_clears_after_batch_finishes(controller, sample_manga, queued):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    controller.config.set("manga", [manga])
    _complete(controller, {"results": [_result(manga, "1", "2")]})
    assert queued == ["1", "2"]
    state = controller.state
    assert state.get_new_chapters(title) == 2
    controller.batches.on_download_complete(_done(title, "1"))
    assert state.get_new_chapters(title) == 1
    controller.batches.on_download_complete(_done(title, "2"))
    assert state.get_new_chapters(title) == 0


def test_auto_badge_keeps_failed_batch_count(controller, sample_manga, queued):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    controller.config.set("manga", [manga])
    _complete(controller, {"results": [_result(manga, "1", "2")]})
    controller.batches.on_download_complete(_done(title, "1"))
    controller.batches.on_download_error({"title": title, "chapter": "2",
                                          "task_id": f"{title}:2", "error": "boom"})
    assert controller.state.get_new_chapters(title) == 1


def test_auto_badge_accounts_for_skipped_downloaded_chapters(controller, sample_manga, queued):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    controller.config.set("manga", [manga])
    controller.state.add_downloaded_chapter(title, "1")
    _complete(controller, {"results": [_result(manga, "1", "2")]})
    assert queued == ["2"]
    assert controller.state.get_new_chapters(title) == 1
    controller.batches.on_download_complete(_done(title, "2"))
    assert controller.state.get_new_chapters(title) == 0


def test_overlapping_duplicate_check_waits_for_original_terminal_event(controller, sample_manga):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    task_id = f"{title}:1"
    controller.config.set("manga", [manga])
    accepted = iter((task_id, None))
    controller.worker.download_chapter = lambda **kw: next(accepted)
    controller.worker.last_admitted_attempt = lambda task_id=None: None
    data = {"results": [_result(manga, "1")]}
    # The first check starts the download. A second overlapping check sees
    # the same task id and the worker rejects that duplicate enqueue.
    _complete(controller, data)
    _complete(controller, data)
    batches = controller.new_chapters._new_chapter_batches
    assert batches[title]["pending"] == {task_id}
    # The original download's terminal event still owns and settles it.
    controller.batches.on_download_complete(_done(title, "1"))
    assert controller.state.get_new_chapters(title) == 0
    assert title not in batches


def test_immediate_terminal_event_settles_pre_registered_task(controller, sample_manga):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    task_id = f"{title}:1"
    controller.config.set("manga", [manga])

    def complete_immediately(**kw):
        controller.batches.on_download_complete(
            _done(title, str(kw["chapter"].number), task_id))
        return task_id

    controller.worker.download_chapter = complete_immediately
    controller.worker.last_admitted_attempt = lambda task_id=None: None
    _complete(controller, {"results": [_result(manga, "1")]})
    assert controller.state.get_new_chapters(title) == 0
    assert title not in controller.new_chapters._new_chapter_batches


def test_unrelated_same_title_completion_does_not_consume_batch(controller, sample_manga, queued):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    controller.config.set("manga", [manga])
    _complete(controller, {"results": [_result(manga, "1")]})
    controller.batches.on_download_complete(_done(title, "99", f"manual-{title}:99"))
    assert controller.state.get_new_chapters(title) == 1
    controller.batches.on_download_complete(_done(title, "1"))
    assert controller.state.get_new_chapters(title) == 0


def _complete_everywhere(controller, event_bus, data):
    """One check_complete payload through the bus. Returns the toasts,
    whether the check history grew, and whether "Synced just now" was
    nudged."""
    history_before = list(controller.state.get_check_history())
    silent = []
    event_bus.subscribe("check_complete_silent", silent.append)
    event_bus.publish("check_complete", data)
    controller.pump.tick()
    controller.pump.tick()
    recorded = list(controller.state.get_check_history()) != history_before
    return _toasts(controller), recorded, bool(silent)


@pytest.mark.parametrize("queue_all", [False, True])
def test_check_that_checked_nothing_claims_no_success(controller, event_bus, queue_all):
    # A check whose only outcome was errors (no source, offline, every
    # manga failed): the error is the whole answer.
    toasts, recorded, nudged = _complete_everywhere(
        controller, event_bus, {"results": [], "errors": 1, "queue_all": queue_all})
    assert toasts == []
    assert not recorded and not nudged


@pytest.mark.parametrize("mode, numbers, errors, expected", [
    # Checked, nothing new: still a success.
    ("auto", (), 0, "No new chapters found"),
    # Mixed sweep: one manga checked, another failed.
    ("auto", (), 1, "No new chapters found"),
    ("manual", ("1", "2"), 1,
     "2 new chapters available — open the manga to download"),
    ("manual", ("1",), 0,
     "1 new chapter available — open the manga to download"),
])
def test_check_with_results_keeps_its_outcome(controller, event_bus, sample_manga,
                                              mode, numbers, errors, expected):
    manga = {**sample_manga, "mode": mode}
    controller.config.set("manga", [manga])
    toasts, recorded, nudged = _complete_everywhere(
        controller, event_bus, {"results": [_result(manga, *numbers)], "errors": errors})
    assert toasts == [expected]
    assert recorded and nudged


# ── TestDownloadsPage and the reader prefetch's check errors ────────

def test_check_error_toast_is_short_and_redacted(controller, isolated_home):
    # Issue #342: the toast is a summary pointing to Notifications.
    title = f"{isolated_home}/Manga/Title " + "t" * 80
    error = ("HTTPSConnectionPool(host='127.0.0.1', port=9): Max retries "
             "exceeded password=hunter22 (Caused by NewConnectionError("
             "'Connection refused'))")
    controller.on_check_error({"title": title, "error": error})
    (text, kind), = controller.toasts.shown
    assert kind == "error"
    assert text.startswith("Error: ~/Manga/")
    assert text.endswith("(details in Notifications)")
    assert str(isolated_home) not in text and "hunter22" not in text
    assert len(text) < 140
    controller.on_check_error({"title": "T", "error": error, "request_id": 1})
    assert len(controller.toasts.shown) == 1


# ── test_downloads_page.py: the admission ───────────────────────────

MANUAL = {"title": "M", "mode": "manual", "source": "x.test", "url": "u"}


def test_admission_says_what_really_happened(controller):
    # 300 listed; 2 were saved (the selection already left them out);
    # 5 of the selected are queued already.
    numbers = [str(n) for n in range(3, 301)]
    pending = {f"M:{n}" for n in numbers[:5]}
    for task_id in pending:
        controller.worker.active_tasks[task_id] = threading.Event()
    admitted = []

    def download_chapter(**kw):
        task_id = f"M:{kw['chapter'].number}"
        if task_id in pending:
            return None
        admitted.append(task_id)
        return task_id

    controller.worker.download_chapter = download_chapter
    controller.worker.last_admitted_attempt = lambda task_id=None: None
    _complete(controller, {"results": [{
        "manga": MANUAL, "chapters": _chapters(*numbers), "all_chapters": [],
        "listed": 300, "saved": 2}], "queue_all": True})
    assert len(admitted) == 293
    assert controller.toasts.shown == [
        ("Queued 293 chapters. 5 already in the queue, 2 already saved.", "success")]


def test_second_identical_request_is_only_already_queued(controller, monkeypatch):
    for n in ("1", "2"):
        controller.worker.active_tasks[f"M:{n}"] = threading.Event()
    batches = []
    monkeypatch.setattr(controller.batches, "add_batch_member",
                        lambda *a: batches.append(a))
    _complete(controller, {"results": [{
        "manga": MANUAL, "chapters": _chapters("1", "2"), "all_chapters": [],
        "listed": 2, "saved": 0}], "queue_all": True})
    assert _toasts(controller) == ["Nothing new to queue. 2 already in the queue."]
    assert batches == []   # nothing admitted, nothing owned


def test_admission_reads_per_manga_not_per_chapter(controller, monkeypatch):
    import memanga.email_settings as email_settings
    state = controller.state
    reads, kindle = [], []
    real_downloaded = state.get_downloaded_chapters
    monkeypatch.setattr(state, "get_downloaded_chapters",
                        lambda title: reads.append(title) or real_downloaded(title))
    real_kindle = email_settings.kindle_delivery_settings
    monkeypatch.setattr(email_settings, "kindle_delivery_settings",
                        lambda cfg, manga, **options: kindle.append(1)
                        or real_kindle(cfg, manga, **options))
    results = [{"manga": {**MANUAL, "title": t},
                "chapters": _chapters(*[str(n) for n in range(1, 51)]),
                "all_chapters": []} for t in ("A", "B")]
    controller.admission.on_check_complete({"results": results, "queue_all": True})
    assert sorted(reads) == ["A", "B"] and len(kindle) == 2


def test_retry_failed_admission_queues_saved_chapters(controller, queued):
    controller.state.add_downloaded_chapter("M", "2")   # old copy kept
    controller.admission.retry_pending = True
    _complete(controller, {"results": [{
        "manga": MANUAL, "chapters": _chapters("2", "7"), "all_chapters": [],
        "listed": 9, "not_listed": 1}], "queue_all": True, "retry_failed": True})
    assert queued == ["2", "7"]
    assert _toasts(controller) == [
        "Retrying 2 failed chapters. 1 not listed by the source."]
    assert controller.admission.retry_pending is False


def test_redownload_names_only_saved_chapters_as_again(controller, queued, monkeypatch):
    state = controller.state
    state.add_downloaded_chapter("M", "1")   # chapter 3 was never saved
    reads = []
    real_downloaded = state.get_downloaded_chapters
    monkeypatch.setattr(state, "get_downloaded_chapters",
                        lambda title: reads.append(title) or real_downloaded(title))
    controller.admission.on_check_complete({"results": [{
        "manga": MANUAL, "chapters": _chapters("1", "3"), "all_chapters": [],
        "listed": 2}], "queue_all": True, "redownload": True})
    assert _toasts(controller) == ["Queued 2 chapters, 1 to download again."]
    assert reads == ["M"]


@pytest.mark.parametrize("extra", [
    {},                        # Download all / from chapter
    {"retry_failed": True},    # Retry failed
])
def test_sidebar_counts_the_queue_after_an_explicit_request(controller, event_bus, queued,
                                                           admitted, extra):
    # Only the admission can bring the Downloads badge up to date: its
    # downloads_admitted carries the count. No notification is added.
    notes_before = len(controller.state.get("notifications", []))
    event_bus.publish("check_complete", {"results": [{
        "manga": MANUAL, "chapters": _chapters("1", "2", "3"), "all_chapters": [],
        "listed": 3}], "queue_all": True, **extra})
    controller.pump.tick()
    controller.pump.tick()
    assert queued == ["1", "2", "3"]
    assert admitted == [{"queued": 3}]
    notes = controller.state.get("notifications", [])
    assert len(notes) == notes_before
    assert not any("new chapter" in n["message"] for n in notes)


# ── new ─────────────────────────────────────────────────────────────

def test_auto_series_are_queued_after_the_controller_handled_the_check(
        controller, event_bus, sample_manga, queued, admitted):
    manga = {**sample_manga, "mode": "auto"}
    title = manga["title"]
    controller.config.set("manga", [manga])
    event_bus.publish("check_complete", {"results": [_result(manga, "4", "5")],
                                         "errors": []})
    controller.pump.tick()
    controller.pump.tick()
    assert [c["number"] for c in controller.state.get_available_chapters(title)] == ["4", "5"]
    assert queued == ["4", "5"]
    assert admitted == [{"queued": 2}]
    assert controller.toasts.shown == [
        ("Found 2 new chapters. Queued 2.", "success")]


def test_one_toast_per_check(controller, event_bus, sample_manga):
    controller.config.set("manga", [sample_manga])
    event_bus.publish("check_complete", {"results": [_result(sample_manga, "1", "2")],
                                         "errors": []})
    for _ in range(3):
        controller.pump.tick()
    assert controller.toasts.shown == [
        ("2 new chapters available — open the manga to download", "info")]


def test_nothing_is_queued_while_closing(controller, sample_manga, queued, admitted):
    controller.closing = True
    controller.admission.on_check_complete({
        "results": [_result(sample_manga, "1")], "queue_all": True})
    assert queued == [] and admitted == []
    assert controller.toasts.shown == []


def test_a_failed_retry_check_ends_the_retry(controller):
    controller.admission.retry_pending = True
    _complete(controller, {"results": [], "errors": ["offline"],
                           "queue_all": True, "retry_failed": True})
    assert controller.admission.retry_pending is False
    assert controller.toasts.shown == []


def test_a_correlated_check_keeps_the_retry_waiting(controller):
    controller.admission.retry_pending = True
    _complete(controller, {"results": [], "request_id": 3, "retry_failed": True})
    assert controller.admission.retry_pending is True


def test_an_admission_error_is_logged_and_does_not_escape(controller, sample_manga, caplog):
    def broken(**kw):
        raise RuntimeError("worker gone")

    controller.worker.download_chapter = broken
    ended = []
    real_end = controller.batches.end_download_batch
    controller.batches.end_download_batch = (
        lambda batch_id, label="": ended.append(label) or real_end(batch_id, label))
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        controller.on_check_complete({"results": [_result(sample_manga, "1")],
                                      "queue_all": True})
    assert any("Unhandled error" in r.getMessage() for r in caplog.records)
    assert ended == ["0 manga"]      # the batch still ends
    assert controller.state.get("last_check") is not None


def test_the_check_handling_logs_no_error(controller, sample_manga, queued, caplog):
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        controller.on_check_complete({"results": [_result(sample_manga, "1")],
                                      "queue_all": True})
        controller.on_check_error({"title": "T", "error": "boom"})
    assert [r for r in caplog.records if r.levelno >= logging.ERROR
            and r.getMessage() != "Check failed: T: boom"] == []
    assert queued == ["1"]
