"""The real scraper updates seam: what the version before left (the
sources new since then), a check of the latest release on the user's
press only, and "Update now" opening that release's page. The settings,
the runner, the fetch and the opener are fakes; nothing goes online."""

from __future__ import annotations

import json
import socket
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from memanga.gui.quick.seams import scraper_updates as su
from memanga.gui.quick.seams.scraper_updates import ReleaseScraperUpdates

NOW = datetime(2026, 12, 9, 12, 0)
REPO = "https://github.com/owner/MeManga"
PAGE = "https://github.com/owner/MeManga/releases/tag/v0.7.0"


def _info(domain, nsfw=False, language="en"):
    return SimpleNamespace(domain=domain, nsfw=nsfw, language=language)


CATALOG = [_info("mangadex.org"), _info("comick.io"), _info("lectormanga.es", language="es"),
           _info("adult.test", nsfw=True)]


class Settings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 (QSettings)
        self.values[key] = value


class Runner:
    def __init__(self):
        self.jobs = []

    def __call__(self, fn, done, failed):
        self.jobs.append((fn, done, failed))

    def finish(self):
        fn, done, failed = self.jobs.pop(0)
        try:
            value = fn()
        except Exception as error:  # noqa: BLE001 (as the runner)
            failed(error)
        else:
            done(value)


def _made(settings=None, version="0.6.0", catalog=CATALOG, answer=None, opener=None):
    fetched = []

    def fetch(url):
        fetched.append(url)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    runner = Runner()
    seam = ReleaseScraperUpdates(None, settings if settings is not None else Settings(),
                                 version=version, catalog=lambda: list(catalog),
                                 repository=REPO, fetch=fetch, opener=opener, run=runner,
                                 now=lambda: NOW)
    return seam, runner, fetched


def _check(seam, runner):
    answers = []
    seam.check(answers.append)
    assert seam.status()["state"] == "checking"
    runner.finish()
    return answers


def test_it_is_the_real_backend():
    assert ReleaseScraperUpdates.STUB is False


def test_the_first_run_remembers_and_shows_no_summary():
    settings = Settings()
    seam, _runner, fetched = _made(settings)
    assert seam.status() == {"state": "idle", "checked_at": None, "fixes": 0, "added": 0,
                             "version": ""}
    assert seam.last_summary() is None
    assert settings.values["scrapers/seen_version"] == "0.6.0"
    assert fetched == []  # nothing online at start


def test_a_new_version_lists_the_sources_it_added():
    settings = Settings({"scrapers/seen_version": "0.6.0",
                         "scrapers/seen_sources": '["mangadex.org"]'})
    seam, _runner, fetched = _made(settings, version="0.7.0")
    assert seam.status()["state"] == "done"
    assert seam.status()["added"] == 2 and seam.status()["version"] == "0.7.0"
    summary = seam.last_summary()
    # An adult source is never listed; an unchanged one is not new.
    assert summary == {"updated": 2, "fixed": [], "version": "0.7.0",
                       "added": [{"domain": "comick.io", "language": "English"},
                                 {"domain": "lectormanga.es", "language": "Spanish"}]}
    assert settings.values["scrapers/seen_version"] == "0.7.0"
    assert fetched == []
    # The next start of the same version: no "done" any more, the summary kept.
    again, _runner, _fetched = _made(settings, version="0.7.0")
    assert again.status()["state"] == "idle"
    assert again.last_summary() == summary


@pytest.mark.parametrize("tag, state", [("v0.7.0", "available"), ("0.6.1", "available"),
                                        ("v0.6.0", "uptodate"), ("v0.5.9", "uptodate"),
                                        ("nightly", "uptodate")])
def test_a_check_compares_the_latest_release(tag, state):
    seam, runner, fetched = _made(answer={"tag_name": tag, "html_url": PAGE})
    answers = _check(seam, runner)
    assert fetched == ["https://api.github.com/repos/owner/MeManga/releases/latest"]
    assert answers[0]["state"] == state and "error" not in answers[0]
    assert seam.status()["checked_at"] == NOW
    if state == "available":
        assert seam.status()["version"] == tag.lstrip("v")


def test_a_page_on_another_host_is_refused():
    settings = Settings()
    seam, runner, _fetched = _made(settings, answer={"tag_name": "v9.0.0",
                                                     "html_url": "https://evil.test/x"})
    answers = _check(seam, runner)
    assert answers[0]["state"] == "idle" and answers[0]["error"]
    assert "scrapers/latest_url" not in settings.values
    assert seam.status()["checked_at"] is None


@pytest.mark.parametrize("answer", [OSError("no route to host"), {"tag_name": 7},
                                    ["not", "a", "dict"]])
def test_a_failed_check_keeps_the_earlier_state(answer):
    seam, runner, _fetched = _made(answer=answer)
    answers = _check(seam, runner)
    assert answers[0]["state"] == "idle" and answers[0]["error"]



def test_a_failed_fetch_is_answered_not_raised():
    # The task runner logs a raised job with its traceback; the view-model
    # already logs the failure once, so the job answers it instead.
    error = ConnectionError("no route to host")
    seam, runner, _fetched = _made(answer=error)
    answers = []
    seam.check(answers.append)
    fn, _done, _failed = runner.jobs[0]
    assert not isinstance(fn(), BaseException)
    runner.finish()
    assert answers[0]["state"] == "idle"
    assert answers[0]["error"] == "no route to host"
    assert answers[0]["exception"] is error


def test_an_unknown_release_address_raises_before_anything():
    seam = ReleaseScraperUpdates(None, Settings(), version="0.6.0", catalog=list,
                                 repository="https://example.test/x", run=Runner())
    with pytest.raises(RuntimeError):
        seam.check(lambda status: None)
    assert seam.status()["state"] == "idle"
    assert su.release_endpoint("https://github.com/a/b.git") == \
        "https://api.github.com/repos/a/b/releases/latest"
    assert su.release_endpoint("http://github.com/a/b") is None
    assert su.release_endpoint("https://github.com/a") is None


def test_update_now_opens_exactly_the_stored_page():
    opened = []
    settings = Settings()
    seam, runner, _fetched = _made(settings, answer={"tag_name": "v0.7.0", "html_url": PAGE},
                                   opener=lambda url: opened.append(url) or True)
    _check(seam, runner)
    answers = []
    seam.apply(answers.append)
    assert opened == [PAGE]
    assert answers[0]["opened"] is True and answers[0]["state"] == "available"
    # Nothing is installed or remembered as seen.
    assert settings.values["scrapers/seen_version"] == "0.6.0"


def test_update_now_without_a_newer_release_does_nothing():
    opened = []
    seam, _runner, _fetched = _made(opener=lambda url: opened.append(url) or True)
    seam.apply(lambda status: opened.append("answered"))
    assert opened == []


def test_a_page_that_does_not_open_raises():
    seam, runner, _fetched = _made(answer={"tag_name": "v0.7.0", "html_url": PAGE},
                                   opener=lambda url: False)
    _check(seam, runner)
    with pytest.raises(RuntimeError):
        seam.apply(lambda status: None)


def test_a_stored_newer_release_is_available_at_start():
    settings = Settings({"scrapers/seen_version": "0.6.0", "scrapers/seen_sources": "[]",
                         "scrapers/latest_version": "0.7.0", "scrapers/latest_url": PAGE,
                         "scrapers/checked_at": "2026-12-08T10:00:00"})
    seam, _runner, _fetched = _made(settings)
    assert seam.status()["state"] == "available"
    assert seam.status()["checked_at"] == datetime(2026, 12, 8, 10, 0)


def test_an_answer_after_close_is_dropped():
    seam, runner, _fetched = _made(answer={"tag_name": "v0.7.0", "html_url": PAGE})
    answers = []
    seam.check(answers.append)
    seam.close()
    runner.finish()
    assert answers == []


# ── the request itself: bounded, no redirect, one known address ────

LATEST = "https://api.github.com/repos/owner/MeManga/releases/latest"


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Response:
    """A streamed answer: ``chunks`` read one by one (each moves the clock
    by ``step`` seconds); records how many were read and the close."""

    def __init__(self, status=200, chunks=(b'{"tag_name": "v0.7.0"}',), headers=None,
                 clock=None, step=0.0):
        self.status_code = status
        self.headers = dict(headers or {})
        self.chunks = list(chunks)
        self.clock = clock
        self.step = step
        self.read = 0
        self.closed = False

    def iter_content(self, chunk_size=1):
        for chunk in self.chunks:
            self.read += 1
            if self.clock is not None:
                self.clock.now += self.step
            yield chunk

    def close(self):
        self.closed = True


class Session:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def _fetch(response, clock=None, url=LATEST):
    session = Session(response)
    try:
        return su._fetch_json(url, session=session, clock=clock or Clock())
    finally:
        assert len(session.calls) <= 1


def test_the_release_answer_is_read_with_a_bounded_request():
    response = Response()
    session = Session(response)
    assert su._fetch_json(LATEST, session=session, clock=Clock()) == {"tag_name": "v0.7.0"}
    [(url, options)] = session.calls
    assert url == LATEST
    assert options["allow_redirects"] is False and options["stream"] is True
    assert options["timeout"] == (su.TIMEOUT_S, su.TIMEOUT_S)
    assert options["headers"] == {"Accept": "application/vnd.github+json",
                                  "User-Agent": "MeManga"}
    request = object()
    assert options["auth"](request) is request  # nothing from a .netrc file
    assert response.closed


BIG = 100_000
FAILURES = {
    "redirect elsewhere": lambda clock: Response(302, (), {"Location": "https://evil.test/"}),
    "redirect same host": lambda clock: Response(302, (), {"Location": LATEST + "?x=1"}),
    "404": lambda clock: Response(404, (b"{}",)),
    "500": lambda clock: Response(500, (b"{}",)),
    "length too large": lambda clock: Response(
        200, (b"{}",), {"Content-Length": str(su.MAX_BYTES + 1)}),
    "growing past the cap": lambda clock: Response(200, (b" " * BIG,) * 5),
    "too slow": lambda clock: Response(200, (b" ",) * 5, clock=clock, step=8.0),
    "a list": lambda clock: Response(200, (b"[1, 2]",)),
    "not json": lambda clock: Response(200, (b"<html>",)),
}


@pytest.mark.parametrize("case", FAILURES)
def test_a_bad_release_answer_fails_and_is_closed(case):
    clock = Clock()
    response = FAILURES[case](clock)
    with pytest.raises((OSError, ValueError)):
        _fetch(response, clock)
    assert response.closed
    if case == "length too large":
        assert response.read == 0  # nothing read
    if case == "growing past the cap":
        assert response.read == 3  # stopped at the cap
    if case == "too slow":
        assert response.read == 3 and clock.now > su.DEADLINE_S


@pytest.mark.parametrize("url", [
    "https://evil.test/repos/owner/MeManga/releases/latest",
    "http://api.github.com/repos/owner/MeManga/releases/latest",
    "https://api.github.com.evil.test/repos/owner/MeManga/releases/latest",
    "https://user@api.github.com/repos/owner/MeManga/releases/latest",
    "https://api.github.com:8443/repos/owner/MeManga/releases/latest",
])
def test_another_address_is_refused_before_a_request(url):
    session = Session(Response())
    with pytest.raises(ValueError):
        su._fetch_json(url, session=session, clock=Clock())
    assert session.calls == []


@pytest.mark.parametrize("case", FAILURES)
def test_a_bad_answer_leaves_the_stored_release(case):
    stored = {"scrapers/seen_version": "0.6.0", "scrapers/seen_sources": "[]",
              "scrapers/latest_version": "0.6.5", "scrapers/latest_url": PAGE,
              "scrapers/checked_at": "2026-12-08T10:00:00"}
    settings = Settings(stored)
    clock = Clock()
    response = FAILURES[case](clock)
    runner = Runner()
    seam = ReleaseScraperUpdates(
        None, settings, version="0.6.0", catalog=lambda: list(CATALOG), repository=REPO,
        fetch=lambda url: su._fetch_json(url, session=Session(response), clock=clock),
        run=runner, now=lambda: NOW)
    before = seam.status()
    answers = _check(seam, runner)
    assert answers[0]["error"]
    assert answers[0]["state"] == before["state"] == "available"
    assert seam.status() == before
    assert settings.values == stored


# ── the total deadline, against a real loopback server ──────────────

DEADLINE = 0.6
READ_TIMEOUT = 0.4
MARGIN = 0.3
STATUS = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"


class Server:
    """A throw-away server on 127.0.0.1: each accepted connection has its
    request read, then ``serve(client, stop)`` answers it."""

    def __init__(self, serve):
        self.serve = serve
        self.accepted = 0
        self.stop = threading.Event()
        self.clients = []
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(4)
        self.listener.settimeout(0.05)
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.listener.getsockname()[1]}/release"

    def _accept(self):
        while not self.stop.is_set():
            try:
                client, _address = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.accepted += 1
            self.clients.append(client)
            threading.Thread(target=self._answer, args=(client,), daemon=True).start()

    def _answer(self, client):
        try:
            client.settimeout(5)
            client.recv(65536)
            self.serve(client, self.stop)
        except OSError:
            pass

    def close(self):
        self.stop.set()
        for client in self.clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            client.close()
        self.listener.close()
        self.thread.join(5)


def _drip(client, stop, data):
    for byte in data:
        if stop.wait(0.1):
            return
        client.sendall(bytes([byte]))


def _slow_headers(client, stop):
    # The status line and then one header byte every 0.1 s, never ending.
    _drip(client, stop, STATUS)
    _drip(client, stop, b"X-Slow: " + b"a" * 100_000)


def _slow_body(client, stop):
    client.sendall(STATUS + b"Content-Length: 4000\r\n\r\n")
    _drip(client, stop, b" " * 4000)


def _fast(client, stop):
    body = json.dumps({"tag_name": "v0.7.0"}).encode()
    client.sendall(STATUS + b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
                   + body)


def _session():
    import requests

    session = requests.Session()
    session.trust_env = False  # no proxy from the environment for 127.0.0.1
    return session


def _helper_ends(timeout=5):
    helper = su._helper
    if helper is not None:
        helper.join(timeout)
        assert not helper.is_alive()


@pytest.fixture
def serve():
    servers = []

    def start(answer):
        server = Server(answer)
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.close()
    _helper_ends()


def _timed(server, session):
    began = time.monotonic()
    try:
        return su._within(server.url, session=session, deadline_s=DEADLINE,
                          timeout_s=READ_TIMEOUT)
    finally:
        _timed.took = time.monotonic() - began


def test_slow_headers_end_at_the_deadline(serve):
    server = serve(_slow_headers)
    with pytest.raises(TimeoutError, match="took too long"):
        _timed(server, _session())
    assert DEADLINE - 0.05 <= _timed.took <= DEADLINE + MARGIN
    assert server.accepted == 1


def test_a_body_dripping_inside_one_chunk_is_cut_at_the_deadline(serve):
    server = serve(_slow_body)
    with pytest.raises(TimeoutError, match="took too long"):
        _timed(server, _session())
    assert DEADLINE - 0.05 <= _timed.took <= DEADLINE + MARGIN
    helper = su._helper
    helper.join(0.5)
    assert not helper.is_alive()  # the cut ended the read


def test_no_second_check_while_one_still_waits_for_headers(serve):
    server = serve(_slow_headers)
    with pytest.raises(TimeoutError, match="took too long"):
        _timed(server, _session())
    assert su._helper.is_alive()
    with pytest.raises(TimeoutError, match="still waiting for the server"):
        _timed(server, _session())
    time.sleep(0.2)
    assert server.accepted == 1  # no second connection


def test_a_fast_answer_returns_and_leaves_no_thread(serve):
    server = serve(_fast)
    assert _timed(server, _session()) == {"tag_name": "v0.7.0"}
    assert _timed.took < DEADLINE
    su._helper.join(1)
    assert not su._helper.is_alive()
