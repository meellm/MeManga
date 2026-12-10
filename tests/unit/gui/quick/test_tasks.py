"""Background work whose results come back on the GUI thread."""

from __future__ import annotations

import logging
import threading

from memanga.gui.quick.core.tasks import Tasks

from .conftest import FakeWorker


def _held(event_bus):
    """Tasks on a worker that keeps the jobs until ``run_all``."""
    worker = FakeWorker()
    worker.inline = False
    return Tasks(event_bus, worker), worker


def _run_all(worker):
    while worker.jobs_submitted:
        worker.jobs_submitted.pop(0)()


def test_result_reaches_done_only_when_the_bus_is_polled(event_bus):
    tasks = Tasks(event_bus, FakeWorker())
    seen = []
    tasks.run(lambda: 42, seen.append)
    assert seen == []
    event_bus.poll()
    assert seen == [42]


def test_exception_reaches_failed_and_is_logged(event_bus, caplog):
    tasks = Tasks(event_bus, FakeWorker())
    errors, seen = [], []

    def broken():
        raise ValueError("bad page")

    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        tasks.run(broken, seen.append, errors.append)
    event_bus.poll()
    assert seen == []
    assert [str(e) for e in errors] == ["bad page"]
    assert any(r.exc_info for r in caplog.records)


def test_a_cancelled_task_reaches_failed_without_a_warning(event_bus, caplog):
    # The downloader's cancel event ends a fetch with InterruptedError: a
    # cancel, not a failure to report.
    tasks = Tasks(event_bus, FakeWorker())
    errors = []

    def cancelled():
        raise InterruptedError("Download cancelled")

    with caplog.at_level(logging.DEBUG, logger="memanga.gui.quick"):
        tasks.run(cancelled, errors.append, errors.append)
        event_bus.poll()
    assert [type(error) for error in errors] == [InterruptedError]
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_no_failed_callback_is_quiet(event_bus):
    tasks = Tasks(event_bus, FakeWorker())
    seen = []

    def broken():
        raise ValueError("bad page")

    assert tasks.run(broken, seen.append) > 0
    assert event_bus.poll() == 1
    assert seen == []
    assert tasks.pending() == 0


def test_cancel_before_delivery_drops_the_result(event_bus):
    tasks, worker = _held(event_bus)
    seen = []
    task_id = tasks.run(lambda: 1, seen.append)
    tasks.cancel(task_id)
    _run_all(worker)
    event_bus.poll()
    assert seen == []
    assert tasks.pending() == 0


def test_scope_reset_drops_only_that_scopes_tasks(event_bus):
    tasks, worker = _held(event_bus)
    scope, other = tasks.scope(), tasks.scope()
    seen = []
    scope.run(lambda: "scoped", seen.append)
    other.run(lambda: "other", seen.append)
    tasks.run(lambda: "plain", seen.append)
    scope.reset()
    _run_all(worker)
    event_bus.poll()
    assert sorted(seen) == ["other", "plain"]


def test_scope_forgets_delivered_tasks(event_bus):
    tasks, worker = _held(event_bus)
    scope = tasks.scope()
    seen = []
    scope.run(lambda: 1, seen.append)
    _run_all(worker)
    event_bus.poll()
    later = scope.run(lambda: 2, seen.append)
    scope.reset()
    _run_all(worker)
    event_bus.poll()
    assert seen == [1]
    assert later > 0


def test_ids_are_distinct_and_positive(event_bus):
    tasks = Tasks(event_bus, FakeWorker())
    ids = [tasks.run(lambda: None, lambda _v: None) for _ in range(5)]
    assert all(i > 0 for i in ids)
    assert len(set(ids)) == 5


def test_a_stopped_worker_returns_zero_and_never_calls_back(event_bus):
    worker = FakeWorker()
    worker.stopped = True
    tasks = Tasks(event_bus, worker)
    seen = []
    assert tasks.run(lambda: 1, seen.append, seen.append) == 0
    assert tasks.pending() == 0
    event_bus.poll()
    assert seen == []


def test_no_worker_returns_zero(event_bus):
    tasks = Tasks(event_bus, None)
    assert tasks.run(lambda: 1, lambda _v: None) == 0


def test_pending_counts_undelivered_tasks(event_bus):
    tasks, worker = _held(event_bus)
    tasks.run(lambda: 1, lambda _v: None)
    tasks.run(lambda: 2, lambda _v: None)
    assert tasks.pending() == 2
    _run_all(worker)
    assert tasks.pending() == 2
    event_bus.poll()
    assert tasks.pending() == 0


def test_round_trip_on_a_real_worker(qtbot, event_bus):
    from memanga.gui.workers import BackgroundWorker

    worker = BackgroundWorker(event_bus)
    try:
        tasks = Tasks(event_bus, worker)
        seen = []
        tasks.run(lambda: threading.current_thread().name,
                  lambda name: seen.append((name, threading.current_thread())))
        qtbot.waitUntil(lambda: event_bus.poll() >= 0 and bool(seen), timeout=5000)
        (worker_thread, handler_thread), = seen
        assert worker_thread.startswith("memanga-worker")
        assert handler_thread is threading.main_thread()
    finally:
        worker.shutdown()


def test_close_stops_delivery(event_bus):
    tasks, worker = _held(event_bus)
    seen = []
    tasks.run(lambda: 1, seen.append)
    tasks.close()
    _run_all(worker)
    event_bus.poll()
    assert seen == []
    assert tasks.pending() == 0


def test_shutdown_closes_the_tasks(controller, event_bus):
    controller.worker.inline = False
    seen = []
    controller.tasks.run(lambda: 1, seen.append)
    controller.shutdown()
    for job in controller.worker.jobs_submitted:
        job()
    event_bus.poll()
    assert seen == []
