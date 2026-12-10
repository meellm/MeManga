"""Reading a chapter online: the setting, when a chapter can be read so,
and the real seam fetching the chapter's pages from its source into its
own cache folder (the engine's chapter download is a fake here); the
library's own folder, and deleting in the background only."""

from __future__ import annotations

import functools
import hashlib
import itertools
import logging
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from memanga.downloader.errors import DownloaderError, SourceUnavailableError
from memanga.gui.quick.seams import read_online as ro
from memanga.gui.quick.seams.read_online import FakeReadOnline, SourceReadOnline

# The seam's run id in these tests: an open's folders are "<RUN>-<token>"
# and "w<RUN>-<token>".
RUN = "0123456789abcdef"
ENTRY = {"number": "12.5", "url": "https://source.test/12.5", "source": "source.test"}
MANGA = {"title": "Berserk", "sources": [{"url": "https://primary.test/b",
                                         "source": "primary.test"}]}


def _now(ms, fn):
    fn()


def _inline(fn, done, failed):
    try:
        result = fn()
    except Exception as error:  # noqa: BLE001
        failed(error)
    else:
        done(result)


class Fetch:
    """The engine's ``download_chapter`` for an image format: pages into
    ``output_dir/<title>/Chapter <n>``, progress per page, a cancel raises."""

    def __init__(self, pages=3):
        self.pages = pages
        self.calls = []
        self.error = None

    def __call__(self, manga, chapter, output_dir, **options):
        self.calls.append((manga, chapter, output_dir, options))
        for page in range(1, self.pages + 1):
            if options["cancel_event"].is_set():
                raise InterruptedError("Download cancelled")
            options["progress_callback"](page, self.pages)
        if self.error is not None:
            raise self.error
        folder = output_dir / manga["title"] / f"Chapter {chapter.number}"
        folder.mkdir(parents=True)
        for page in range(1, self.pages + 1):
            (folder / f"{page:03d}.jpg").write_bytes(b"page")
        return folder


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def root(tmp_path):
    return tmp_path / "cache" / "online"


@pytest.fixture
def fetch():
    return Fetch()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def seam(controller, root, fetch, clock):
    return SourceReadOnline(controller, root=root, defer=_now, run=_inline, fetch=fetch,
                            clock=clock, run_id=RUN)


def _folder(root, token):
    """The chapter folder of this run's ``token``."""
    return root / f"{RUN}-{token}"


def _work(root, token):
    """The work folder of this run's ``token``."""
    return root / f"w{RUN}-{token}"


def _ready(seam):
    """The run's first sweep is handed over: later opens hand over only
    their fetch."""
    seam._sweep_leftovers()


def _open(seam, entry=ENTRY, progress=None):
    answers = []
    token = seam.open(MANGA, entry, lambda t, folder: answers.append(("done", t, folder)),
                      lambda t, text: answers.append(("failed", t, text)), progress=progress)
    return token, answers


# ── the setting ─────────────────────────────────────────────────────


def test_the_setting_is_on_by_default_and_written(seam, controller, event_bus):
    published = []
    event_bus.subscribe(ro.EVENT, published.append)
    assert seam.enabled() is True
    assert seam.set_enabled(False) is None
    assert controller.config.get(ro.SETTING) is False
    assert seam.enabled() is False
    event_bus.poll()
    assert published == [{"on": False}]


def test_a_failed_save_leaves_the_setting(seam, controller, monkeypatch):
    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", fail)
    error = seam.set_enabled(False)
    assert isinstance(error, OSError)
    assert seam.enabled() is True


def test_reading_online_needs_the_setting_the_network_and_an_address(seam, controller):
    assert seam.can_read(MANGA, ENTRY) is True
    assert seam.can_read(MANGA, {"number": "3"}) is False
    controller.network.is_online = False
    assert seam.can_read(MANGA, ENTRY) is False
    controller.network.is_online = True
    controller.config.set(ro.SETTING, False)
    assert seam.can_read(MANGA, ENTRY) is False


def test_the_source_is_the_entry_s_else_the_primary(seam):
    assert seam.source_of(MANGA, ENTRY) == "source.test"
    assert seam.source_of(MANGA, {"number": "1"}) == "primary.test"
    assert seam.source_of({"title": "x", "source": "single.test"}, {}) == "single.test"


# ── fetching the chapter ────────────────────────────────────────────


def test_it_is_the_real_backend():
    assert SourceReadOnline.STUB is False


def test_the_pages_land_in_the_token_s_folder(seam, root, fetch, controller, tmp_path):
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    token, answers = _open(seam)
    folder = _folder(root, token)
    assert answers == [("done", token, folder)]
    assert sorted(p.name for p in folder.iterdir()) == ["001.jpg", "002.jpg", "003.jpg"]
    assert not _work(root, token).exists()
    ((manga, chapter, output_dir, options),) = fetch.calls
    assert output_dir == _work(root, token)
    assert (chapter.number, chapter.url, chapter.source) == (
        "12.5", "https://source.test/12.5", "source.test")
    # Nothing recorded and nothing delivered: no state, no template, no hook.
    assert options["state"] is None
    assert options["output_format"] == "jpg"
    assert options["naming_template"] is None and options["post_processing"] is None
    assert options["allow_partial"] is False
    assert isinstance(options["cancel_event"], threading.Event)
    # Nothing written outside the cache root.
    written = {p for p in tmp_path.rglob("*") if p.is_file()} - before
    assert written and all(root in p.parents for p in written)


def test_the_fetch_takes_the_library_s_settings_and_records_nothing(seam, fetch,
                                                                   controller):
    entry = dict(ENTRY, group_names=["Group A", "Group B"], group_ids=["ga", "gb"])
    _open(seam, entry)
    ((_manga, chapter, _output_dir, options),) = fetch.calls
    assert options["state"] is None
    assert options["config_dir"] == controller.config.config_dir
    # The listed entry's groups travel with the chapter: no state needed.
    assert (chapter.group_names, chapter.group_ids) == (["Group A", "Group B"],
                                                        ["ga", "gb"])


def test_an_entry_without_its_source_is_fetched_from_the_named_one(seam, fetch):
    entry = {"number": "3", "url": "https://primary.test/3"}
    _open(seam, entry)
    assert fetch.calls[0][1].source == seam.source_of(MANGA, entry) == "primary.test"


def test_an_entry_without_an_address_is_not_fetched(seam, fetch):
    token, answers = _open(seam, {"number": "3"})
    assert answers == [("failed", token, ro.NOT_OPENED)]
    assert fetch.calls == []


def test_a_failure_cleans_up_and_says_why(seam, root, fetch):
    fetch.error = RuntimeError("HTTP 500")
    token, answers = _open(seam)
    assert answers == [("failed", token, "This chapter could not be opened online: HTTP 500")]
    assert not _folder(root, token).exists() and not _work(root, token).exists()


def test_a_source_asking_to_wait_says_so(seam, fetch):
    fetch.error = SourceUnavailableError("busy", host="img.source.test", retry_after=60)
    token, answers = _open(seam)
    assert answers == [("failed", token,
                        "img.source.test asked to wait. Try again in a little while.")]



def _connection_error():
    import requests

    return requests.exceptions.ConnectionError(
        "HTTPSConnectionPool(host='img.source.test', port=443): Max retries exceeded")


def _wrapped_connection_error():
    try:
        raise _connection_error()
    except Exception as error:
        try:
            raise DownloaderError("Failed to get pages") from error
        except DownloaderError as wrapper:
            return wrapper


@pytest.mark.parametrize("error", [
    _connection_error(),
    _wrapped_connection_error(),
    DownloaderError("Failed to get pages: HTTPSConnectionPool(host='x'): Max retries exceeded"),
    DownloaderError("Failed to get pages: read timed out"),
], ids=["connection", "wrapped", "text-only", "timed-out"])
def test_a_lost_connection_reads_plainly(error):
    text = ro.failure_text(error, "source.test")
    assert text == ro.NO_CONNECTION
    assert "ConnectionPool" not in text and "Max retries" not in text


def test_a_lost_connection_from_the_fetch_says_so(seam, fetch):
    fetch.error = _wrapped_connection_error()
    token, answers = _open(seam)
    assert answers == [("failed", token, ro.NO_CONNECTION)]


def test_other_failures_keep_their_text():
    busy = SourceUnavailableError("busy", host="img.source.test", retry_after=60)
    assert ro.failure_text(busy, "source.test") == (
        "img.source.test asked to wait. Try again in a little while.")
    assert ro.failure_text(DownloaderError("no pages"), "source.test") == (
        "This chapter could not be opened online: no pages")
    assert ro.failure_text(ValueError("bad page"), "source.test") == (
        "This chapter could not be opened online: bad page")


def test_offline_answers_without_fetching(seam, controller, root, fetch):
    controller.network.is_online = False
    token, answers = _open(seam)
    assert answers == [("failed", token, ro.OFFLINE)]
    assert fetch.calls == [] and not root.exists()


def test_a_cancel_stops_the_fetch_and_nothing_answers(seam, root, fetch):
    _ready(seam)
    later = []
    seam._run = lambda fn, done, failed: later.append(lambda: _inline(fn, done, failed))
    token, answers = _open(seam)
    seam.cancel(token)
    later[0]()
    assert fetch.calls[0][3]["cancel_event"].is_set()
    assert answers == []
    assert not _folder(root, token).exists() and not _work(root, token).exists()


def _through_the_task_runner(controller, root, fetch, clock, event_bus, inline=True):
    from memanga.gui.quick.core.tasks import Tasks

    from ..conftest import FakeWorker

    worker = FakeWorker()
    worker.inline = inline
    tasks = Tasks(event_bus, worker)
    seam = SourceReadOnline(controller, root=root, defer=_now, run=tasks.run, fetch=fetch,
                            clock=clock, run_id=RUN)
    return seam, worker


@pytest.mark.parametrize("error, traceback", [
    (OSError("Name or service not known"), False),
    (DownloaderError("Failed to get pages: timed out"), False),
    (SourceUnavailableError("busy", host="img.source.test", retry_after=60), False),
    (RuntimeError("HTTP 500"), True),
])
def test_a_failure_is_logged_once(controller, root, fetch, clock, event_bus, caplog, error,
                                  traceback):
    # The network or the source failing is one line; a fault of the code
    # keeps its traceback. The task runner logs nothing more.
    seam, _worker = _through_the_task_runner(controller, root, fetch, clock, event_bus)
    fetch.error = error
    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        token, answers = _open(seam)
        event_bus.poll()
    assert [answer[:2] for answer in answers] == [("failed", token)]
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert [r.getMessage().split(":")[0] for r in warnings] == [
        "Could not open chapter 12.5 online"]
    assert bool(warnings[0].exc_info) is traceback


def test_a_cancel_logs_no_warning(controller, root, fetch, clock, event_bus, caplog):
    seam, worker = _through_the_task_runner(controller, root, fetch, clock, event_bus,
                                            inline=False)
    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        token, answers = _open(seam)
        worker.jobs_submitted.pop(0)()  # the run's first sweep
        event_bus.poll()
        assert len(worker.jobs_submitted) == 1  # the fetch
        seam.cancel(token)
        worker.jobs_submitted.pop(0)()
        event_bus.poll()
    assert answers == []
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_the_fetch_publishes_its_pages_on_the_bus(seam, event_bus):
    published = []
    event_bus.subscribe(ro.PROGRESS_EVENT, published.append)
    token, answers = _open(seam)
    event_bus.poll()
    assert published == [{"token": token, "current": n, "total": 3} for n in (1, 2, 3)]
    assert answers[0][0] == "done"


def test_progress_of_a_running_open_follows_the_clock(seam, event_bus, clock):
    seen = []
    seam._run = lambda fn, done, failed: None  # still fetching
    token, _answers = _open(seam, progress=lambda t, current, total: seen.append(current))
    for now, current in ((0.0, 1), (0.05, 2), (0.15, 3), (0.2, 4), (0.3, 5)):
        clock.now = now
        event_bus.publish(ro.PROGRESS_EVENT, {"token": token, "current": current, "total": 9})
        event_bus.poll()
    assert seen == [1, 3, 5]
    seam.cancel(token)
    event_bus.publish(ro.PROGRESS_EVENT, {"token": token, "current": 6, "total": 9})
    event_bus.poll()
    assert seen == [1, 3, 5]


# ── its folders ─────────────────────────────────────────────────────


def test_release_deletes_only_its_own_folders(seam, root, tmp_path):
    token, answers = _open(seam)
    folder = answers[0][2]
    other = tmp_path / "other" / "5"
    other.mkdir(parents=True)
    named = root / "notes"
    named.mkdir()
    work = root / "w42"
    work.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    link = root / "77"
    link.symlink_to(outside, target_is_directory=True)
    for path in (other, named, link, root):
        seam.release(path)
    assert other.is_dir() and named.is_dir() and link.is_symlink()
    assert (outside / "keep.txt").exists()
    seam.release(folder)
    seam.release(work)
    assert not folder.exists() and not work.exists()


def test_the_first_open_empties_only_its_own_root(controller, root, tmp_path, fetch):
    left = root / "3"
    left.mkdir(parents=True)
    (left / "001.jpg").write_bytes(b"x")
    (root / "w4").mkdir()
    (root / "note.txt").write_text("kept")
    sibling = tmp_path / "cache" / "4"
    sibling.mkdir()
    seam = SourceReadOnline(controller, root=root, defer=_now, run=_inline, fetch=fetch,
                            run_id=RUN)
    assert left.exists()  # nothing on disk is touched before an open
    _open(seam)
    assert not left.exists() and not (root / "w4").exists()
    assert (root / "note.txt").exists()
    assert sibling.exists()


def test_clear_cache_keeps_held_and_in_work_folders(seam, root):
    _token, answers = _open(seam)
    held = answers[0][2]
    later = []
    seam._run = lambda fn, done, failed: later.append(fn)
    fetching, _answers = _open(seam)
    work = _work(root, fetching)
    work.mkdir()
    for stray in ("99", "w98"):
        (root / stray).mkdir()
    seam.clear_cache()
    assert len(later) == 2  # the fetch, and the clear handed to the background
    later.pop()()
    assert sorted(p.name for p in root.iterdir()) == sorted([held.name, work.name])


def test_the_fake_answers_at_once(tmp_path):
    fake = FakeReadOnline(tmp_path)
    answers = []
    token = fake.open(MANGA, ENTRY, lambda t, f: answers.append((t, f)), None,
                      progress=lambda *args: None)
    assert answers == [(token, tmp_path)]
    assert fake.opens == [("Berserk", "12.5")]
    assert fake.can_read(MANGA, ENTRY) and not fake.can_read(MANGA, {"number": "1"})


# ── the library's own folder; deleting in the background ────────────


def _on_gui():
    return threading.current_thread() is threading.main_thread()


class Runner:
    """Background jobs kept until asked for: each runs on a thread of its
    own and is answered on the caller's (the GUI) thread. While ``refuse``
    is above 0, a job is refused (0, as ``Tasks.run``)."""

    def __init__(self):
        self.jobs = []
        self.refuse = 0
        self._ids = itertools.count(1)

    def __call__(self, fn, done, failed):
        if self.refuse:
            self.refuse -= 1
            return 0
        self.jobs.append((fn, done, failed))
        return next(self._ids)

    def take(self, index=0):
        """Run one job now; returns its answer, to be called."""
        fn, done, failed = self.jobs.pop(index)
        outcome = {}

        def body():
            try:
                outcome["value"] = fn()
            except Exception as error:  # noqa: BLE001
                outcome["error"] = error

        thread = threading.Thread(target=body)
        thread.start()
        thread.join()
        if "error" in outcome:
            return lambda: failed(outcome["error"])
        return lambda: done(outcome["value"])

    def work(self):
        """Run and answer jobs until none is left."""
        while self.jobs:
            self.take()()


class Removals:
    """Every folder deletion: ``(path, on the GUI thread)``; ``before[name]``
    runs just before the folder of that name is deleted."""

    def __init__(self):
        self.calls = []
        self.before = {}

    def on_gui(self):
        return [path for path, gui in self.calls if gui]


@pytest.fixture
def runner():
    return Runner()


@pytest.fixture
def removals(monkeypatch):
    real = shutil.rmtree
    record = Removals()

    def rmtree(path, *args, **kwargs):
        path = Path(path)
        record.calls.append((path, _on_gui()))
        hook = record.before.pop(path.name, None)
        if hook is not None:
            hook()
        return real(path, *args, **kwargs)

    monkeypatch.setattr(ro.shutil, "rmtree", rmtree)
    return record


@pytest.fixture
def bg(controller, root, fetch, runner):
    """A seam whose background work waits for ``runner``; its run's first
    sweep is done."""
    seam = SourceReadOnline(controller, root=root, defer=_now, run=runner, fetch=fetch,
                            run_id=RUN)
    _ready(seam)
    runner.work()
    return seam


def _library(folder):
    return SimpleNamespace(config=SimpleNamespace(config_dir=folder))


def _pages(folder):
    return sorted(p.name for p in folder.iterdir())


PAGES = ["001.jpg", "002.jpg", "003.jpg"]


def test_the_namespace_is_the_config_folder_s_hash(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "library"
    expected = hashlib.sha256(str(folder).encode("utf-8")).hexdigest()[:16]
    assert ro.namespace(_library(folder)) == expected
    assert ro.namespace(_library("library")) == expected  # made absolute
    assert not folder.exists()  # nothing is read from disk
    assert ro.namespace(None) == ro.namespace(_library(None)) == "default"


def test_each_library_reads_online_in_its_own_folder(tmp_path, monkeypatch, fetch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(ro, "_cache_location", lambda: cache)

    def seam(controller):
        return SourceReadOnline(controller, defer=_now, run=_inline, fetch=fetch, run_id=RUN)

    one, two = seam(_library(tmp_path / "one")), seam(_library(tmp_path / "two"))
    assert one.root.parent == two.root.parent == cache / "online"
    assert one.root != two.root
    assert seam(_library(str(tmp_path / "one"))).root == one.root
    assert seam(None).root == cache / "online" / "default"
    earlier = cache / "online" / "5"  # left by an earlier build
    earlier.mkdir(parents=True)

    first, one_answers = _open(one)
    second, two_answers = _open(two)
    assert first == second == 1
    held_one, held_two = one_answers[0][2], two_answers[0][2]
    assert (held_one, held_two) == (_folder(one.root, 1), _folder(two.root, 1))
    assert [call[2] for call in fetch.calls] == [_work(one.root, 1), _work(two.root, 1)]

    stray = two.root / "99"
    stray.mkdir()
    (stray / "page.png").write_bytes(b"x" * 300)
    assert one.cache_bytes() == 3 * len(b"page")
    one.clear()
    one.clear_cache()
    assert _pages(held_two) == PAGES and stray.is_dir()
    two.clear_cache()
    assert _pages(held_one) == PAGES and _pages(held_two) == PAGES
    assert not stray.exists() and earlier.is_dir()


def test_the_first_open_does_not_wait_and_the_leftovers_still_go(controller, root, fetch,
                                                                 runner, removals):
    # Leftovers of earlier runs, among them the plain names of earlier
    # builds ("1", "w1") and another run's names.
    for name in ("1", "w1", "7", "aaaaaaaaaaaaaaaa-1", "waaaaaaaaaaaaaaaa-1"):
        (root / name).mkdir(parents=True)
        (root / name / "001.jpg").write_bytes(b"old")
    filled = []

    def fetch_into(manga, chapter, output_dir, **options):
        filled.append(output_dir.exists() and any(output_dir.iterdir()))
        return fetch(manga, chapter, output_dir, **options)

    seam = SourceReadOnline(controller, root=root, defer=_now, run=runner, fetch=fetch_into,
                            run_id=RUN)
    first, answers = _open(seam)
    # The sweep and the fetch are both handed over at once, the sweep first.
    assert len(runner.jobs) == 2 and runner.jobs[0][0] == seam._sweep
    second, more = _open(seam)
    assert len(runner.jobs) == 3  # one sweep a run
    runner.take(1)()  # the first fetch answers while the sweep is still held
    assert answers == [("done", first, _folder(root, first))]
    assert (root / "1" / "001.jpg").read_bytes() == b"old"
    runner.work()
    assert more == [("done", second, _folder(root, second))]
    assert sorted(p.name for p in root.iterdir()) == sorted(
        [_folder(root, first).name, _folder(root, second).name])
    assert _pages(_folder(root, first)) == PAGES
    assert (_folder(root, first) / "001.jpg").read_bytes() == b"page"
    assert filled == [False, False]
    assert removals.calls and removals.on_gui() == []


def test_a_refused_sweep_still_starts_the_open_and_is_tried_again(controller, root, fetch,
                                                                  runner):
    runner.refuse = 1
    seam = SourceReadOnline(controller, root=root, defer=_now, run=runner, fetch=fetch,
                            run_id=RUN)
    token, answers = _open(seam)
    assert len(runner.jobs) == 1  # the fetch
    runner.work()
    assert answers == [("done", token, _folder(root, token))]
    _open(seam)
    assert [job[0] for job in runner.jobs][0] == seam._sweep  # tried again
    runner.work()
    _open(seam)
    assert all(job[0] != seam._sweep for job in runner.jobs)  # once it was taken


def test_release_deletes_in_the_background_only_its_own(bg, root, runner, removals,
                                                       tmp_path):
    token, answers = _open(bg)
    runner.work()
    folder = answers[0][2]
    bg.release(folder)
    assert folder.is_dir() and removals.on_gui() == []
    runner.work()
    assert not folder.exists()

    elsewhere = tmp_path / "elsewhere" / "4"
    elsewhere.mkdir(parents=True)
    named = root / "notes"
    named.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("x")
    link = root / "8"
    link.symlink_to(target, target_is_directory=True)
    for path in (elsewhere, named, link, root):
        bg.release(path)
    runner.work()
    assert elsewhere.is_dir() and named.is_dir() and link.is_symlink()
    assert (target / "keep.txt").exists()
    assert removals.on_gui() == []


def test_a_failed_fetch_cleans_up_on_its_own_thread(controller, root, runner, removals):
    def broken(manga, chapter, output_dir, **options):
        (output_dir / "Berserk").mkdir(parents=True)
        _folder(root, 1).mkdir()  # a partial result
        raise OSError("connection reset")

    seam = SourceReadOnline(controller, root=root, defer=_now, run=runner, fetch=broken,
                            run_id=RUN)
    token, answers = _open(seam)
    runner.work()
    assert [answer[:2] for answer in answers] == [("failed", token)]
    assert answers[0][2].startswith("This chapter could not be opened online")
    assert not _folder(root, 1).exists() and not _work(root, 1).exists()
    assert {path.name for path, _gui in removals.calls} >= {_folder(root, 1).name,
                                                            _work(root, 1).name}
    assert removals.on_gui() == []


def test_an_answer_nobody_waits_for_is_deleted_in_the_background(bg, root, runner,
                                                                 removals):
    token, answers = _open(bg)
    answer = runner.take()  # the pages are fetched...
    bg.cancel(token)  # ...and the reader moved on before the answer
    answer()
    assert answers == [] and _folder(root, token).is_dir()
    runner.work()
    assert not _folder(root, token).exists()
    assert removals.on_gui() == []


def test_a_refused_delete_leaves_the_folder_for_a_later_clear(bg, root, runner):
    token, answers = _open(bg)
    runner.work()
    folder = answers[0][2]
    runner.refuse = 1
    bg.release(folder)
    assert folder.is_dir() and bg._doomed == set()
    bg.clear_cache()
    assert folder.is_dir() and len(runner.jobs) == 1  # handed to the background
    runner.work()
    assert not folder.exists()


def test_an_open_reserved_while_a_clear_runs_keeps_its_folder(bg, root, runner, removals):
    _held, answers = _open(bg)
    runner.work()
    (root / "10").mkdir()
    _work(root, 2).mkdir()  # the next open's work folder, being written
    reserved = []
    removals.before["10"] = lambda: reserved.append(_open(bg)[0])
    bg.clear_cache()
    runner.take()()  # the clear: it listed the work folder before the open was made
    assert reserved == [2]
    assert not (root / "10").exists() and _work(root, 2).is_dir()
    assert _folder(root, 1).is_dir()


def test_a_fetch_answering_during_a_clear_keeps_its_folder(bg, root, runner, removals):
    _open(bg)
    runner.work()
    token, answers = _open(bg)
    answer = runner.take()  # the pages are in root/2; not answered yet
    (root / "10").mkdir()
    removals.before["10"] = answer
    bg.clear_cache()
    runner.take()()
    assert answers == [("done", token, _folder(root, token))]
    assert _pages(_folder(root, token)) == PAGES
    assert not (root / "10").exists()


def test_a_cancelled_fetch_keeps_its_work_folder_until_it_answers(bg, root, runner):
    token, answers = _open(bg)
    work = _work(root, token)
    work.mkdir(parents=True)
    (work / "001.jpg").write_bytes(b"page")
    bg.cancel(token)
    bg.clear_cache()
    runner.take(-1)()  # the clear, before the fetch job ran
    assert (work / "001.jpg").exists()
    runner.work()  # the fetch sees the cancel and removes its own folder
    assert not work.exists() and answers == []


# ── one folder name per open of one run ─────────────────────────────


class Threads:
    """Background jobs, each started at once on a thread of its own (as in
    the task runner's pool); their answers wait for ``settle`` on the
    test's (the GUI) thread."""

    def __init__(self):
        self.started = []  # (fn, thread), in the order handed over
        self._answers = []
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def __call__(self, fn, done, failed):
        def body():
            try:
                value = fn()
            except Exception as error:  # noqa: BLE001
                answer = functools.partial(failed, error)
            else:
                answer = functools.partial(done, value)
            with self._lock:
                self._answers.append(answer)

        thread = threading.Thread(target=body, daemon=True)
        self.started.append((fn, thread))
        thread.start()
        return next(self._ids)

    def join(self, index):
        thread = self.started[index][1]
        thread.join(10)
        assert not thread.is_alive()

    def settle(self):
        """Wait for every job and give the answers, until none is left."""
        while True:
            for _fn, thread in list(self.started):
                thread.join(10)
                assert not thread.is_alive()
            with self._lock:
                answers, self._answers = self._answers, []
            if not answers:
                return
            for answer in answers:
                answer()


@pytest.mark.parametrize("claimed", ["1", "w1"])
@pytest.mark.parametrize("when", ["after-the-first-sweep", "while-writing"])
def test_a_clear_holding_a_stale_name_never_meets_the_first_open(controller, root, removals,
                                                                claimed, when):
    # Stale non-empty "1" and "w1" of an earlier build. A settings clear
    # has claimed one of them and is held in its removal; then the run's
    # first open comes. It must not write into, publish to or lose a
    # claimed name, whatever the order the clear resumes in.
    for name in ("1", "w1"):
        (root / name).mkdir(parents=True)
        (root / name / "001.jpg").write_bytes(b"old")
    threads = Threads()
    paused, resume = threading.Event(), threading.Event()
    writing, go = threading.Event(), threading.Event()
    doomed_seen, claims, held = [], [], []

    def hold():
        paused.set()
        held.append(resume.wait(10))

    def fetch(manga, chapter, output_dir, **options):
        folder = output_dir / manga["title"] / f"Chapter {chapter.number}"
        folder.mkdir(parents=True)
        for page in (1, 2, 3):
            (folder / f"{page:03d}.jpg").write_bytes(b"page")
            with seam._lock:
                doomed_seen.append(set(seam._doomed))
            if page == 1:
                writing.set()
                assert go.wait(10)
        return folder

    seam = SourceReadOnline(controller, root=root, defer=_now, run=threads, fetch=fetch,
                            run_id=RUN)
    claim = seam._claim

    def recorded(name):
        took = claim(name)
        if took:
            claims.append(name)
        return took

    seam._claim = recorded
    removals.before[claimed] = hold
    if when == "after-the-first-sweep":
        go.set()
    seam.clear_cache()
    assert paused.wait(10)  # the clear holds the stale name
    assert claimed in seam._doomed
    token, answers = _open(seam)  # the run's first open
    assert [fn for fn, _thread in threads.started][:2] == [seam._sweep, seam._sweep]
    assert len(threads.started) == 3  # the clear, the first open's sweep, the fetch
    work, folder = _work(root, token), _folder(root, token)
    if when == "after-the-first-sweep":
        threads.join(1)  # the first open's sweep runs to its end...
        threads.join(2)  # ...and the fetch too, while the clear is held
    else:
        assert writing.wait(10)  # the fetch is writing its pages
    resume.set()
    threads.join(0)  # the clear ends
    go.set()
    threads.settle()
    assert held == [True]
    assert answers == [("done", token, folder)]
    assert _pages(folder) == PAGES
    assert (folder / "001.jpg").read_bytes() == b"page"
    assert not work.exists()
    assert not (root / "1").exists() and not (root / "w1").exists()
    assert claimed in claims
    assert {work.name, folder.name}.isdisjoint(claims)
    assert len(doomed_seen) == 3
    assert all({work.name, folder.name}.isdisjoint(seen) for seen in doomed_seen)
    assert seam._doomed == set()
    assert removals.on_gui() == []


def test_another_run_s_names_are_leftovers_this_run_s_are_owned(controller, root, runner):
    deferred = []
    seam = SourceReadOnline(controller, root=root, defer=lambda _ms, fn: deferred.append(fn),
                            run=runner, fetch=Fetch(), run_id=RUN)
    others = [root / "aaaaaaaaaaaaaaaa-1", root / "waaaaaaaaaaaaaaaa-1"]

    def sweep():
        for path in others:
            path.mkdir(parents=True, exist_ok=True)
            (path / "001.jpg").write_bytes(b"old")
        seam._sweep()
        assert not any(path.exists() for path in others)

    token, answers = _open(seam)
    work, folder = _work(root, token), _folder(root, token)
    work.mkdir(parents=True)
    folder.mkdir()
    sweep()  # pending, not started
    assert work.is_dir() and folder.is_dir()
    folder.rmdir()
    deferred.pop()()  # it starts: the fetch is handed over, not run
    assert token in seam._working
    sweep()  # working
    assert work.is_dir()
    runner.work()
    assert answers == [("done", token, folder)] and folder in seam._held
    sweep()  # held by the reader
    assert _pages(folder) == PAGES


def test_a_name_of_this_run_not_handed_out_yet_is_never_claimed(bg, root, runner, removals):
    _open(bg)
    runner.work()
    ahead = _folder(root, 9)
    ahead.mkdir()
    (ahead / "001.jpg").write_bytes(b"x")
    bg.release(ahead)
    bg.clear_cache()
    assert bg._last == 1 and bg._doomed == set()
    runner.work()  # the clear
    assert ahead.is_dir()
    assert ahead not in [path for path, _gui in removals.calls]
    runner.refuse = 8
    assert [_open(bg)[0] for _ in range(8)][-1] == 9  # handed out, and over
    assert bg._last == 9 and runner.jobs == []
    bg.release(ahead)
    runner.work()
    assert not ahead.exists()



def test_a_folder_is_deleted_by_one_deleter_only(bg, root, runner, removals):
    _token, answers = _open(bg)
    runner.work()
    folder = answers[0][2]
    bg.release(folder)
    bg.release(folder)  # again: already claimed
    assert len(runner.jobs) == 1
    runner.work()
    assert not folder.exists()
    _second, answers = _open(bg)
    runner.work()
    folder = answers[0][2]
    with bg._lock:
        bg._held.discard(folder)  # the reader let it go...
    # ...and a clear holds its claim while the reader's release comes.
    removals.before[folder.name] = lambda: bg.release(folder)
    bg.clear_cache()
    runner.work()
    assert not folder.exists() and runner.jobs == [] and bg._doomed == set()
    assert [path for path, _gui in removals.calls].count(folder) == 1

@pytest.mark.parametrize("name, own", [
    ("12", True), ("w12", True), (f"{RUN}-3", True), (f"w{RUN}-3", True),
    ("x1", False), ("0123456789abcde-3", False), ("0123456789ABCDEF-3", False),
    ("\u0661\u0662", False), ("-3", False), ("w", False), ("", False), ("12\n", False),
    ("ww12", False), (f"{RUN}-", False), (f"{RUN}-3-4", False), ("w-3", False),
])
def test_the_seam_s_own_names(name, own):
    assert ro._own_name(name) is own


def test_two_seams_on_one_root_take_each_other_s_folders_for_leftovers(controller, root,
                                                                      fetch):
    # The limit: the config folder's lock keeps two apps off one library.
    # If two seams ran on one root anyway, each takes the other's folders
    # for leftovers; their names never meet.
    one = SourceReadOnline(controller, root=root, defer=_now, run=_inline, fetch=fetch,
                           run_id=RUN)
    two = SourceReadOnline(controller, root=root, defer=_now, run=_inline, fetch=fetch,
                           run_id="fedcba9876543210")
    _first, one_answers = _open(one)
    held_one = one_answers[0][2]
    _second, two_answers = _open(two)  # its first sweep takes one's folder
    held_two = two_answers[0][2]
    assert held_one != held_two
    assert not held_one.exists() and _pages(held_two) == PAGES
    one.clear_cache()
    assert not held_two.exists()


def test_the_run_id_is_random_and_checked(controller):
    first, second = SourceReadOnline(controller), SourceReadOnline(controller)
    assert ro._RUN_ID.fullmatch(first._run_id) and ro._RUN_ID.fullmatch(second._run_id)
    assert first._run_id != second._run_id
    for bad in ("0123456789ABCDEF", "0123456789abcde", "w123456789abcdef"):
        with pytest.raises(ValueError):
            SourceReadOnline(controller, run_id=bad)


# ── closing the app ─────────────────────────────────────────────────


def test_stop_all_stops_every_open_and_nothing_answers(bg, root, runner, fetch):
    first, first_answers = _open(bg)
    second, second_answers = _open(bg)
    assert len(runner.jobs) == 2  # both fetches handed over, not run yet
    stops = [bg._stops[first], bg._stops[second]]
    bg.stop_all()
    assert all(stop.is_set() for stop in stops)
    runner.work()  # the fetches see the stop and end
    assert first_answers == [] and second_answers == []
    assert not any(path.exists() for token in (1, 2)
                   for path in (_folder(root, token), _work(root, token)))
    assert bg._working == set() and bg._held == set() and bg._doomed == set()
    bg.stop_all()  # again: nothing more happens
    assert runner.jobs == []


def test_after_stop_all_no_open_starts(controller, root, fetch, runner):
    deferred = []
    seam = SourceReadOnline(controller, root=root, defer=lambda _ms, fn: deferred.append(fn),
                            run=runner, fetch=fetch, run_id=RUN)
    waiting, answers = _open(seam)  # its start is still to come
    seam.stop_all()
    for start in deferred:
        start()  # the start comes: the open was dropped, nothing starts
    later, later_answers = _open(seam)
    assert len(deferred) == 1  # nothing asked after stop_all
    runner.work()
    assert later == waiting + 1
    assert fetch.calls == [] and answers == [] and later_answers == []
    assert seam._pending == set() and seam._working == set()


def test_a_clear_stops_at_the_next_folder_once_closing(bg, root, runner, removals):
    for name in ("10", "11", "12"):
        (root / name).mkdir(parents=True)
    removals.before["10"] = bg.stop_all
    bg.clear_cache()
    runner.work()
    assert sorted(p.name for p in root.iterdir()) == ["11", "12"]


def test_a_delete_after_stop_all_leaves_the_folder(bg, root, runner):
    _token, answers = _open(bg)
    runner.work()
    folder = answers[0][2]
    bg.release(folder)
    bg.stop_all()
    runner.work()
    assert folder.is_dir() and bg._doomed == set()


def test_the_fake_records_stop_all():
    fake = FakeReadOnline()
    fake.stop_all()
    assert fake.stops == 1
