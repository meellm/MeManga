"""Tests for BaseScraper helpers (Chapter, Manga, retry, etc.).

These cover the bits of memanga.scrapers.base that aren't tied to
any one site — the dataclasses, rate-limit logic, get_cover_url
fallback, get_new_chapters filtering, and the looks_like_image body
sniffer shared with the GUI cover fetch.
"""

from __future__ import annotations

import io
import time
import pytest
import requests
from PIL import Image

from datetime import datetime, timezone

from memanga.scrapers.base import (
    BaseScraper, Chapter, Manga, MAX_RETRY_AFTER, _retry, is_image_file,
    is_retryable_request_error, looks_like_image, parse_retry_after,
)



def _image_bytes(fmt: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (200, 40, 40)).save(buf, fmt)
    return buf.getvalue()


_JPEG = _image_bytes("JPEG")
_PNG = _image_bytes("PNG")


# ──────────────────────────────────────────────────────────────────────
# Chapter dataclass + .numeric property
# ──────────────────────────────────────────────────────────────────────


class TestChapterNumeric:
    @pytest.mark.parametrize("raw,expected", [
        ("1", 1.0),
        ("10.5", 10.5),
        ("Chapter 7", 7.0),
        ("vol1 chapter 23.5", 1.0),  # picks the FIRST number
        ("Extra", 0.0),
        ("0", 0.0),
    ])
    def test_extraction(self, raw, expected):
        c = Chapter(number=raw, title="", url="")
        assert c.numeric == expected

    def test_sorts_by_numeric(self):
        cs = [Chapter("10", "", ""), Chapter("2", "", ""), Chapter("1.5", "", "")]
        cs.sort()
        assert [c.number for c in cs] == ["1.5", "2", "10"]


# ──────────────────────────────────────────────────────────────────────
# Manga dataclass
# ──────────────────────────────────────────────────────────────────────


class TestMangaDataclass:
    def test_default_chapters_is_independent_list(self):
        m1 = Manga(title="A", url="u1")
        m2 = Manga(title="B", url="u2")
        m1.chapters.append(Chapter("1", "", ""))
        # Default-factory ensures lists aren't shared
        assert m2.chapters == []

    def test_optional_fields_default_none(self):
        m = Manga(title="X", url="u")
        assert m.cover_url is None
        assert m.description is None


# ──────────────────────────────────────────────────────────────────────
# Retry helper
# ──────────────────────────────────────────────────────────────────────


class TestRetry:
    def test_returns_immediately_on_success(self):
        calls = []
        def fn():
            calls.append(1)
            return "ok"
        assert _retry(fn) == "ok"
        assert len(calls) == 1

    def test_retries_then_succeeds(self):
        calls = []
        def fn():
            calls.append(1)
            if len(calls) < 3:
                raise IOError("transient")
            return "ok"
        assert _retry(fn, max_attempts=5, base_delay=0.001) == "ok"
        assert len(calls) == 3

    def test_raises_after_max_attempts(self):
        def fn():
            raise IOError("nope")
        with pytest.raises(IOError):
            _retry(fn, max_attempts=2, base_delay=0.001)

    def test_only_retries_specified_exceptions(self):
        def fn():
            raise ValueError("unrelated")
        with pytest.raises(ValueError):
            _retry(fn, max_attempts=3, base_delay=0.001, exceptions=(IOError,))

    def test_retry_if_false_raises_without_retrying(self):
        calls = []
        def fn():
            calls.append(1)
            raise OSError("permanent")
        with pytest.raises(OSError):
            _retry(fn, max_attempts=3, base_delay=0.001, retry_if=lambda e: False)
        assert len(calls) == 1


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(f"{status} error", response=response)


class TestRetryableRequestError:
    @pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
    def test_retryable_statuses(self, status):
        assert is_retryable_request_error(_http_error(status))

    @pytest.mark.parametrize("status", [400, 401, 403, 404, 410])
    def test_permanent_statuses(self, status):
        assert not is_retryable_request_error(_http_error(status))

    @pytest.mark.parametrize("error", [
        requests.ConnectionError("refused"),
        requests.Timeout("slow"),
        requests.exceptions.ChunkedEncodingError("cut off"),
    ])
    def test_transport_errors_are_retryable(self, error):
        assert is_retryable_request_error(error)

    def test_invalid_url_is_not_retryable(self):
        assert not is_retryable_request_error(requests.exceptions.InvalidURL("bad"))

    def test_mangaball_still_retries_an_expired_csrf_token(self):
        from memanga.scrapers.mangaball import _is_retryable_post_error
        assert _is_retryable_post_error(_http_error(419))
        assert not _is_retryable_post_error(_http_error(404))


# ──────────────────────────────────────────────────────────────────────
# HTTP 429 Retry-After
# ──────────────────────────────────────────────────────────────────────


_NOW = datetime(2015, 10, 21, 7, 28, 0, tzinfo=timezone.utc)


class TestParseRetryAfter:
    @pytest.mark.parametrize("value,expected", [
        ("0", 0.0),
        ("120", 120.0),
        ("  7 ", 7.0),
    ])
    def test_delay_seconds(self, value, expected):
        assert parse_retry_after(value, now=_NOW) == expected

    @pytest.mark.parametrize("value", [
        "Wed, 21 Oct 2015 07:28:30 GMT",      # IMF-fixdate
        "Wednesday, 21-Oct-15 07:28:30 GMT",  # obsolete RFC 850
        "Wed Oct 21 07:28:30 2015",           # obsolete asctime (no zone = UTC)
    ])
    def test_http_date_forms(self, value):
        assert parse_retry_after(value, now=_NOW) == 30.0

    def test_http_date_in_the_past_means_no_wait(self):
        assert parse_retry_after("Wed, 21 Oct 2015 07:00:00 GMT", now=_NOW) == 0.0

    def test_http_date_defaults_to_local_utc_clock(self):
        wait = parse_retry_after("Fri, 01 Jan 2100 00:00:00 GMT")
        assert wait is not None and wait > MAX_RETRY_AFTER

    @pytest.mark.parametrize("value", [
        None, "", "   ", "-5", "1.5", "+3", "1e3", "\u0663", "soon",
        "5, 10",  # two Retry-After headers folded into one value
        "Wed, 32 Oct 2015 07:28:30 GMT",
    ])
    def test_missing_or_malformed_is_none(self, value):
        assert parse_retry_after(value, now=_NOW) is None


def _rate_limited(retry_after=None, date=None, url="https://cdn.example.test/ch/1.jpg?token=secret"):
    response = requests.Response()
    response.status_code = 429
    response.url = url
    if retry_after is not None:
        response.headers["Retry-After"] = retry_after
    if date is not None:
        response.headers["Date"] = date
    return requests.HTTPError("429 Client Error", response=response)


class TestRetryHonorsRetryAfter:
    @pytest.fixture
    def sleeps(self, monkeypatch):
        sleeps = []
        monkeypatch.setattr("memanga.scrapers.base.time.sleep", sleeps.append)
        return sleeps

    def _flaky(self, *errors):
        """Callable raising each error in turn, then returning "ok"."""
        pending = list(errors)
        calls = []
        def fn():
            calls.append(1)
            if pending:
                raise pending.pop(0)
            return "ok"
        return fn, calls

    def test_waits_for_retry_after_seconds(self, sleeps):
        fn, calls = self._flaky(_rate_limited("5"))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [5.0]
        assert len(calls) == 2

    def test_waits_until_http_date_measured_from_server_date(self, sleeps):
        # Local clock is irrelevant: the wait is Retry-After minus Date.
        fn, _ = self._flaky(_rate_limited(
            "Wed, 21 Oct 2015 07:28:12 GMT", date="Wed, 21 Oct 2015 07:28:00 GMT",
        ))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [12.0]

    def test_backoff_is_a_floor_for_short_retry_after(self, sleeps):
        fn, _ = self._flaky(_rate_limited("0"), _rate_limited("1"))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [1.0, 2.0]

    def test_wait_at_the_cap_is_honored(self, sleeps):
        fn, _ = self._flaky(_rate_limited(str(int(MAX_RETRY_AFTER))))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [MAX_RETRY_AFTER]

    @pytest.mark.parametrize("retry_after", [
        str(int(MAX_RETRY_AFTER) + 1),
        "Fri, 01 Jan 2100 00:00:00 GMT",
    ])
    def test_wait_over_the_cap_raises_without_retrying(self, sleeps, retry_after):
        fn, calls = self._flaky(_rate_limited(retry_after))
        with pytest.raises(requests.HTTPError):
            _retry(fn, max_attempts=3, base_delay=1.0)
        assert sleeps == []
        assert len(calls) == 1

    @pytest.mark.parametrize("retry_after", [None, "soon", "-1"])
    def test_missing_or_malformed_retry_after_keeps_backoff(self, sleeps, retry_after):
        fn, calls = self._flaky(_rate_limited(retry_after), _rate_limited(retry_after))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [1.0, 2.0]
        assert len(calls) == 3

    def test_persistent_429_raises_after_max_attempts(self, sleeps):
        fn, calls = self._flaky(*[_rate_limited("2") for _ in range(3)])
        with pytest.raises(requests.HTTPError):
            _retry(fn, max_attempts=3, base_delay=1.0)
        assert sleeps == [2.0, 2.0]
        assert len(calls) == 3

    def test_other_errors_ignore_retry_after(self, sleeps):
        # Only 429 and 503 carry a request to wait (see TestSourceRefusals).
        error = _rate_limited("30")
        error.response.status_code = 500
        fn, _ = self._flaky(error, IOError("reset"))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [1.0, 2.0]

    def test_logs_rate_limiting_with_host_only(self, sleeps, caplog):
        fn, _ = self._flaky(_rate_limited("5"))
        with caplog.at_level("INFO", logger="memanga.scrapers.base"):
            _retry(fn, max_attempts=3, base_delay=1.0)
        messages = [r.getMessage() for r in caplog.records]
        assert any("cdn.example.test" in m and "429" in m and "5.0s" in m for m in messages)
        assert not any("token" in m or "/ch/" in m for m in messages)

    def test_logs_a_warning_when_the_wait_is_too_long(self, sleeps, caplog):
        fn, _ = self._flaky(_rate_limited("3600"))
        with caplog.at_level("INFO", logger="memanga.scrapers.base"):
            with pytest.raises(requests.HTTPError):
                _retry(fn, max_attempts=3, base_delay=1.0)
        warnings = [r for r in caplog.records if r.levelname == "WARNING"]
        assert len(warnings) == 1
        assert "3600s" in warnings[0].getMessage()
        assert "token" not in warnings[0].getMessage()

    def test_request_honors_retry_after(self, monkeypatch, sleeps):
        s = _DummyScraper()
        s._rate_limit = 0
        responses = []
        def fake_get(url, **kw):
            response = requests.Response()
            response.url = url
            response._content = b"ok"
            if not responses:
                response.status_code = 429
                response.headers["Retry-After"] = "4"
            else:
                response.status_code = 200
            responses.append(response)
            return response
        monkeypatch.setattr(s.session, "get", fake_get)

        assert s._request("https://dummy.test/page").status_code == 200
        assert len(responses) == 2
        assert sleeps == [4.0]


# ──────────────────────────────────────────────────────────────────────
# Concrete subclass for testing BaseScraper instance behavior
# ──────────────────────────────────────────────────────────────────────


class _DummyScraper(BaseScraper):
    base_url = "https://dummy.test"
    def search(self, query): return []
    def get_chapters(self, url): return []
    def get_pages(self, url): return []


class TestRateLimit:
    def test_enforces_minimum_gap_between_requests(self, monkeypatch, fake_response):
        s = _DummyScraper()
        s._rate_limit = 0.05  # 50ms gap

        calls = []
        def fake_get(url, **kw):
            calls.append(time.monotonic())
            return fake_response(text="x")
        monkeypatch.setattr(s.session, "get", fake_get)

        s._request("https://x/1")
        s._request("https://x/2")
        # Second call must be at least 50ms after the first
        assert calls[1] - calls[0] >= 0.04


class TestRequestRetries:
    def _scraper(self, monkeypatch, statuses):
        s = _DummyScraper()
        s._rate_limit = 0
        monkeypatch.setattr("memanga.scrapers.base.time.sleep", lambda _s: None)
        calls = []
        def fake_get(url, **kw):
            calls.append(url)
            response = requests.Response()
            response.status_code = statuses[min(len(calls), len(statuses)) - 1]
            response._content = b"ok"
            return response
        monkeypatch.setattr(s.session, "get", fake_get)
        return s, calls

    @pytest.mark.parametrize("status", [403, 404, 410])
    def test_permanent_http_error_is_not_retried(self, monkeypatch, status):
        s, calls = self._scraper(monkeypatch, [status])
        with pytest.raises(requests.HTTPError):
            s._request("https://x/gone")
        assert len(calls) == 1

    def test_server_error_is_retried(self, monkeypatch):
        s, calls = self._scraper(monkeypatch, [503, 200])
        assert s._request("https://x/busy").text == "ok"
        assert len(calls) == 2


def _status_error(status):
    response = requests.Response()
    response.status_code = status
    response.url = "https://cdn.example.test/p.jpg"
    return requests.HTTPError(f"{status} Error", response=response)


class TestRequestScope:
    """A download's page fetch opens a thread-local scope that
    caps `_retry`, records how it ended and makes its waits cancellable."""

    def test_nesting_inherits_and_restores(self):
        import threading
        from memanga.scrapers.base import current_request_scope, request_scope
        cancel = threading.Event()
        assert current_request_scope() is None
        with request_scope(cancel=cancel, max_attempts=3) as outer:
            with pytest.raises(RuntimeError):
                with request_scope(max_attempts=1) as inner:
                    assert current_request_scope() is inner
                    assert inner.cancel is cancel and inner.max_attempts == 1
                    assert inner.failures is not outer.failures
                    raise RuntimeError("boom")
            assert current_request_scope() is outer
            with request_scope() as plain:
                assert plain.max_attempts == 3
        assert current_request_scope() is None

    def test_scope_belongs_to_one_thread_and_never_leaks_into_a_pool(self):
        from concurrent.futures import ThreadPoolExecutor
        from memanga.scrapers.base import current_request_scope, request_scope

        def scoped_task():
            with request_scope(max_attempts=1):
                with pytest.raises(requests.HTTPError):
                    _retry(lambda: (_ for _ in ()).throw(_status_error(404)),
                           retry_if=is_retryable_request_error)
            return current_request_scope()

        with request_scope(max_attempts=2):
            with ThreadPoolExecutor(max_workers=1) as pool:
                # Not inherited by another thread ...
                assert pool.submit(current_request_scope).result() is None
                assert pool.submit(scoped_task).result() is None
                # ... and nothing left behind for the thread's next task.
                assert pool.submit(current_request_scope).result() is None

    @pytest.fixture
    def no_sleep(self, monkeypatch):
        monkeypatch.setattr("memanga.scrapers.base.time.sleep", lambda _s: None)

    def _failing(self, error):
        calls = []

        def fn():
            calls.append(1)
            raise error
        return fn, calls

    def test_scope_caps_attempts_and_records_a_retryable_failure(self, no_sleep):
        from memanga.scrapers.base import request_scope
        fn, calls = self._failing(_status_error(503))
        with request_scope(max_attempts=1) as scope:
            with pytest.raises(requests.HTTPError):
                _retry(fn, max_attempts=3,
                       exceptions=(requests.RequestException,),
                       retry_if=is_retryable_request_error)
        assert len(calls) == 1
        assert scope.failures == [True] and scope.successes == 0

    def test_permanent_status_is_recorded_as_refused(self, no_sleep):
        from memanga.scrapers.base import request_scope
        fn, calls = self._failing(_status_error(404))
        with request_scope() as scope:
            with pytest.raises(requests.HTTPError):
                _retry(fn, exceptions=(requests.RequestException,),
                       retry_if=is_retryable_request_error)
        assert len(calls) == 1 and scope.failures == [False]

    def test_failure_without_a_status_is_never_called_permanent(self, no_sleep):
        # A helper that catches everything and fails with no HTTP status
        # (here a parsing error) may still succeed later.
        from memanga.scrapers.base import request_scope
        fn, calls = self._failing(ValueError("bad body"))
        with request_scope() as scope:
            with pytest.raises(ValueError):
                _retry(fn, max_attempts=3, exceptions=(Exception,))
        assert len(calls) == 3 and scope.failures == [True]

    def test_success_is_counted(self):
        from memanga.scrapers.base import request_scope
        with request_scope() as scope:
            assert _retry(lambda: "ok") == "ok"
        assert scope.successes == 1 and scope.failures == []

    def test_cancel_ends_the_backoff_wait_and_sends_nothing_more(self):
        import threading
        from memanga.scrapers.base import request_scope
        cancel = threading.Event()
        fn, calls = self._failing(_status_error(503))
        timer = threading.Timer(0.2, cancel.set)
        start = time.monotonic()
        timer.start()
        try:
            with request_scope(cancel=cancel):
                with pytest.raises(InterruptedError):
                    # Backoff would be 10 s, then 20 s.
                    _retry(fn, max_attempts=3, base_delay=10.0,
                           exceptions=(Exception,))
        finally:
            timer.cancel()
        assert time.monotonic() - start < 2.0
        assert len(calls) == 1

    def test_cancel_ends_a_retry_after_wait(self):
        import threading
        from memanga.scrapers.base import request_scope
        cancel = threading.Event()
        fn, calls = self._failing(_rate_limited("5"))
        timer = threading.Timer(0.2, cancel.set)
        start = time.monotonic()
        timer.start()
        try:
            with request_scope(cancel=cancel):
                with pytest.raises(InterruptedError):
                    _retry(fn, max_attempts=3, base_delay=1.0)
        finally:
            timer.cancel()
        assert time.monotonic() - start < 2.0
        assert len(calls) == 1

    def test_no_attempt_starts_after_cancel(self):
        import threading
        from memanga.scrapers.base import request_scope
        cancel = threading.Event()
        cancel.set()
        calls = []
        with request_scope(cancel=cancel):
            with pytest.raises(InterruptedError):
                _retry(lambda: calls.append(1))
        assert calls == []

    def test_request_waiting_for_its_spacing_turn_ends_on_cancel(
            self, monkeypatch):
        import threading
        from memanga.scrapers.base import request_scope
        s = _DummyScraper()
        s._rate_limit = 0
        sent = []
        monkeypatch.setattr(s.session, "get",
                            lambda url, **kw: sent.append(url))
        cancel = threading.Event()
        outcome = []

        def request():
            with request_scope(cancel=cancel):
                try:
                    s._request("https://dummy.test/p1")
                except InterruptedError as e:
                    outcome.append(e)

        lock = s._rate_lock
        lock.acquire()   # another thread's spacing turn
        try:
            worker = threading.Thread(target=request)
            worker.start()
            time.sleep(0.2)
            cancel.set()
            worker.join(timeout=2.0)
            assert not worker.is_alive()
        finally:
            lock.release()
        assert len(outcome) == 1 and sent == []

    def test_cancel_during_spacing_sends_nothing(self, monkeypatch):
        import threading
        from memanga.scrapers.base import request_scope
        s = _DummyScraper()
        s._rate_limit = 5.0
        s._last_request = time.time()  # the next request must wait 5 s
        sent = []
        monkeypatch.setattr(s.session, "get",
                            lambda url, **kw: sent.append(url))
        cancel = threading.Event()
        timer = threading.Timer(0.2, cancel.set)
        start = time.monotonic()
        timer.start()
        try:
            with request_scope(cancel=cancel):
                with pytest.raises(InterruptedError):
                    s._request("https://dummy.test/p1")
        finally:
            timer.cancel()
        assert time.monotonic() - start < 2.0
        assert sent == []


class TestSourceRefusals:
    """A host that asks us to wait (429, or 503 with Retry-After) and is
    not retried is remembered for that wait: other requests to it are
    refused here without being sent, until the wait is over."""

    @pytest.fixture
    def clock(self, monkeypatch):
        now = [1000.0]
        monkeypatch.setattr("memanga.scrapers.base._monotonic", lambda: now[0])
        return now

    @pytest.fixture
    def sleeps(self, monkeypatch):
        sleeps = []
        monkeypatch.setattr("memanga.scrapers.base.time.sleep", sleeps.append)
        return sleeps

    def _scraper(self, monkeypatch, answer):
        """_DummyScraper whose session answers ``answer(url, n)`` with a
        status or (status, headers); returns (scraper, sent urls)."""
        s = _DummyScraper()
        s._rate_limit = 0
        sent = []

        def fake_get(url, **kw):
            sent.append(url)
            status = answer(url, sent.count(url))
            headers = {}
            if isinstance(status, tuple):
                status, headers = status
            response = requests.Response()
            response.status_code = status
            response.url = url
            response.headers.update(headers)
            response._content = b"ok"
            return response
        monkeypatch.setattr(s.session, "get", fake_get)
        return s, sent

    def test_long_wait_blocks_the_host_and_only_that_host(
            self, monkeypatch, clock, sleeps):
        from memanga.scrapers.base import SourceCooldownError, source_refusal
        s, sent = self._scraper(
            monkeypatch,
            lambda url, n: (429, {"Retry-After": "120"})
            if "busy.test" in url else 200)
        with pytest.raises(requests.HTTPError):
            s._request("https://busy.test/a")
        assert source_refusal("busy.test") == pytest.approx(120)
        with pytest.raises(SourceCooldownError) as exc:
            s._request("https://busy.test/b")
        assert exc.value.host == "busy.test"
        assert sent == ["https://busy.test/a"]   # nothing more was sent
        assert s._request("https://other.test/x").status_code == 200
        clock[0] += 121
        with pytest.raises(requests.HTTPError):
            s._request("https://busy.test/b")
        assert sent[-1] == "https://busy.test/b"   # sent again after the wait

    def test_deadline_is_never_shortened_and_expires(self, clock):
        from memanga.scrapers.base import note_source_refusal, source_refusal
        note_source_refusal("h.test", 300)
        note_source_refusal("h.test", 100)   # a later, shorter refusal
        assert source_refusal("h.test") == pytest.approx(300)
        note_source_refusal("h.test", 500)
        assert source_refusal("h.test") == pytest.approx(500)
        clock[0] += 501
        assert source_refusal("h.test") is None

    @pytest.mark.parametrize("asked, kept", [
        # Not a wait at all: the default.
        (float("nan"), 60.0), (-5, 60.0), ("soon", 60.0),
        # Valid waits are kept as asked, however long.
        (86400, 86400.0), (1e12, 1e12), (0, 0.0),
        # Too large to represent: nothing is sent again in this process.
        (float("inf"), float("inf")),
    ])
    def test_waits_are_kept_as_asked(self, clock, asked, kept):
        from memanga.scrapers.base import note_source_refusal, source_refusal
        note_source_refusal("h.test", asked)
        left = source_refusal("h.test")
        assert (left or 0.0) == pytest.approx(kept)

    def test_day_long_wait_still_blocks_after_six_hours(
            self, monkeypatch, clock, sleeps):
        from memanga.scrapers.base import SourceCooldownError
        s, sent = self._scraper(
            monkeypatch,
            lambda url, n: (429, {"Retry-After": "86400"})
            if url.endswith("/a") else 200)
        with pytest.raises(requests.HTTPError):
            s._request("https://busy.test/a")
        clock[0] += 6 * 3600 + 1
        with pytest.raises(SourceCooldownError):
            s._request("https://busy.test/b")
        assert sent == ["https://busy.test/a"]
        clock[0] = 1000.0 + 86400 + 1
        assert s._request("https://busy.test/b").status_code == 200

    def test_wait_is_shared_while_the_first_request_waits(self, monkeypatch, clock):
        # 429 with Retry-After 5: recorded on receipt, so other requests to
        # the host wait as well instead of drawing their own 429.
        from memanga.scrapers.base import source_refusal
        seen = []
        monkeypatch.setattr("memanga.scrapers.base.time.sleep",
                            lambda s: seen.append((s, source_refusal("cdn.example.test"))))
        fn, calls = self._flaky_once(_rate_limited("5"))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert seen == [(5.0, pytest.approx(5.0))]
        assert len(calls) == 2

    @staticmethod
    def _flaky_once(error):
        calls = []

        def fn():
            calls.append(1)
            if len(calls) == 1:
                raise error
            return "ok"
        return fn, calls

    def test_retry_waits_for_a_longer_wait_recorded_by_another_request(
            self, clock, sleeps):
        from memanga.scrapers.base import note_source_refusal
        note_source_refusal("cdn.example.test", 40)   # another request's
        fn, _ = self._flaky_once(_rate_limited("5"))
        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [pytest.approx(40)]

    @pytest.mark.parametrize("extended_to, outcome", [
        (40, "sent after both waits"),
        (300, "refused"),
    ])
    def test_wait_lengthened_while_waiting_is_honoured(
            self, monkeypatch, clock, extended_to, outcome):
        from memanga.scrapers.base import (SourceCooldownError,
                                           note_source_refusal)
        s, sent = self._scraper(monkeypatch, lambda url, n: 200)
        note_source_refusal("busy.test", 30)
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            clock[0] += seconds
            if len(waits) == 1:
                # Another request is refused while this one waits.
                note_source_refusal("busy.test", extended_to)

        monkeypatch.setattr("memanga.scrapers.base.time.sleep", sleep)
        if outcome == "refused":
            with pytest.raises(SourceCooldownError):
                s._request("https://busy.test/a")
            assert sent == [] and waits == [pytest.approx(30)]
        else:
            assert s._request("https://busy.test/a").status_code == 200
            assert waits == [pytest.approx(30), pytest.approx(40)]
            assert sent == ["https://busy.test/a"]

    @pytest.mark.parametrize("extended_to, outcome", [
        (40, "sent after both waits"),
        (300, "refused"),
    ])
    def test_wait_lengthened_during_a_retry_after_wait_is_honoured(
            self, monkeypatch, clock, extended_to, outcome):
        # The request's own 429 asks for 5 s; while it waits them, another
        # request's refusal lengthens the host's wait. Only the 5 s were
        # waited out, so the retry must not be sent before the new deadline.
        from memanga.scrapers.base import (SourceCooldownError,
                                           note_source_refusal)
        s, sent = self._scraper(
            monkeypatch,
            lambda url, n: (429, {"Retry-After": "5"}) if n == 1 else 200)
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            clock[0] += seconds
            if len(waits) == 1:
                note_source_refusal("busy.test", extended_to)

        monkeypatch.setattr("memanga.scrapers.base.time.sleep", sleep)
        if outcome == "refused":
            with pytest.raises(SourceCooldownError):
                s._request("https://busy.test/a")
            assert waits == [pytest.approx(5)]
            assert sent == ["https://busy.test/a"]   # no early retry
        else:
            assert s._request("https://busy.test/a").status_code == 200
            assert waits == [pytest.approx(5), pytest.approx(40)]
            assert sent == ["https://busy.test/a", "https://busy.test/a"]

    def test_refusal_during_the_spacing_wait_is_honoured(self, monkeypatch, clock):
        from memanga.scrapers.base import note_source_refusal
        s, sent = self._scraper(monkeypatch, lambda url, n: 200)
        s._rate_limit = 5.0
        s._last_request = time.time()   # this request must wait its turn
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            clock[0] += seconds
            if len(waits) == 1:
                # A refusal recorded while waiting for the spacing turn.
                note_source_refusal("busy.test", 30)
                assert sent == []

        monkeypatch.setattr("memanga.scrapers.base.time.sleep", sleep)
        assert s._request("https://busy.test/a").status_code == 200
        assert pytest.approx(30) in waits[1:]
        assert sent == ["https://busy.test/a"]

    def test_success_in_flight_does_not_lift_a_newer_refusal(
            self, monkeypatch, clock):
        from memanga.scrapers.base import note_source_refusal, source_refusal

        def answer(url, n):
            # Another thread's request to the host is refused while this
            # one is on the wire; this one then succeeds.
            note_source_refusal("busy.test", 300)
            return 200

        s, _ = self._scraper(monkeypatch, answer)
        assert s._request("https://busy.test/a").status_code == 200
        assert source_refusal("busy.test") == pytest.approx(300)

    @pytest.mark.parametrize("headers, noted", [
        ({}, 60.0),                         # no wait named: default
        ({"Retry-After": "0"}, 60.0),       # nothing left of it: default
        ({"Retry-After": "soon"}, 60.0),    # malformed: default
        ({"Retry-After": "5"}, 60.0),       # waited in-request already
    ])
    def test_persistent_429_is_remembered_for_at_least_the_default(
            self, clock, sleeps, headers, noted):
        from memanga.scrapers.base import request_scope, source_refusal
        error = _rate_limited(headers.get("Retry-After"))
        calls = []

        def fn():
            calls.append(1)
            raise error

        with request_scope() as scope:
            with pytest.raises(requests.HTTPError):
                _retry(fn, max_attempts=3, base_delay=1.0)
        assert len(calls) == 3
        # Retry-After 0 never makes a zero wait: the backoff still applies.
        assert all(s >= 1.0 for s in sleeps)
        assert source_refusal("cdn.example.test") == pytest.approx(noted)
        assert scope.refusals == [("cdn.example.test", noted)]

    def test_http_date_wait_is_measured_from_the_server_date(self, clock, sleeps):
        from memanga.scrapers.base import source_refusal
        fn = lambda: (_ for _ in ()).throw(_rate_limited(   # noqa: E731
            "Wed, 21 Oct 2015 09:28:00 GMT", date="Wed, 21 Oct 2015 07:28:00 GMT"))
        with pytest.raises(requests.HTTPError):
            _retry(fn, max_attempts=3)
        assert sleeps == []
        assert source_refusal("cdn.example.test") == pytest.approx(7200)

    def test_503_with_retry_after_is_honoured_and_remembered(self, clock, sleeps):
        from memanga.scrapers.base import source_refusal
        error = _rate_limited("2")
        error.response.status_code = 503
        pending = [error]

        def fn():
            if pending:
                raise pending.pop()
            return "ok"

        assert _retry(fn, max_attempts=3, base_delay=1.0) == "ok"
        assert sleeps == [2.0]
        persistent = _rate_limited("2")
        persistent.response.status_code = 503
        with pytest.raises(requests.HTTPError):
            _retry(lambda: (_ for _ in ()).throw(persistent), max_attempts=2)
        assert source_refusal("cdn.example.test") == pytest.approx(60)

    def test_503_without_retry_after_stays_transient(self, clock, sleeps):
        from memanga.scrapers.base import request_scope, source_refusal
        error = _rate_limited(None)
        error.response.status_code = 503
        with request_scope() as scope:
            with pytest.raises(requests.HTTPError):
                _retry(lambda: (_ for _ in ()).throw(error), max_attempts=3)
        assert sleeps == [1.0, 2.0]
        assert source_refusal("cdn.example.test") is None
        assert scope.refusals == [] and scope.failures == [True]

    def test_short_remaining_wait_is_waited_then_sent(
            self, monkeypatch, clock, sleeps):
        from memanga.scrapers.base import note_source_refusal
        s, sent = self._scraper(monkeypatch, lambda url, n: 200)
        note_source_refusal("busy.test", 30)
        assert s._request("https://busy.test/a").status_code == 200
        assert sleeps == [pytest.approx(30)]
        assert sent == ["https://busy.test/a"]

    def test_local_refusal_spends_no_attempts_and_is_recorded(self, sleeps):
        from memanga.scrapers.base import SourceCooldownError, request_scope
        calls = []

        def fn():
            calls.append(1)
            raise SourceCooldownError("busy.test", 300)

        with request_scope() as scope:
            with pytest.raises(SourceCooldownError):
                # A direct caller that retries every exception.
                _retry(fn, max_attempts=3, exceptions=(Exception,))
        assert calls == [1] and sleeps == []
        assert scope.refusals == [("busy.test", 300.0)]

    def test_refusal_is_recorded_when_an_override_swallows_it(
            self, monkeypatch, clock, sleeps, tmp_path):
        from memanga.scrapers.base import request_scope
        s, _ = self._scraper(
            monkeypatch, lambda url, n: (429, {"Retry-After": "120"}))
        with request_scope() as scope:
            # The base download_image returns False on any error.
            assert s.download_image("https://busy.test/p.png",
                                    tmp_path / "p.png") is False
        assert scope.refusals == [("busy.test", 120.0)]
        assert not (tmp_path / "p.png").exists()

    def test_cancel_while_waiting_for_a_blocked_host_sends_nothing(
            self, monkeypatch, clock):
        import threading
        from memanga.scrapers.base import note_source_refusal, request_scope
        s, sent = self._scraper(monkeypatch, lambda url, n: 200)
        note_source_refusal("busy.test", 30)
        cancel = threading.Event()
        timer = threading.Timer(0.2, cancel.set)
        start = time.monotonic()
        timer.start()
        try:
            with request_scope(cancel=cancel):
                with pytest.raises(InterruptedError):
                    s._request("https://busy.test/a")
        finally:
            timer.cancel()
        assert time.monotonic() - start < 2.0
        assert sent == []


class TestGetCoverUrl:
    def test_returns_og_image_when_present(self, monkeypatch):
        s = _DummyScraper()
        html = '<html><head><meta property="og:image" content="https://cdn.x/cover.jpg"></head></html>'
        monkeypatch.setattr(s, "_get_html", lambda *a, **k: html)
        assert s.get_cover_url("https://x/manga") == "https://cdn.x/cover.jpg"

    def test_returns_none_when_no_meta(self, monkeypatch):
        s = _DummyScraper()
        monkeypatch.setattr(s, "_get_html", lambda *a, **k: "<html></html>")
        assert s.get_cover_url("https://x/manga") is None

    def test_returns_none_on_exception(self, monkeypatch):
        s = _DummyScraper()
        def boom(*a, **k):
            raise IOError("fail")
        monkeypatch.setattr(s, "_get_html", boom)
        assert s.get_cover_url("https://x/manga") is None


class TestGetNewChapters:
    def test_filters_only_newer(self, monkeypatch):
        s = _DummyScraper()
        all_chapters = [Chapter("1", "", ""), Chapter("2", "", ""),
                         Chapter("3", "", ""), Chapter("3.5", "", "")]
        monkeypatch.setattr(s, "get_chapters", lambda url: all_chapters)
        new = s.get_new_chapters("https://x", last_chapter=2.0)
        # Only ch 3 and 3.5 are strictly > 2.0
        assert [c.number for c in new] == ["3", "3.5"]

    def test_returns_empty_when_caught_up(self, monkeypatch):
        s = _DummyScraper()
        monkeypatch.setattr(s, "get_chapters",
                             lambda url: [Chapter("1", "", "")])
        assert s.get_new_chapters("https://x", last_chapter=10.0) == []


class TestDownloadImage:
    def test_writes_to_disk_on_success(self, monkeypatch, tmp_path, fake_response):
        s = _DummyScraper()
        monkeypatch.setattr(s, "_request",
                             lambda *a, **k: fake_response(content=_JPEG))
        ok = s.download_image("https://x", tmp_path / "p.jpg")
        assert ok is True
        assert (tmp_path / "p.jpg").read_bytes() == _JPEG

    @pytest.mark.parametrize("body,ctype", [
        (b"<!DOCTYPE html><html><body>Just a moment...</body></html>",
         "text/html; charset=UTF-8"),
        # The header is not trusted: markup labeled as an image is still markup.
        (b"<html>hotlink blocked</html>", "image/jpeg"),
        (b"", "image/jpeg"),
        (b"", ""),
    ])
    def test_non_image_body_is_a_failed_page(self, monkeypatch, tmp_path,
                                             fake_response, body, ctype):
        # Issue #229: a 200 block page or empty body must not be saved
        # as page bytes and reported as success.
        s = _DummyScraper()
        monkeypatch.setattr(s, "_request", lambda *a, **k: fake_response(
            content=body, headers={"Content-Type": ctype}))
        path = tmp_path / "page_007.jpg"
        assert s.download_image("https://x", path) is False
        assert not path.exists()

    def test_image_without_image_content_type_is_kept(self, monkeypatch, tmp_path,
                                                      fake_response):
        # TIFF has no sniffed magic number and some CDNs label images
        # application/octet-stream; Pillow still recognises the bytes.
        s = _DummyScraper()
        tiff = _image_bytes("TIFF")
        monkeypatch.setattr(s, "_request", lambda *a, **k: fake_response(
            content=tiff, headers={"Content-Type": "application/octet-stream"}))
        path = tmp_path / "p.tif"
        assert s.download_image("https://x", path) is True
        assert path.read_bytes() == tiff

    def test_non_image_body_removes_stale_file(self, monkeypatch, tmp_path,
                                               fake_response):
        s = _DummyScraper()
        path = tmp_path / "page_007.jpg"
        path.write_bytes(_JPEG)
        monkeypatch.setattr(s, "_request", lambda *a, **k: fake_response(
            content=b"<html>hotlink blocked</html>"))
        assert s.download_image("https://x", path) is False
        assert not path.exists()

    def test_failure_returns_false(self, monkeypatch, tmp_path):
        s = _DummyScraper()
        def boom(*a, **k):
            raise IOError()
        monkeypatch.setattr(s, "_request", boom)
        assert s.download_image("https://x", tmp_path / "p.jpg") is False


# ──────────────────────────────────────────────────────────────────────
# looks_like_image — shared body sniffer (issue #174)
# ──────────────────────────────────────────────────────────────────────


class TestLooksLikeImage:
    """Canonical tests for the helper that keeps HTML block pages from
    being written where image bytes belong. memanga.gui.workers re-exports
    it for the cover fetch; this is where its behaviour is pinned down.
    """

    @pytest.mark.parametrize("name,body", [
        ("jpeg", b"\xff\xd8\xff\xe0" + b"\x00" * 16),
        ("png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16),
        ("gif87a", b"GIF87a" + b"\x00" * 16),
        ("gif89a", b"GIF89a" + b"\x00" * 16),
        ("bmp", b"BM" + b"\x00" * 16),
        ("webp", b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 16),
        ("avif", b"\x00\x00\x00 ftypavifmif1" + b"\x00" * 8),
        ("heic", b"\x00\x00\x00 ftypheicmif1" + b"\x00" * 8),
    ])
    def test_magic_bytes_pass_without_a_content_type(self, name, body):
        # No header at all: the bytes alone have to carry the decision,
        # since some CDNs serve images as application/octet-stream.
        assert looks_like_image(body) is True

    def test_content_type_rescues_a_format_we_do_not_sniff(self):
        # SVG is XML — no magic number to match, so only the header can
        # tell it apart from a block page.
        svg = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>'
        assert looks_like_image(svg, "image/svg+xml") is True

    def test_content_type_parameters_and_case_are_ignored(self):
        svg = b"<svg xmlns='http://www.w3.org/2000/svg'/>"
        assert looks_like_image(svg, "Image/SVG+XML; charset=utf-8") is True

    @pytest.mark.parametrize("body,ctype", [
        (b"<!DOCTYPE html><html><body>Forbidden</body></html>",
         "text/html; charset=UTF-8"),
        (b"<html>blocked</html>", ""),
        (b"", "image/jpeg"),          # empty body is never an image
        (b"", ""),
        (b"RIFF\x24\x00\x00\x00AVI LIST", ""),   # RIFF, but not WEBP
        (b"\x00\x00\x00 ftypmp42", ""),           # ISO-BMFF, but video
    ])
    def test_rejects_non_images(self, body, ctype):
        assert looks_like_image(body, ctype) is False


# ──────────────────────────────────────────────────────────────────────
# is_image_file — saved-page check used by the downloader (issue #229)
# ──────────────────────────────────────────────────────────────────────


class TestIsImageFile:
    @pytest.mark.parametrize("fmt", ["JPEG", "PNG", "GIF", "BMP", "TIFF"])
    def test_decodable_images_pass(self, tmp_path, fmt):
        p = tmp_path / "page"
        p.write_bytes(_image_bytes(fmt))
        assert is_image_file(p) is True

    def test_webp_passes(self, tmp_path):
        from PIL import features
        if not features.check("webp"):
            pytest.skip("Pillow built without WebP")
        p = tmp_path / "p.webp"
        p.write_bytes(_image_bytes("WEBP"))
        assert is_image_file(p) is True

    @pytest.mark.parametrize("body", [
        b"",
        b"<!DOCTYPE html><html><body>Forbidden</body></html>",
        b"<html>blocked</html>",
    ])
    def test_rejects_non_image_bytes(self, tmp_path, body):
        p = tmp_path / "p.jpg"
        p.write_bytes(body)
        assert is_image_file(p) is False

    @pytest.mark.parametrize("body", [
        b"\xff\xd8\xff\xe0" + b"\x00" * 16,   # JPEG signature, no image
        _JPEG[: len(_JPEG) // 2],              # body cut short
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 16,  # PNG signature, no image
        _PNG[:-20],                            # IDAT/IEND cut off
    ], ids=["jpeg-signature-only", "jpeg-truncated",
            "png-signature-only", "png-truncated"])
    def test_rejects_corrupt_bytes_behind_a_valid_signature(self, tmp_path, body):
        # Issue #229: a signature alone is not an image; CBZ/ZIP would
        # store these bytes verbatim as a page nobody can open.
        p = tmp_path / "p.img"
        p.write_bytes(body)
        assert is_image_file(p) is False

    _AVIF_SIGNATURE = b"\x00\x00\x00 ftypavifmif1" + b"\x00" * 8

    def test_format_without_a_decoder_is_judged_by_signature(
            self, tmp_path, monkeypatch):
        # A Pillow build without AVIF support cannot decode the page, so
        # its signature is all there is to go on.
        from PIL import features
        try:
            from PIL import AvifImagePlugin
            monkeypatch.setattr(AvifImagePlugin, "SUPPORTED", False)
        except ImportError:
            pass  # older Pillow: no AVIF plugin at all
        real = features.check_module
        monkeypatch.setattr(features, "check_module",
                            lambda name: name != "avif" and real(name))
        p = tmp_path / "p.avif"
        p.write_bytes(self._AVIF_SIGNATURE)
        assert is_image_file(p) is True

    def test_format_with_a_decoder_must_decode(self, tmp_path):
        from PIL import features
        if "avif" not in features.modules or not features.check_module("avif"):
            pytest.skip("Pillow built without AVIF")
        p = tmp_path / "p.avif"
        p.write_bytes(self._AVIF_SIGNATURE)
        assert is_image_file(p) is False

    def test_missing_file(self, tmp_path):
        assert is_image_file(tmp_path / "nope.jpg") is False


# ──────────────────────────────────────────────────────────────────────
# Page pixel limit (issue #386)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
class TestPagePixelLimit:
    @pytest.mark.parametrize("size", [(2048, 65536), (100_000, 100_000)],
                             ids=["just-over", "far-over"])
    def test_over_limit_page_raises_instead_of_failing_silently(
            self, tmp_path, declared_png, size):
        from memanga.image_limits import ImageTooLargeError
        p = tmp_path / "page.png"
        p.write_bytes(declared_png(*size))
        with pytest.raises(ImageTooLargeError):
            is_image_file(p)

    def test_over_limit_page_still_identifies_as_an_image(self, declared_png):
        # Its download is kept so the page check can say why it's refused.
        from memanga.scrapers.base import _identifies_as_image
        assert _identifies_as_image(declared_png(100_000, 100_000)) is True

    def test_page_at_the_limit_is_decoded_as_before(self, tmp_path,
                                                    monkeypatch):
        from memanga import image_limits
        monkeypatch.setattr(image_limits, "MAX_PAGE_PIXELS", 32 * 32)
        p = tmp_path / "page"
        p.write_bytes(_image_bytes("PNG"))
        assert is_image_file(p) is True


# ──────────────────────────────────────────────────────────────────────
# cloudscraper sessions (issue #214)
# ──────────────────────────────────────────────────────────────────────


class _FakeCloudscraper:
    """Stand-in for the cloudscraper module: records create_scraper calls."""

    def __init__(self):
        self.calls = []

    def create_scraper(self, **kwargs):
        self.calls.append(kwargs)
        return requests.Session()


@pytest.fixture
def fake_cloudscraper(monkeypatch):
    import sys
    fake = _FakeCloudscraper()
    monkeypatch.setitem(sys.modules, "cloudscraper", fake)
    return fake


class TestUseCloudscraper:
    def test_default_profile_replaces_session(self, fake_cloudscraper):
        s = _DummyScraper()
        base = s.session
        session = s._use_cloudscraper()
        assert fake_cloudscraper.calls == [{}]
        assert session is s.session
        assert session is not base

    def test_browser_profile_is_passed_as_a_copy(self, fake_cloudscraper):
        from memanga.scrapers.base import CLOUDSCRAPER_CHROME_DESKTOP
        _DummyScraper()._use_cloudscraper(CLOUDSCRAPER_CHROME_DESKTOP)
        (call,) = fake_cloudscraper.calls
        assert call == {"browser": {"browser": "chrome", "platform": "windows",
                                    "desktop": True}}
        assert call["browser"] is not CLOUDSCRAPER_CHROME_DESKTOP

    def test_without_cloudscraper_the_base_session_stays(self, monkeypatch):
        import sys
        monkeypatch.setitem(sys.modules, "cloudscraper", None)
        s = _DummyScraper()
        base = s.session
        assert s._use_cloudscraper() is base
        assert s.session is base

    def test_scrapers_keep_their_own_profile_and_headers(self, fake_cloudscraper):
        from memanga.scrapers.mangadna import MangaDNAScraper
        from memanga.scrapers.mangafire import MangaFireScraper
        from memanga.scrapers.readjjkcom import ReadJJKComScraper

        fire = MangaFireScraper()
        assert fake_cloudscraper.calls[-1] == {"browser": {
            "browser": "chrome", "platform": "windows", "mobile": False}}
        assert fire.session.headers["Accept-Language"] == "en-US,en;q=0.9"

        readjjk = ReadJJKComScraper()
        assert fake_cloudscraper.calls[-1] == {}
        assert readjjk.session.headers["Referer"] == "https://read-jjk.com"

        dna = MangaDNAScraper()
        assert dna.scraper is dna.session
        assert fake_cloudscraper.calls[-1]["browser"]["desktop"] is True

    def test_worker_copy_builds_a_fresh_cloudscraper_session(self, fake_cloudscraper):
        from memanga.scrapers.mangadna import MangaDNAScraper
        s = MangaDNAScraper()
        clone = s.worker_copy()
        assert len(fake_cloudscraper.calls) == 2
        assert clone.session is not s.session
        assert clone.scraper is clone.session
