"""The composition root of the Qt Quick interface's core: the event pump,
the background tasks, the notifier and the end of a run.

Everything here runs on the GUI thread. Worker threads publish on the
thread-safe event bus and never emit Qt signals; the pump handles their
events on the GUI thread. No exception leaves a timer slot (PySide6 6.8.0
reports it late, PYSIDE-2900): each slot catches and logs.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal

from ... import tracker_service
from ...counts import plural
from ...events import EventBus
from ...workers import check_failed_outright, source_hold_message
from ....chapters import chapter_value
from ....downloader.sources import _get_sources_from_manga
from ....perf import timed
from ..seams.primary_swap import PrimarySwap
from ..seams.undo import Undo
from .admission import Admission
from .auto_check import AutoCheck
from .batches import DownloadBatches
from .guard import guarded
from .new_chapters import NewChapters
from .notifier import Notifier
from .reload import Reloader
from .tasks import Tasks
from .tracker_requests import TrackerRequests

logger = logging.getLogger("memanga.gui.quick")

POLL_MS = 100
SHUTDOWN_WAIT_S = 10.0
QUIT_SAVE_S = 60.0
SHUTDOWN_STEP_S = 0.05
DRAIN_ROUNDS = 20
FLUSH_MS = 5000


def _listed_entry(chapter: Any) -> dict:
    """A chapter a check found, as the state keeps it."""
    return {
        "number": chapter.number,
        "title": getattr(chapter, "title", "") or "",
        "source": getattr(chapter, "source", ""),
        "source_url": getattr(chapter, "source_url", ""),
        "is_backup": getattr(chapter, "is_backup", False),
        "url": chapter.url,
        "group_ids": getattr(chapter, "group_ids", []),
        "group_names": getattr(chapter, "group_names", []),
    }


class EventPump(QObject):
    """Handles the event bus on the GUI thread, every ``POLL_MS``."""

    def __init__(self, events: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._events = events
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.tick)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def running(self) -> bool:
        return self._timer.isActive()

    def interval_ms(self) -> int:
        return self._timer.interval()

    def tick(self) -> int:
        """Handle the waiting events (at most ``EventBus.POLL_CAP``); returns
        how many. Never raises."""
        try:
            return self._events.poll()
        except Exception:
            logger.exception("Handling events failed")
            return 0

    def drain(self, rounds: int = DRAIN_ROUNDS) -> bool:
        """Tick until the queue is found empty (True) or ``rounds`` are used
        up (False)."""
        for _ in range(rounds):
            if self.tick() < EventBus.POLL_CAP:
                return True
        return False


class AppController(QObject):
    """The services of one run and what happens between them: events,
    notifications, toasts, timers, and the end of the run."""

    networkRecovered = Signal()

    def __init__(self, *, config: Any, state: Any, events: Any, worker: Any, network: Any,
                 trackers: Any, toasts: Any, parent: QObject | None = None,
                 clock: Callable[[], float] = time.time,
                 monotonic: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__(parent)
        self.config = config
        self.state = state
        state.hidden_groups = self._blocked_groups
        self.events = events
        self.worker = worker
        self.network = network
        # Hands each tracker request's results to whoever follows it. The
        # ``trackers`` setter binds it to the service, also to one set
        # after the controller is made (the launcher does that). The bus
        # holds this router's bound method: it is never replaced.
        self.tracker_requests = TrackerRequests(None)
        self.trackers = trackers
        self.toasts = toasts
        # The cover cache and service (`attach_covers`); None in tests.
        self.cover_cache = None
        self.covers = None
        self._on_covers_recovered: Callable[[], None] | None = None
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self.closing = False
        self._started = False
        self._shut_down = False
        self._work_outlived_shutdown = False
        # The save after the window closed failed (``shutdown``): the
        # launcher tells the user.
        self.last_save_failed = False
        self._subscriptions: list[tuple[str, Callable]] = []
        self.pump = EventPump(events, self)
        self.tasks = Tasks(events, worker)
        # The one undo offer of the window's toasts, and "Make primary".
        self.undo = Undo(toasts)
        self.primary_swap = PrimarySwap(self)
        self.notifier = Notifier(lambda: self.state, events)
        self.new_chapters = NewChapters(config_of=lambda: self.config,
                                        state_of=lambda: self.state)
        self.batches = DownloadBatches(notifier=self.notifier, toast=self.toast,
                                       is_closing=self.is_closing,
                                       settle=self.new_chapters.settle_new_chapter_download)
        self._subscribe("download_queued", self.batches.note_attempt)
        self._subscribe("download_started", self.batches.note_attempt)
        self._subscribe("download_complete", self.batches.on_download_complete)
        self._subscribe("download_error", self.batches.on_download_error)
        self._subscribe("download_cancelled", self.batches.on_download_cancelled)
        self._subscribe("source_hold", self.on_source_hold)
        self._subscribe("source_resumed", self.on_source_resumed)
        # Queues what a check found, after the controller's own handling.
        self.admission = Admission(self)
        self._subscribe("check_complete", self.on_check_complete)
        # After the row above: the controller writes last_check first.
        self.auto_check = AutoCheck(self, self)
        # The in-app daily check (``launch`` builds it once the shell's
        # check action exists); None in tests.
        self.daily_check = None
        self._subscribe("check_complete", self.auto_check.on_check_complete)
        self._subscribe("check_progress", self.auto_check.on_check_progress)
        self._on_recovered = self.auto_check.on_network_recovered
        self.networkRecovered.connect(self._on_recovered)
        self._subscribe("check_error", self.on_check_error)
        self._subscribe("kindle_sent", self.on_kindle_sent)
        self._subscribe("kindle_skipped", self.on_kindle_skipped)
        self._subscribe("kindle_error", self.on_kindle_error)
        self._subscribe(tracker_service.EVENT_FINISHED, self.on_tracker_sync_finished)
        self._subscribe(tracker_service.EVENT_ACCOUNTS_CHANGED,
                        self.on_tracker_accounts_changed)
        self._subscribe(tracker_service.EVENT_REQUEST, self.tracker_requests.on_request)
        self._subscribe("network_online", self.on_network_recovered)
        # Said once per session: a new sign-in needed, an internal error.
        self._tracker_seen: set = set()
        self._tracker_timer = self._single_shot(self._drain_timer)
        self._tracker_start_timer = self._single_shot(self._drain_startup)
        self._tracker_online_timer = self._single_shot(self._drain_online)
        # Every view reads the config and the state again after they were
        # changed as a whole (`reload`); `launch` registers the views.
        self.reloader = Reloader(events)
        # The periodic state save, on a background writer.
        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(FLUSH_MS)
        self._flush_timer.timeout.connect(self.flush_tick)

    @property
    def trackers(self) -> Any:
        """The tracker service of the run, or None."""
        return self._trackers

    @trackers.setter
    def trackers(self, service: Any) -> None:
        self._trackers = service
        self.tracker_requests.use(service)

    def _single_shot(self, slot: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(slot)
        return timer

    def _subscribe(self, event: str, handler: Callable) -> None:
        self._subscriptions.append((event, handler))
        self.events.subscribe(event, handler)

    def is_closing(self) -> bool:
        return self.closing

    def attach_covers(self, covers: Any) -> None:
        """Use ``covers`` (a :class:`~.covers.Covers`): it fetches what the
        cache asks for, follows arrived and failed covers and rendered
        cover images, and runs the backfill after start and after the
        network returns."""
        self.covers = covers
        self._subscribe("cover_fetch_request", covers.on_cover_fetch_request)
        self._subscribe("cover_loaded", covers.on_cover_loaded)
        self._subscribe("cover_rendered", covers.on_cover_rendered)
        self._on_covers_recovered = covers.on_network_recovered
        self.networkRecovered.connect(self._on_covers_recovered)

    def reload(self, reason: str = "") -> int:
        """Every view reads the config and the state again (they were
        changed in place as a whole); returns how many refreshed. Nothing
        while closing."""
        if self.closing:
            return 0
        return self.reloader.run(reason)

    def on_reload(self, method: Callable[[], Any], order: int = 100) -> None:
        """Call the bound ``method`` on each reload, by ``order``."""
        self.reloader.register(method, order)

    def toast(self, text: str, kind: str = "info", duration: int | None = None) -> None:
        """A window-wide toast; nothing while closing. ``duration`` (ms)
        replaces the time the text and kind give."""
        if self.closing or self.toasts is None:
            return
        if duration is None:
            self.toasts.show(text, kind)
        else:
            self.toasts.show(text, kind, duration=duration)

    # ── events ──────────────────────────────────────────────────────

    def on_check_complete(self, data) -> None:
        with timed("gui.check_complete"):
            self._handle_check_complete(data)
        # Then what the check queues and its one toast (the widget's
        # Downloads page did this after the window's own handling).
        guarded(self.admission.on_check_complete)(data)

    def _blocked_groups(self) -> set:
        from ....scrapers.mangadex import removed_group_ids
        return removed_group_ids(self.config)

    def _sources_now(self, manga) -> set:
        """The addresses of a checked series' sources as saved now: they
        can be edited or swapped while a check runs."""
        saved = self.new_chapters.saved_entry(manga)
        return {source["url"] for source in _get_sources_from_manga(saved)}

    @staticmethod
    def _still_asked(manga, saved) -> bool:
        """Whether a check of ``manga`` began with the "I'm on chapter N" and
        the primary source that are ``saved`` now. One that began before they
        were edited says nothing about the new ones."""
        def asked(entry):
            sources = _get_sources_from_manga(entry)
            return (chapter_value(entry.get("external_threshold")),
                    sources[0]["url"] if sources else "")
        return asked(manga) == asked(saved)

    def _listed_numbers(self, title: str) -> set:
        return {entry["number"] for entry in self.state.get_available_chapters(title)}

    def _mark_read_rows(self, title: str, numbers: set) -> None:
        """Mark the new rows among ``numbers`` read elsewhere. An older row
        can have been marked unread by hand."""
        for number in numbers & self._listed_numbers(title):
            if not self.state.is_chapter_read(title, number):
                self.state.mark_external_chapter(title, number)

    def _handle_check_complete(self, data) -> None:
        if self.closing:
            # A result left over from before the stop: nothing is queued,
            # cached or recorded from it (the next check finds it again).
            return
        self.new_chapters.leave_out_read_elsewhere(data)
        results = data.get("results", [])
        correlated = data.get("request_id") is not None
        total_new = sum(len(r["chapters"]) for r in results)
        config_dirty = False

        for r in results:
            manga = r["manga"]
            title = manga.get("title", "")
            if not correlated:
                self.new_chapters.count_found(manga, r["chapters"], data)

            # Cache the primary source's list and what a backup adds to it,
            # so the Detail page can render every chapter as Read/Download
            # without re-scraping. Done for BOTH modes — lets users freely
            # toggle auto↔manual without losing visibility.
            all_chapters = r.get("all_chapters") or []
            on_backup = [c for c in r["chapters"] if getattr(c, "is_backup", False)]
            found = {c.number for c in on_backup}
            read = self.new_chapters.read_on_backup(
                manga, [c for c in r.get("only_on_backup") or [] if c.number not in found])
            listed = [_listed_entry(c) for c in all_chapters]
            before = self._listed_numbers(title)
            if listed or on_backup or before:
                self.state.set_available_chapters(
                    title, listed or None, [_listed_entry(c) for c in (*on_backup, *read)],
                    self._sources_now(manga) - {entry["source_url"] for entry in listed})
                self._mark_read_rows(title, {c.number for c in read} - before)

            # Resolve "I'm on chapter N" onboarding sentinel. Done after
            # caching available_chapters so we always have something to walk.
            # The sentinel goes once the source lists chapter N.
            saved = self.new_chapters.saved_entry(manga)
            threshold_raw = saved.get("external_threshold")
            if (threshold_raw is not None and all_chapters and not correlated
                    and not data.get("queue_all") and self._still_asked(manga, saved)
                    and self.new_chapters.resolve_external_threshold(
                        saved, threshold_raw, all_chapters)):
                config_dirty = True

        if correlated:
            return

        if config_dirty:
            # Persist the popped sentinels and the freshly-set last_chapter.
            self.config.set("manga", self.config.get("manga", []))
            self.config.save_later()

        if check_failed_outright(data):
            # Nothing was checked; the error is already reported. Keep
            # the last check (and "Synced …") as it was.
            return

        if total_new > 0 and not data.get("queue_all"):
            # An explicit download request's chapters are not "new"; its
            # admission and batch say what happened.
            self.notifier.add("check", f"Found {plural(total_new, 'new chapter')}")
        # No-news checks are silent — adding a "No new chapters found"
        # notification on every auto-check makes the bell badge bounce
        # back to "1" right after Mark all read.
        self.state.update_last_check(new_chapters=total_new)
        # Still nudge the interface so the "Synced just now" timestamp
        # refreshes even when there's nothing new.
        self.events.publish("check_complete_silent", {})
        # Tracker updates that are due go out after a library check.
        if self.trackers is not None:
            self.trackers.request_drain("check")

    def on_check_error(self, data) -> None:
        # Issue #107: a request_id marks a correlated background check
        # (the reader's prefetch fallback). Its initiator handles the outcome, so no
        # notification for a lookup the user never made.
        if data.get("request_id") is not None:
            return
        title = data.get("title", "")
        error = data.get("error", "Unknown")
        # Issue #342: a short line in the list, the full error behind
        # its Details button.
        self.notifier.error(f"Check failed: {title}", error)
        logger.error("Check failed: %s: %s", title, error)
        guarded(self.admission.on_check_error)(data)

    def on_source_hold(self, data) -> None:
        """A source asked us to wait: one notification per hold, saying
        how many chapters wait and how they continue."""
        if self.closing:
            # Its chapters were just dropped: none of them waits.
            return
        message = source_hold_message(data)
        self.notifier.add("warn", message)
        self.toast(message, "warning")

    def on_source_resumed(self, data) -> None:
        waiting = int(data.get("waiting") or 0)
        if waiting:
            self.toast(
                f"{data.get('host') or data.get('source')}: continuing "
                f"{plural(waiting, 'waiting chapter')}", "info")

    def on_kindle_sent(self, data) -> None:
        # Issue #338: with delete-after-send on, say what happened to the
        # local copy. A copy that couldn't be deleted is a warning with the reason
        # behind Details; the chapter was still sent.
        local_copy = data.get("local_copy")
        if local_copy == "kept":
            # Title and chapter, like the send-failure notification: the
            # short prefix leaves no room for a long file name.
            label = f"{data.get('title', '')} Ch. {data.get('chapter', '')}"
            self.notifier.error(f"Sent to Kindle; local copy not deleted: {label}",
                                data.get("delete_error") or "Unknown error",
                                ntype="warn")
            return
        name = str(data.get("path", "")).replace("\\", "/").rsplit("/", 1)[-1]
        message = f"Sent to Kindle: {name}"
        if local_copy == "deleted":
            message += " — local copy deleted"
        self.notifier.add("kindle", message)

    def on_kindle_error(self, data) -> None:
        # The chapter is saved but the e-mail failed (SMTP, auth, size);
        # without this the failure was only in the log.
        task_id = data.get("task_id", "")
        title, _, chapter = task_id.rpartition(":")
        label = f"{title} Ch. {chapter}" if title else task_id
        error = data.get("error", "Unknown")
        self.notifier.error(f"Not sent to Kindle: {label}", error)
        logger.error("Not sent to Kindle: %s: %s", label, error)

    def on_kindle_skipped(self, data) -> None:
        # Issues #340, #362: Kindle doesn't accept the saved format (an
        # image folder, CBZ or ZIP). The chapter is still downloaded; say why no book reaches
        # the Kindle.
        reason = data.get("reason") or "Its format can't be sent to Kindle."
        self.notifier.add(
            "warn",
            f"Not sent to Kindle: {data.get('title', '')} Ch. {data.get('chapter', '')} "
            f"— {reason} Choose PDF or EPUB in Settings to send to Kindle.",
        )

    def on_tracker_sync_finished(self, data) -> None:
        """A tracker job ended: show what needs the user (see
        tracker_service.notices) and arm the retry timer. The payload
        holds no secrets."""
        notes, toast = tracker_service.notices(data, self._tracker_seen)
        for ntype, message in notes:
            self.state.add_notification(ntype, message)
        if notes:
            self.notifier.changed()
        if toast:
            self.toast(toast, "warning")
        delay = tracker_service.timer_delay(data, self._clock())
        if delay is None:
            self._tracker_timer.stop()
        else:
            self._tracker_timer.start(int(delay * 1000))

    def on_tracker_accounts_changed(self, data) -> None:
        """A tracker was connected or disconnected in Settings. A new
        connection gets its own sign-in notice when it later needs one,
        and updates waiting for it go out (when auto-sync is on and
        something is due)."""
        if not isinstance(data, dict):
            return
        change = data.get("change")
        if change not in ("connected", "disconnected"):
            return  # a failed save changed no connection
        self._tracker_seen.discard(f"signin:{data.get('provider')}")
        if change == "connected" and self.trackers is not None:
            self.trackers.request_drain("connect")

    def on_network_recovered(self, _data=None) -> None:
        """Connectivity came back: say so, send the tracker updates that
        waited, and emit ``networkRecovered``.

        The automatic check (800 ms later, when ``gui.auto_check`` is on)
        and the cover backfill (500 ms later) are connected to
        ``networkRecovered``.
        """
        if self.closing:
            return
        self.toast("Back online", "success")
        self._tracker_online_timer.start(tracker_service.ONLINE_DELAY_MS)
        self.networkRecovered.emit()

    # ── timer slots (never raise) ───────────────────────────────────

    def _drain(self, reason: str) -> None:
        if self.closing or self.trackers is None:
            return
        try:
            self.trackers.request_drain(reason)
        except Exception:
            logger.exception("Starting the tracker updates (%s) failed", reason)

    def _drain_timer(self) -> None:
        self._drain("timer")

    def _drain_startup(self) -> None:
        self._drain("startup")

    def _drain_online(self) -> None:
        self._drain("online")

    def flush_tick(self) -> None:
        """Write the changes of the state in use on a background thread;
        returns at once."""
        try:
            self.state.flush_later()
        except Exception:
            logger.exception("Starting the periodic state save failed")

    # ── the run ─────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the pump, the network checks, the tracker start timer, the
        periodic save, the automatic and daily checks and the cover backfill
        timer.
        A second call does nothing."""
        if self._started:
            return
        self._started = True
        self.pump.start()
        if self.network is not None and self.config.get("gui.network_check", True):
            self.network.start()
        # Queued tracker updates that are due go out shortly after start.
        self._tracker_start_timer.start(tracker_service.START_DELAY_MS)
        self.state.batch_saves(True)
        self._flush_timer.start()
        self.auto_check.start()
        if self.daily_check is not None:
            self.daily_check.start()
        if self.covers is not None:
            self.covers.start()

    # ── closing (the close flow asks; ``shutdown`` ends) ────────────

    def download_work(self) -> dict:
        """The download work to ask about at close, after handling every
        event already published: a download request whose listing has
        finished has queued its chapters by then, so they are counted."""
        counts = self.worker.download_counts()
        while True:
            before = counts["listing"]
            self.pump.drain()
            counts = self.worker.download_counts()
            # Listings are added on this thread only: a handler that
            # added one during the polls keeps it counted.
            if counts["listing"] >= before:
                return counts

    def owned_settled(self) -> bool:
        """No chapter and no counted job left (read first), then every
        event they published handled: a tick that handled fewer than its
        cap found the queue empty."""
        if sum(self.owned_jobs()):
            return False
        return self.pump.tick() < EventBus.POLL_CAP

    def owned_jobs(self) -> tuple[int, int]:
        """(chapters, counted jobs) still running."""
        return tuple(self.worker.owned_jobs()) if self.worker is not None else (0, 0)

    def shutdown(self) -> None:
        """End the run: save, stop downloads, wait for owned work, stop
        everything, save once more. Asks nothing (the close flow asked
        before the window closed, and waited for the work then); every
        step runs even when an earlier one fails. A second call does
        nothing."""
        if self._shut_down:
            return
        self._shut_down = True
        # A pending deletion or tracker update is carried out first.
        self._step("ending the undo offer", self.undo.flush)
        self._step("saving the settings", self._save_config)
        self._step("saving the state", self._save_state)
        self.closing = True
        self._step("stopping downloads", self._stop_downloads)
        self._step("waiting for running work", self._wait_for_owned_work)
        # No event is handled after this point.
        self._step("stopping the event pump", self.pump.stop)
        self._step("stopping the timers", self._stop_timers)
        self._step("stopping the trackers", self._stop_trackers)
        self._step("the final save", self._final_save)
        self._step("stopping the worker", self._stop_worker)
        self._step("stopping the network checks", self._stop_network)
        self._step("unsubscribing", self._unsubscribe_all)

    @staticmethod
    def _step(name: str, fn: Callable[[], object]) -> None:
        try:
            fn()
        except Exception:
            logger.exception("Closing: %s failed", name)

    def _save_config(self) -> None:
        if not self.config.flush_pending(QUIT_SAVE_S):
            logger.error("The settings could not be saved to %s",
                         self.config.config_path.name)

    def _save_state(self) -> None:
        state = self.state
        if not state.load_error and not state.flush_pending(QUIT_SAVE_S):
            logger.error("The state could not be saved to %s", state.state_path.name)

    def _stop_downloads(self) -> None:
        if self.worker is not None:
            self.worker.stop_downloads()

    def _wait_for_owned_work(self) -> None:
        """Until no chapter and no counted job is left and their events are
        handled, at most ``SHUTDOWN_WAIT_S``."""
        deadline = self._monotonic() + SHUTDOWN_WAIT_S
        while True:
            jobs = self.owned_jobs()
            if sum(jobs) == 0 and self.pump.tick() < EventBus.POLL_CAP:
                return
            if self._monotonic() >= deadline:
                logger.warning("Closing without waiting longer: %d download(s) and "
                               "%d job(s) still running", jobs[0], jobs[1])
                self._work_outlived_shutdown = True
                return
            self._sleep(SHUTDOWN_STEP_S)

    def wait_for_jobs(self) -> None:
        """After ``shutdown``, until no chapter and no counted job is left,
        however long that takes: they may be saving, and the process ends
        soon after this. What they changed after the final save is saved."""
        while sum(self.owned_jobs()):
            self._sleep(SHUTDOWN_STEP_S)
        if self._work_outlived_shutdown:
            self._step("saving the settings of late work", self._save_config)
            self._step("saving the state of late work", self._save_state)

    def _stop_timers(self) -> None:
        """The controller's own timers. Tracker work stops between series;
        no periodic writer starts after the final save."""
        for timer in (self._tracker_timer, self._tracker_start_timer,
                      self._tracker_online_timer, self._flush_timer):
            timer.stop()
        self.state.batch_saves(False)
        self.auto_check.stop()
        if self.daily_check is not None:
            self.daily_check.stop()
        if self.covers is not None:
            self.covers.stop()

    def _stop_trackers(self) -> None:
        self.tracker_requests.close()
        if self.trackers is not None:
            self.trackers.shutdown()

    def _final_save(self) -> None:
        """Wait up to ``QUIT_SAVE_S`` for a slow disk; a save that failed
        ends the wait at once."""
        state = self.state
        if not state.load_error and not state.flush_pending(QUIT_SAVE_S):
            self.last_save_failed = True
            logger.error("The last changes could not be saved to %s", state.state_path.name)
            late = len(self.batches.saved_while_closing)
            if late:
                # Their records were in the changes that were not saved.
                logger.error("%d chapter(s) finished downloading while closing; their "
                             "files are saved but that was not recorded", late)

    def _stop_worker(self) -> None:
        if self.worker is not None:
            self.worker.shutdown()

    def _stop_network(self) -> None:
        if self.network is not None:
            self.network.stop()

    def _unsubscribe_all(self) -> None:
        for event, handler in self._subscriptions:
            self.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        self.tasks.close()
