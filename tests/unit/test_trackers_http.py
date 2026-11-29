"""Tracker HTTP transport: one request, paced by the provider's headers,
classified without leaking what was sent.

The session is faked at the requests boundary: it records each call and
returns real ``requests.Response`` objects. No network.
"""

from __future__ import annotations

import io
import json
import logging

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.trackers import http
from memanga.trackers.http import (Budget, OutOfTime, ProviderBlocked,
                                   RateLimiter, Transport)
from memanga.trackers.model import (AuthRequired, Permanent, RateLimited,
                                    Transient)

SECRET = "sentinel-token-7f3a9c"
URL = "https://tracker.example/graphql"


def response(status=200, body=b"{}", headers=None):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict(headers or {})
    resp.raw = io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
    return resp


class FakeSession:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class Clock:
    """Monotonic and wall time that only move when slept on."""

    def __init__(self, now=1000.0, wall=1_700_000_000.0):
        self.now = now
        self.wall_offset = wall - now
        self.slept = []

    def __call__(self):
        return self.now

    def wall(self):
        return self.now + self.wall_offset

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def transport(*replies, clock=None, **kwargs):
    clock = clock or Clock()
    session = FakeSession(*replies)
    limiter = RateLimiter(clock=clock, wall=clock.wall)
    t = Transport("anilist", session=session, limiter=limiter, clock=clock,
                  sleep=clock.sleep, **kwargs)
    return t, session, clock


def send(t, budget=None):
    return t.send("POST", URL, headers={"Authorization": f"Bearer {SECRET}"},
                  json_body={"query": "{ x }"}, budget=budget)


def assert_secret_safe(err):
    assert SECRET not in str(err)
    assert SECRET not in repr(err)
    # Not chained: a requests exception holds the request and its headers.
    assert err.__cause__ is None and err.__context__ is None


def _failing_request(exc_type):
    prepared = requests.Request(
        "POST", URL, headers={"Authorization": f"Bearer {SECRET}"}).prepare()
    return exc_type(f"failed with Bearer {SECRET}", request=prepared)


# ── Classification ──────────────────────────────────────────────────────

@pytest.mark.parametrize("exc_type", [requests.ConnectTimeout, requests.ReadTimeout,
                                      requests.ConnectionError])
def test_network_failures_are_transient_and_secret_safe(exc_type):
    t, _, _ = transport(_failing_request(exc_type))
    with pytest.raises(Transient) as info:
        send(t)
    assert_secret_safe(info.value)
    assert info.value.provider == "anilist"


@pytest.mark.parametrize("status", [500, 502, 503])
def test_server_errors_are_transient(status):
    t, _, _ = transport(response(status, b"<html>oops " + SECRET.encode() + b"</html>"))
    with pytest.raises(Transient) as info:
        send(t)
    assert_secret_safe(info.value)
    assert "oops" not in str(info.value)


def test_429_reports_retry_after_seconds():
    t, _, _ = transport(response(429, {"errors": [{"status": 429}]},
                                 {"retry-after": "30"}))
    with pytest.raises(RateLimited) as info:
        send(t)
    assert info.value.retry_after == 30


def test_429_retry_after_http_date_and_reset_fallback():
    clock = Clock()
    date = "Tue, 14 Nov 2023 22:14:20 GMT"  # wall 1_700_000_000 + 60
    t, _, _ = transport(response(429, b"{}", {"Retry-After": date}), clock=clock)
    with pytest.raises(RateLimited) as info:
        send(t)
    assert info.value.retry_after == pytest.approx(60)

    reset = str(int(clock.wall()) + 45)
    t, _, _ = transport(response(429, b"{}", {"X-RateLimit-Reset": reset}), clock=clock)
    with pytest.raises(RateLimited) as info:
        send(t)
    assert info.value.retry_after == pytest.approx(45)


@pytest.mark.parametrize("body", [b"", b"<html>blocked</html>", b"[1, 2]",
                                  b'{"a": NaN}', b"{not json"])
def test_body_that_is_not_a_json_object_is_permanent(body):
    t, _, _ = transport(response(200, body))
    with pytest.raises(Permanent):
        send(t)


def test_non_json_403_is_provider_back_off():
    t, _, _ = transport(response(403, b"<html>Forbidden</html>"))
    with pytest.raises(ProviderBlocked) as info:
        send(t)
    assert isinstance(info.value, RateLimited)
    assert info.value.retry_after is None


@pytest.mark.parametrize("body", [b"",
                                  b"<html>Unauthorized " + SECRET.encode() + b"</html>"])
def test_non_json_401_is_auth_required(body):
    t, _, _ = transport(response(401, body))
    with pytest.raises(AuthRequired) as info:
        send(t)
    assert not isinstance(info.value, Permanent)
    assert_secret_safe(info.value)
    assert "Unauthorized" not in str(info.value) and "html" not in str(info.value)


def test_other_statuses_with_json_are_returned_for_the_client():
    t, _, _ = transport(response(400, {"errors": [{"message": "x", "status": 400}]}))
    result = send(t)
    assert result.status == 400
    assert result.data["errors"][0]["message"] == "x"


def test_redirect_is_not_followed():
    t, session, _ = transport(response(302, b"", {"Location": "https://elsewhere.example/"}))
    with pytest.raises(Permanent):
        send(t)
    assert session.calls[0]["allow_redirects"] is False


def test_oversized_body_is_refused():
    big = b'{"data": "' + b"x" * 200 + b'"}'
    t, _, _ = transport(response(200, big), max_bytes=100)
    with pytest.raises(Permanent):
        send(t)
    t, _, _ = transport(response(200, b"{}", {"Content-Length": "5000"}), max_bytes=100)
    with pytest.raises(Permanent):
        send(t)


def test_request_shape():
    t, session, _ = transport(response(200, {"data": {}}))
    send(t)
    call = session.calls[0]
    assert call["stream"] is True
    assert call["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert call["headers"]["User-Agent"].startswith("MeManga/")
    assert call["timeout"] == (http.CONNECT_TIMEOUT, http.READ_TIMEOUT)


def test_form_body_is_sent_form_encoded_and_never_with_json():
    t, session, _ = transport(response(200, {"data": {}}))
    t.send("PATCH", URL, form_body={"num_chapters_read": "4"})
    call = session.calls[0]
    assert call["data"] == {"num_chapters_read": "4"}
    assert call["json"] is None
    with pytest.raises(ValueError):
        t.send("POST", URL, json_body={"a": 1}, form_body={"b": "2"})
    assert len(session.calls) == 1


def test_debug_log_holds_no_headers_or_body(caplog):
    t, _, _ = transport(response(200, {"data": {"echo": SECRET}}),
                        _failing_request(requests.ConnectionError))
    with caplog.at_level(logging.DEBUG, logger="memanga.trackers.http"):
        send(t)
        with pytest.raises(Transient):
            send(t)
    assert caplog.records
    assert SECRET not in caplog.text
    assert "Authorization" not in caplog.text


# ── Pacing and budgets ──────────────────────────────────────────────────

def test_after_429_the_next_request_is_not_sent_within_a_no_wait_budget():
    t, session, clock = transport(response(429, b"{}", {"Retry-After": "30"}),
                                  response(200, {"data": {}}))
    with pytest.raises(RateLimited):
        send(t)
    with pytest.raises(RateLimited) as info:
        send(t, Budget(max_wait=0, clock=clock))
    assert info.value.retry_after == pytest.approx(30)
    assert len(session.calls) == 1
    assert clock.slept == []


def test_429_without_timing_blocks_for_one_window():
    t, _, clock = transport(response(429, b"{}"))
    with pytest.raises(RateLimited):
        send(t)
    assert t.limiter.wait_time() == pytest.approx(http.RATE_WINDOW)


def test_a_far_retry_after_blocks_the_process_for_at_most_ten_minutes():
    t, _, _ = transport(response(429, b"{}", {"Retry-After": "86400"}))
    with pytest.raises(RateLimited) as info:
        send(t)
    assert info.value.retry_after == pytest.approx(86400)
    assert t.limiter.wait_time() <= http.MAX_BLOCK == 600


def test_requests_are_spread_by_the_reported_limit():
    ok = {"X-RateLimit-Limit": "30", "X-RateLimit-Remaining": "20"}
    t, session, clock = transport(response(200, {"data": {}}, ok),
                                  response(200, {"data": {}}, ok))
    send(t)
    send(t)
    assert clock.slept == [pytest.approx(60 / 30)]
    assert len(session.calls) == 2


def test_no_built_in_rate_before_the_provider_says_one():
    t, _, clock = transport(response(200, {"data": {}}), response(200, {"data": {}}))
    send(t)
    send(t)
    assert clock.slept == []


def test_smallest_spacing_holds_without_and_below_a_reported_limit():
    clock = Clock()
    limiter = RateLimiter(clock=clock, wall=clock.wall, min_interval=1.0)
    fast = {"X-RateLimit-Limit": "600", "X-RateLimit-Remaining": "500"}
    t = Transport("mal", session=FakeSession(response(200, {"data": {}}),
                                             response(200, {"data": {}}, fast),
                                             response(200, {"data": {}})),
                  limiter=limiter, clock=clock, sleep=clock.sleep)
    send(t)
    send(t)
    send(t)
    assert clock.slept == [pytest.approx(1.0), pytest.approx(1.0)]
    with pytest.raises(ValueError):
        RateLimiter(min_interval=-1)


def test_low_remaining_waits_for_the_window():
    low = {"X-RateLimit-Limit": "30", "X-RateLimit-Remaining": "1"}
    t, _, _ = transport(response(200, {"data": {}}, low))
    send(t)
    assert t.limiter.wait_time() == pytest.approx(http.RATE_WINDOW)


def test_spent_budget_sends_nothing():
    clock = Clock()
    t, session, _ = transport(response(200, {"data": {}}), clock=clock)
    budget = Budget(5, clock=clock)
    clock.now += 6
    with pytest.raises(OutOfTime):
        send(t, budget)
    assert session.calls == []


def test_timeouts_are_capped_by_the_budget():
    clock = Clock()
    t, session, _ = transport(response(200, {"data": {}}), clock=clock)
    send(t, Budget(4, clock=clock))
    assert session.calls[0]["timeout"] == (4, 4)


# ── A real socket ───────────────────────────────────────────────────────

def test_a_silent_server_is_given_up_within_the_budget():
    """The timeouts reach a real socket: a loopback listener that accepts
    the connection and never answers ends the request within the budget."""
    import socket
    import time

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    session = requests.Session()
    session.trust_env = False  # no proxy from the environment
    transport = http.Transport("anilist", session=session,
                               limiter=http.RateLimiter())
    start = time.monotonic()
    try:
        with pytest.raises(Transient):
            transport.send("GET", f"http://127.0.0.1:{port}/", budget=Budget(0.5))
    finally:
        session.close()
        server.close()
    assert time.monotonic() - start < 2.0
