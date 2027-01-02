"""Tests for memanga.gui.workers.BackgroundWorker."""

from __future__ import annotations

import dataclasses
import threading
import pytest

from memanga.email_settings import EmailSettings


@pytest.fixture
def worker(event_bus):
    from memanga.gui.workers import BackgroundWorker
    w = BackgroundWorker(event_bus)
    yield w
    w.shutdown()


class TestWorkerLifecycle:
    def test_construct(self, worker):
        assert worker._max_concurrent_downloads >= 1

    def test_submit_task_returns_future(self, worker):
        called = []
        fut = worker.submit_task(lambda: called.append(1))
        fut.result(timeout=2)
        assert called == [1]


class TestPauseResume:
    def test_starts_not_paused(self, worker):
        assert worker.is_paused() is False

    def test_pause_sets_flag(self, worker):
        worker.pause_all()
        assert worker.is_paused() is True

    def test_resume_clears_flag(self, worker):
        worker.pause_all()
        worker.resume_all()
        assert worker.is_paused() is False


@pytest.fixture
def gated_downloads(monkeypatch, worker):
    """Patch the downloader with a fake that blocks until released,
    so tests can hold jobs "in flight" and observe real concurrency
    (in total and per chapter ``source``). Afterwards ``worker`` starts
    nothing more, and its started chapters end before the patch goes.
    """
    import time
    import memanga.downloader as dl

    class Harness:
        def __init__(self):
            self.gates: dict[str, threading.Event] = {}
            self.running: set[str] = set()
            self.max_running = 0
            self.by_source: dict[str, int] = {}
            self.max_by_source: dict[str, int] = {}
            # task id -> error raised once when that chapter's gate opens.
            self.defer: dict[str, Exception] = {}
            self._lock = threading.Lock()

        def release(self, *task_ids):
            for tid in task_ids:
                self.gates[tid].set()

        def release_all(self):
            for gate in self.gates.values():
                gate.set()

        def wait_for(self, predicate, timeout=5.0):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if predicate():
                    return True
                time.sleep(0.02)
            return predicate()

    h = Harness()

    def fake_download_chapter(manga, chapter, output_dir, output_format,
                               state, progress_callback=None,
                               naming_template=None, cancel_event=None,
                               **kwargs):
        tid = f"{manga['title']}:{chapter.number}"
        source = getattr(chapter, "source", "") or ""
        with h._lock:
            h.running.add(tid)
            h.max_running = max(h.max_running, len(h.running))
            h.by_source[source] = h.by_source.get(source, 0) + 1
            h.max_by_source[source] = max(h.max_by_source.get(source, 0),
                                          h.by_source[source])
        h.gates[tid].wait(timeout=10)
        with h._lock:
            h.running.discard(tid)
            h.by_source[source] -= 1
            error = h.defer.pop(tid, None)
        if error is not None:
            raise error
        return None

    monkeypatch.setattr(dl, "download_chapter", fake_download_chapter)
    yield h
    # A chapter that started once a gate opened would otherwise call the
    # next test's fake, before that test made its gates.
    worker.stop_downloads()
    h.release_all()
    assert h.wait_for(lambda: worker.owned_jobs()[0] == 0, timeout=10.0)


class TestPauseResumeQueue:
    """Issue #40 — Pause All / Resume All must hold the queue and then
    refill every free slot, without dropping queued items or breaching
    `_max_concurrent_downloads`.
    """

    def _queue(self, worker, harness, n, state):
        """Queue chapters M:1..M:n through the public API."""
        import types
        for i in range(1, n + 1):
            tid = f"M:{i}"
            harness.gates[tid] = threading.Event()
            worker.download_chapter(
                {"title": "M"}, types.SimpleNamespace(number=str(i)),
                "/tmp/out", "pdf", state,
            )

    def test_resume_refills_all_free_slots(self, worker, gated_downloads,
                                           state):
        # Everything queued while paused; resume must start a full
        # `_max_concurrent_downloads` batch, not just one job.
        worker.pause_all()
        self._queue(worker, gated_downloads, 4, state)
        assert len(worker._download_queue) == 4

        worker.resume_all()
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 2)
        assert len(worker._download_queue) == 2
        assert worker._active_downloads == 2
        gated_downloads.release_all()

    def test_toggle_while_in_flight_keeps_queue_and_cap(
            self, worker, gated_downloads, state):
        # Pause/resume while jobs are running used to release a slot no
        # job ever held — each toggle dequeued one extra item past the
        # concurrency cap, where a later Pause All could no longer hold
        # it ("the queue drops").
        self._queue(worker, gated_downloads, 6, state)
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 2)

        for _ in range(3):
            worker.pause_all()
            worker.resume_all()

        # Nothing new may start while both slots are taken.
        assert not gated_downloads.wait_for(
            lambda: len(gated_downloads.running) > 2, timeout=0.3)
        assert len(worker._download_queue) == 4
        assert worker._active_downloads == 2

        gated_downloads.release_all()
        assert gated_downloads.wait_for(
            lambda: len(worker._download_queue) == 0
            and worker._active_downloads == 0)
        assert gated_downloads.max_running == 2

    def test_pause_resume_drains_everything(self, worker, event_bus,
                                             gated_downloads, state):
        # Full reported flow: queue, pause, let in-flight finish,
        # resume — every chapter must still complete exactly once.
        completed = []
        event_bus.subscribe("download_complete",
                            lambda d: completed.append(d["task_id"]))
        self._queue(worker, gated_downloads, 5, state)
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 2)

        worker.pause_all()
        gated_downloads.release("M:1", "M:2")
        assert gated_downloads.wait_for(
            lambda: worker._active_downloads == 0)
        assert len(worker._download_queue) == 3  # queue held, not dropped

        worker.resume_all()
        gated_downloads.release_all()
        assert gated_downloads.wait_for(
            lambda: len(worker._download_queue) == 0
            and worker._active_downloads == 0)
        event_bus.poll()
        assert sorted(completed) == [f"M:{i}" for i in range(1, 6)]
        assert gated_downloads.max_running == 2


class TestDownloadScheduling:
    """Downloads run on their own pool up to the configured limit (1-8),
    at most DOWNLOADS_PER_SOURCE per source, through one admission path;
    each job gives back exactly its own slot."""

    @staticmethod
    def _queue(worker, harness, state, *specs, title="M", explicit=False):
        """Queue ``"<source>/<n>"`` chapters through the public API."""
        import types
        for spec in specs:
            source, _, number = spec.partition("/")
            tid = f"{title}:{number}"
            # A repeated request shares the chapter's gate.
            harness.gates.setdefault(tid, threading.Event())
            worker.download_chapter(
                {"title": title},
                types.SimpleNamespace(number=number, source=source),
                "/tmp/out", "pdf", state, explicit=explicit,
            )

    @staticmethod
    def _queued(worker):
        return [it["task_id"] for it in worker._download_queue]

    @staticmethod
    def _settled(worker, event_bus, errors, count):
        """Every job published its error and gave its slot back."""
        event_bus.poll()
        return len(errors) == count and worker._active_downloads == 0

    def _drained(self, worker, harness):
        harness.release_all()
        assert harness.wait_for(
            lambda: not worker._download_queue
            and worker._active_downloads == 0)
        assert worker._running_by_source == {}

    def test_check_completes_while_downloads_fill_the_limit(
            self, worker, event_bus, gated_downloads, state, monkeypatch):
        import time
        import memanga.downloader as downloader
        monkeypatch.setattr(
            downloader, "check_for_updates",
            lambda manga, _state, return_all=False, **kw:
                ([], []) if return_all else [])
        assert worker.set_max_concurrent_downloads(8) == 8
        self._queue(worker, gated_downloads, state,
                    *[f"s{i % 4}.test/{i}" for i in range(1, 9)])
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 8)

        done = []
        event_bus.subscribe("check_complete", lambda d: done.append(d))
        worker.check_updates([{"title": "Other", "status": "reading",
                               "source": "mock.test", "url": "u"}],
                             state, config=None, force=True)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not done:
            event_bus.poll()
            time.sleep(0.02)
        # Answered while all eight chapters still hold their threads.
        assert done and len(gated_downloads.running) == 8
        self._drained(worker, gated_downloads)

    def test_limit_above_three_is_honoured_across_sources(
            self, worker, event_bus, gated_downloads, state):
        completed = []
        event_bus.subscribe("download_complete",
                            lambda d: completed.append(d["task_id"]))
        worker.set_max_concurrent_downloads(8)
        specs = [f"s{i % 5}.test/{i}" for i in range(1, 16)]
        self._queue(worker, gated_downloads, state, *specs)
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 8)
        # Started means running: no job waits for a thread uncounted.
        assert worker._active_downloads == 8
        assert len(worker._download_queue) == 7
        self._drained(worker, gated_downloads)
        # A poll takes at most POLL_CAP events; fifteen jobs publish more.
        while event_bus.poll() == event_bus.POLL_CAP:
            pass
        assert sorted(completed) == sorted(f"M:{i}" for i in range(1, 16))
        assert gated_downloads.max_running == 8
        assert max(gated_downloads.max_by_source.values()) == 2

    def test_one_source_runs_two_at_most(self, worker, gated_downloads,
                                         state):
        worker.set_max_concurrent_downloads(8)
        self._queue(worker, gated_downloads, state,
                    *[f"one.test/{i}" for i in range(1, 7)])
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 2)
        assert not gated_downloads.wait_for(
            lambda: len(gated_downloads.running) > 2, timeout=0.3)
        assert self._queued(worker) == [f"M:{i}" for i in range(3, 7)]
        self._drained(worker, gated_downloads)
        assert gated_downloads.max_running == 2

    def test_busy_source_does_not_hold_back_others_and_keeps_order(
            self, worker, event_bus, gated_downloads, state):
        queued_events = []
        event_bus.subscribe("download_queued",
                            lambda d: queued_events.append(d["task_id"]))
        worker.set_max_concurrent_downloads(3)
        self._queue(worker, gated_downloads, state,
                    "a.test/1", "a.test/2", "a.test/3", "a.test/4",
                    "b.test/5", "b.test/6")
        # b's first chapter passes a's waiting ones.
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2", "M:5"})
        assert self._queued(worker) == ["M:3", "M:4", "M:6"]
        event_bus.poll()
        assert queued_events == ["M:3", "M:4", "M:6"]

        gated_downloads.release("M:1")   # a frees one: its next in line
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:2", "M:5", "M:3"})
        gated_downloads.release("M:5")   # b frees one; a is full
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:2", "M:3", "M:6"})
        assert self._queued(worker) == ["M:4"]
        self._drained(worker, gated_downloads)

    def test_pause_resume_fills_free_slots_by_source(
            self, worker, gated_downloads, state):
        worker.set_max_concurrent_downloads(4)
        worker.pause_all()
        self._queue(worker, gated_downloads, state,
                    "a.test/1", "a.test/2", "a.test/3", "b.test/4",
                    "b.test/5")
        assert not gated_downloads.wait_for(
            lambda: gated_downloads.running, timeout=0.3)
        worker.resume_all()
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2", "M:4", "M:5"})
        assert self._queued(worker) == ["M:3"]
        self._drained(worker, gated_downloads)

    def test_limit_changes_at_runtime(self, worker, gated_downloads, state):
        self._queue(worker, gated_downloads, state,
                    "a.test/1", "a.test/2", "b.test/3", "b.test/4",
                    "c.test/5", "c.test/6")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2"})
        # A raise starts queued chapters at once.
        assert worker.set_max_concurrent_downloads(5) == 5
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 5)
        # A cut stops nothing running and starts nothing new until
        # fewer than the limit run.
        assert worker.set_max_concurrent_downloads(1) == 1
        gated_downloads.release("M:1", "M:2", "M:3", "M:4")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:5"})
        assert not gated_downloads.wait_for(
            lambda: "M:6" in gated_downloads.running, timeout=0.3)
        gated_downloads.release("M:5")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:6"})
        self._drained(worker, gated_downloads)
        assert gated_downloads.max_running == 5

    @pytest.mark.parametrize("value, expected", [
        (0, 1), (-4, 1), (9, 8), (99, 8), ("6", 6), (3.7, 3),
        ("abc", 2), (None, 2), (float("nan"), 2), (float("inf"), 2),
    ])
    def test_limit_is_clamped(self, worker, value, expected):
        assert worker.set_max_concurrent_downloads(value) == expected
        assert worker.max_concurrent_downloads == expected

    def test_old_job_ending_keeps_its_replacements_flag(
            self, worker, event_bus, gated_downloads, state):
        # Cancelled while running, the chapter is requested again before
        # the old job ends; the old job's cleanup must leave the new one
        # cancellable and still deduplicated.
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        worker.cancel_download("M:1")
        worker.pause_all()
        self._queue(worker, gated_downloads, state, "a.test/1")
        replacement = worker.active_tasks["M:1"]
        assert not replacement.is_set()
        assert self._queued(worker) == ["M:1"]

        gated_downloads.release("M:1")   # the old job ends
        assert gated_downloads.wait_for(
            lambda: worker._active_downloads == 0)
        assert worker.active_tasks["M:1"] is replacement
        assert worker._running_by_source == {}
        # A third request is still a duplicate of the queued one.
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert self._queued(worker) == ["M:1"]

        worker.resume_all()
        assert gated_downloads.wait_for(
            lambda: "M:1" not in worker.active_tasks
            and worker._active_downloads == 0)
        self._drained(worker, gated_downloads)

    def test_import_failure_releases_each_slot_and_source(
            self, worker, event_bus, gated_downloads, state, monkeypatch):
        import sys
        errors = []
        event_bus.subscribe("download_error",
                            lambda d: errors.append(d["task_id"]))
        # `_download` imports this module when the job starts.
        monkeypatch.setitem(sys.modules, "memanga.gui.download_events", None)
        worker.set_max_concurrent_downloads(8)
        self._queue(worker, gated_downloads, state,
                    *[f"a.test/{i}" for i in range(1, 6)])
        # Five jobs of one source can only all end if each released its
        # source count.
        assert gated_downloads.wait_for(
            lambda: self._settled(worker, event_bus, errors, 5))
        assert sorted(errors) == [f"M:{i}" for i in range(1, 6)]
        assert worker._running_by_source == {}
        assert worker.active_tasks == {}

    def test_unexpected_job_error_is_reported_and_released(
            self, worker, event_bus, gated_downloads, state, monkeypatch):
        errors = []
        event_bus.subscribe("download_error",
                            lambda d: errors.append(d["task_id"]))

        def _boom(item):
            raise ValueError("bad options")

        monkeypatch.setattr(worker, "_download", _boom)
        self._queue(worker, gated_downloads, state, "a.test/1", "a.test/2",
                    "a.test/3")
        assert gated_downloads.wait_for(
            lambda: self._settled(worker, event_bus, errors, 3))
        assert worker._running_by_source == {} and worker.active_tasks == {}

    def test_refused_submission_gives_its_reservation_back(
            self, worker, gated_downloads, state, monkeypatch):
        def _refuse(*a, **k):
            raise RuntimeError("cannot schedule new futures after shutdown")

        monkeypatch.setattr(worker._download_pool, "submit", _refuse)
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert worker._active_downloads == 0
        assert worker._running_by_source == {}
        assert worker.active_tasks == {} and worker._download_queue == []

    def test_nothing_is_admitted_after_shutdown(self, worker,
                                                gated_downloads, state):
        worker.shutdown()
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert worker._download_queue == [] and worker.active_tasks == {}
        assert worker._active_downloads == 0


class TestDownloadSourceKey:
    def test_backup_chapter_keys_by_its_own_source(self):
        from memanga.chapters import Chapter, ChapterWithSource
        from memanga.gui.workers import download_source_key
        manga = {"title": "T", "sources": [
            {"source": "mangadex.org", "url": "https://mangadex.org/title/x"},
            {"source": "mangafire.to", "url": "https://mangafire.to/manga/x"}]}
        backup = ChapterWithSource(Chapter(number="3"), "WWW.MangaFire.to",
                                   "https://mangafire.to/manga/x",
                                   is_backup=True)
        primary = ChapterWithSource(Chapter(number="3"), "mangadex.org",
                                    "https://mangadex.org/title/x")
        assert download_source_key(manga, backup) == "mangafire:MangaFireScraper"
        assert download_source_key(manga, primary) == "mangadex:MangaDexScraper"

    def test_plain_chapter_uses_the_configured_primary(self):
        import types
        from memanga.gui.workers import download_source_key
        chapter = types.SimpleNamespace(number="1")
        new_format = {"title": "T", "sources": [
            {"url": "https://ww3.mangafreak.me/Manga/x"}]}
        legacy = {"title": "T", "source": "api.mangadex.org", "url": "u"}
        assert download_source_key(new_format, chapter) == (
            "mangafreak:MangaFreakScraper")
        # Domains of one scraper share one key.
        assert download_source_key(legacy, chapter) == download_source_key(
            {"title": "T", "source": "mangadex.org", "url": "u"}, chapter)

    def test_unknown_and_missing_sources(self):
        import types
        from memanga.gui.workers import download_source_key
        assert download_source_key(
            {"title": "T"}, types.SimpleNamespace(number="1",
                                                  source="Mock.Test")) == "mock.test"
        assert download_source_key(
            {"title": "T"}, types.SimpleNamespace(number="1")) == "unknown"


class TestSourceHolds:
    """A chapter deferred because its source asked us to wait goes back
    in the queue (identity, flag and order kept); its source is held while
    others go on, reopens at its time, and stops after three holds in a
    row until the user resumes it. Clock and timers are the test's own."""

    KEY = "a.test"
    _queue = staticmethod(TestDownloadScheduling._queue)

    @pytest.fixture
    def clock(self, monkeypatch):
        now = [500.0]
        monkeypatch.setattr("memanga.gui.workers._monotonic", lambda: now[0])
        return now

    @pytest.fixture
    def timers(self, monkeypatch):
        armed = []

        class _Timer:
            def __init__(self, delay, fn, args):
                self.delay, self.fn, self.args = delay, fn, args
                self.cancelled = False
                self.fired = False

            def cancel(self):
                self.cancelled = True

            def fire(self):
                self.fired = True
                self.fn(*self.args)

        def start(delay, fn, *args):
            timer = _Timer(delay, fn, args)
            armed.append(timer)
            return timer

        monkeypatch.setattr("memanga.gui.workers._start_timer", start)
        return armed

    @staticmethod
    def _refusal(seconds=120, host="img.a.test"):
        from memanga.downloader.errors import SourceUnavailableError
        return SourceUnavailableError(f"{host} asked to wait", host=host,
                                      retry_after=seconds)

    @staticmethod
    def _events(event_bus, *names):
        seen = {name: [] for name in names}
        for name in names:
            event_bus.subscribe(name, seen[name].append)
        return seen

    @staticmethod
    def _queued(worker):
        return [it["task_id"] for it in worker._download_queue]

    @staticmethod
    def _live(timers):
        """Timers still waiting to fire."""
        return [t for t in timers if not t.cancelled and not t.fired]

    def _hold_source_a(self, worker, harness, state):
        """a.test/1-3 and b.test/4-6 queued at limit 8; chapters 1 and 2
        of a.test are refused together."""
        worker.set_max_concurrent_downloads(8)
        self._queue(worker, harness, state, "a.test/1", "a.test/2",
                    "a.test/3", "b.test/4", "b.test/5", "b.test/6")
        assert harness.wait_for(
            lambda: harness.running == {"M:1", "M:2", "M:4", "M:5"})
        harness.defer["M:1"] = self._refusal()
        harness.defer["M:2"] = self._refusal()
        harness.release("M:1", "M:2")
        assert harness.wait_for(
            lambda: self._queued(worker)[:3] == ["M:1", "M:2", "M:3"]
            and worker._running_by_source.get(self.KEY) is None)

    def test_refusals_together_make_one_hold_and_others_go_on(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._events(event_bus, "source_hold", "download_error")
        self._hold_source_a(worker, gated_downloads, state)
        event_bus.poll()
        # One hold, one message, the chapters still in line with their flags.
        assert len(seen["source_hold"]) == 1
        hold = seen["source_hold"][0]
        assert hold["stopped"] is False and hold["host"] == "img.a.test"
        assert hold["seconds"] == 120 and hold["waiting"] == 3
        assert seen["download_error"] == []
        assert state.get_failed_chapters("M") == {}
        assert {"M:1", "M:2", "M:3"} <= set(worker.active_tasks)
        assert len(self._live(timers)) == 1
        assert self._live(timers)[0].delay == pytest.approx(120)
        # The other source keeps going; the held one starts nothing.
        gated_downloads.release("M:4")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:5", "M:6"})
        assert not gated_downloads.wait_for(
            lambda: "M:3" in gated_downloads.running, timeout=0.3)
        assert worker.held_sources()[self.KEY]["stopped"] is False

    def test_hold_reopens_at_its_time_and_ignores_stale_wakeups(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._events(event_bus, "source_resumed", "download_complete")
        self._hold_source_a(worker, gated_downloads, state)
        timer = self._live(timers)[0]
        key, gen, deadline = timer.args
        # A wake-up of an older hold, or one before its time, starts nothing.
        worker._on_hold_timer(key, gen - 1, deadline)
        timer.fire()
        assert self._queued(worker)[:3] == ["M:1", "M:2", "M:3"]
        clock[0] += 120
        self._live(timers)[-1].fire()
        assert gated_downloads.wait_for(
            lambda: "M:3" in gated_downloads.running)
        event_bus.poll()
        assert len(seen["source_resumed"]) == 1
        assert {"M:1", "M:2"} <= {d["task_id"] for d in seen["download_complete"]}

    @pytest.mark.parametrize("resume", ["resume_all", "request_again"])
    def test_three_holds_in_a_row_stop_until_resumed(
            self, worker, event_bus, gated_downloads, state, clock, timers,
            resume):
        seen = self._events(event_bus, "source_hold", "download_complete")
        worker.set_max_concurrent_downloads(8)
        self._queue(worker, gated_downloads, state, "a.test/1", "a.test/2")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2"})
        for cycle in range(3):
            gated_downloads.defer["M:1"] = self._refusal()
            gated_downloads.defer["M:2"] = self._refusal()
            if cycle == 0:
                gated_downloads.release("M:1", "M:2")
            else:
                clock[0] += 120
                self._live(timers)[-1].fire()
            assert gated_downloads.wait_for(
                lambda: self._queued(worker) == ["M:1", "M:2"]
                and worker._active_downloads == 0)
        event_bus.poll()
        assert [h["stopped"] for h in seen["source_hold"]] == [False, False, True]
        assert self._live(timers) == []   # no more probes
        clock[0] += 10_000
        assert not gated_downloads.wait_for(
            lambda: worker._active_downloads, timeout=0.3)
        if resume == "resume_all":
            assert not worker.is_paused()
            worker.resume_all()
        else:
            self._queue(worker, gated_downloads, state, "a.test/1",
                        explicit=True)
        assert gated_downloads.wait_for(
            lambda: not worker._download_queue and worker._active_downloads == 0)
        event_bus.poll()
        assert {"M:1", "M:2"} <= {d["task_id"] for d in seen["download_complete"]}
        assert worker.held_sources() == {}

    def test_saved_job_from_before_the_hold_does_not_end_the_run(
            self, worker, gated_downloads, state, clock, timers):
        worker.set_max_concurrent_downloads(8)
        self._queue(worker, gated_downloads, state, "a.test/1", "a.test/2")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2"})
        gated_downloads.defer["M:2"] = self._refusal()
        gated_downloads.release("M:2")
        assert gated_downloads.wait_for(lambda: self._queued(worker) == ["M:2"])
        gated_downloads.release("M:1")   # started before the hold; saved
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        assert worker._hold_strikes[self.KEY] == 1
        assert self.KEY in worker.held_sources()

    def test_cancel_a_held_chapter_settles_it(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._events(event_bus, "download_cancelled")
        self._hold_source_a(worker, gated_downloads, state)
        worker.cancel_download("M:3")
        event_bus.poll()
        assert [d["task_id"] for d in seen["download_cancelled"]] == ["M:3"]
        assert "M:3" not in worker.active_tasks
        assert "M:3" not in self._queued(worker)

    def test_deferred_job_cancelled_while_running_ends_cancelled(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._events(event_bus, "download_cancelled", "source_hold")
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        gated_downloads.defer["M:1"] = self._refusal()
        worker.cancel_download("M:1")
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        event_bus.poll()
        assert [d["task_id"] for d in seen["download_cancelled"]] == ["M:1"]
        assert seen["source_hold"] == []
        assert worker.active_tasks == {} and worker._download_queue == []

    def test_a_deferred_chapter_still_counts_for_its_series(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._events(event_bus, "download_settled")
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        gated_downloads.defer["M:1"] = self._refusal()
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(
            lambda: self._queued(worker) == ["M:1"]
            and worker._active_downloads == 0)
        assert worker.has_unfinished_downloads("M")
        event_bus.poll()
        assert seen["download_settled"] == []
        worker.cancel_download("M:1")
        assert not worker.has_unfinished_downloads("M")

    def test_shutdown_stops_the_wakeup(self, worker, gated_downloads, state,
                                       clock, timers):
        self._hold_source_a(worker, gated_downloads, state)
        timer = self._live(timers)[0]
        worker.shutdown()
        assert timer.cancelled
        clock[0] += 120
        timer.fire()   # a wake-up that raced the shutdown
        assert self._queued(worker)[:3] == ["M:1", "M:2", "M:3"]

    @pytest.mark.parametrize("seconds, start", [
        (7200, "img.a.test asked to wait 2 h."),
        # A wait too large to represent stops it too, never a 60 s retry.
        (float("inf"), "img.a.test asked to wait a long time."),
    ])
    def test_long_wait_stops_the_source_at_once(
            self, worker, event_bus, gated_downloads, state, clock, timers,
            seconds, start):
        from memanga.gui.workers import source_hold_message
        seen = self._events(event_bus, "source_hold")
        self._queue(worker, gated_downloads, state, "a.test/1", "a.test/2",
                    "a.test/3")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2"})
        gated_downloads.defer["M:1"] = self._refusal(seconds=seconds)
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: "M:1" in self._queued(worker))
        event_bus.poll()
        [hold] = seen["source_hold"]
        assert hold["stopped"] is True and self._live(timers) == []
        message = source_hold_message(hold)
        assert message.startswith(start)
        assert "Resume all" in message


class TestHoldLifetimeAndExplicitRequests:
    """A hold lives only while a chapter of its source is queued or
    running; Cancel all is one worker call; only a request the user made
    reopens a stopped source, and never lifts the host's own wait."""

    _queue = staticmethod(TestDownloadScheduling._queue)
    _refusal = staticmethod(TestSourceHolds._refusal)
    _events = staticmethod(TestSourceHolds._events)
    _queued = staticmethod(TestSourceHolds._queued)
    clock = TestSourceHolds.clock
    timers = TestSourceHolds.timers

    def _stop_source_a(self, worker, harness, state, *extra):
        """a.test/1 and 2 run (limit 2), a.test/3 and ``extra`` queue;
        chapter 1 is refused for two hours: a.test is stopped."""
        self._queue(worker, harness, state, "a.test/1", "a.test/2",
                    "a.test/3", *extra)
        assert harness.wait_for(lambda: harness.running == {"M:1", "M:2"})
        harness.defer["M:1"] = self._refusal(seconds=7200)
        harness.release("M:1")
        assert harness.wait_for(lambda: "M:1" in self._queued(worker))
        assert worker.held_sources()["a.test"]["stopped"] is True

    def test_cancel_all_is_atomic_and_leaves_no_hold(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._events(event_bus, "download_cancelled")
        self._stop_source_a(worker, gated_downloads, state)
        queued, running = worker.cancel_all()
        assert sorted(queued) == ["M:1", "M:3"] and running == ["M:2"]
        assert worker._download_queue == []
        assert set(worker.active_tasks) == {"M:2"}   # still running
        assert worker.active_tasks["M:2"].is_set()
        # The running chapter ends cancelled late; then nothing is left.
        gated_downloads.defer["M:2"] = InterruptedError("Download cancelled")
        gated_downloads.release("M:2")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        event_bus.poll()
        # One download_cancelled per chapter: queued ones from cancel_all,
        # the running one from its own stop.
        assert sorted(d["task_id"] for d in seen["download_cancelled"]) == [
            "M:1", "M:2", "M:3"]
        assert worker.held_sources() == {} and worker._hold_strikes == {}
        assert worker.active_tasks == {}

    def test_cancelling_the_last_queued_chapter_drops_the_hold(
            self, worker, gated_downloads, state, clock, timers):
        self._stop_source_a(worker, gated_downloads, state)
        gated_downloads.release("M:2")   # finishes normally
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        assert worker.held_sources()   # M:1 and M:3 still wait on it
        worker.cancel_download("M:1")
        assert worker.held_sources()
        worker.cancel_download("M:3")
        assert worker.held_sources() == {} and worker._hold_strikes == {}

    @pytest.mark.parametrize("explicit", [True, False])
    def test_new_chapter_reopens_a_stopped_source_only_when_asked_for(
            self, worker, event_bus, gated_downloads, state, clock, timers,
            explicit):
        seen = self._events(event_bus, "source_resumed", "download_queued")
        self._stop_source_a(worker, gated_downloads, state)
        gated_downloads.release("M:2")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        event_bus.poll()
        seen["download_queued"].clear()
        self._queue(worker, gated_downloads, state, "a.test/9",
                    explicit=explicit)
        event_bus.poll()
        if explicit:
            assert [d["source"] for d in seen["source_resumed"]] == ["a.test"]
            assert gated_downloads.wait_for(
                lambda: "M:3" in gated_downloads.running)
            assert "a.test" not in worker.held_sources()
        else:
            # A background or prefetch request leaves it stopped; its row
            # can say so (the queued event names the source).
            assert seen["source_resumed"] == []
            assert [d["source"] for d in seen["download_queued"]] == ["a.test"]
            assert [d["domain"] for d in seen["download_queued"]] == ["a.test"]
            assert worker.held_sources()["a.test"]["stopped"] is True
            assert not gated_downloads.wait_for(
                lambda: gated_downloads.running, timeout=0.3)

    def test_duplicate_request_reopens_only_when_asked_for(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        self._stop_source_a(worker, gated_downloads, state)
        self._queue(worker, gated_downloads, state, "a.test/3")   # prefetch-like
        assert worker.held_sources()["a.test"]["stopped"] is True
        self._queue(worker, gated_downloads, state, "a.test/3", explicit=True)
        assert "a.test" not in worker.held_sources()

    def test_explicit_request_leaves_a_finite_hold(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._events(event_bus, "source_resumed")
        self._queue(worker, gated_downloads, state, "a.test/1", "a.test/2")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2"})
        gated_downloads.defer["M:1"] = self._refusal(seconds=120)
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: "M:1" in self._queued(worker))
        self._queue(worker, gated_downloads, state, "a.test/9", explicit=True)
        event_bus.poll()
        assert seen["source_resumed"] == []
        assert worker.held_sources()["a.test"]["stopped"] is False
        assert self._queued(worker) == ["M:1", "M:9"]

    def test_explicit_request_after_cancel_all_gets_a_fresh_message(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        # The host's wait still runs: the new chapter is refused (here:
        # deferred again by the fake, as the shared request helper does
        # without sending anything) and the user is told again.
        seen = self._events(event_bus, "source_hold")
        self._stop_source_a(worker, gated_downloads, state)
        worker.cancel_all()
        gated_downloads.release("M:2")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        assert worker.held_sources() == {}
        gated_downloads.defer["M:9"] = self._refusal(seconds=7000)
        gated_downloads.gates["M:9"] = threading.Event()
        gated_downloads.gates["M:9"].set()
        self._queue(worker, gated_downloads, state, "a.test/9", explicit=True)
        assert gated_downloads.wait_for(lambda: self._queued(worker) == ["M:9"])
        event_bus.poll()
        assert [h["stopped"] for h in seen["source_hold"]] == [True, True]
        assert worker.held_sources()["a.test"]["stopped"] is True


class TestAttemptIdentity:
    """Each admission is one attempt with its own id on every event; a
    deferred chapter keeps its id, a new request after a cancel gets a new
    one."""

    _queue = staticmethod(TestDownloadScheduling._queue)
    _refusal = staticmethod(TestSourceHolds._refusal)
    clock = TestSourceHolds.clock
    timers = TestSourceHolds.timers

    @staticmethod
    def _record(event_bus):
        seen = []
        for name in ("download_queued", "download_started",
                     "download_progress", "download_complete",
                     "download_error", "download_cancelled"):
            event_bus.subscribe(name, lambda d, n=name: seen.append((n, d)))
        return seen

    def test_events_carry_the_admission_attempt(
            self, worker, event_bus, gated_downloads, state):
        seen = self._record(event_bus)
        worker.pause_all()
        self._queue(worker, gated_downloads, state, "a.test/1")
        first = worker.last_admitted_attempt("M:1")
        assert first is not None
        assert worker.last_admitted_attempt("M:2") is None
        # A duplicate admits nothing.
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert worker.last_admitted_attempt("M:1") is None
        worker.resume_all()
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        event_bus.poll()
        names = [n for n, _ in seen]
        assert names[0] == "download_queued" and names[-1] == "download_complete"
        assert "download_started" in names
        assert {d.get("attempt") for _, d in seen} == {first}

    def test_deferral_keeps_the_attempt_and_a_new_request_gets_a_new_one(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        seen = self._record(event_bus)
        self._queue(worker, gated_downloads, state, "a.test/1")
        first = worker.last_admitted_attempt("M:1")
        assert gated_downloads.wait_for(lambda: "M:1" in gated_downloads.running)
        gated_downloads.defer["M:1"] = self._refusal(seconds=120)
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(
            lambda: [it["task_id"] for it in worker._download_queue] == ["M:1"])
        worker.cancel_download("M:1")
        self._queue(worker, gated_downloads, state, "a.test/1")
        second = worker.last_admitted_attempt("M:1")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        event_bus.poll()
        assert second is not None and second > first
        # Started directly, then deferred: its one queued event is the
        # requeue, under the same attempt.
        assert [d["attempt"] for n, d in seen if n == "download_queued"] == [first]
        assert [d["attempt"] for n, d in seen
                if n == "download_cancelled"] == [first]
        assert [d["attempt"] for n, d in seen
                if n == "download_started"] == [first, second]

    def test_reporter_carries_the_attempt(self, event_bus):
        import threading as _threading
        import types
        from memanga.gui.download_events import GuiChapterReporter
        seen = []
        event_bus.subscribe("download_started", seen.append)
        event_bus.subscribe("download_progress", seen.append)
        reporter = GuiChapterReporter(
            event_bus, "M:1", {"title": "M"}, types.SimpleNamespace(number="1"),
            _threading.Event(), attempt=7)
        reporter.downloading(None)
        reporter.progress(1, 2)
        event_bus.poll()
        assert [d["attempt"] for d in seen] == [7, 7]


class TestAdmissionMessage:
    @pytest.mark.parametrize("args, kwargs, expected", [
        ((293,), dict(already_queued=5, saved=2, listed=300),
         "Queued 293 chapters. 5 already in the queue, 2 already saved."),
        ((298,), dict(saved=2, listed=300), "Queued 298 chapters. 2 already saved."),
        ((0,), dict(already_queued=104, saved=3),
         "Nothing new to queue. 104 already in the queue, 3 already saved."),
        ((0,), dict(saved=107, listed=107),
         "All 107 listed chapters are already saved."),
        ((0,), dict(saved=2, listed=2), "All 2 listed chapters are already saved."),
        ((0,), dict(saved=1, listed=1), "The listed chapter is already saved."),
        ((0,), dict(), "No chapters to download"),
        ((107,), dict(again=107), "Queued 107 chapters to download again."),
        ((1,), dict(again=1), "Queued 1 chapter to download again."),
        ((2,), dict(again=2), "Queued 2 chapters to download again."),
        # Only chapters that were saved are "again".
        ((2,), dict(again=1), "Queued 2 chapters, 1 to download again."),
        ((3,), dict(again=1), "Queued 3 chapters, 1 to download again."),
        ((1,), dict(again=0), "Queued 1 chapter."),
        ((2,), dict(), "Queued 2 chapters."),
        # Retry while the failed chapter is already queued: nothing new,
        # never "no failed chapters".
        ((0,), dict(retry_failed=True, already_queued=1),
         "Nothing new to retry. 1 already in the queue."),
        ((0,), dict(retry_failed=True, not_queued=1),
         "Nothing new to retry. 1 not queued."),
        ((0,), dict(retry_failed=True, already_queued=1, not_queued=1,
                    not_listed=2),
         "Nothing new to retry. 2 not listed by the source. "
         "1 already in the queue, 1 not queued."),
        ((3,), dict(retry_failed=True, not_listed=1),
         "Retrying 3 failed chapters. 1 not listed by the source."),
        ((1,), dict(retry_failed=True), "Retrying 1 failed chapter."),
        ((2,), dict(retry_failed=True), "Retrying 2 failed chapters."),
        ((0,), dict(retry_failed=True, not_listed=2),
         "No failed chapters to retry. 2 not listed by the source."),
        ((5,), dict(explicit=False, selected=5), "Found 5 new chapters. Queued 5."),
        ((1,), dict(explicit=False, selected=1), "Found 1 new chapter. Queued 1."),
        ((2,), dict(explicit=False, selected=2), "Found 2 new chapters. Queued 2."),
        ((1,), dict(not_queued=2), "Queued 1 chapter. 2 not queued."),
    ])
    def test_message(self, args, kwargs, expected):
        from memanga.gui.workers import admission_message
        assert admission_message(*args, **kwargs) == expected

    @pytest.mark.parametrize("counts, expected", [
        (dict(saved=280, partial=3, failed=17, unlisted_failures=12),
         "One Piece: 280 saved, 3 partial, 17 failed (12 failures without "
         "their own notification; see the Downloads page or 'memanga failed')"),
        (dict(failed=6, unlisted_failures=1),
         "One Piece: 6 failed (1 failure without its own notification; see the "
         "Downloads page or 'memanga failed')"),
        (dict(failed=7, unlisted_failures=2),
         "One Piece: 7 failed (2 failures without their own notification; see the "
         "Downloads page or 'memanga failed')"),
        (dict(saved=41), "One Piece: 41 saved"),
    ])
    def test_batch_summary(self, counts, expected):
        from memanga.gui.workers import batch_summary
        assert batch_summary("One Piece", **counts) == expected


class TestSourceHoldMessage:
    @pytest.mark.parametrize("data, expected", [
        ({"host": "x.test", "waiting": 5, "seconds": 120, "stopped": False},
         "x.test asked to wait 2 min. 5 chapters are waiting and will "
         "continue by themselves."),
        ({"host": "x.test", "waiting": 5, "seconds": 120, "stopped": True},
         "x.test keeps limiting requests. 5 chapters are waiting. Press "
         "Resume all on the Downloads page, or Download all again, to try "
         "again."),
        ({"host": "x.test", "waiting": 1, "seconds": 120, "stopped": True},
         "x.test keeps limiting requests. 1 chapter is waiting. Press "
         "Resume all on the Downloads page, or Download all again, to try "
         "again."),
        ({"host": "x.test", "waiting": 1, "seconds": 45, "stopped": False},
         "x.test asked to wait 45 s. 1 chapter is waiting and will "
         "continue by itself."),
        ({"host": "x.test", "waiting": 2, "seconds": 45, "stopped": False},
         "x.test asked to wait 45 s. 2 chapters are waiting and will "
         "continue by themselves."),
    ])
    def test_message(self, data, expected):
        from memanga.gui.workers import source_hold_message
        assert source_hold_message(data) == expected


class TestPartialDownload:
    """Partial-chapter tolerance (issue #86): the worker forwards the
    config-derived settings to the downloader and surfaces the accepted
    partial in the download_complete event."""

    def test_partial_info_forwarded_and_surfaced(
            self, worker, event_bus, monkeypatch, tmp_path, state):
        import types
        import time
        import memanga.downloader as dl

        seen_kwargs = {}

        def fake_download_chapter(manga, chapter, output_dir, output_format,
                                   state, progress_callback=None,
                                   naming_template=None, cancel_event=None,
                                   allow_partial=False, partial_threshold=0.0,
                                   on_partial=None, **kwargs):
            seen_kwargs["allow_partial"] = allow_partial
            seen_kwargs["partial_threshold"] = partial_threshold
            # Simulate an accepted partial download.
            if on_partial is not None:
                on_partial([6], 40)
            return tmp_path / "out.pdf"

        monkeypatch.setattr(dl, "download_chapter", fake_download_chapter)

        completed = []
        event_bus.subscribe("download_complete", lambda d: completed.append(d))

        worker.download_chapter(
            {"title": "Vinland Saga"}, types.SimpleNamespace(number="71"),
            str(tmp_path), "pdf", state,
            allow_partial=True, partial_threshold=5,
        )

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not completed:
            event_bus.poll()
            time.sleep(0.02)

        assert seen_kwargs == {"allow_partial": True, "partial_threshold": 5}
        assert completed and completed[0].get("partial") == {
            "failed_pages": [6], "total": 40}
        assert completed[0].get("source") == "unknown"
        # The shared pipeline recorded the partial before the event.
        record = state.get_partial_chapter("Vinland Saga", "71")
        assert record["failed_pages"] == [6]
        assert state.is_chapter_downloaded("Vinland Saga", "71")


class TestBackupFirst:
    """Backup-first parity with the CLI (issue #86): when a primary
    download fails and the manga has a backup source, the worker prefers
    a *complete* backup download over keeping a primary partial. Only if
    the backup also fails does partial tolerance salvage the best partial
    (backup first, then primary) within threshold."""

    # Manga with a real backup source configured (sources array, len 2).
    _MANGA = {
        "title": "Vinland Saga",
        "sources": [
            {"url": "https://primary.test/vs", "source": "primary.test"},
            {"url": "https://backup.test/vs", "source": "backup.test"},
        ],
    }

    def _run(self, worker, event_bus, monkeypatch, fake_dl,
             allow_partial, partial_threshold, tmp_path, state):
        """Drive a single download through the worker with a faked
        downloader + backup lookup; return (completes, errors, cancels)."""
        import types
        import time
        import memanga.downloader as dl

        # Backup lookup returns a chapter tagged as backup so the fake
        # downloader can tell primary and backup attempts apart.
        backup_ch = types.SimpleNamespace(
            number="71", url="https://backup.test/vs/71",
            source="backup.test", is_backup=True)
        monkeypatch.setattr(
            dl, "_find_chapter_on_backup",
            lambda manga, num, state=None: backup_ch)
        monkeypatch.setattr(dl, "download_chapter", fake_dl)

        completes, errors, cancels = [], [], []
        event_bus.subscribe("download_complete", lambda d: completes.append(d))
        event_bus.subscribe("download_error", lambda d: errors.append(d))
        event_bus.subscribe("download_cancelled", lambda d: cancels.append(d))

        chapter = types.SimpleNamespace(number="71", url="https://primary.test/vs/71")
        worker.download_chapter(
            self._MANGA, chapter, str(tmp_path), "pdf", state,
            allow_partial=allow_partial, partial_threshold=partial_threshold)

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not (completes or errors or cancels):
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        return completes, errors, cancels

    def test_primary_error_backup_complete_no_partial(
            self, worker, event_bus, monkeypatch, tmp_path, state):
        # Primary raises; backup delivers a complete chapter → completes
        # from backup with no partial warning.
        from memanga.downloader import DownloaderError

        def fake_dl(manga, chapter, output_dir, output_format, state=None,
                    on_partial=None, **kw):
            if not getattr(chapter, "is_backup", False):
                raise DownloaderError("primary boom",
                                      failed_pages=[3], total_pages=10)
            return tmp_path / "backup.pdf"  # complete, no on_partial

        completes, errors, cancels = self._run(
            worker, event_bus, monkeypatch, fake_dl,
            allow_partial=True, partial_threshold=5, tmp_path=tmp_path,
            state=state)

        assert not errors and not cancels
        assert len(completes) == 1
        assert completes[0].get("from_backup") is True
        assert "partial" not in completes[0]

    def test_primary_partial_still_prefers_complete_backup(
            self, worker, event_bus, monkeypatch, tmp_path, state):
        # Even when the primary *could* have been kept as a partial within
        # threshold, the presence of a backup means the primary is tried
        # with partial disabled first, so it errors and the complete
        # backup wins.
        from memanga.downloader import DownloaderError

        seen = {"primary_allow_partial": None}

        def fake_dl(manga, chapter, output_dir, output_format, state=None,
                    allow_partial=False, on_partial=None, **kw):
            if not getattr(chapter, "is_backup", False):
                seen["primary_allow_partial"] = allow_partial
                raise DownloaderError("primary incomplete")
            return tmp_path / "backup.pdf"

        completes, errors, cancels = self._run(
            worker, event_bus, monkeypatch, fake_dl,
            allow_partial=True, partial_threshold=90, tmp_path=tmp_path,
            state=state)

        # Primary was attempted with partial disabled (backup exists).
        assert seen["primary_allow_partial"] is False
        assert not errors and len(completes) == 1
        assert completes[0].get("from_backup") is True
        assert "partial" not in completes[0]

    def test_backup_partial_under_threshold_kept_from_backup(
            self, worker, event_bus, monkeypatch, tmp_path, state):
        # Primary fails, backup can't complete either, but the backup
        # partial is within threshold → keep the backup partial.
        from memanga.downloader import DownloaderError

        def fake_dl(manga, chapter, output_dir, output_format, state=None,
                    allow_partial=False, on_partial=None, **kw):
            if not getattr(chapter, "is_backup", False):
                raise DownloaderError("primary boom")
            if not allow_partial:
                raise DownloaderError("backup incomplete")  # complete attempt
            if on_partial is not None:
                on_partial([4], 20)  # 5% missing, within threshold
            return tmp_path / "backup_partial.pdf"

        completes, errors, cancels = self._run(
            worker, event_bus, monkeypatch, fake_dl,
            allow_partial=True, partial_threshold=10, tmp_path=tmp_path,
            state=state)

        assert not errors and len(completes) == 1
        assert completes[0].get("from_backup") is True
        assert completes[0].get("partial") == {"failed_pages": [4], "total": 20}

    def test_all_fail_over_threshold_errors(
            self, worker, event_bus, monkeypatch, tmp_path, state):
        # Primary fails, backup complete fails, and neither backup nor
        # primary partial is within threshold → download_error, and the
        # message names both sources.
        from memanga.downloader import DownloaderError

        def fake_dl(manga, chapter, output_dir, output_format, state=None,
                    allow_partial=False, on_partial=None, **kw):
            # Over-threshold partials raise from the real downloader; the
            # fake mimics that by always raising.
            raise DownloaderError("incomplete")

        completes, errors, cancels = self._run(
            worker, event_bus, monkeypatch, fake_dl,
            allow_partial=True, partial_threshold=1, tmp_path=tmp_path,
            state=state)

        assert not completes and not cancels
        assert len(errors) == 1
        assert "Primary" in errors[0]["error"] and "Backup" in errors[0]["error"]
        # One failure record, with the same text as the event.
        record = state.get_failed_chapters("Vinland Saga")["71"]
        assert record["error"] == errors[0]["error"]
        assert record["source"] == "unknown+backup.test"

    def test_partial_disabled_backup_complete_still_used(
            self, worker, event_bus, monkeypatch, tmp_path, state):
        # With partial tolerance off, a failing primary still falls back to
        # a *complete* backup (parity with the CLI multi-source backup),
        # but no partial is ever kept.
        from memanga.downloader import DownloaderError

        def fake_dl(manga, chapter, output_dir, output_format, state=None,
                    allow_partial=False, on_partial=None, **kw):
            if not getattr(chapter, "is_backup", False):
                raise DownloaderError("primary boom")
            if not allow_partial:
                return tmp_path / "backup.pdf"
            raise AssertionError("partial salvage must not run when disabled")

        completes, errors, cancels = self._run(
            worker, event_bus, monkeypatch, fake_dl,
            allow_partial=False, partial_threshold=0, tmp_path=tmp_path,
            state=state)

        assert not errors and len(completes) == 1
        assert completes[0].get("from_backup") is True
        assert "partial" not in completes[0]


class TestCancelFlags:
    def test_active_tasks_starts_empty(self, worker):
        assert worker.active_tasks == {}

    def test_cancel_download_unknown_is_noop(self, worker):
        worker.cancel_download("never-existed")


class TestDownloadChapter:
    def test_forwards_post_processing_config(self, worker, monkeypatch,
                                             state):
        import time
        import types
        from pathlib import Path
        import memanga.downloader as dl

        seen = {}

        def fake_download_chapter(manga, chapter, output_dir, output_format,
                                  **kwargs):
            seen.update(kwargs)
            return Path("/tmp/out/M/Chapter 1.cbz")

        monkeypatch.setattr(dl, "download_chapter", fake_download_chapter)

        post_processing = {
            "enabled": True,
            "command": "echo ok",
            "fail_on_error": True,
        }
        worker.download_chapter(
            {"title": "M"},
            types.SimpleNamespace(number="1"),
            "/tmp/out",
            "cbz",
            state,
            post_processing=post_processing,
        )

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not seen:
            time.sleep(0.02)

        assert seen["post_processing"] is post_processing

    def test_download_error_records_failed_chapter(self, worker, monkeypatch,
                                                   event_bus):
        import time
        import types
        import memanga.downloader as dl

        class FakeState:
            def __init__(self):
                self.failed = []

            def add_failed_chapter(self, *args, **kwargs):
                self.failed.append(args)

        def fake_download_chapter(manga, chapter, output_dir, output_format,
                                  **kwargs):
            raise dl.DownloaderError("post-processing command exited with code 3")

        monkeypatch.setattr(dl, "download_chapter", fake_download_chapter)

        errors = []
        event_bus.subscribe("download_error", errors.append)
        state = FakeState()
        chapter = types.SimpleNamespace(number="1", source="mock.test")

        worker.download_chapter(
            {"title": "M", "source": "mock.test"},
            chapter,
            "/tmp/out",
            "cbz",
            state,
            post_processing={
                "enabled": True,
                "command": "exit 3",
                "fail_on_error": True,
            },
        )

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not state.failed:
            time.sleep(0.02)
        event_bus.poll()

        assert state.failed == [
            ("M", "1", "mock.test",
             "post-processing command exited with code 3")
        ]
        assert errors


class TestWorkRoot:
    """Chapter downloads fetch into the library's work folder in the cache;
    the ``dl-*`` folders an earlier, killed run left there are removed once,
    in the background, before the folder is used."""

    def test_leftovers_are_removed_and_the_rest_is_kept(self, worker, tmp_path):
        import os

        root = tmp_path / "work" / "lib"
        (root / "dl-abc" / "sub").mkdir(parents=True)
        (root / "dl-abc" / "sub" / "page_000.jpg").write_bytes(b"x" * 64)
        (root / "dl-def").mkdir()
        (root / "dl-file").write_text("a file, not a folder", encoding="utf-8")
        (root / "other").mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("kept", encoding="utf-8")
        try:
            os.symlink(outside, root / "dl-link", target_is_directory=True)
            linked = True
        except (OSError, NotImplementedError):
            linked = False  # no link rights (Windows without developer mode)
        future = worker.use_work_root(root)
        assert future is not None
        future.result(timeout=10)
        names = sorted(p.name for p in root.iterdir())
        assert names == sorted(["dl-file", "other"] + (["dl-link"] if linked else []))
        assert (outside / "keep.txt").read_text(encoding="utf-8") == "kept"
        assert worker._work_root == root

    def test_the_folder_is_listed_before_it_is_used(self, worker, tmp_path, monkeypatch):
        import os

        root = tmp_path / "work"
        (root / "dl-old").mkdir(parents=True)
        listdir = os.listdir

        def listing_then_a_new_download(path):
            names = listdir(path)
            # Nothing of this run uses the folder until it is listed.
            assert worker._work_root is None
            (root / "dl-new").mkdir()
            return names

        monkeypatch.setattr(os, "listdir", listing_then_a_new_download)
        worker._sweep_work_root(root)
        monkeypatch.undo()
        assert sorted(p.name for p in root.iterdir()) == ["dl-new"]
        assert worker._work_root == root

    def test_a_missing_folder_is_made_and_an_unusable_one_is_not_used(self, worker,
                                                                      tmp_path):
        root = tmp_path / "cache" / "work" / "lib"
        worker._sweep_work_root(root)
        assert root.is_dir() and worker._work_root == root
        blocked = tmp_path / "a-file"
        blocked.write_text("x", encoding="utf-8")
        other = type(worker)(worker._events)
        try:
            other._sweep_work_root(blocked)
            assert other._work_root is None
        finally:
            other.shutdown()

    def test_downloads_get_the_work_root_once_it_is_set(self, worker, monkeypatch,
                                                        state, tmp_path):
        import types
        import memanga.downloader as dl

        calls = []
        done = threading.Event()

        def fake_download_chapter(manga, chapter, output_dir, output_format, **kwargs):
            calls.append(kwargs.get("work_root"))
            done.set()
            return tmp_path / "out" / "M" / f"Chapter {chapter.number}.cbz"

        monkeypatch.setattr(dl, "download_chapter", fake_download_chapter)

        def download(number):
            done.clear()
            worker.download_chapter({"title": "M"}, types.SimpleNamespace(number=number),
                                    str(tmp_path / "out"), "cbz", state)
            assert done.wait(10)

        download("1")
        root = tmp_path / "work"
        worker.use_work_root(root).result(timeout=10)
        download("2")
        assert calls == [None, root]

    def test_nothing_is_swept_after_shutdown(self, event_bus, tmp_path):
        from memanga.gui.workers import BackgroundWorker

        closed = BackgroundWorker(event_bus)
        closed.shutdown()
        assert closed.use_work_root(tmp_path / "work") is None
        assert not (tmp_path / "work").exists()


class TestPingSources:
    def test_dispatches_to_pool(self, worker, state, monkeypatch):
        # Patch requests.head so we don't hit the network.
        import requests
        import time
        from unittest.mock import MagicMock
        resp = MagicMock()
        resp.status_code = 200
        monkeypatch.setattr(requests, "head", lambda *a, **k: resp)

        worker.ping_sources(["mock.test"], state)
        # ping_sources runs on the shared pool, which then spins up its
        # own inner ThreadPoolExecutor — wait for the state update to
        # actually land. Polling with a short deadline keeps the test
        # fast on success without flaking on slow CI.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            h = state.get_source_health("mock.test")
            if h.get("status"):
                break
            time.sleep(0.05)
        h = state.get_source_health("mock.test")
        assert h.get("status") == "ok"


class TestCountChapters:
    """Lazy chapter-count probe used by the search page to show "47 ch"
    chips next to results so users can spot out-of-date sources at a
    glance.
    """

    def test_pool_matches_cli_bound(self, worker):
        # Issue #405: the app and `memanga search` share one bound.
        from memanga.search import CHAPTER_COUNT_WORKERS
        assert worker._count_pool._max_workers == CHAPTER_COUNT_WORKERS

    def test_publishes_event_with_count(self, event_bus, monkeypatch):
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)

        # Fake scraper that returns 5 chapters for any URL.
        class _Fake:
            def get_chapters(self, _url):
                return [object() for _ in range(5)]
        import memanga.scrapers as scr
        monkeypatch.setattr(scr, "get_scraper", lambda _d: _Fake())

        seen = []
        event_bus.subscribe("search_chapter_count", lambda d: seen.append(d))

        w.count_chapters("mangadex.org", "https://x/m")
        # Poll until the background task lands an event — pool has 3
        # workers and the count_chapters task races with sentinel-style
        # waits, so just spin-wait for the publish.
        import time
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not seen:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        assert seen and seen[0]["count"] == 5
        assert seen[0]["source"] == "mangadex.org"
        assert seen[0]["url"] == "https://x/m"

    def test_failure_publishes_minus_one(self, event_bus, monkeypatch):
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        # Disable retry back-off so the test doesn't sit through the
        # production 4 + 8 + 16 s wait waiting for each attempt to
        # fail. The retry behaviour itself is exercised by
        # test_retries_on_transient_failure below.
        w._COUNT_RETRY_DELAYS = ()

        class _Boom:
            def get_chapters(self, _url): raise IOError("network")
        import memanga.scrapers as scr
        monkeypatch.setattr(scr, "get_scraper", lambda _d: _Boom())

        seen = []
        event_bus.subscribe("search_chapter_count", lambda d: seen.append(d))
        w.count_chapters("mangadex.org", "https://x/m")
        import time
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not seen:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        assert seen and seen[0]["count"] == -1

    def test_retries_on_transient_failure(self, event_bus, monkeypatch):
        """A transient failure must be retried so the chip fills in
        once the source recovers, instead of staying blank after a
        single network blip.
        """
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        # Compress the retry schedule to keep the test fast.
        w._COUNT_RETRY_DELAYS = (0.05, 0.05)

        calls = {"n": 0}
        class _FlakyThenOk:
            def get_chapters(self, _url):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise IOError("transient")
                return [object() for _ in range(7)]
        import memanga.scrapers as scr
        monkeypatch.setattr(scr, "get_scraper", lambda _d: _FlakyThenOk())

        seen = []
        event_bus.subscribe("search_chapter_count", lambda d: seen.append(d))
        w.count_chapters("mangadex.org", "https://x/m")
        import time
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not seen:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        assert calls["n"] == 3, f"expected 3 attempts, got {calls['n']}"
        assert seen and seen[0]["count"] == 7

    def test_offline_is_noop(self, event_bus):
        from memanga.gui.workers import BackgroundWorker
        class _OfflineMon:
            is_online = False
        w = BackgroundWorker(event_bus)
        w.network = _OfflineMon()

        seen = []
        event_bus.subscribe("search_chapter_count", lambda d: seen.append(d))
        w.count_chapters("mangadex.org", "https://x/m")
        event_bus.poll()
        assert seen == []


class _RecordingCache:
    """Stand-in for CoverCache that records calls instead of touching
    disk or QPixmap."""

    def __init__(self):
        self.saved = {}
        self.failed = []

    def save_to_disk(self, url, content):
        self.saved[url] = content

    def mark_failed(self, url):
        self.failed.append(url)


class TestCoverPool:
    def test_covers_have_their_own_pool(self, event_bus):
        # Covers no longer queue behind downloads and checks on the
        # shared pool.
        from memanga.gui.workers import COVER_WORKERS, BackgroundWorker
        w = BackgroundWorker(event_bus)
        try:
            assert w._cover_pool is not w._pool
            assert w._cover_pool._max_workers == COVER_WORKERS == 4
        finally:
            w.shutdown()

    def test_shutdown_closes_the_cover_pool(self, event_bus):
        from memanga.gui.workers import BackgroundWorker
        w = BackgroundWorker(event_bus)
        w.shutdown()
        # Nothing is submitted after shutdown, and the pool refuses work.
        assert w.fetch_cover("https://covers.test/late.jpg") is None
        with pytest.raises(RuntimeError):
            w._cover_pool.submit(lambda: None)


class TestCoverFetch:
    """Issue #48 — MangaPill covers live on a hotlink-protected CDN
    that answers 403 (or an HTML block page) unless the request carries
    the site's Referer. The generic cover fetch must send the right
    Referer and must refuse to cache non-image bodies.
    """

    _CDN_URL = "https://cdn.readdetectiveconan.com/file/mangapill/i/580.webp"
    _WEBP_BYTES = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 16

    def test_mangapill_cdn_url_gets_referer(self):
        from memanga.gui.workers import cover_request_headers
        headers = cover_request_headers(self._CDN_URL)
        assert headers["Referer"] == "https://mangapill.com/"

    def test_unknown_host_gets_no_referer(self):
        from memanga.gui.workers import cover_request_headers
        headers = cover_request_headers(
            "https://uploads.mangadex.org/covers/abc/def.512.jpg")
        assert "Referer" not in headers
        assert "User-Agent" in headers

    def test_mangadex_covers_get_the_client_user_agent(self):
        # MangaDex answers a browser identity with an HTML page (200),
        # so its covers never loaded; its scraper's agent gets the image.
        from memanga.gui.workers import BROWSER_USER_AGENT_SHORT, cover_request_headers
        from memanga.scrapers.mangadex import USER_AGENT
        for url in ("https://uploads.mangadex.org/covers/abc/def.256.jpg",
                    "https://mangadex.org/covers/abc/def.jpg"):
            assert cover_request_headers(url)["User-Agent"] == USER_AGENT
        # Other hosts, and look-alikes, keep the browser's.
        for url in (self._CDN_URL, "https://notmangadex.org/c.jpg",
                    "https://mangadex.org.example/c.jpg", "not a url"):
            assert cover_request_headers(url)["User-Agent"] == BROWSER_USER_AGENT_SHORT

    def test_mangahere_cdn_url_gets_referer(self):
        # Issue #174: fmcdn.mangahere.com answers a refererless request
        # with a 403 HTML page, so the cover stayed blank.
        from memanga.gui.workers import cover_request_headers
        headers = cover_request_headers(
            "https://fmcdn.mangahere.com/store/manga/8602/cover.jpg")
        assert headers["Referer"] == "https://www.mangahere.cc/"

    # looks_like_image now lives in memanga.scrapers.base and is pinned
    # down there (tests/scrapers/test_base_helpers.py). These only check
    # that the workers re-export still behaves for the cover fetch.
    def test_looks_like_image_accepts_magic_bytes(self):
        from memanga.gui.workers import looks_like_image
        assert looks_like_image(b"\xff\xd8\xff" + b"\x00" * 16)          # JPEG
        assert looks_like_image(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)     # PNG
        assert looks_like_image(self._WEBP_BYTES)                        # WEBP

    def test_looks_like_image_content_type_fallback(self):
        from memanga.gui.workers import looks_like_image
        # SVG has no magic number — trust the Content-Type header.
        assert looks_like_image(b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                                "image/svg+xml")

    def test_looks_like_image_rejects_html_and_empty(self):
        from memanga.gui.workers import looks_like_image
        assert not looks_like_image(b"<!DOCTYPE html><html>blocked",
                                    "text/html; charset=UTF-8")
        assert not looks_like_image(b"")

    def _run_fetch(self, worker, event_bus, monkeypatch, body, ctype,
                   headers=None):
        """Drive fetch_cover against a faked requests.Session; return the
        (recording cache, captured request headers, error events)."""
        import time

        response = _FakeCoverResponse(
            [body], {"Content-Type": ctype, **(headers or {})})
        sessions = _fake_cover_sessions(monkeypatch, response)

        errors = []
        event_bus.subscribe(
            "cover_loaded",
            lambda d: errors.append(d) if d.get("error") else None)

        cache = _RecordingCache()
        worker.fetch_cover(self._CDN_URL, cache=cache)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not (cache.saved or cache.failed):
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        captured = dict(sessions[0].kwargs.get("headers") or {}) if sessions else {}
        return cache, captured, errors

    def test_image_response_saved_with_referer(self, worker, event_bus,
                                               monkeypatch):
        cache, captured, errors = self._run_fetch(
            worker, event_bus, monkeypatch,
            self._WEBP_BYTES, "image/webp")
        assert captured.get("Referer") == "https://mangapill.com/"
        assert cache.saved == {self._CDN_URL: self._WEBP_BYTES}
        assert cache.failed == []
        assert errors == []

    def test_html_block_page_marks_failed(self, worker, event_bus,
                                          monkeypatch):
        # 200 + HTML must not reach the disk cache — a cached non-image
        # is never refetched and leaves the cover permanently blank.
        cache, _captured, errors = self._run_fetch(
            worker, event_bus, monkeypatch,
            b"<!DOCTYPE html><html>blocked</html>",
            "text/html; charset=UTF-8")
        assert cache.saved == {}
        assert cache.failed == [self._CDN_URL]
        assert errors and errors[0]["url"] == self._CDN_URL


    def test_refused_cover_marks_failed(self, worker, event_bus,
                                        monkeypatch):
        from memanga.gui.workers import COVER_MAX_BYTES
        cache, _captured, errors = self._run_fetch(
            worker, event_bus, monkeypatch, self._WEBP_BYTES, "image/webp",
            headers={"Content-Length": str(COVER_MAX_BYTES + 1)})
        assert cache.saved == {}
        assert cache.failed == [self._CDN_URL]
        assert errors and errors[0]["url"] == self._CDN_URL


class _FakeCoverResponse:
    """A streamed response: yields *chunks*, records what was read."""

    def __init__(self, chunks, headers=None, on_chunk=None):
        self._chunks = chunks
        self.headers = dict(headers or {})
        self._on_chunk = on_chunk
        self.iterated = False
        self.yielded = 0
        self.chunk_size = None
        self.closed = False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=None):
        self.iterated = True
        self.chunk_size = chunk_size
        for chunk in self._chunks:
            self.yielded += 1
            if self._on_chunk:
                self._on_chunk()
            yield chunk

    def close(self):
        self.closed = True


def _fake_cover_sessions(monkeypatch, response):
    """Replace requests.Session with a fake whose get() answers *response*;
    returns the list of sessions made."""
    import requests

    made = []

    class _Session:
        def __init__(self):
            self.max_redirects = 30
            self.url = None
            self.kwargs = {}
            self.closed = False
            made.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.closed = True
            return False

        def get(self, url, **kwargs):
            self.url = url
            self.kwargs = kwargs
            return response

    monkeypatch.setattr(requests, "Session", _Session)
    return made


class TestReadCover:
    """Cover downloads are bounded: http and https only, a size cap checked on
    the declared length and on the running total, a total time checked
    between chunks, and a few redirects at most."""

    _URL = "https://cdn.readdetectiveconan.com/file/mangapill/i/580.webp"

    @pytest.mark.parametrize("url", ["ftp://covers.test/c.jpg",
                                     "file:///covers/c.jpg"])
    def test_other_schemes_are_not_fetched(self, monkeypatch, url):
        from memanga.gui.workers import read_cover
        sessions = _fake_cover_sessions(monkeypatch, _FakeCoverResponse([]))
        with pytest.raises(ValueError):
            read_cover(url)
        assert sessions == []

    def test_declared_length_over_the_cap_is_refused_unread(self,
                                                            monkeypatch):
        from memanga.gui.workers import COVER_MAX_BYTES, read_cover
        response = _FakeCoverResponse(
            [b"x"], {"Content-Length": f" {COVER_MAX_BYTES + 1} "})
        _fake_cover_sessions(monkeypatch, response)
        with pytest.raises(ValueError):
            read_cover(self._URL)
        assert not response.iterated
        assert response.closed

    def test_body_over_the_cap_stops_at_the_crossing_chunk(self,
                                                           monkeypatch):
        from memanga.gui import workers
        monkeypatch.setattr(workers, "COVER_MAX_BYTES", 64 << 10)
        response = _FakeCoverResponse(
            (bytes(16 << 10) for _ in range(1000)),
            {"Content-Length": "unknown"})
        _fake_cover_sessions(monkeypatch, response)
        with pytest.raises(ValueError):
            workers.read_cover(self._URL)
        assert response.yielded == 5  # 80 KiB: the first total over 64 KiB
        assert response.closed

    def test_download_past_the_deadline_stops(self, monkeypatch):
        from memanga.gui.workers import read_cover
        now = [0.0]

        def advance():
            now[0] += 11.0

        response = _FakeCoverResponse([b"a"] * 10, {}, on_chunk=advance)
        _fake_cover_sessions(monkeypatch, response)
        with pytest.raises(TimeoutError):
            read_cover(self._URL, clock=lambda: now[0])
        assert response.yielded == 3  # 33 s after the start
        assert response.closed

    def test_image_is_returned_with_its_type(self, monkeypatch):
        from memanga.gui.workers import read_cover
        response = _FakeCoverResponse([b"RIFF", b"WEBP"],
                                      {"Content-Type": "image/webp",
                                       "Content-Length": "8"})
        sessions = _fake_cover_sessions(monkeypatch, response)
        assert read_cover(self._URL) == (b"RIFFWEBP", "image/webp")
        (session,) = sessions
        assert session.url == self._URL
        assert session.max_redirects == 5
        assert session.kwargs["stream"] is True
        assert session.kwargs["timeout"] == 15
        assert session.kwargs["headers"]["Referer"] == "https://mangapill.com/"
        assert response.chunk_size == 16384
        assert response.closed and session.closed


class TestCheckUpdates:
    """Issue #30: explicit per-manga checks must bypass the reading-only
    filter that the library-wide sweep applies to non-reading manga."""

    def _run_check(self, worker, event_bus, state, monkeypatch,
                   manga_list, force, fail=()):
        import time
        import memanga.downloader as downloader
        checked = []

        def _fake_check(manga, _state, return_all=False, **_kw):
            checked.append(manga.get("title"))
            if manga.get("title") in fail:
                raise RuntimeError("source down")
            return ([], []) if return_all else []

        monkeypatch.setattr(downloader, "check_for_updates", _fake_check)

        done = []
        event_bus.subscribe("check_complete", lambda d: done.append(d))
        worker.check_updates(manga_list, state, config=None, force=force)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not done:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        assert done, "check_complete never fired"
        return checked

    def test_sweep_skips_non_reading(self, worker, event_bus, state,
                                     monkeypatch):
        checked = self._run_check(worker, event_bus, state, monkeypatch, [
            {"title": "Reading one", "status": "reading",
             "source": "mock.test", "url": "u"},
            {"title": "Plan one", "status": "plan",
             "source": "mock.test", "url": "u"},
        ], force=False)
        assert checked == ["Reading one"]

    def test_force_checks_non_reading(self, worker, event_bus, state,
                                      monkeypatch):
        checked = self._run_check(worker, event_bus, state, monkeypatch, [
            {"title": "Plan one", "status": "plan",
             "source": "mock.test", "url": "u"},
        ], force=True)
        assert checked == ["Plan one"]

    @pytest.mark.parametrize("force", [False, True])
    def test_source_free_entry_is_never_checked(self, worker, event_bus,
                                                state, monkeypatch, force):
        errors = []
        event_bus.subscribe("check_error", lambda d: errors.append(d))
        checked = self._run_check(worker, event_bus, state, monkeypatch, [
            {"title": "Reading one", "status": "reading",
             "source": "mock.test", "url": "u"},
            {"title": "No source one", "status": "reading", "sources": []},
        ], force=force)
        assert checked == ["Reading one"]
        # The sweep passes over it; an explicit check says why, once.
        assert [e["title"] for e in errors] == (
            ["No source one"] if force else [])
        assert set(state.get_all_source_health()) <= {"mock.test"}

    @pytest.mark.parametrize("manga_list, fail, results, errors, outright", [
        # Explicit check of a source-free entry: nothing was checked.
        ([{"title": "No source one", "status": "reading", "sources": []}],
         (), 0, 1, True),
        # Every requested check failed.
        ([{"title": "Down one", "status": "reading",
           "source": "mock.test", "url": "u"}],
         ("Down one",), 0, 1, True),
        # Checked, nothing new: a success, not a failure.
        ([{"title": "Reading one", "status": "reading",
           "source": "mock.test", "url": "u"}],
         (), 1, 0, False),
        # Mixed: one checked, one failed, one without a source.
        ([{"title": "Reading one", "status": "reading",
           "source": "mock.test", "url": "u"},
          {"title": "Down one", "status": "reading",
           "source": "mock.test", "url": "u"},
          {"title": "No source one", "status": "reading", "sources": []}],
         ("Down one",), 1, 2, False),
    ])
    def test_complete_counts_errors(self, worker, event_bus, state,
                                    monkeypatch, manga_list, fail,
                                    results, errors, outright):
        from memanga.gui.workers import check_failed_outright
        published = []
        done = []
        event_bus.subscribe("check_error", lambda d: published.append(d))
        event_bus.subscribe("check_complete", lambda d: done.append(d))
        self._run_check(worker, event_bus, state, monkeypatch, manga_list,
                        force=True, fail=fail)
        assert len(done[0]["results"]) == results
        assert done[0]["errors"] == len(published) == errors
        assert check_failed_outright(done[0]) is outright

    def _check_sources(self, worker, event_bus, state, monkeypatch, answers):
        """Check one series with a primary and a backup source through the
        real check; ``answers``: chapter numbers, or the error, of each.
        The published payloads of ``check_complete`` and ``check_error``."""
        from memanga.downloader import updates
        from memanga.scrapers.base import Chapter

        class _Scraper:
            def __init__(self, answer):
                self.answer = answer

            def get_chapters(self, _url):
                if isinstance(self.answer, Exception):
                    raise self.answer
                return [Chapter(number=str(n), url=f"u/{n}") for n in self.answer]

        monkeypatch.setattr(updates, "get_scraper",
                            lambda source: _Scraper(answers[source]))
        done, errors = [], []
        event_bus.subscribe("check_complete", done.append)
        event_bus.subscribe("check_error", errors.append)
        worker.check_updates([{"title": "M", "status": "reading", "sources": [
            {"source": source, "url": f"https://{source}/m"} for source in answers]}],
            state, config=None, force=True)
        assert _wait(lambda: event_bus.poll() >= 0 and done)
        return done[0], errors

    @staticmethod
    def _health(state):
        return {source: (entry["status"], entry.get("last_error_msg", ""))
                for source, entry in state.get_all_source_health().items()}

    def test_a_failing_primary_is_not_healthy_when_the_backup_answers(
            self, worker, event_bus, state, monkeypatch):
        done, errors = self._check_sources(worker, event_bus, state, monkeypatch, {
            "primary.test": RuntimeError("HTTP 503"), "backup.test": [1, 2]})
        assert self._health(state) == {"primary.test": ("warning", "HTTP 503"),
                                       "backup.test": ("ok", "")}
        # A backup that covers for the primary is no error of the series.
        assert len(done["results"]) == 1 and done["errors"] == 0 and errors == []

    def test_a_failing_backup_is_recorded(self, worker, event_bus, state, monkeypatch):
        done, _errors = self._check_sources(worker, event_bus, state, monkeypatch, {
            "primary.test": [1, 2], "backup.test": RuntimeError("HTTP 522")})
        assert self._health(state) == {"primary.test": ("ok", ""),
                                       "backup.test": ("warning", "HTTP 522")}
        [result] = done["results"]
        assert [c.number for c in result["all_chapters"]] == ["1", "2"]

    def test_a_source_without_chapters_is_not_healthy(self, worker, event_bus, state,
                                                      monkeypatch):
        self._check_sources(worker, event_bus, state, monkeypatch, {
            "primary.test": [], "backup.test": [1]})
        assert self._health(state) == {
            "primary.test": ("warning", "No chapters returned"), "backup.test": ("ok", "")}

    def test_every_source_failing_records_each_and_reports_the_series(
            self, worker, event_bus, state, monkeypatch):
        done, errors = self._check_sources(worker, event_bus, state, monkeypatch, {
            "primary.test": RuntimeError("HTTP 503"), "backup.test": RuntimeError("HTTP 522")})
        assert self._health(state) == {"primary.test": ("warning", "HTTP 503"),
                                       "backup.test": ("warning", "HTTP 522")}
        assert done["results"] == [] and done["errors"] == 1
        assert [e["error"] for e in errors] == [
            "All sources failed for 'M': primary.test: HTTP 503; backup.test: HTTP 522"]

    @staticmethod
    def _check_failed_records(caplog):
        return [r for r in caplog.records if r.name == "memanga.gui.workers"
                and r.getMessage().startswith("Check failed for")]

    def test_a_handled_check_failure_is_logged_without_a_traceback(
            self, worker, event_bus, state, monkeypatch, caplog):
        # Every source answering 404: each is logged where it failed and
        # the user is told; the series' line needs no traceback.
        import logging
        with caplog.at_level(logging.DEBUG, logger="memanga.gui.workers"):
            done, errors = self._check_sources(worker, event_bus, state, monkeypatch, {
                "primary.test": RuntimeError("HTTP 404"),
                "backup.test": RuntimeError("HTTP 404")})
        [record] = self._check_failed_records(caplog)
        assert record.levelno == logging.ERROR and not record.exc_info
        assert record.getMessage() == (
            "Check failed for 'M': All sources failed for 'M': "
            "primary.test: HTTP 404; backup.test: HTTP 404")
        assert done["results"] == [] and done["errors"] == 1 and len(errors) == 1
        assert self._health(state) == {"primary.test": ("warning", "HTTP 404"),
                                       "backup.test": ("warning", "HTTP 404")}

    def test_an_unexpected_check_failure_keeps_its_traceback(
            self, worker, event_bus, state, monkeypatch, caplog):
        import logging
        with caplog.at_level(logging.DEBUG, logger="memanga.gui.workers"):
            self._run_check(worker, event_bus, state, monkeypatch, [
                {"title": "Down one", "status": "reading",
                 "source": "mock.test", "url": "u"}], force=True, fail=("Down one",))
        [record] = self._check_failed_records(caplog)
        assert record.levelno == logging.ERROR
        assert record.exc_info and record.exc_info[0] is RuntimeError

    def test_a_check_that_breaks_before_a_source_blames_them_all(
            self, worker, event_bus, state, monkeypatch):
        self._run_check(worker, event_bus, state, monkeypatch, [
            {"title": "Down one", "status": "reading", "sources": [
                {"source": "primary.test", "url": "https://primary.test/m"},
                "https://backup.test/m"]}], force=True, fail=("Down one",))
        assert self._health(state) == {"primary.test": ("warning", "source down"),
                                       "backup.test": ("warning", "source down")}

    def test_sweep_with_nothing_to_check_is_not_a_failure(
            self, worker, event_bus, state, monkeypatch):
        # The sweep passes over source-free and non-reading entries
        # quietly; that is an empty check, not a failed one.
        from memanga.gui.workers import check_failed_outright
        done = []
        event_bus.subscribe("check_complete", lambda d: done.append(d))
        self._run_check(worker, event_bus, state, monkeypatch, [
            {"title": "No source one", "status": "reading", "sources": []},
            {"title": "Plan one", "status": "plan",
             "source": "mock.test", "url": "u"},
        ], force=False)
        assert done[0]["results"] == [] and done[0]["errors"] == 0
        assert check_failed_outright(done[0]) is False

    def test_correlated_check_tags_progress(self, worker, event_bus, state,
                                            monkeypatch):
        import time
        import memanga.downloader as downloader

        asked = []

        def _fake_check(_manga, _state, return_all=False, **kw):
            asked.append(kw.get("read_elsewhere"))
            return ([], []) if return_all else []

        monkeypatch.setattr(downloader, "check_for_updates", _fake_check)

        progress = []
        done = []
        event_bus.subscribe("check_progress", lambda d: progress.append(d))
        event_bus.subscribe("check_complete", lambda d: done.append(d))

        worker.check_updates([
            {"title": "Correlated one", "status": "reading",
             "source": "mock.test", "url": "u"},
        ], state, config=None, force=True, request_id="Correlated one:1")

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not done:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()

        assert progress
        assert progress[0]["request_id"] == "Correlated one:1"
        assert done[0]["request_id"] == "Correlated one:1"
        assert asked == [True]

    @staticmethod
    def _series(title, status="reading", source=True):
        manga = {"title": title, "status": status}
        if source:
            manga.update(source="mock.test", url=f"https://mock.test/{title}")
        else:
            manga["sources"] = []
        return manga

    def _progress(self, worker, event_bus, state, monkeypatch, manga_list,
                  force=False):
        progress = []
        event_bus.subscribe("check_progress", lambda d: progress.append(d))
        self._run_check(worker, event_bus, state, monkeypatch, manga_list,
                        force=force)
        return [(p["current"], p["total"], p["title"]) for p in progress]

    def test_progress_counts_only_the_series_checked(
            self, worker, event_bus, state, monkeypatch):
        manga_list = [
            self._series("Plan one", "plan"),
            self._series("Read one"),
            self._series("Dropped one", "dropped"),
            self._series("Read two"),
            self._series("Completed one", "completed"),
            self._series("Held one", "on_hold"),
            self._series("Read three"),
        ]
        assert self._progress(worker, event_bus, state, monkeypatch,
                              manga_list) == [
            (1, 3, "Read one"), (2, 3, "Read two"), (3, 3, "Read three")]

    def test_progress_leaves_out_a_series_without_a_source(
            self, worker, event_bus, state, monkeypatch):
        manga_list = [
            self._series("Read one"),
            self._series("No source one", source=False),
            self._series("Plan one", "plan"),
            self._series("Read two"),
            self._series("Read three"),
        ]
        assert self._progress(worker, event_bus, state, monkeypatch,
                              manga_list) == [
            (1, 3, "Read one"), (2, 3, "Read two"), (3, 3, "Read three")]

    def test_forced_check_of_a_dropped_series_counts_one(
            self, worker, event_bus, state, monkeypatch):
        assert self._progress(worker, event_bus, state, monkeypatch,
                              [self._series("Dropped one", "dropped")],
                              force=True) == [(1, 1, "Dropped one")]



class TestFirstCheckAfterTrackerProgress:
    """A source-free manual series read to 40 elsewhere gets a source and
    its starting point, then Auto: its first check takes only what comes
    after 40, and the check itself downloads nothing."""

    def test_only_chapters_after_the_progress(self, worker, event_bus, state,
                                              patch_get_scraper, monkeypatch):
        import time
        from memanga.scrapers.base import Chapter

        patch_get_scraper._chapters = [
            Chapter(number=str(n), title="", url=f"https://mock.test/c/{n}")
            for n in range(38, 43)]
        title = "Read Along"
        state.library.raise_read_elsewhere_upto(title, 40)
        manga = {"title": title, "status": "reading", "mode": "manual",
                 "sources": []}
        manga["sources"] = [{"url": "https://mock.test/m", "source": "mock.test"}]
        assert state.library.ensure_download_baseline(title) == "40"
        manga["mode"] = "auto"
        downloads = []
        monkeypatch.setattr(worker, "download_chapter",
                            lambda *a, **k: downloads.append((a, k)))

        done = []
        event_bus.subscribe("check_complete", lambda d: done.append(d))
        worker.check_updates([manga], state, config=None, force=True)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not done:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        assert done, "check_complete never fired"
        [result] = done[0]["results"]
        assert sorted((c.number for c in result["chapters"]), key=float) == ["41", "42"]
        assert downloads == []
        assert state.get_suspicious_batch(title) is None
        assert state.library.get_read_elsewhere_upto(title) == 40


class TestExplicitDownloadRange:
    """"Download all" / "Download from chapter" carry their start in the
    request (``from_chapter``), as `memanga check --all`/`--from` do,
    instead of rewriting the stored last-chapter cursor for a check
    that reads it later."""

    TITLE = "Range One"
    MANGA = {"title": TITLE, "status": "reading", "mode": "auto",
             "sources": [{"url": "https://mock.test/m", "source": "mock.test"}]}

    @staticmethod
    def _catalogue(scraper, labels):
        from memanga.scrapers.base import Chapter
        scraper._chapters = [
            Chapter(number=label, title="", url=f"https://mock.test/c/{label}")
            for label in labels]

    def _check(self, worker, event_bus, state, before_run=None, **kwargs):
        import time
        done = []
        errors = []
        event_bus.subscribe("check_complete", lambda d: done.append(d))
        event_bus.subscribe("check_error", lambda d: errors.append(d))
        worker.check_updates([dict(self.MANGA)], state, config=None,
                             force=True, queue_all=True, **kwargs)
        if before_run is not None:
            before_run()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not done:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        assert done, "check_complete never fired"
        return done[0], errors

    @staticmethod
    def _numbers(payload):
        [result] = payload["results"]
        return [c.number for c in result["chapters"]]

    def _state_of(self, state):
        return (state.get_last_chapter(self.TITLE),
                list(state.get_downloaded_chapters(self.TITLE)),
                dict(state.get_partial_chapters(self.TITLE)))

    def test_all_includes_zero_and_unnumbered_and_keeps_cursor(
            self, worker, event_bus, state, patch_get_scraper):
        self._catalogue(patch_get_scraper,
                        ["0", "Extra", "1", "2", "3", "4", "5"])
        state.add_downloaded_chapter(self.TITLE, "2")
        state.add_downloaded_chapter(self.TITLE, "3")
        payload, errors = self._check(worker, event_bus, state,
                                      from_chapter=0.0)
        assert errors == []
        assert sorted(self._numbers(payload)) == sorted(
            ["0", "Extra", "1", "4", "5"])
        assert payload["queue_all"] is True and payload["redownload"] is False
        assert state.get_last_chapter(self.TITLE) == "3"

    def test_from_n_is_inclusive(self, worker, event_bus, state,
                                 patch_get_scraper):
        self._catalogue(patch_get_scraper,
                        ["0", "Extra", "2", "2.5", "3", "3.5", "4"])
        state.add_downloaded_chapter(self.TITLE, "4")
        payload, _ = self._check(worker, event_bus, state, from_chapter=3.0)
        assert self._numbers(payload) == ["3", "3.5"]
        assert state.get_last_chapter(self.TITLE) == "4"

    def test_normal_check_still_follows_the_cursor(
            self, worker, event_bus, state, patch_get_scraper):
        self._catalogue(patch_get_scraper, ["0", "Extra", "1", "2", "3", "4"])
        state.add_downloaded_chapter(self.TITLE, "2")
        payload, _ = self._check(worker, event_bus, state)
        assert self._numbers(payload) == ["3", "4"]
        assert payload["redownload"] is False

    def test_completion_before_a_queued_request_runs_does_not_narrow_it(
            self, worker, event_bus, state, patch_get_scraper):
        # Baseline race: with every worker thread busy, the request waits;
        # a chapter finishing meanwhile moves the stored cursor to 101.
        labels = ["0", "Extra"] + [str(n) for n in range(1, 106)]
        assert len(labels) == 107
        self._catalogue(patch_get_scraper, labels)
        gate = threading.Event()
        busy = [worker.submit_task(lambda: gate.wait(5.0)) for _ in range(3)]
        assert all(f is not None for f in busy)

        def _download_finishes_then_threads_free():
            state.add_downloaded_chapter(self.TITLE, "101")
            assert state.get_last_chapter(self.TITLE) == "101"
            gate.set()

        try:
            payload, _ = self._check(
                worker, event_bus, state, from_chapter=0.0,
                before_run=_download_finishes_then_threads_free)
        finally:
            gate.set()
        numbers = self._numbers(payload)
        assert len(numbers) == len(set(numbers)) == 106
        assert set(numbers) == set(labels) - {"101"}

    def test_redownload_selects_saved_chapters_and_keeps_records(
            self, worker, event_bus, state, patch_get_scraper):
        self._catalogue(patch_get_scraper, ["1", "2", "3", "4", "5"])
        for n in ("1", "3", "4"):
            state.add_downloaded_chapter(self.TITLE, n)
        state.add_partial_chapter(self.TITLE, "4", failed_pages=[1],
                                  total_pages=3)
        before = self._state_of(state)
        payload, _ = self._check(worker, event_bus, state,
                                 from_chapter=3.0, redownload=True)
        assert self._numbers(payload) == ["3", "4", "5"]
        assert payload["redownload"] is True
        # Selecting them again clears nothing; only a saved copy will.
        assert self._state_of(state) == before

    def test_redownload_without_a_range_is_a_normal_check(
            self, worker, event_bus, state, patch_get_scraper):
        self._catalogue(patch_get_scraper, ["1", "2", "3"])
        state.add_downloaded_chapter(self.TITLE, "2")
        payload, _ = self._check(worker, event_bus, state, redownload=True)
        assert self._numbers(payload) == ["3"]
        assert payload["redownload"] is False

    @pytest.mark.parametrize("redownload", [False, True])
    def test_failed_discovery_changes_nothing(
            self, worker, event_bus, state, patch_get_scraper, redownload):
        self._catalogue(patch_get_scraper, ["1", "2", "3"])
        patch_get_scraper._raise_on_fetch = True
        state.add_downloaded_chapter(self.TITLE, "2")
        state.add_downloaded_chapter(self.TITLE, "3")
        state.add_partial_chapter(self.TITLE, "3", failed_pages=[1],
                                  total_pages=3)
        before = self._state_of(state)
        payload, errors = self._check(worker, event_bus, state,
                                      from_chapter=0.0, redownload=redownload)
        assert payload["results"] == [] and len(errors) == 1
        assert self._state_of(state) == before


class TestRetryFailedSelection:
    """``only_failed`` lists the whole range once and selects exactly the
    listed chapters with a failed record, below the cursor and with an old
    copy included; records are only read."""

    TITLE = "Range One"
    MANGA = TestExplicitDownloadRange.MANGA
    _catalogue = staticmethod(TestExplicitDownloadRange._catalogue)
    _check = TestExplicitDownloadRange._check

    def test_selects_failed_records_whatever_the_cursor(
            self, worker, event_bus, state, patch_get_scraper):
        self._catalogue(patch_get_scraper,
                        ["0", "Extra", "1", "2", "3", "4", "5"])
        for n in ("1", "2", "3", "4", "5"):
            state.add_downloaded_chapter(self.TITLE, n)
        state.set_last_chapter(self.TITLE, "3")
        for n in ("0", "Extra", "2", "9"):
            state.add_failed_chapter(self.TITLE, n, "mock.test", "boom")
        records = state.get_failed_chapters(self.TITLE)
        payload, errors = self._check(worker, event_bus, state, only_failed=True)
        assert errors == []
        [result] = payload["results"]
        assert sorted(c.number for c in result["chapters"]) == sorted(
            ["0", "Extra", "2"])
        assert result["not_listed"] == 1   # chapter 9
        assert payload["retry_failed"] is True and payload["queue_all"] is True
        assert state.get_last_chapter(self.TITLE) == "3"
        assert state.get_failed_chapters(self.TITLE) == records

    def _with_a_backup(self, patch_get_scraper, monkeypatch, days):
        """The main source lists 1 and 2, the backup 1 to 4."""
        from memanga.scrapers.base import Chapter
        backup = "https://backup.test/m"
        monkeypatch.setattr(self, "MANGA", {**self.MANGA, "fallback_delay_days": days, "sources": [
            *self.MANGA["sources"], {"url": backup, "source": "backup.test"}]}, raising=False)
        monkeypatch.setattr(patch_get_scraper, "get_chapters", lambda url: [
            Chapter(number=n, url=f"{url}/{n}") for n in ("1", "2", "3", "4")[:4 if url == backup else 2]])

    def test_a_failed_chapter_only_the_backup_has_is_selected(
            self, worker, event_bus, state, patch_get_scraper, monkeypatch):
        self._with_a_backup(patch_get_scraper, monkeypatch, 0)
        for n in ("2", "3", "9"):
            state.add_failed_chapter(self.TITLE, n, "mock.test", "boom")
        state.set_pending_backup(self.TITLE, "3", "backup.test", "https://backup.test/m/3")
        payload, _ = self._check(worker, event_bus, state, only_failed=True)
        [result] = payload["results"]
        assert [(c.number, c.source) for c in result["chapters"]] == [("2", "mock.test"), ("3", "backup.test")]
        assert result["not_listed"] == 1, "chapter 9"

    @pytest.mark.parametrize("seen", [True, False])
    def test_a_failed_chapter_does_not_wait_for_the_backup(
            self, worker, event_bus, state, patch_get_scraper, monkeypatch, seen):
        """Chapter 4 did not fail: it waits its days, as in every check."""
        self._with_a_backup(patch_get_scraper, monkeypatch, 3)
        for n in ("2", "3"):
            state.add_failed_chapter(self.TITLE, n, "mock.test", "boom")
        if seen:
            state.set_pending_backup(self.TITLE, "3", "backup.test", "https://backup.test/m/3")
        payload, _ = self._check(worker, event_bus, state, only_failed=True)
        assert self._numbers(payload) == ["2", "3"]
        assert payload["results"][0]["not_listed"] == 0
        assert state.get_pending_backup(self.TITLE, "4")
        payload, _ = self._check(worker, event_bus, state)
        assert self._numbers(payload) == ["1", "2"], "an ordinary check leaves 3 and 4 waiting"

    _numbers = staticmethod(TestExplicitDownloadRange._numbers)

    def test_failed_listing_selects_nothing(self, worker, event_bus, state,
                                            patch_get_scraper):
        self._catalogue(patch_get_scraper, ["1", "2"])
        patch_get_scraper._raise_on_fetch = True
        state.add_failed_chapter(self.TITLE, "2", "mock.test", "boom")
        payload, errors = self._check(worker, event_bus, state, only_failed=True)
        assert payload["results"] == [] and len(errors) == 1
        assert payload["retry_failed"] is True
        assert "2" in state.get_failed_chapters(self.TITLE)

    def test_range_request_reports_listed_and_saved(
            self, worker, event_bus, state, patch_get_scraper):
        self._catalogue(patch_get_scraper, ["0", "Extra", "1", "2", "3", "4"])
        state.add_downloaded_chapter(self.TITLE, "2")
        state.add_downloaded_chapter(self.TITLE, "4")
        payload, _ = self._check(worker, event_bus, state, from_chapter=2.0)
        [result] = payload["results"]
        # In range: 2, 3, 4 (not 0, Extra, 1); saved of those: 2 and 4.
        assert (result["listed"], result["saved"]) == (3, 2)
        assert [c.number for c in result["chapters"]] == ["3"]


class TestSearchRelevanceFilter:
    """Regression for the 'searching Blue Lock returns Beastars, Tokyo
    Ghoul, …' bug. Single-manga aggregators (TGManga, BeastarsManga,
    HajimNoIppo, …) blindly return their one hardcoded manga regardless
    of the query string. The worker's _result_matches_query() drops
    those obvious mismatches before publishing."""

    def test_exact_match_passes(self):
        from memanga.gui.workers import _result_matches_query
        assert _result_matches_query("Blue Lock", "blue lock")

    def test_substring_match_passes(self):
        from memanga.gui.workers import _result_matches_query
        assert _result_matches_query("Blue Lock Legions", "blue lock")
        assert _result_matches_query("Blue Lock - Episode Nagi", "blue lock")

    def test_unrelated_singleton_dropped(self):
        from memanga.gui.workers import _result_matches_query
        # Single-manga scrapers return their hard-coded title regardless
        # of the query; the filter must drop those mismatches.
        assert not _result_matches_query("Beastars", "blue lock")
        assert not _result_matches_query("Tokyo Ghoul", "blue lock")
        assert not _result_matches_query("Hajime no Ippo", "blue lock")
        assert not _result_matches_query("One Piece", "blue lock")

    def test_single_token_requires_all(self):
        from memanga.gui.workers import _result_matches_query
        assert _result_matches_query("Naruto", "naruto")
        assert not _result_matches_query("Boruto", "naruto")

    def test_long_query_allows_partial(self):
        from memanga.gui.workers import _result_matches_query
        # 3-token query → at least 2 of 3 (60%) tokens must hit.
        assert _result_matches_query("Spy x Family", "spy x family")
        # Title with only 1 of 3 tokens fails.
        assert not _result_matches_query("Other Series", "spy x family")

    def test_empty_query_passes_everything(self):
        from memanga.gui.workers import _result_matches_query
        assert _result_matches_query("Anything", "")


class TestPopularitySort:
    """Sources must be searched + presented in popularity order so the
    most-trusted aggregators (MangaDex, MangaPill, MangaFire, …) always
    appear above the long-tail."""

    def test_known_sources_ordered_by_rank(self):
        from memanga.gui.workers import sort_sources_by_popularity
        out = sort_sources_by_popularity([
            "akiramanga.com",          # unranked
            "mangapill.com",           # rank 1
            "mangabuddy.com",          # rank 3
            "mangadex.org",            # rank 0
        ])
        assert out == ["mangadex.org", "mangapill.com",
                        "mangabuddy.com", "akiramanga.com"]

    def test_unranked_sources_sort_alphabetically(self):
        from memanga.gui.workers import sort_sources_by_popularity
        out = sort_sources_by_popularity(["zzz.com", "aaa.com", "mmm.com"])
        assert out == ["aaa.com", "mmm.com", "zzz.com"]

    def test_source_rank(self):
        from memanga.gui.workers import source_rank
        assert source_rank("mangadex.org") < source_rank("mangapill.com")
        assert source_rank("anything-unranked.com") == 999


class TestSharedChapterPipeline:
    """Issue #295: GUI downloads run through the same chapter pipeline as
    `memanga check` and `failed retry`. The pipeline writes the records
    and does the delivery; the worker turns its hooks and outcome into
    the events the pages listen to."""

    _MANGA = {"title": "Vinland Saga", "source": "primary.test",
              "url": "https://primary.test/vs"}
    _KINDLE = EmailSettings(
        kindle_email="reader@example.com",
        sender_email="sender@example.com",
        smtp_server="smtp.example.test",
        smtp_port=2525,
        smtp_timeout=9,
        app_password="secret",
    )

    def _chapter(self):
        from memanga.downloader import ChapterWithSource
        from memanga.scrapers.base import Chapter
        return ChapterWithSource(
            Chapter(number="71", url="https://primary.test/c/71"),
            "primary.test", "https://primary.test/vs")

    def _run(self, worker, event_bus, state, monkeypatch, fake_dl,
             fake_send=None, output_format="pdf", manga=None, **kwargs):
        """Queue one chapter and collect every event it publishes."""
        import time
        import memanga.downloader as dl
        import memanga.emailer as emailer

        monkeypatch.setattr(dl, "download_chapter", fake_dl)
        monkeypatch.setattr(dl, "_find_chapter_on_backup",
                            lambda manga, num, state=None: None)
        if fake_send is not None:
            monkeypatch.setattr(emailer, "send_to_kindle", fake_send)

        events = []
        for name in ("download_started", "download_progress",
                     "download_complete", "download_error",
                     "download_cancelled", "kindle_sent", "kindle_error",
                     "kindle_skipped"):
            event_bus.subscribe(name, lambda d, n=name: events.append((n, d)))

        worker.download_chapter(manga or self._MANGA, self._chapter(),
                                "/tmp/out", output_format, state, **kwargs)

        terminal = {"download_complete", "download_error", "download_cancelled"}
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            event_bus.poll()
            if any(n in terminal for n, _ in events):
                break
            time.sleep(0.02)
        event_bus.poll()
        return events

    @staticmethod
    def _names(events):
        return [n for n, _ in events]

    def test_complete_records_state_before_event(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        state.add_failed_chapter("Vinland Saga", "71", "primary.test", "boom")
        seen = {}

        def fake_dl(manga, chapter, output_dir, output_format, **kwargs):
            seen.update(kwargs)
            kwargs["progress_callback"](1, 2)
            return pdf

        events = self._run(worker, event_bus, state, monkeypatch, fake_dl,
                           naming_template="{title} {chapter}")

        assert self._names(events) == [
            "download_started", "download_progress", "download_complete"]
        payload = events[-1][1]
        assert payload["path"] == str(pdf)
        assert payload["source"] == "primary.test"
        assert payload["from_backup"] is False
        assert "partial" not in payload
        # Every event of this run carries its one admission's attempt.
        attempt = events[0][1]["attempt"]
        assert isinstance(attempt, int)
        assert events[1][1] == {"task_id": "Vinland Saga:71",
                                "current": 1, "total": 2, "attempt": attempt}
        assert payload["attempt"] == attempt
        # GUI-only inputs reach the downloader through the pipeline.
        assert seen["naming_template"] == "{title} {chapter}"
        assert seen["cancel_event"] is not None
        assert state.is_chapter_downloaded("Vinland Saga", "71")
        assert state.get_failed_chapters("Vinland Saga") == {}

    def test_kindle_send_then_delete_after_send(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        sent = []

        def fake_send(**kwargs):
            sent.append(kwargs)
            assert pdf.exists()

        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: pdf, fake_send,
            kindle_cfg=self._KINDLE, delete_after_send=True)

        assert self._names(events)[-2:] == ["kindle_sent", "download_complete"]
        # Issue #338: one event says it was sent and the copy deleted.
        assert self._names(events).count("kindle_sent") == 1
        assert events[-2][1] == {"task_id": "Vinland Saga:71", "path": str(pdf),
                                 "title": "Vinland Saga", "chapter": "71",
                                 "local_copy": "deleted"}
        assert "kindle_skipped" not in self._names(events)
        assert sent[0]["pdf_path"] == pdf
        assert sent[0]["app_password"] == "secret"
        assert (sent[0]["smtp_server"], sent[0]["smtp_port"],
                sent[0]["timeout"]) == ("smtp.example.test", 2525, 9)
        assert not pdf.exists()
        assert state.is_chapter_downloaded("Vinland Saga", "71")
        entry = state.get_download_history()[0]
        assert (entry["kindle_sent"], entry["deleted_after_send"]) == (True, True)

    def test_kindle_send_without_delete_keeps_file(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")

        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: pdf, lambda **kw: None,
            kindle_cfg=self._KINDLE)

        assert self._names(events)[-2:] == ["kindle_sent", "download_complete"]
        # No deletion was asked for, so the event says nothing about it.
        assert events[-2][1] == {"task_id": "Vinland Saga:71", "path": str(pdf),
                                 "title": "Vinland Saga", "chapter": "71"}
        assert pdf.exists()
        entry = state.get_download_history()[0]
        assert (entry["kindle_sent"], entry["deleted_after_send"]) == (True, False)

    def test_kindle_send_with_failed_delete_reports_kept_copy(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        # Issue #338: sent, but the local copy could not be deleted. The
        # event says so, with the reason, instead of claiming a deletion.
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")

        real_unlink = type(pdf).unlink

        def refuse(self, *args, **kwargs):
            if self == pdf:
                raise PermissionError("in use")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(type(pdf), "unlink", refuse)
        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: pdf, lambda **kw: None,
            kindle_cfg=self._KINDLE, delete_after_send=True)

        assert self._names(events)[-2:] == ["kindle_sent", "download_complete"]
        assert self._names(events).count("kindle_sent") == 1
        assert events[-2][1] == {"task_id": "Vinland Saga:71", "path": str(pdf),
                                 "title": "Vinland Saga", "chapter": "71",
                                 "local_copy": "kept",
                                 "delete_error": "in use"}
        assert "kindle_error" not in self._names(events)
        assert pdf.exists()
        entry = state.get_download_history()[0]
        assert (entry["kindle_sent"], entry["deleted_after_send"]) == (True, False)

    @pytest.mark.parametrize("fmt", ["jpg", "png", "webp"])
    def test_image_folder_skips_kindle_with_event(
            self, worker, event_bus, state, monkeypatch, tmp_path, fmt):
        # Issue #340: image formats save a folder of pages. Like the CLI,
        # the GUI skips Kindle delivery and says so, instead of staying
        # silent; the folder and the chapter record are kept.
        folder = tmp_path / "Vinland Saga" / "Chapter 71"
        folder.mkdir(parents=True)
        (folder / f"001.{fmt}").write_bytes(b"img")
        sent = []

        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: folder,
            lambda **kw: sent.append(kw),
            output_format=fmt,
            kindle_cfg=self._KINDLE, delete_after_send=True)

        assert self._names(events)[-2:] == ["kindle_skipped", "download_complete"]
        assert events[-2][1] == {
            "task_id": "Vinland Saga:71", "title": "Vinland Saga",
            "chapter": "71", "path": str(folder),
            "reason": "Image folders can't be sent to Kindle; "
                      "only PDF and EPUB can.",
        }
        assert "kindle_sent" not in self._names(events)
        assert "kindle_error" not in self._names(events)
        assert sent == []
        assert (folder / f"001.{fmt}").exists()
        assert state.is_chapter_downloaded("Vinland Saga", "71")

    @pytest.mark.parametrize("fmt", ["cbz", "zip"])
    def test_archive_skips_kindle_with_event(
            self, worker, event_bus, state, monkeypatch, tmp_path, fmt):
        # Issue #362: Kindle rejects CBZ and ZIP. The GUI skips them like
        # image folders, says why, and keeps the file and the chapter.
        archive = tmp_path / f"Vinland Saga - Chapter 71.{fmt}"
        archive.write_bytes(b"PK")
        sent = []

        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: archive,
            lambda **kw: sent.append(kw),
            output_format=fmt,
            kindle_cfg=self._KINDLE, delete_after_send=True)

        assert self._names(events)[-2:] == ["kindle_skipped", "download_complete"]
        assert events[-2][1]["reason"] == (
            f"{fmt.upper()} files can't be sent to Kindle; only PDF and EPUB can.")
        assert "kindle_sent" not in self._names(events)
        assert "kindle_error" not in self._names(events)
        assert sent == []
        assert archive.exists()
        assert state.is_chapter_downloaded("Vinland Saga", "71")
        assert state.failures.get_all_undelivered() == {}

    def test_kindle_failure_keeps_file_and_chapter(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        from memanga.emailer import EmailError
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")

        def fake_send(**kwargs):
            raise EmailError("SMTP down")

        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: pdf, fake_send,
            kindle_cfg=self._KINDLE, delete_after_send=True)

        assert self._names(events)[-2:] == ["kindle_error", "download_complete"]
        assert events[-2][1]["error"] == "SMTP down"
        assert (events[-2][1]["title"], events[-2][1]["chapter"]) == (
            "Vinland Saga", "71")
        assert pdf.exists()
        assert state.is_chapter_downloaded("Vinland Saga", "71")
        # Issue #360: kept for a later send.
        record = state.failures.get_undelivered("Vinland Saga")["71"]
        assert record["path"] == str(pdf)

    def _resend(self, worker, event_bus, state, monkeypatch, fake_send,
                manga=None, kindle_cfg=None, **kwargs):
        """Send the recorded chapter again; collect events until done."""
        import time
        import memanga.emailer as emailer

        monkeypatch.setattr(emailer, "send_to_kindle", fake_send)
        events = []
        for name in ("kindle_sent", "kindle_error", "kindle_resend_done"):
            event_bus.subscribe(name, lambda d, n=name: events.append((n, d)))

        worker.send_pending(manga or self._MANGA, "71", state,
                            kindle_cfg or self._KINDLE, **kwargs)

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            event_bus.poll()
            if any(n == "kindle_resend_done" for n, _ in events):
                break
            time.sleep(0.02)
        return events

    def test_sends_that_wait_for_the_password_hold_up_nothing_else(
            self, worker, state, monkeypatch, tmp_path):
        import memanga.emailer as emailer
        sent, asked, answer = [], threading.Semaphore(0), threading.Event()
        monkeypatch.setattr(emailer, "send_to_kindle",
                            lambda **kwargs: sent.append(kwargs["pdf_path"]))

        def read():
            asked.release()
            assert answer.wait(10)
            return "pw"
        numbers = ["1", "2", "3", "4"]
        jobs = []
        for number in numbers:
            file = tmp_path / f"{number}.pdf"
            file.write_bytes(b"%PDF")
            state.failures.add_undelivered("Vinland Saga", number, str(file), "SMTP down")
            jobs.append(worker.send_pending(self._MANGA, number, state, self._KINDLE,
                                            app_password=read))
        try:
            assert all(asked.acquire(timeout=5) for _ in range(3))
            assert worker.submit_task(lambda: "ran").result(timeout=5) == "ran"
            assert worker.owned_jobs()[1] >= len(numbers)
            worker.stop_downloads()
        finally:
            answer.set()
        for job in jobs:
            job.result(timeout=5)
        assert sorted(path.stem for path in sent) == ["1", "2", "3"], "4 had not begun"
        assert set(state.failures.get_undelivered("Vinland Saga")) == {"4"}
        assert worker.owned_jobs() == (0, 0)

    def test_a_download_cancelled_during_the_shared_read_is_not_sent(
            self, worker, event_bus, state, config, monkeypatch, tmp_path):
        import memanga.downloader as dl
        import memanga.emailer as emailer
        from memanga import keyring_access
        from memanga.downloader import ChapterWithSource
        from memanga.email_settings import app_password_reader
        from memanga.scrapers.base import Chapter
        asked, entered, answer, ended = [], threading.Event(), threading.Event(), []

        def get_password(_service, _key, *, wait=None, prompt=True):
            asked.append(prompt)
            entered.set()
            assert answer.wait(10)
            return "pw"

        def download(manga, chapter, *args, **kwargs):
            path = tmp_path / f"{chapter.number}.pdf"
            path.write_bytes(b"%PDF")
            return path
        sent = []
        monkeypatch.setattr(keyring_access, "get_password", get_password)
        monkeypatch.setattr(dl, "download_chapter", download)
        monkeypatch.setattr(emailer, "send_to_kindle",
                            lambda **kwargs: sent.append(kwargs["pdf_path"].stem))
        event_bus.subscribe("download_complete", ended.append)
        read = app_password_reader(config)
        for number in ("71", "72"):
            worker.download_chapter(
                self._MANGA, ChapterWithSource(
                    Chapter(number=number, url=f"https://primary.test/c/{number}"),
                    "primary.test", "https://primary.test/vs"),
                str(tmp_path), "pdf", state, kindle_cfg=self._KINDLE, app_password=read)
        assert entered.wait(5)
        worker.cancel_download("Vinland Saga:71")
        answer.set()
        for _ in range(250):
            event_bus.poll()
            if len(ended) == 2:
                break
            threading.Event().wait(0.02)
        assert (sent, asked[0], len(ended)) == (["72"], True, 2)
        assert set(state.failures.get_undelivered("Vinland Saga")) == {"71"}
        assert worker.owned_jobs()[0] == 0

    def test_send_pending_sends_deletes_and_clears_record(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        state.add_downloaded_chapter("Vinland Saga", "71")
        state.add_download_history("Vinland Saga", "71", "pdf", str(pdf), 0.1)
        state.failures.add_undelivered("Vinland Saga", "71", str(pdf), "SMTP down")
        sent = []

        def fake_send(**kwargs):
            assert kwargs["pdf_path"].exists()
            sent.append(kwargs)

        events = self._resend(worker, event_bus, state, monkeypatch, fake_send,
                              delete_after_send=True)

        assert self._names(events) == ["kindle_sent", "kindle_resend_done"]
        assert events[0][1]["local_copy"] == "deleted"
        assert events[-1][1]["sent"] is True
        assert sent[0]["pdf_path"] == pdf
        assert sent[0]["app_password"] == "secret"
        assert (sent[0]["smtp_server"], sent[0]["smtp_port"],
                sent[0]["timeout"]) == ("smtp.example.test", 2525, 9)
        assert not pdf.exists()
        assert state.failures.get_undelivered("Vinland Saga") == {}
        assert state.is_chapter_downloaded("Vinland Saga", "71")
        # Issue #338: History shows the chapter as sent and deleted.
        history = state.get_download_history()
        assert len(history) == 1
        assert (history[0]["kindle_sent"],
                history[0]["deleted_after_send"]) == (True, True)

    def test_send_pending_without_delete_marks_history_sent(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        state.add_downloaded_chapter("Vinland Saga", "71")
        state.add_download_history("Vinland Saga", "71", "pdf", str(pdf), 0.1)
        state.failures.add_undelivered("Vinland Saga", "71", str(pdf), "SMTP down")

        events = self._resend(worker, event_bus, state, monkeypatch,
                              lambda **kw: None)

        assert self._names(events) == ["kindle_sent", "kindle_resend_done"]
        assert "local_copy" not in events[0][1]
        assert pdf.exists()
        entry = state.get_download_history()[0]
        assert (entry["kindle_sent"], entry["deleted_after_send"]) == (True, False)

    def test_send_pending_honors_kindle_opt_out(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        """#341: the shared resend step never emails a manga that opted
        out, even when handed Kindle settings."""
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        state.failures.add_undelivered("Vinland Saga", "71", str(pdf), "SMTP down")
        before = state.failures.get_undelivered("Vinland Saga")
        sent = []

        events = self._resend(worker, event_bus, state, monkeypatch,
                              lambda **kw: sent.append(kw),
                              manga={**self._MANGA, "send_to_kindle": False},
                              delete_after_send=True)

        assert self._names(events) == ["kindle_resend_done"]
        assert events[-1][1]["sent"] is False
        assert sent == []
        assert pdf.exists()
        assert state.failures.get_undelivered("Vinland Saga") == before

    def test_send_pending_failure_keeps_record_and_file(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        from memanga.emailer import EmailError
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        state.failures.add_undelivered("Vinland Saga", "71", str(pdf), "SMTP down")

        def fake_send(**kwargs):
            raise EmailError("Mailbox full")

        events = self._resend(worker, event_bus, state, monkeypatch, fake_send,
                              delete_after_send=True)

        assert self._names(events) == ["kindle_error", "kindle_resend_done"]
        assert events[0][1]["error"] == "Mailbox full"
        assert events[-1][1] == {"task_id": "Vinland Saga:71",
                                 "title": "Vinland Saga", "chapter": "71",
                                 "sent": False}
        assert pdf.exists()
        record = state.failures.get_undelivered("Vinland Saga")["71"]
        assert (record["error"], record["attempts"]) == ("Mailbox full", 2)

    # ── the app password, read when the chapter is sent ─────────────

    _NO_PW = dataclasses.replace(_KINDLE, app_password=None)

    def test_the_password_is_read_when_the_chapter_is_sent(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        downloaded, reads, sent = [], [], []

        def fake_dl(manga, chapter, *a, **k):
            downloaded.append(True)
            return pdf

        def reader():
            reads.append((threading.current_thread(), bool(downloaded)))
            return "from-reader"

        events = self._run(worker, event_bus, state, monkeypatch, fake_dl,
                           lambda **kw: sent.append(kw),
                           kindle_cfg=self._NO_PW, app_password=reader)

        assert self._names(events)[-2:] == ["kindle_sent", "download_complete"]
        assert sent[0]["app_password"] == "from-reader"
        ((thread, after_download),) = reads
        assert after_download is True
        assert thread is not threading.main_thread()

    def test_an_unread_password_is_a_kindle_error(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        from memanga.config import APP_PASSWORD_UNREAD, AppPasswordUnread
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        sent = []

        def reader():
            raise AppPasswordUnread(APP_PASSWORD_UNREAD)

        events = self._run(worker, event_bus, state, monkeypatch,
                           lambda manga, chapter, *a, **k: pdf,
                           lambda **kw: sent.append(kw),
                           kindle_cfg=self._NO_PW, app_password=reader,
                           delete_after_send=True)

        assert self._names(events)[-2:] == ["kindle_error", "download_complete"]
        assert "download_error" not in self._names(events)
        assert events[-2][1]["error"] == APP_PASSWORD_UNREAD
        assert sent == []
        assert pdf.exists()
        assert state.is_chapter_downloaded("Vinland Saga", "71")
        record = state.failures.get_undelivered("Vinland Saga")["71"]
        assert record["error"] == APP_PASSWORD_UNREAD

    @pytest.mark.parametrize("kindle_cfg, manga", [
        (None, None),
        (_KINDLE, {**_MANGA, "send_to_kindle": False}),
    ])
    def test_a_local_chapter_never_reads_the_password(
            self, worker, event_bus, state, monkeypatch, tmp_path, kindle_cfg, manga):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        reads, sent = [], []

        events = self._run(worker, event_bus, state, monkeypatch,
                           lambda manga, chapter, *a, **k: pdf,
                           lambda **kw: sent.append(kw), manga=manga,
                           kindle_cfg=kindle_cfg,
                           app_password=lambda: reads.append(1) or "pw")

        assert self._names(events)[-1] == "download_complete"
        assert reads == [] and sent == []

    def test_the_reader_wins_over_the_settings_password(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        sent = []

        self._run(worker, event_bus, state, monkeypatch,
                  lambda manga, chapter, *a, **k: pdf,
                  lambda **kw: sent.append(kw),
                  kindle_cfg=self._KINDLE, app_password=lambda: "from-reader")

        assert self._KINDLE.app_password == "secret"
        assert [kw["app_password"] for kw in sent] == ["from-reader"]

    def test_send_pending_reads_the_password_when_it_sends(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        state.add_downloaded_chapter("Vinland Saga", "71")
        state.failures.add_undelivered("Vinland Saga", "71", str(pdf), "SMTP down")
        reads, sent = [], []

        def reader():
            reads.append(threading.current_thread())
            return "from-reader"

        events = self._resend(worker, event_bus, state, monkeypatch,
                              lambda **kw: sent.append(kw),
                              kindle_cfg=self._NO_PW, app_password=reader)

        assert self._names(events) == ["kindle_sent", "kindle_resend_done"]
        assert sent[0]["app_password"] == "from-reader"
        (thread,) = reads
        assert thread is not threading.main_thread()

    def test_send_pending_with_an_unread_password(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        from memanga.config import APP_PASSWORD_UNREAD, AppPasswordUnread
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        state.failures.add_undelivered("Vinland Saga", "71", str(pdf), "SMTP down")
        sent = []

        def reader():
            raise AppPasswordUnread(APP_PASSWORD_UNREAD)

        events = self._resend(worker, event_bus, state, monkeypatch,
                              lambda **kw: sent.append(kw),
                              kindle_cfg=self._NO_PW, app_password=reader,
                              delete_after_send=True)

        assert self._names(events) == ["kindle_error", "kindle_resend_done"]
        assert events[0][1]["error"] == APP_PASSWORD_UNREAD
        assert events[-1][1]["sent"] is False
        assert sent == []
        assert pdf.exists()
        record = state.failures.get_undelivered("Vinland Saga")["71"]
        assert (record["error"], record["attempts"]) == (APP_PASSWORD_UNREAD, 2)

    def test_the_real_reader_reports_an_unanswered_keyring(
            self, worker, event_bus, state, config, monkeypatch, tmp_path):
        from memanga import keyring_access
        from memanga.config import APP_PASSWORD_UNREAD
        from memanga.email_settings import app_password_reader
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        sent = []

        def unanswered(*args, **kwargs):
            raise keyring_access.KeyringUnanswered("the keyring is locked")
        monkeypatch.setattr(keyring_access, "get_password", unanswered)

        events = self._run(worker, event_bus, state, monkeypatch,
                           lambda manga, chapter, *a, **k: pdf,
                           lambda **kw: sent.append(kw),
                           kindle_cfg=self._NO_PW,
                           app_password=app_password_reader(config))

        assert self._names(events)[-2:] == ["kindle_error", "download_complete"]
        assert events[-2][1]["error"] == APP_PASSWORD_UNREAD
        assert sent == []

    def test_kindle_preparation_error_still_completes(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        from memanga import emailer
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")

        def full_disk(path, max_size):
            raise OSError("No space left on device")

        monkeypatch.setattr(emailer, "split_pdf", full_disk)

        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: pdf, emailer.send_to_kindle,
            kindle_cfg=self._KINDLE, delete_after_send=True,
            app_password=lambda: "app password")

        assert self._names(events)[-2:] == ["kindle_error", "download_complete"]
        assert events[-2][1]["error"] == (
            "Could not prepare ch71.pdf for sending: No space left on device")
        assert "download_error" not in self._names(events)
        assert pdf.exists()
        assert state.is_chapter_downloaded("Vinland Saga", "71")
        assert state.get_failed_chapters("Vinland Saga") == {}

    def test_no_kindle_cfg_never_sends_or_deletes(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")
        sent = []

        events = self._run(
            worker, event_bus, state, monkeypatch,
            lambda manga, chapter, *a, **k: pdf,
            lambda **kw: sent.append(kw),
            delete_after_send=True)

        assert self._names(events)[-1] == "download_complete"
        assert sent == []
        assert pdf.exists()

    def test_partial_writes_one_record_and_one_warning(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        pdf = tmp_path / "ch71.pdf"
        pdf.write_bytes(b"%PDF")

        def fake_dl(manga, chapter, output_dir, output_format, **kwargs):
            kwargs["on_partial"]([3], 30)
            return pdf

        events = self._run(worker, event_bus, state, monkeypatch, fake_dl,
                           allow_partial=True, partial_threshold=10)

        assert events[-1][0] == "download_complete"
        assert events[-1][1]["partial"] == {"failed_pages": [3], "total": 30}
        assert state.get_partial_chapter("Vinland Saga", "71")["failed_pages"] == [3]
        warnings = [n for n in state.get("notifications", [])
                    if "partial" in n["message"]]
        assert len(warnings) == 1

    def test_failure_records_and_reports_once(
            self, worker, event_bus, state, monkeypatch):
        from memanga.downloader import DownloaderError

        def fake_dl(manga, chapter, output_dir, output_format, **kwargs):
            raise DownloaderError("HTTP 503", failed_pages=[2], total_pages=9)

        events = self._run(worker, event_bus, state, monkeypatch, fake_dl)

        assert self._names(events) == ["download_started", "download_error"]
        # The error belongs to the attempt that started.
        attempt = events[0][1]["attempt"]
        assert isinstance(attempt, int)
        assert events[-1][1] == {"task_id": "Vinland Saga:71",
                                 "error": "HTTP 503",
                                 "title": "Vinland Saga", "chapter": "71",
                                 "attempt": attempt}
        record = state.get_failed_chapters("Vinland Saga")["71"]
        assert (record["source"], record["error"]) == ("primary.test", "HTTP 503")
        assert record["failed_pages"] == [2]
        assert not state.is_chapter_downloaded("Vinland Saga", "71")

    def test_cancel_reports_cancelled_without_records(
            self, worker, event_bus, state, monkeypatch):
        def fake_dl(manga, chapter, output_dir, output_format, **kwargs):
            raise InterruptedError("Download cancelled")

        events = self._run(worker, event_bus, state, monkeypatch, fake_dl)

        assert self._names(events) == ["download_started", "download_cancelled"]
        assert state.get_failed_chapters("Vinland Saga") == {}
        assert not state.is_chapter_downloaded("Vinland Saga", "71")

    def test_progress_after_cancel_flag_stops_download(
            self, worker, event_bus, state, monkeypatch, tmp_path):
        # The progress hook raises once the task's cancel flag is set,
        # as the worker's progress callback always has.
        def fake_dl(manga, chapter, output_dir, output_format, **kwargs):
            worker.cancel_download("Vinland Saga:71")
            kwargs["progress_callback"](1, 2)
            return tmp_path / "never.pdf"

        events = self._run(worker, event_bus, state, monkeypatch, fake_dl)

        assert self._names(events)[-1] == "download_cancelled"
        assert not state.is_chapter_downloaded("Vinland Saga", "71")


class TestSearchChannels:
    """A search on its own channel (the source chooser's) reaches only its
    own subscribers and its own cancel slot; the Search page's channel is
    the default, with the event names it always had."""

    SUFFIXES = ("started", "result", "source_done", "source_failed", "complete")

    @pytest.fixture
    def gates(self, monkeypatch):
        """Fake scrapers: each source answers one hit for the query; a
        source with a gate waits for it."""
        import types
        import memanga.scrapers as scrapers

        gates: dict[str, threading.Event] = {}

        class Fake:
            def __init__(self, domain):
                self.domain = domain

            def search(self, query):
                gate = gates.get(self.domain)
                if gate is not None:
                    gate.wait(10)
                return [types.SimpleNamespace(
                    title=f"{query} on {self.domain}",
                    url=f"https://{self.domain}/{query}",
                    cover_url=None, description=None)]
        monkeypatch.setattr(scrapers, "get_scraper", lambda domain: Fake(domain))
        yield gates
        for gate in gates.values():
            gate.set()

    def _record(self, bus, *channels):
        seen = []
        for channel in channels:
            for suffix in self.SUFFIXES:
                name = f"{channel}_{suffix}"
                bus.subscribe(name, lambda data, n=name: seen.append((n, data)))
        return seen

    @staticmethod
    def _until(bus, test, timeout=5.0):
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            bus.poll()
            if test():
                return True
            time.sleep(0.02)
        bus.poll()
        return test()

    def test_each_channel_publishes_only_its_own_events(self, worker, event_bus, gates):
        seen = self._record(event_bus, "search", "source_choice")
        worker.search_manga("piece", ["a.test", "b.test"], channel="source_choice")
        assert self._until(event_bus, lambda: any(
            n == "source_choice_complete" for n, _d in seen))
        names = [n for n, _d in seen]
        assert not any(n.startswith("search_") for n in names)
        assert set(names) == {"source_choice_started", "source_choice_result",
                              "source_choice_source_done", "source_choice_complete"}
        assert names.count("source_choice_result") == 2

        seen.clear()
        worker.search_manga("piece", ["a.test"])  # the Search page's
        assert self._until(event_bus, lambda: any(n == "search_complete" for n, _d in seen))
        names = [n for n, _d in seen]
        assert set(names) == {"search_started", "search_result", "search_source_done",
                              "search_complete"}
        result = next(d for n, d in seen if n == "search_result")
        assert set(result) == {"title", "url", "cover_url", "description", "source", "seq"}

    def test_a_new_search_or_a_cancel_ends_only_its_own_channel(self, worker, event_bus,
                                                                 gates):
        seen = self._record(event_bus, "search", "source_choice")
        gates["slow.test"] = threading.Event()
        worker.search_manga("old", ["slow.test"])
        first = worker._search_cancel["search"]
        worker.search_manga("pick", ["slow.test"], channel="source_choice")
        chooser = worker._search_cancel["source_choice"]

        worker.search_manga("new", ["fast.test"])  # replaces the Search page's only
        assert first.is_set() and not chooser.is_set()
        assert self._until(event_bus, lambda: any(
            n == "search_complete" and d["query"] == "new" for n, d in seen))

        worker.cancel_search("source_choice")
        assert chooser.is_set()
        assert "source_choice" not in worker._search_cancel
        worker.cancel_search("source_choice")  # nothing left: no error
        gates["slow.test"].set()
        assert not self._until(event_bus, lambda: any(
            n.endswith("_complete") and d["query"] in ("old", "pick") for n, d in seen),
            timeout=1.0)

        gates["slower.test"] = threading.Event()
        worker.search_manga("a", ["slower.test"])
        worker.search_manga("b", ["slower.test"], channel="source_choice")
        both = [worker._search_cancel["search"], worker._search_cancel["source_choice"]]
        worker.shutdown()
        assert all(cancel.is_set() for cancel in both)
        assert worker._search_cancel == {} and worker._search_pool == {}

    def test_a_search_returns_the_number_its_events_carry(self, worker, event_bus,
                                                         gates):
        import types

        seen = self._record(event_bus, "search", "source_choice")
        first = worker.search_manga("piece", ["a.test"])
        second = worker.search_manga("piece", ["b.test"], channel="source_choice")
        assert isinstance(first, int) and isinstance(second, int) and first != second
        assert self._until(event_bus, lambda: sum(
            n.endswith("_complete") for n, _d in seen) == 2)
        carried = {("source_choice" if name.startswith("source_choice_") else "search",
                    data["seq"]) for name, data in seen}
        assert carried == {("search", first), ("source_choice", second)}
        worker.network = types.SimpleNamespace(is_online=False)
        assert worker.search_manga("piece", ["a.test"], channel="source_choice") == -1


class TestImportedLibraryCheck:
    """The app's own check on a library made by the engine's import: an
    opted-in row downloads only after its baseline, and a first batch that
    looks too large is held back. The source is a fake scraper; nothing is
    downloaded."""

    TITLE = "Read Along"

    def _imported(self, tmp_path, progress):
        from memanga.trackers import importer
        from memanga.trackers.model import ANILIST
        from test_trackers_importer import NOW, SOURCE, Library, item, plan_for

        lib = Library(tmp_path / "library", ())
        plan = plan_for(lib, item(ANILIST, 50, "CURRENT", progress, titles=(self.TITLE,)),
                        item(ANILIST, 60, "CURRENT", 12, titles=("No Source Yet",)))
        plan.set_source("anilist:50", SOURCE)
        plan.set_auto_download("anilist:50", True)
        importer.apply_plan(plan, lib.config, lib.state, now=NOW)
        return lib

    def _check(self, worker, event_bus, monkeypatch, lib, numbers):
        import time
        import memanga.downloader as downloader
        from memanga.downloader import updates
        from memanga.scrapers.base import Chapter

        class Catalogue:
            def get_chapters(self, url):
                return [Chapter(number=str(n), url=f"https://x.test/{n}") for n in numbers]
        monkeypatch.setattr(updates, "get_scraper", lambda source: Catalogue())
        downloads = []
        monkeypatch.setattr(downloader, "download_chapter",
                            lambda *a, **k: downloads.append(a))
        monkeypatch.setattr(worker, "download_chapter",
                            lambda *a, **k: downloads.append(a))
        done = []
        event_bus.subscribe("check_complete", done.append)
        worker.check_updates(lib.config.get("manga"), lib.state, lib.config)
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not done:
            event_bus.poll()
            time.sleep(0.02)
        event_bus.poll()
        [payload] = done
        assert downloads == []
        return {r["manga"]["title"]: r for r in payload["results"]}

    def test_an_opted_in_row_gets_only_the_chapters_after_its_baseline(
            self, worker, event_bus, tmp_path, monkeypatch):
        lib = self._imported(tmp_path, 40)
        assert lib.state.get_last_chapter(self.TITLE) == "40"
        results = self._check(worker, event_bus, monkeypatch, lib, range(38, 43))
        assert [c.number for c in results[self.TITLE]["chapters"]] == ["41", "42"]
        assert "No Source Yet" not in results  # source-free: passed over
        assert lib.state.get_suspicious_batch(self.TITLE) is None

    def test_a_large_first_batch_is_held_back_and_reported(
            self, worker, event_bus, tmp_path, monkeypatch):
        lib = self._imported(tmp_path, 5)
        results = self._check(worker, event_bus, monkeypatch, lib, range(1, 153))
        assert results[self.TITLE]["chapters"] == []
        held = lib.state.get_suspicious_batch(self.TITLE)
        assert held is not None and held["count"] == 147
        warnings = [n for n in lib.state.get_notifications()
                    if n.get("type") == "warn" and self.TITLE in n.get("message", "")]
        assert len(warnings) == 1
        assert lib.state.get_last_chapter(self.TITLE) == "5"

    def test_a_source_that_catches_up_with_the_tracker_is_not_held_back(
            self, worker, event_bus, tmp_path, monkeypatch):
        lib = self._imported(tmp_path, 40)
        self._check(worker, event_bus, monkeypatch, lib, range(1, 41))
        lib.state.library.raise_read_elsewhere_upto(self.TITLE, 100)
        results = self._check(worker, event_bus, monkeypatch, lib, range(1, 102))
        assert [c.number for c in results[self.TITLE]["chapters"]] == ["101"]
        assert lib.state.get_suspicious_batch(self.TITLE) is None


def _wait(predicate, timeout=5.0):
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


_DOWNLOAD_EVENTS = ("download_queued", "download_started", "download_progress",
                    "download_complete", "download_error", "download_cancelled")


def _record_downloads(event_bus):
    seen = []
    for name in _DOWNLOAD_EVENTS:
        event_bus.subscribe(name, lambda d, n=name: seen.append((n, d)))
    return seen


class TestStopDownloads:
    """Stopping for closing: admission ends for good, the waiting list is
    dropped without any event, hold timers are cancelled and running
    chapters are signalled; they end on their own."""

    _queue = staticmethod(TestDownloadScheduling._queue)
    _refusal = staticmethod(TestSourceHolds._refusal)
    _live = staticmethod(TestSourceHolds._live)
    _queued = staticmethod(TestSourceHolds._queued)
    clock = TestSourceHolds.clock
    timers = TestSourceHolds.timers

    def test_queue_is_dropped_silently_and_running_ones_signalled(
            self, worker, event_bus, gated_downloads, state):
        self._queue(worker, gated_downloads, state,
                    *[f"s{i}.test/{i}" for i in range(1, 8)])
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2"})
        event_bus.poll()
        seen = _record_downloads(event_bus)
        queued, running = worker.stop_downloads()
        assert sorted(queued) == [f"M:{i}" for i in range(3, 8)]
        assert sorted(running) == ["M:1", "M:2"]
        assert worker._download_queue == []
        assert set(worker.active_tasks) == {"M:1", "M:2"}
        assert all(flag.is_set() for flag in worker.active_tasks.values())
        assert worker.owned_jobs() == (2, 0)
        gated_downloads.release_all()
        assert gated_downloads.wait_for(lambda: worker.owned_jobs() == (0, 0))
        # Nothing else starts once the slots are free.
        assert not gated_downloads.wait_for(
            lambda: gated_downloads.running, timeout=0.3)
        assert gated_downloads.max_running == 2
        event_bus.poll()
        dropped = {f"M:{i}" for i in range(3, 8)}
        assert [d for _, d in seen if d.get("task_id") in dropped] == []
        assert worker.active_tasks == {}

    @pytest.mark.parametrize("offline", [False, True])
    def test_nothing_is_admitted_after_the_stop(
            self, worker, event_bus, gated_downloads, state, offline):
        import types
        worker.pause_all()
        self._queue(worker, gated_downloads, state, "a.test/1")
        worker.stop_downloads()
        event_bus.poll()
        if offline:
            worker.network = types.SimpleNamespace(is_online=False)
        seen = _record_downloads(event_bus)
        gated_downloads.gates["M:2"] = threading.Event()
        assert worker.download_chapter(
            {"title": "M"}, types.SimpleNamespace(number="2", source="a.test"),
            "/tmp/out", "pdf", state, explicit=True) is None
        worker.resume_all()
        worker.set_max_concurrent_downloads(8)
        assert not gated_downloads.wait_for(
            lambda: gated_downloads.running, timeout=0.3)
        event_bus.poll()
        assert seen == []
        assert worker._download_queue == [] and worker.active_tasks == {}
        assert worker.owned_jobs() == (0, 0)

    def test_held_chapters_are_dropped_and_timers_cancelled(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        worker.set_max_concurrent_downloads(8)
        self._queue(worker, gated_downloads, state, "a.test/1", "a.test/2",
                    "a.test/3")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2"})
        gated_downloads.defer["M:1"] = self._refusal()
        gated_downloads.defer["M:2"] = self._refusal()
        gated_downloads.release("M:1", "M:2")
        assert gated_downloads.wait_for(
            lambda: self._queued(worker) == ["M:1", "M:2", "M:3"]
            and worker._active_downloads == 0)
        event_bus.poll()
        timer = self._live(timers)[0]
        seen = _record_downloads(event_bus)
        queued, running = worker.stop_downloads()
        assert sorted(queued) == ["M:1", "M:2", "M:3"] and running == []
        assert timer.cancelled and self._live(timers) == []
        assert worker.held_sources() == {}
        clock[0] += 120
        timer.fire()   # a wake-up that raced the stop
        assert not gated_downloads.wait_for(
            lambda: gated_downloads.running, timeout=0.3)
        event_bus.poll()
        assert seen == []
        assert worker.owned_jobs() == (0, 0)

    def test_chapter_deferred_after_the_stop_ends_cancelled(
            self, worker, event_bus, gated_downloads, state, clock, timers):
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        event_bus.poll()
        seen = _record_downloads(event_bus)
        holds = []
        event_bus.subscribe("source_hold", holds.append)
        assert worker.stop_downloads() == ([], ["M:1"])
        gated_downloads.defer["M:1"] = self._refusal()
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: worker.owned_jobs() == (0, 0))
        event_bus.poll()
        assert [(n, d["task_id"]) for n, d in seen] == [
            ("download_cancelled", "M:1")]
        assert holds == [] and self._live(timers) == []
        assert worker._download_queue == [] and worker.active_tasks == {}

    def test_calling_it_twice_is_harmless(
            self, worker, event_bus, gated_downloads, state):
        self._queue(worker, gated_downloads, state, "a.test/1", "b.test/2",
                    "c.test/3")
        assert gated_downloads.wait_for(
            lambda: len(gated_downloads.running) == 2)
        first = worker.stop_downloads()
        assert first[0] == ["M:3"] and len(first[1]) == 2
        assert worker.stop_downloads() == ([], [])
        gated_downloads.release_all()
        assert gated_downloads.wait_for(lambda: worker.owned_jobs() == (0, 0))


class TestCancelledBeforeStart:
    """A chapter cancelled after its slot was reserved and before its
    thread began never runs the pipeline and ends once as cancelled."""

    _queue = staticmethod(TestDownloadScheduling._queue)

    @pytest.mark.parametrize("how", ["cancel_download", "stop_downloads"])
    def test_reserved_job_does_nothing(
            self, worker, event_bus, gated_downloads, state, monkeypatch, how):
        started = []
        monkeypatch.setattr(worker._download_pool, "submit",
                            lambda fn, *args: started.append((fn, args))
                            or object())
        seen = _record_downloads(event_bus)
        self._queue(worker, gated_downloads, state, "a.test/1")
        attempt = worker.last_admitted_attempt("M:1")
        [(run, (item,))] = started
        assert worker._download_queue == [] and worker._active_downloads == 1
        if how == "cancel_download":
            worker.cancel_download("M:1")
        else:
            worker.stop_downloads()
        gated_downloads.gates["M:1"].set()
        run(item)   # its thread begins only now
        event_bus.poll()
        assert gated_downloads.max_running == 0   # the pipeline never ran
        names = [n for n, _ in seen]
        assert "download_started" not in names
        cancelled = [d for n, d in seen if n == "download_cancelled"]
        assert [(d["task_id"], d["attempt"]) for d in cancelled] == [
            ("M:1", attempt)]
        assert worker._active_downloads == 0
        assert worker._running_by_source == {} and worker.active_tasks == {}


class TestUnfinishedDownloads:
    """A series has unfinished downloads while a chapter of it is queued
    or its job has not returned, cancelled or not."""

    _queue = staticmethod(TestDownloadScheduling._queue)

    def test_a_cancelled_running_chapter_counts_until_its_job_returns(
            self, worker, gated_downloads, state):
        assert not worker.has_unfinished_downloads("M")
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        assert worker.has_unfinished_downloads("M")
        assert not worker.has_unfinished_downloads("Other")
        worker.cancel_download("M:1")
        assert not worker.is_pending("M:1")
        assert worker.has_unfinished_downloads("M")
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        assert not worker.has_unfinished_downloads("M")
        assert worker._started == {}

    def test_pending_ids_follow_the_series_title_not_the_id_text(
            self, worker, gated_downloads, state):
        worker.set_max_concurrent_downloads(2)
        self._queue(worker, gated_downloads, state, "a.test/1", title="Re")
        self._queue(worker, gated_downloads, state, "b.test/1", title="Re:Zero")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"Re:1", "Re:Zero:1"})
        self._queue(worker, gated_downloads, state, "a.test/2", title="Re")
        self._queue(worker, gated_downloads, state, "b.test/2", title="Re:Zero")
        assert sorted(worker.pending_download_ids("Re")) == ["Re:1", "Re:2"]
        assert sorted(worker.pending_download_ids("Re:Zero")) == [
            "Re:Zero:1", "Re:Zero:2"]
        assert worker.pending_download_ids("Unknown") == []
        worker.cancel_download("Re:1")
        assert worker.pending_download_ids("Re") == ["Re:2"]
        assert "Re:1" in gated_downloads.running
        assert worker.has_unfinished_downloads("Re")

    def test_a_cancelled_queued_chapter_stops_counting_at_once(
            self, worker, gated_downloads, state):
        worker.pause_all()
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert worker.has_unfinished_downloads("M")
        worker.cancel_download("M:1")
        assert not worker.has_unfinished_downloads("M")

    def test_a_new_request_does_not_hide_the_cancelled_job(
            self, worker, gated_downloads, state):
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        worker.cancel_download("M:1")
        worker.pause_all()
        # The replacement stays queued.
        self._queue(worker, gated_downloads, state, "a.test/1")
        worker.cancel_download("M:1")
        assert worker.active_tasks == {}
        assert worker._download_queue == []
        assert worker.has_unfinished_downloads("M")
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        assert not worker.has_unfinished_downloads("M")

    def test_the_job_is_settled_after_its_slot_is_back(
            self, worker, event_bus, gated_downloads, state):
        seen = []
        event_bus.subscribe("download_settled", lambda d: seen.append((
            d["task_id"], d["title"], d["attempt"],
            worker.has_unfinished_downloads("M"))))
        self._queue(worker, gated_downloads, state, "a.test/1")
        attempt = worker.last_admitted_attempt("M:1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(
            lambda: event_bus.poll() >= 0 and seen)
        assert seen == [("M:1", "M", attempt, False)]

    def test_a_rename_waits_for_a_cancelled_job(
            self, worker, gated_downloads, state, config):
        import types
        from memanga.gui.quick.core import edit_series
        controller = types.SimpleNamespace(worker=worker, config=config,
                                           state=state)
        self._queue(worker, gated_downloads, state, "a.test/1")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1"})
        worker.cancel_download("M:1")
        assert edit_series.title_problem(controller, "M", "Renamed") == (
            edit_series.WAIT_FOR_DOWNLOADS)
        gated_downloads.release("M:1")
        assert gated_downloads.wait_for(lambda: worker._active_downloads == 0)
        assert edit_series.title_problem(controller, "M", "Renamed") == ""


class TestWriterJobs:
    """Jobs that may write state or config are counted from submission
    until they end (after their last event); after the stop none starts
    its work and nothing new is accepted."""

    @staticmethod
    def _gated_check(monkeypatch, gate, entered):
        import memanga.downloader as downloader
        checked = []

        def _fake_check(manga, _state, return_all=False, **kw):
            checked.append(manga.get("title"))
            entered.set()
            gate.wait(5.0)
            return ([], []) if return_all else []

        monkeypatch.setattr(downloader, "check_for_updates", _fake_check)
        return checked

    @staticmethod
    def _manga(*titles):
        return [{"title": t, "status": "reading", "source": "mock.test",
                 "url": "u"} for t in titles]

    def test_counted_until_it_returns_and_its_event_comes_first(
            self, worker, event_bus):
        entered, gate = threading.Event(), threading.Event()
        seen = []
        event_bus.subscribe("job_done", seen.append)

        def _job():
            entered.set()
            gate.wait(5.0)
            event_bus.publish("job_done", 1)

        assert worker.submit_task(_job) is not None
        assert entered.wait(5.0)
        assert worker.owned_jobs() == (0, 1)
        gate.set()
        assert _wait(lambda: worker.owned_jobs() == (0, 0))
        # Counted down only after its last publish.
        assert event_bus.poll() == 1 and seen == [1]

    def test_submit_task_still_returns_the_result(self, worker):
        assert worker.submit_task(lambda: 42).result(timeout=2) == 42
        assert _wait(lambda: worker.owned_jobs() == (0, 0))

    def test_a_job_that_waits_for_a_person_is_not_counted(self, worker):
        entered, gate = threading.Event(), threading.Event()

        def _asks():
            entered.set()
            gate.wait(5.0)

        thread = worker.submit_waiting(_asks)
        try:
            assert entered.wait(5.0)
            assert worker.owned_jobs() == (0, 0)
            assert thread.daemon is True
        finally:
            gate.set()
        thread.join(5.0)
        assert not thread.is_alive()

    @pytest.mark.parametrize("stop", ["stop_downloads", "shutdown"])
    def test_a_job_that_waits_is_refused_after_the_stop(self, worker, stop):
        ran = []
        getattr(worker, stop)()
        assert worker.submit_waiting(lambda: ran.append(1)) is None
        assert ran == []

    def test_a_job_that_waits_is_refused_without_a_thread(self, worker, monkeypatch):
        def _refuse(self):
            raise RuntimeError("can't start new thread")

        monkeypatch.setattr(threading.Thread, "start", _refuse)
        assert worker.submit_waiting(lambda: None) is None

    def test_a_queued_job_never_runs_after_the_stop(self, worker):
        gate, started = threading.Event(), threading.Semaphore(0)

        def _busy():
            started.release()
            gate.wait(5.0)

        # The pool's three threads are all inside a job before the stop:
        # a job that has not started by then ends without its work and
        # would leave the count early.
        busy = [worker.submit_task(_busy) for _ in range(3)]
        assert all(started.acquire(timeout=5.0) for _ in range(3))
        ran = []
        try:
            assert worker.submit_task(lambda: ran.append(1)) is not None
            assert worker.owned_jobs() == (0, 4)
            worker.stop_downloads()
            assert worker.submit_task(lambda: ran.append(2)) is None
            assert worker.owned_jobs() == (0, 4)
        finally:
            gate.set()
        assert all(f is not None for f in busy)
        assert _wait(lambda: worker.owned_jobs() == (0, 0))
        assert ran == []

    def test_a_refused_submission_gives_its_count_back(
            self, worker, state, monkeypatch):
        def _refuse(*args, **kwargs):
            raise RuntimeError("cannot schedule new futures after shutdown")

        monkeypatch.setattr(worker._pool, "submit", _refuse)
        assert worker.submit_task(lambda: None) is None
        worker.check_updates(self._manga("A"), state, config=None,
                             force=True, queue_all=True)
        assert worker.owned_jobs() == (0, 0)
        assert worker.download_counts()["listing"] == 0

    def test_a_check_stops_at_the_next_manga(
            self, worker, event_bus, state, monkeypatch):
        entered, gate = threading.Event(), threading.Event()
        checked = self._gated_check(monkeypatch, gate, entered)
        seen = []
        for name in ("check_complete", "check_progress", "check_error"):
            event_bus.subscribe(name, lambda d, n=name: seen.append(n))
        worker.check_updates(self._manga("A", "B"), state, config=None,
                             force=True, queue_all=True)
        try:
            assert entered.wait(5.0)
            worker.stop_downloads()
        finally:
            gate.set()
        assert _wait(lambda: worker.owned_jobs() == (0, 0))
        event_bus.poll()
        assert checked == ["A"]
        assert "check_complete" not in seen
        assert worker.download_counts()["listing"] == 0

    def test_cancel_all_stops_a_download_all_still_listing(
            self, worker, event_bus, state, monkeypatch):
        # "Cancel all" while "Download all" checks its series: it stops at
        # the next series and its result says so (it queues nothing). A
        # request made after the cancel is not touched.
        entered, gate = threading.Event(), threading.Event()
        checked = self._gated_check(monkeypatch, gate, entered)
        seen = []
        event_bus.subscribe("check_complete", seen.append)
        worker.check_updates(self._manga("A", "B"), state, config=None,
                             force=True, queue_all=True)
        try:
            assert entered.wait(5.0)
            assert worker.cancel_all() == ([], [])
        finally:
            gate.set()
        assert _wait(lambda: worker.owned_jobs() == (0, 0))
        event_bus.poll()
        assert checked == ["A"]
        assert [d.get("cancelled") for d in seen] == [True]
        worker.check_updates(self._manga("C"), state, config=None,
                             force=True, queue_all=True)
        assert _wait(lambda: worker.owned_jobs() == (0, 0))
        event_bus.poll()
        assert checked == ["A", "C"]
        assert "cancelled" not in seen[-1]

    @pytest.mark.parametrize("queue_all, request_id, listing", [
        (True, None, 1),     # Download all: the user's request
        (True, 7, 0),        # a page's own lookup
        (False, None, 0),    # the background sweep
    ])
    def test_only_a_download_request_counts_as_listing(
            self, worker, event_bus, state, monkeypatch, queue_all,
            request_id, listing):
        entered, gate = threading.Event(), threading.Event()
        self._gated_check(monkeypatch, gate, entered)
        worker.check_updates(self._manga("A"), state, config=None,
                             force=True, queue_all=queue_all,
                             request_id=request_id)
        try:
            assert entered.wait(5.0)
            assert worker.download_counts()["listing"] == listing
            assert worker.owned_jobs() == (0, 1)
        finally:
            gate.set()
        assert _wait(lambda: worker.owned_jobs() == (0, 0))
        assert worker.download_counts()["listing"] == 0
        event_bus.poll()

    @pytest.mark.parametrize("queue_all, request_id, announced", [
        (True, None, [1, 0]),   # Download all: the user's request
        (True, 7, []),          # a page's own lookup
        (False, None, []),      # the background sweep
    ])
    def test_a_download_all_announces_its_listing(
            self, worker, event_bus, state, monkeypatch, queue_all,
            request_id, announced):
        # Nothing is queued while a "Download all" lists its chapters, so
        # no download event tells the pages it is live work: its count is
        # announced when it starts and again after it ended.
        entered, gate = threading.Event(), threading.Event()
        self._gated_check(monkeypatch, gate, entered)
        seen = []
        event_bus.subscribe("downloads_listing", lambda d: seen.append(d["listing"]))
        worker.check_updates(self._manga("A"), state, config=None,
                             force=True, queue_all=queue_all,
                             request_id=request_id)
        try:
            assert entered.wait(5.0)
            event_bus.poll()
            assert seen == announced[:1]
        finally:
            gate.set()
        assert _wait(lambda: event_bus.poll() >= 0 and seen == announced)
        assert worker.download_counts()["listing"] == 0

    @pytest.mark.parametrize("offline", [False, True])
    def test_writers_are_refused_after_the_stop_without_an_event(
            self, worker, event_bus, state, monkeypatch, offline):
        import types
        import memanga.downloader as downloader
        monkeypatch.setattr(
            downloader, "check_for_updates",
            lambda *a, **k: pytest.fail("a check ran after the stop"))
        worker.stop_downloads()
        if offline:
            worker.network = types.SimpleNamespace(is_online=False)
        seen = []
        for name in ("check_error", "check_complete", "kindle_error",
                     "kindle_resend_done", "sources_health_updated"):
            event_bus.subscribe(name, lambda d, n=name: seen.append(n))
        worker.check_updates(self._manga("A"), state, config=None,
                             force=True, queue_all=True)
        assert worker.send_pending({"title": "M"}, "1", state, None) is None
        worker.ping_sources(["mock.test"], state)
        assert worker.submit_task(lambda: None) is None
        assert worker.owned_jobs() == (0, 0)
        assert event_bus.poll() == 0 and seen == []

    def test_search_is_not_counted(self, worker, monkeypatch):
        submitted = []
        monkeypatch.setattr(worker._pool, "submit",
                            lambda fn, *a, **k: submitted.append(fn)
                            or object())
        worker.search_manga("x", ["mock.test"])
        assert worker.owned_jobs() == (0, 0)
        worker.submit_task(lambda: None)   # counted, never run here
        assert worker.owned_jobs() == (0, 1)


class TestDownloadCounts:
    """What closing asks about: running, waiting (held among them),
    paused and pending listings; reading never drops an expired hold."""

    _queue = staticmethod(TestDownloadScheduling._queue)
    _refusal = staticmethod(TestSourceHolds._refusal)
    _queued = staticmethod(TestSourceHolds._queued)
    clock = TestSourceHolds.clock
    timers = TestSourceHolds.timers

    def test_idle(self, worker):
        assert worker.download_counts() == {
            "running": 0, "waiting": 0, "held": 0, "paused": False,
            "listing": 0, "stopped": False}
        worker.stop_downloads()
        assert worker.download_counts()["stopped"] is True

    def test_running_waiting_held_and_paused(
            self, worker, gated_downloads, state, clock, timers):
        worker.set_max_concurrent_downloads(8)
        self._queue(worker, gated_downloads, state, "a.test/1", "a.test/2",
                    "a.test/3", "b.test/4")
        assert gated_downloads.wait_for(
            lambda: gated_downloads.running == {"M:1", "M:2", "M:4"})
        gated_downloads.defer["M:1"] = self._refusal()
        gated_downloads.defer["M:2"] = self._refusal()
        gated_downloads.release("M:1", "M:2")
        assert gated_downloads.wait_for(
            lambda: self._queued(worker) == ["M:1", "M:2", "M:3"]
            and worker._active_downloads == 1)
        assert worker.download_counts() == {
            "running": 1, "waiting": 3, "held": 3, "paused": False,
            "listing": 0, "stopped": False}
        worker.pause_all()
        assert worker.download_counts()["paused"] is True
        clock[0] += 120   # the hold has expired; its wake-up has not run
        counts = worker.download_counts()
        assert counts["held"] == 0 and counts["waiting"] == 3
        assert "a.test" in worker._source_holds   # not dropped by reading
        gated_downloads.release_all()


class TestCloseTexts:
    @pytest.mark.parametrize("counts, start", [
        (dict(running=2, waiting=5),
         "2 chapters are downloading and 5 are waiting."),
        (dict(running=1, waiting=1), "1 chapter is downloading and 1 is waiting."),
        (dict(running=1, waiting=3), "1 chapter is downloading and 3 are waiting."),
        (dict(running=2, waiting=1), "2 chapters are downloading and 1 is waiting."),
        (dict(running=2), "2 chapters are downloading."),
        (dict(running=1), "1 chapter is downloading."),
        (dict(waiting=5), "5 chapters are waiting to download."),
        (dict(waiting=1), "1 chapter is waiting to download."),
        (dict(waiting=5, held=3),
         "5 chapters are waiting to download. 3 of the waiting ones are "
         "held because a source asked to wait."),
        (dict(waiting=5, held=1),
         "5 chapters are waiting to download. 1 of the waiting ones is "
         "held because a source asked to wait."),
        (dict(running=1, waiting=4, paused=True),
         "1 chapter is downloading and 4 are waiting. Downloads are "
         "paused."),
        (dict(listing=1),
         "A download request is still looking up its chapters."),
        (dict(running=1, listing=2),
         "1 chapter is downloading. A download request is still "
         "looking up its chapters."),
    ])
    def test_question(self, counts, start):
        from memanga.gui.workers import close_downloads_text
        text = close_downloads_text(counts)
        assert text.startswith(start + "\n\n")
        assert "the waiting list is not kept" in text
        assert "looking up chapters, that cannot be interrupted" in text
        assert "request already sent" not in text
        assert text.endswith("To get the rest later, use Download all again.")

    @pytest.mark.parametrize("downloads, other, lines", [
        (2, 0, ["2 chapters are stopping or being saved."]),
        (1, 0, ["1 chapter is stopping or being saved."]),
        (0, 1, ["1 other task is finishing."]),
        (0, 2, ["2 other tasks are finishing."]),
        (3, 2, ["3 chapters are stopping or being saved.",
                "2 other tasks are finishing."]),
        (0, 0, []),
    ])
    def test_wait(self, downloads, other, lines):
        from memanga.gui.workers import closing_wait_text
        text = closing_wait_text(downloads, other)
        head, _, tail = text.partition("\n\n")
        assert head.split("\n") == ["Finishing before MeManga closes…"] + lines
        assert "cannot be interrupted" in tail
        assert tail.endswith("MeManga closes by itself when this is done.")


def test_the_shown_domain_and_the_scheduling_key_are_apart():
    # The key of a known scraper is its "module:Class" path, shared by
    # its domains; events give the domain beside it for people to read.
    from types import SimpleNamespace

    from memanga.gui.workers import download_source_domain, download_source_key

    manga = {"title": "T", "sources": [{"source": "www.MangaPark.cc",
                                        "url": "https://mangapark.cc/title/1"}]}
    chapter = SimpleNamespace(number="1", source=None)
    assert download_source_domain(manga, chapter) == "mangapark.cc"
    assert download_source_key(manga, chapter).endswith(":MangaParkCCScraper")
    backup = SimpleNamespace(number="1", source="MangaDex.org")
    assert download_source_domain(manga, backup) == "mangadex.org"
    assert download_source_domain({"title": "T"}, SimpleNamespace(source="")) == ""
    assert download_source_key({"title": "T"}, SimpleNamespace(source="")) == "unknown"
