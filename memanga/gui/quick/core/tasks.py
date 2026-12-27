"""Background work with results delivered on the GUI thread.

``Tasks.run(fn, done, failed)`` runs ``fn`` on the worker pool (with
``waits=True`` on a thread of its own that closing does not wait for); its result
(or exception) comes back through the event bus, and ``done`` (or
``failed``) runs on the GUI thread when the bus is polled. Cancelling only
drops the callbacks; the work itself runs to its end.

Thread rule: the id table is read and written on the GUI thread only
(``run``, ``cancel`` and the bus handler); the pool side only publishes on
the bus, which is thread-safe. No lock is needed.
"""

from __future__ import annotations

import itertools
import logging
from typing import Any, Callable

logger = logging.getLogger("memanga.gui.quick")

EVENT = "quick_task_done"

Done = Callable[[Any], object]
Failed = Callable[[BaseException], object]


class Tasks:
    """Runs callables on the worker pool, one result each."""

    def __init__(self, events: Any, worker: Any) -> None:
        self._events = events
        self._worker = worker
        self._ids = itertools.count(1)
        self._callbacks: dict[int, tuple[Done, Failed | None]] = {}
        # One bound method object: the bus unsubscribes by identity.
        self._handler = self._on_done
        events.subscribe(EVENT, self._handler)

    def run(self, fn: Callable[[], Any], done: Done, failed: Failed | None = None, *,
            expected: tuple[type[BaseException], ...] = (), waits: bool = False) -> int:
        """Run ``fn`` in the background. Returns its id, or 0 when the worker
        refused it (stopped, or none): then no callback ever runs.

        ``expected``: exception classes the caller handles as an answer (a
        file that is not a backup); they are logged without a traceback.
        ``waits``: ``fn`` waits for a person and writes nothing itself
        (:meth:`BackgroundWorker.submit_waiting`)."""
        if self._worker is None:
            return 0
        task_id = next(self._ids)
        events = self._events

        def job() -> None:
            try:
                value = fn()
            except InterruptedError as error:
                # A cancel (the downloader's cancel event), not a failure.
                logger.debug("Background task %d was cancelled", task_id)
                events.publish(EVENT, {"id": task_id, "ok": False, "error": error})
            except Exception as error:
                if expected and isinstance(error, expected):
                    logger.info("Background task %d ended: %s", task_id, error)
                else:
                    logger.warning("Background task %d failed", task_id, exc_info=True)
                events.publish(EVENT, {"id": task_id, "ok": False, "error": error})
            else:
                events.publish(EVENT, {"id": task_id, "ok": True, "value": value})

        # Stored first: a worker may run the job before its submit returns.
        self._callbacks[task_id] = (done, failed)
        submit = self._worker.submit_waiting if waits else self._worker.submit_task
        if submit(job) is None:
            self._callbacks.pop(task_id, None)
            return 0
        return task_id

    def cancel(self, task_id: int) -> None:
        """Drop the callbacks of ``task_id``; its result is ignored."""
        self._callbacks.pop(task_id, None)

    def scope(self) -> TaskScope:
        """A group of tasks that can be cancelled together."""
        return TaskScope(self)

    def close(self) -> None:
        """Stop listening and drop every callback (end of the run)."""
        self._events.unsubscribe(EVENT, self._handler)
        self._callbacks.clear()

    def pending(self) -> int:
        """Tasks started and not yet delivered or cancelled."""
        return len(self._callbacks)

    def _on_done(self, data: dict) -> None:
        entry = self._callbacks.pop(data.get("id"), None)
        if entry is None:
            return  # cancelled
        done, failed = entry
        if data.get("ok"):
            done(data.get("value"))
        elif failed is not None:
            failed(data.get("error"))


class TaskScope:
    """The tasks one owner started (a view model): ``reset()`` drops the
    results of all of them still running, when the owner's subject
    changes."""

    def __init__(self, tasks: Tasks) -> None:
        self._tasks = tasks
        self._ids: set[int] = set()

    def run(self, fn: Callable[[], Any], done: Done, failed: Failed | None = None, *,
            expected: tuple[type[BaseException], ...] = (), waits: bool = False) -> int:
        holder: dict[str, int] = {}

        def finish(callback: Callable | None) -> Callable[[Any], None]:
            def call(arg: Any) -> None:
                self._ids.discard(holder.get("id", 0))
                if callback is not None:
                    callback(arg)
            return call

        task_id = self._tasks.run(fn, finish(done), finish(failed), expected=expected,
                                  waits=waits)
        if task_id:
            holder["id"] = task_id
            self._ids.add(task_id)
        return task_id

    def reset(self) -> None:
        """Cancel everything this scope started and has not delivered."""
        for task_id in self._ids:
            self._tasks.cancel(task_id)
        self._ids.clear()
