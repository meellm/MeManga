"""Download batches: one summary per request instead of one notification
per chapter, and each chapter's end handled exactly once.

Ported from the widget interface's window (same method names), so both
interfaces word their notifications alike. Runs on the GUI thread only.
"""

from __future__ import annotations

import itertools
from collections import OrderedDict
from typing import Any, Callable

from ...workers import BATCH_DETAILED_ERRORS, batch_summary

# Ended attempts remembered so a repeated terminal event does nothing,
# even after its batch is gone. Repeats come right after the first;
# the bound only keeps a long session's memory flat. Read at each call.
ENDED_ATTEMPTS_KEPT = 4096


class DownloadBatches:
    """The batches of the running requests and the attempts they own."""

    def __init__(self, *, notifier: Any, toast: Callable[[str, str], None],
                 is_closing: Callable[[], bool],
                 settle: Callable[..., None]) -> None:
        self._notifier = notifier
        self._toast = toast
        self._is_closing = is_closing
        self._settle = settle
        # Batches (one per request that admitted chapters), each owning
        # its admitted attempts: (task id, attempt id) -> batch id.
        self._download_batches: dict[int, dict] = {}
        self._batch_of: dict[tuple, int] = {}
        self._batch_ids = itertools.count(1)
        # Newest attempt id per chapter (from admission and its events): a
        # terminal event of an older attempt (one cancelled and asked for
        # again) settles only its own batch.
        self._attempt_seen: dict[str, int] = {}
        # Attempts already ended (bounded; see download_ended).
        self._ended_attempts: OrderedDict[tuple, None] = OrderedDict()
        # Admissions in progress, and ends of attempts not yet added to
        # one: their notification waits for the admission to end.
        self._open_batch_count = 0
        self._early_terminals: dict[tuple, tuple] = {}
        # Attempts saved while closing, once each.
        self.saved_while_closing: set = set()

    # ── the worker's terminal events ────────────────────────────────

    def on_download_complete(self, data) -> None:
        # The worker's chapter pipeline has already recorded the chapter
        # (downloaded, partial or failed records, the partial warning and
        # the download history), the same way `memanga check` does
        # (issues #295, #240).
        self.download_ended(data, "partial" if data.get("partial") else "saved")

    def on_download_error(self, data) -> None:
        # In a batch, only its first failures get their own notification.
        self.download_ended(data, "failed")

    def on_download_cancelled(self, data) -> None:
        self.download_ended(data, "cancelled")

    def download_ended(self, data, kind) -> None:
        """One terminal event (``kind``: saved, partial, failed or
        cancelled) of one attempt, handled once.

        The attempt's own batch, if any, settles whatever came later: a
        batch owns its attempts for good. Only the newest attempt of a
        chapter reaches its badge and its own notification; an older one
        (cancelled, then asked for again) leaves both to the newer one.
        While a request is still admitting its chapters, the notification
        of an attempt not yet added waits for the end of that admission:
        it is a member's (no per-chapter entry) or a lone download's.
        Events without an attempt (older callers) are handled as before.
        """
        task_id, attempt = data.get("task_id"), data.get("attempt")
        key = (task_id, attempt)
        if attempt is not None:
            if key in self._ended_attempts:
                return
            self._ended_attempts[key] = None
            while len(self._ended_attempts) > ENDED_ATTEMPTS_KEPT:
                self._ended_attempts.popitem(last=False)
        if self._is_closing() and kind in ("saved", "partial"):
            # Its file is written and its record is in memory; the final
            # save must still keep it (see AppController.shutdown).
            self.saved_while_closing.add(key)
        stale = (attempt is not None
                 and attempt < self._attempt_seen.get(task_id, attempt))
        if not stale:
            self.note_attempt(data)
        owned = self._settle_batch_member(data, kind)
        if stale:
            return
        if not owned:
            if self._open_batch_count:
                self._early_terminals[key] = (kind, data)
            else:
                self._notify_nonmember(kind, data)
        title = data.get("title", "")
        if not title and ":" in (task_id or ""):
            title = task_id.rsplit(":", 1)[0]
        self._settle(title, task_id, failed=kind in ("failed", "cancelled"))

    def _notify_nonmember(self, kind, data) -> None:
        """The per-chapter notification of a download in no batch."""
        title = data.get("title", "")
        if kind == "saved":
            self._notifier.add(
                "download", f"Downloaded {title} Ch. {data.get('chapter', '')}")
        elif kind == "partial":
            # The pipeline added the partial warning itself.
            self._notifier.changed()
        elif kind == "failed":
            self._notifier.error(f"Failed: {title}", data.get("error", "Unknown"))

    def note_attempt(self, data) -> None:
        task_id, attempt = data.get("task_id"), data.get("attempt")
        if task_id and attempt is not None and \
                attempt > self._attempt_seen.get(task_id, -1):
            self._attempt_seen[task_id] = attempt

    # ── batches ─────────────────────────────────────────────────────

    def begin_download_batch(self) -> int:
        """Open a batch for one request's admission; members are added
        with :meth:`add_batch_member`, then :meth:`end_download_batch`."""
        batch_id = next(self._batch_ids)
        self._download_batches[batch_id] = {
            "label": "", "open": True, "members": set(), "pending": set(),
            "saved": 0, "partial": 0, "failed": 0, "cancelled": 0,
            "detailed": 0, "last": None,
        }
        self._open_batch_count += 1
        return batch_id

    def add_batch_member(self, batch_id, task_id, attempt) -> None:
        """``attempt`` of ``task_id`` was admitted for this batch. An
        attempt has one owner: one already in a batch stays there. The
        admission also makes it the chapter's newest attempt, whatever
        order its own events arrive in."""
        self.note_attempt({"task_id": task_id, "attempt": attempt})
        batch = self._download_batches.get(batch_id)
        key = (task_id, attempt)
        if batch is None or key in self._batch_of:
            return
        self._batch_of[key] = batch_id
        batch["members"].add(key)
        batch["pending"].add(key)
        # Ended before it was added: settle it now, as a member.
        early = self._early_terminals.pop(key, None)
        if early is not None:
            self._settle_batch_member(early[1], early[0])

    def end_download_batch(self, batch_id, label="") -> None:
        batch = self._download_batches.get(batch_id)
        if batch is not None:
            batch["label"] = label
            batch["open"] = False
        self._open_batch_count = max(0, self._open_batch_count - 1)
        if not self._open_batch_count:
            # Ends no admission claimed were lone downloads after all.
            early, self._early_terminals = self._early_terminals, {}
            for kind, data in early.values():
                self._notify_nonmember(kind, data)
        if batch is None:
            return
        if not batch["members"]:
            self._download_batches.pop(batch_id, None)
            return
        self._finish_batch_if_done(batch_id)

    def _settle_batch_member(self, data, kind) -> bool:
        """Settle the batch member this terminal event belongs to, once,
        with its batch's own notifications (the first failures keep a
        detailed entry). Returns whether the attempt belongs to a batch."""
        task_id, attempt = data.get("task_id"), data.get("attempt")
        key = (task_id, attempt)
        batch_id = self._batch_of.get(key)
        if batch_id is None and attempt is not None:
            # Registered by a caller that could not name the attempt.
            batch_id = self._batch_of.get((task_id, None))
            key = (task_id, None) if batch_id is not None else key
        if batch_id is None:
            return False
        batch = self._download_batches.get(batch_id)
        if batch is None or key not in batch["pending"]:
            return True   # already settled: terminal once
        batch["pending"].discard(key)
        batch[kind] += 1
        batch["last"] = (kind, data)
        if kind == "failed" and batch["detailed"] < BATCH_DETAILED_ERRORS:
            batch["detailed"] += 1
            self._notifier.error(f"Failed: {data.get('title', '')}",
                                 data.get("error", "Unknown"))
        self._finish_batch_if_done(batch_id)
        return True

    def _finish_batch_if_done(self, batch_id) -> None:
        """When a closed batch has nothing pending: one summary (a lone
        chapter keeps its ordinary wording; all cancelled says nothing)."""
        batch = self._download_batches.get(batch_id)
        if batch is None or batch["open"] or batch["pending"]:
            return
        self._download_batches.pop(batch_id, None)
        for key in batch["members"]:
            self._batch_of.pop(key, None)
        if self._is_closing():
            return
        saved, partial, failed = batch["saved"], batch["partial"], batch["failed"]
        if not (saved or partial or failed):
            return
        if len(batch["members"]) == 1:
            kind, data = batch["last"]
            if kind == "saved":
                self._notifier.add(
                    "download", f"Downloaded {data.get('title', '')} "
                                f"Ch. {data.get('chapter', '')}")
            else:
                # A failure already has its detailed notification; a
                # partial its warning from the pipeline.
                self._notifier.changed()
            return
        message = batch_summary(
            batch["label"] or "Downloads", saved, partial, failed,
            unlisted_failures=failed - batch["detailed"])
        self._notifier.add("warn" if failed else "download", message)
        self._toast(message, "warning" if failed else "success")
