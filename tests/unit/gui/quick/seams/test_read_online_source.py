"""Reading a chapter online: the setting, when a chapter can be read so,
and the real seam fetching the chapter's pages from its source into its
own cache folder (the engine's chapter download is a fake here)."""

from __future__ import annotations

import logging
import threading

import pytest

from memanga.downloader.errors import DownloaderError, SourceUnavailableError
from memanga.gui.quick.seams import read_online as ro
from memanga.gui.quick.seams.read_online import FakeReadOnline, SourceReadOnline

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
                            clock=clock)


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
    folder = root / str(token)
    assert answers == [("done", token, folder)]
    assert sorted(p.name for p in folder.iterdir()) == ["001.jpg", "002.jpg", "003.jpg"]
    assert not (root / f"w{token}").exists()
    ((manga, chapter, output_dir, options),) = fetch.calls
    assert output_dir == root / f"w{token}"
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
    assert not (root / str(token)).exists() and not (root / f"w{token}").exists()


def test_a_source_asking_to_wait_says_so(seam, fetch):
    fetch.error = SourceUnavailableError("busy", host="img.source.test", retry_after=60)
    token, answers = _open(seam)
    assert answers == [("failed", token,
                        "img.source.test asked to wait. Try again in a little while.")]


def test_offline_answers_without_fetching(seam, controller, root, fetch):
    controller.network.is_online = False
    token, answers = _open(seam)
    assert answers == [("failed", token, ro.OFFLINE)]
    assert fetch.calls == [] and not root.exists()


def test_a_cancel_stops_the_fetch_and_nothing_answers(seam, root, fetch):
    later = []
    seam._run = lambda fn, done, failed: later.append(lambda: _inline(fn, done, failed))
    token, answers = _open(seam)
    seam.cancel(token)
    later[0]()
    assert fetch.calls[0][3]["cancel_event"].is_set()
    assert answers == []
    assert not (root / str(token)).exists() and not (root / f"w{token}").exists()


def _through_the_task_runner(controller, root, fetch, clock, event_bus, inline=True):
    from memanga.gui.quick.core.tasks import Tasks

    from ..conftest import FakeWorker

    worker = FakeWorker()
    worker.inline = inline
    tasks = Tasks(event_bus, worker)
    seam = SourceReadOnline(controller, root=root, defer=_now, run=tasks.run, fetch=fetch,
                            clock=clock)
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
        seam.cancel(token)
        while worker.jobs_submitted:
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
    seam = SourceReadOnline(controller, root=root, defer=_now, run=_inline, fetch=fetch)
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
    work = root / f"w{fetching}"
    work.mkdir()
    for stray in ("99", "w98"):
        (root / stray).mkdir()
    seam.clear_cache()
    assert sorted(p.name for p in root.iterdir()) == sorted([held.name, work.name])


def test_the_fake_answers_at_once(tmp_path):
    fake = FakeReadOnline(tmp_path)
    answers = []
    token = fake.open(MANGA, ENTRY, lambda t, f: answers.append((t, f)), None,
                      progress=lambda *args: None)
    assert answers == [(token, tmp_path)]
    assert fake.opens == [("Berserk", "12.5")]
    assert fake.can_read(MANGA, ENTRY) and not fake.can_read(MANGA, {"number": "1"})
