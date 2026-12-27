"""Scraper calls that a cancelled chapter download leaves behind."""

import io
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import requests
from PIL import Image

import memanga.downloader.chapter as chapter_module
from memanga.downloader import DownloaderError, download_chapter, leave
from memanga.downloader.errors import SourceUnavailableError
from memanga.image_limits import MAX_PAGE_PIXELS, ImageTooLargeError
from memanga.scrapers import base
from memanga.scrapers.base import BaseScraper, SourceCooldownError
from memanga.scrapers.playwright_base import BrowserTimeoutError

LONG = 10.0


@pytest.fixture
def temp(tmp_path, monkeypatch):
    """The system temp folder, empty and of this test alone."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def gate():
    event = threading.Event()
    yield event
    event.set()
    _let_calls_end()


def _let_calls_end():
    for thread in threading.enumerate():
        if thread.name == "scraper-call":
            thread.join(LONG)
            assert not thread.is_alive()


def _leave_once_started(cancel, fn, **kwargs):
    """Cancel a call after it started; it must be left while it still runs."""
    started = threading.Event()

    def begun(folder):
        started.set()
        return fn(folder)

    threading.Thread(target=lambda: (started.wait(LONG), cancel.set()), daemon=True).start()
    with pytest.raises(InterruptedError):
        with leave.call(begun, cancel, **kwargs):
            pytest.fail("a call that was left gave a result")


class TestCall:
    def test_a_finished_call_gives_its_result_and_its_folder(self, temp):
        with leave.call(lambda folder: (folder / "page").write_text("x"), threading.Event()) as (value, folder):
            assert value == 1
            assert (folder / "page").read_text() == "x"
            assert folder.parent == temp
        assert list(temp.iterdir()) == []

    def test_the_folder_is_made_in_the_given_root(self, temp, tmp_path):
        root = tmp_path / "root"
        root.mkdir()
        with leave.call(lambda folder: None, threading.Event(), root=root) as (_, folder):
            assert folder.parent == root
            assert folder.name.startswith(chapter_module.WORK_PREFIX)
        assert list(root.iterdir()) == []

    @pytest.mark.parametrize(
        "error",
        [
            ImageTooLargeError("too large"),
            SourceCooldownError("cdn.test", 60),
            BrowserTimeoutError("too slow"),
            SystemExit(3),
            KeyboardInterrupt(),
        ],
        ids=lambda error: type(error).__name__,
    )
    def test_what_a_call_raises_arrives_unchanged(self, temp, error):
        def fails(folder):
            raise error

        with pytest.raises(type(error)) as raised:
            with leave.call(fails, threading.Event()):
                pytest.fail("a failed call gave a result")
        assert raised.value is error
        assert list(temp.iterdir()) == []

    def test_a_cancel_does_not_wait_for_the_call(self, temp, gate):
        ended = []
        _leave_once_started(threading.Event(), lambda folder: ended.append(gate.wait(LONG)))
        assert ended == []
        assert list(temp.iterdir()) == []

    def test_a_left_call_does_not_hold_up_the_end_of_the_process(self, temp):
        with leave.call(lambda folder: threading.current_thread().daemon, threading.Event()) as (daemon, _):
            assert daemon

    def test_a_left_call_that_writes_late_removes_its_folder_again(self, temp, gate):
        written = []

        def late(folder):
            gate.wait(LONG)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "page").write_text("late")
            written.append(folder)

        _leave_once_started(threading.Event(), late)
        assert list(temp.iterdir()) == []
        gate.set()
        _let_calls_end()
        assert len(written) == 1
        assert list(temp.iterdir()) == []

    def test_a_file_the_left_call_holds_open_goes_when_it_ends(self, temp, gate):
        opened = threading.Event()
        cancel = threading.Event()

        def writing(folder):
            with open(folder / "page", "wb") as page:
                page.write(b"half")
                opened.set()
                cancel.set()
                gate.wait(LONG)

        with pytest.raises(InterruptedError):
            with leave.call(writing, cancel):
                pytest.fail("a call that was left gave a result")
        assert opened.is_set()
        gate.set()
        _let_calls_end()
        assert list(temp.iterdir()) == []

    def test_two_calls_share_nothing(self, temp, gate):
        with leave.call(lambda folder: (folder / "page").write_text("kept"), threading.Event()) as (_, kept):
            _leave_once_started(threading.Event(), lambda folder: gate.wait(LONG))
            assert (kept / "page").read_text() == "kept"
            assert list(temp.iterdir()) == [kept]

    def test_nothing_starts_after_the_cancel(self, temp):
        cancel, ran = threading.Event(), []
        cancel.set()
        with pytest.raises(InterruptedError):
            with leave.call(ran.append, cancel):
                pytest.fail("a cancelled call gave a result")
        assert ran == []
        assert list(temp.iterdir()) == []

    def test_a_call_runs_in_the_scope_of_its_caller(self, temp):
        with base.request_scope(max_attempts=2) as scope:
            with leave.call(lambda folder: base.current_request_scope(), threading.Event()) as (seen, _):
                assert seen is scope
        assert base.current_request_scope() is None

    def test_a_left_call_sends_nothing_more(self, temp, gate):
        cancel, sent, ended = threading.Event(), [], []

        def two_requests(folder):
            try:
                base._retry(lambda: sent.append("first") or gate.wait(LONG))
                base._retry(lambda: sent.append("second"))
            except InterruptedError as error:
                ended.append(error)

        with base.request_scope(cancel=cancel):
            _leave_once_started(cancel, two_requests)
        gate.set()
        _let_calls_end()
        assert sent == ["first"]
        assert len(ended) == 1


def _png() -> bytes:
    data = io.BytesIO()
    Image.effect_noise((60, 60), 90).convert("RGB").save(data, "PNG")
    return data.getvalue()


class _Site:
    """A local site whose pages answer, fail, or go silent until released."""

    def __init__(self):
        self.answers = {}
        self.asked = []
        self.silent = threading.Event()
        self.released = threading.Event()
        self.image = _png()
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                site.asked.append(self.path)
                answer = site.answers.get(self.path, site.answers.get("*", "image"))
                if answer == "dead":
                    self.go_silent()
                status, headers, body = 200, {}, site.image
                if isinstance(answer, tuple):
                    status, headers, body = answer
                try:
                    self.send_response(status)
                    for name, value in headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    half = len(body) // 2
                    self.wfile.write(body[:half])
                    self.wfile.flush()
                    if answer == "half":
                        self.go_silent()
                    self.wfile.write(body[half:])
                except ConnectionError:
                    self.close_connection = True

            def go_silent(self):
                site.silent.set()
                site.released.wait(LONG)

        class Server(ThreadingHTTPServer):
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()

    def close(self):
        self.released.set()
        _let_calls_end()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def site():
    site = _Site()
    yield site
    site.close()


@pytest.fixture
def source(site, monkeypatch):
    """The scraper class of ``cdn.test``, in the real registry lookup."""
    closed = []

    class Session(requests.Session):
        def close(self):
            closed.append(self)
            super().close()

    class Source(BaseScraper):
        name = "cdn"
        pages = 6

        def __init__(self):
            super().__init__()
            self.session = Session()
            self.session.trust_env = False
            self._rate_limit = 0

        def search(self, query):
            return []

        def get_chapters(self, manga_url):
            return []

        def get_pages(self, chapter_url):
            self._request(f"{site.url}/list")
            return [f"{site.url}/p{i}.png" for i in range(self.pages)]

        def get_cover_url(self, manga_url):
            self._request(f"{site.url}/series")
            return f"{site.url}/cover.png"

    Source.closed = closed
    monkeypatch.setattr("memanga.scrapers.SCRAPERS", {"cdn.test": Source})
    return Source


MANGA = {"title": "X", "url": "https://cdn.test/x", "source": "cdn.test"}


def _chapter():
    return types.SimpleNamespace(
        number="1",
        title="",
        url="https://cdn.test/1",
        source="cdn.test",
        source_url="https://cdn.test/x",
        is_backup=False,
    )


def _download(tmp_path, cancel, **kwargs):
    options = {"max_retries": 0, "page_attempts": 1, "output_format": "cbz", **kwargs}
    return download_chapter(MANGA, _chapter(), tmp_path / "library", cancel_event=cancel, **options)


def _stop_when_silent(site):
    """A cancel event that is set once the site has gone silent."""
    cancel = threading.Event()
    threading.Thread(target=lambda: (site.silent.wait(LONG), cancel.set()), daemon=True).start()
    return cancel


class TestStoppedDownload:
    @pytest.mark.parametrize("path, answer", [("/list", "dead"), ("*", "half"), ("*", "dead")])
    def test_a_stop_does_not_wait_for_a_silent_site(self, tmp_path, temp, site, source, path, answer):
        site.answers = {"/list": "image", path: answer}
        folder, told = tmp_path / "pages", []
        with pytest.raises(InterruptedError):
            _download(
                tmp_path,
                _stop_when_silent(site),
                page_dir=folder,
                on_page=lambda *page: told.append(page),
                progress_callback=lambda *count: told.append(count),
            )
        assert not site.released.is_set()
        assert any(thread.name == "scraper-call" for thread in threading.enumerate())
        if folder.exists():
            assert list(folder.iterdir()) == []
            folder.rmdir()

        site.released.set()
        _let_calls_end()
        assert told == []
        assert not folder.exists()
        assert list(temp.iterdir()) == []

    def test_pages_that_arrived_before_the_stop_stay(self, tmp_path, temp, site, source):
        site.answers = {f"/p{i}.png": "half" for i in (2, 3, 4, 5)}
        cancel, folder, told = threading.Event(), tmp_path / "pages", []

        def page(index, total, path):
            told.append(index)
            if len(told) == 2:
                cancel.set()

        with pytest.raises(InterruptedError):
            _download(tmp_path, cancel, page_dir=folder, on_page=page)
        site.released.set()
        _let_calls_end()
        assert sorted(told) == [0, 1]
        assert sorted(path.name for path in folder.iterdir()) == ["page_000.png", "page_001.png"]
        assert list(temp.iterdir()) == []

    def test_a_stopped_download_is_no_failure_and_leaves_nothing(self, tmp_path, temp, site, source, state):
        from memanga.chapter_pipeline import ChapterPipeline, PipelineOptions

        site.answers = {"/list": "image", "*": "half"}
        work, backups = tmp_path / "work", []
        pipeline = ChapterPipeline(
            options=PipelineOptions(download_dir=tmp_path / "library", output_format="cbz"),
            state=state,
            download=lambda *args, **kwargs: download_chapter(*args, work_root=work, **kwargs),
            find_backup=lambda *args: backups.append(args),
            cancel_event=_stop_when_silent(site),
        )
        with pytest.raises(InterruptedError):
            pipeline.process(MANGA, _chapter())
        site.released.set()
        _let_calls_end()
        assert backups == []
        assert state.get_failed_chapters("X") == {}
        assert not state.is_chapter_downloaded("X", "1")
        assert list(work.iterdir()) == []
        assert list(temp.iterdir()) == []
        assert not (tmp_path / "library").exists()

    def test_the_next_chapter_gets_a_session_of_its_own(self, tmp_path, temp, site, source):
        from memanga.scrapers import get_scraper

        before = get_scraper("cdn.test")
        site.answers = {"/list": "dead"}
        with pytest.raises(InterruptedError):
            _download(tmp_path, _stop_when_silent(site))
        site.answers = {}
        folder = tmp_path / "pages"
        assert _download(tmp_path, threading.Event(), page_dir=folder) == folder
        assert len(list(folder.iterdir())) == source.pages
        assert get_scraper("cdn.test") is not before

    def test_a_finished_chapter_keeps_the_session(self, tmp_path, temp, site, source):
        from memanga.scrapers import get_scraper

        before = get_scraper("cdn.test")
        _download(tmp_path, threading.Event())
        assert get_scraper("cdn.test") is before
        assert source.closed and before.session not in source.closed

    def test_a_session_is_not_closed_under_a_left_call(self, tmp_path, temp, site, source):
        site.answers = {"/list": "image", "*": "half"}
        with pytest.raises(InterruptedError):
            _download(tmp_path, _stop_when_silent(site))
        assert source.closed == []

    @pytest.mark.parametrize("path", ["/series", "/cover.png"])
    def test_a_stop_does_not_wait_for_the_cover(self, tmp_path, temp, site, source, path):
        site.answers = {path: "dead"}
        with pytest.raises(InterruptedError):
            _download(tmp_path, _stop_when_silent(site), output_format="epub")
        assert not site.released.is_set()
        assert not (tmp_path / "library").exists()


class TestUnchangedAnswers:
    """What a site answers ends a chapter the same way with and without a
    cancel event."""

    def _both(self, tmp_path, site, **kwargs):
        ends = []
        for name, cancel in (("direct", None), ("leavable", threading.Event())):
            base.reset_source_refusals()
            site.asked.clear()
            told, folder = [], tmp_path / name
            try:
                _download(
                    tmp_path, cancel, page_dir=folder, on_page=lambda index, *_: told.append(index), **kwargs
                )
                error = None
            except DownloaderError as raised:
                error = (type(raised), str(raised))
            ends.append((error, sorted(told), sorted(site.asked), sorted(path.name for path in folder.iterdir())))
        assert ends[0] == ends[1]
        return ends[0]

    def test_every_page_in_place_and_told_once(self, tmp_path, temp, site, source):
        error, told, asked, files = self._both(tmp_path, site)
        assert error is None
        assert told == list(range(source.pages))
        assert files == [f"page_{i:03d}.png" for i in range(source.pages)]
        assert len(asked) == source.pages + 1
        assert list(temp.iterdir()) == []

    @pytest.mark.parametrize("answer", [(404, {}, b"gone"), (200, {}, b"<html>blocked</html>")])
    def test_a_page_that_is_missing(self, tmp_path, temp, site, source, answer):
        site.answers = {"/p2.png": answer}
        error, told, _, files = self._both(tmp_path, site)
        assert error == (DownloaderError, "Incomplete download: 1/6 pages failed (pages [3])")
        assert told == [0, 1, 3, 4, 5]
        assert "page_002.png" not in files

    def test_a_site_that_asks_to_wait(self, tmp_path, temp, site, source):
        site.answers = {"/list": (429, {"Retry-After": "900"}, b"")}
        source.get_pages = lambda self, url: self._request(f"{site.url}/list")
        with pytest.raises(SourceUnavailableError) as raised:
            _download(tmp_path, threading.Event())
        assert raised.value.retry_after > 800
        assert site.asked == ["/list"]

    def test_a_page_that_is_refused_with_a_wait(self, tmp_path, temp, site, source):
        site.answers = {"/p2.png": (429, {"Retry-After": "900"}, b"")}
        with pytest.raises(SourceUnavailableError):
            _download(tmp_path, threading.Event())
        assert site.asked.count("/p2.png") == 1

    def test_a_page_over_the_pixel_limit(self, tmp_path, temp, site, source, declared_png):
        site.answers = {"/p2.png": (200, {}, declared_png(MAX_PAGE_PIXELS, 2))}
        error, _, asked, files = self._both(tmp_path, site)
        assert "; page 3: " in error[1]
        assert asked.count("/p2.png") == 1
        assert "page_002.png" not in files

    def test_without_a_cancel_event_the_calls_are_direct(self, tmp_path, temp, site, source, monkeypatch):
        monkeypatch.setattr(leave, "call", None)
        assert _download(tmp_path, None).is_file()

    def test_a_page_that_cannot_be_moved_leaves_no_half_file(self, tmp_path, temp, site, source, monkeypatch):
        def full_disk(arrived, path):
            Path(path).write_bytes(b"half")
            raise OSError("No space left on device")

        monkeypatch.setattr(chapter_module, "shutil", types.SimpleNamespace(move=full_disk))
        folder = tmp_path / "pages"
        with pytest.raises(DownloaderError, match="6/6 pages failed"):
            _download(tmp_path, threading.Event(), page_dir=folder)
        assert list(folder.iterdir()) == []
