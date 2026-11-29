"""One HTTP request to a tracker, paced and classified.

Shared by the provider clients. Each call to :meth:`Transport.send` makes
at most one request: nothing here retries or schedules anything. The
caller decides what a :class:`~memanga.trackers.model.TrackerError` means
for its work (stop, back off, try again later) and how long it may take,
through a :class:`Budget`.

Pacing follows what the provider's responses say, never a built-in
request rate: a ``429`` blocks further requests for its ``Retry-After``
(or until ``X-RateLimit-Reset``), a response with
``X-RateLimit-Remaining`` at 1 or less blocks until the window resets,
each block lasting at most ``MAX_BLOCK``, and once a response has given
``X-RateLimit-Limit`` the requests are spread evenly over the window,
which also keeps bursts down. A provider without such headers can have
a fixed smallest spacing (``MIN_INTERVAL``). A pause the
budget does not allow is reported as
:class:`~memanga.trackers.model.RateLimited` before anything is sent, so
a caller that must not wait (a CLI run with a deadline) never sleeps.

Nothing secret leaves this module: errors carry fixed text and the HTTP
status, never the provider's body, request headers or exception text,
and the debug log records the provider, method, host, status and time
only.
"""

from __future__ import annotations

import email.utils
import json
import logging
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Mapping, Optional, Tuple
from urllib.parse import urlsplit

import requests
from requests.structures import CaseInsensitiveDict

from .. import __version__
from .model import (
    MAL,
    PROVIDER_LABELS,
    AuthRequired,
    Permanent,
    RateLimited,
    Transient,
    check_provider,
)

logger = logging.getLogger(__name__)

USER_AGENT = f"MeManga/{__version__}"

# Seconds to connect, to wait for each read, and for the whole response.
CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 30.0
TOTAL_TIMEOUT = 60.0
# Largest response body read. A full list chunk is well below this; more
# is not a tracker answer.
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
# Longest pacing pause a request waits for when the caller gave no budget.
DEFAULT_MAX_WAIT = 30.0

# The providers state their limits per minute, and a 429 starts a
# one-minute timeout when it does not say how long.
RATE_WINDOW = 60.0
# Rate-limit times further away than this are not believed.
MAX_RETRY_AFTER = 24 * 60 * 60.0
# Longest the limiter holds back every request to a provider. A longer
# wait the provider asks for is still reported on the error; the caller
# keeps its own back-off for that, so one bad header cannot stop all
# requests, a manual sync included, until the program restarts.
MAX_BLOCK = 600.0
# Stop before the last request of the window: other clients of the same
# account or address share it.
_LOW_REMAINING = 1
# Smallest spacing in seconds between requests to a provider that states
# no limit in its responses. MyAnimeList documents none and answers
# excess with 403.
MIN_INTERVAL = {MAL: 1.0}


class ProviderBlocked(RateLimited):
    """The provider refused service for now (HTTP 403: blocked, or the API
    temporarily disabled). ``retry_after`` is None; the caller backs off on
    its own schedule."""


class OutOfTime(Transient):
    """The caller's budget ran out before or during the request."""


class Budget:
    """How long a run of requests may take, and the longest pause for
    pacing it accepts.

    ``seconds`` None means no deadline (each request still has its own
    timeouts). ``max_wait`` 0 means a request never sleeps for pacing: it
    raises :class:`RateLimited` instead. The clock starts when the budget
    is made.
    """

    def __init__(
        self,
        seconds: Optional[float] = None,
        *,
        max_wait: float = DEFAULT_MAX_WAIT,
        clock: Callable[[], float] = time.monotonic,
    ):
        if seconds is not None and not (math.isfinite(seconds) and seconds >= 0):
            raise ValueError("budget seconds must be a number of at least 0")
        if not (math.isfinite(max_wait) and max_wait >= 0):
            raise ValueError("max_wait must be a number of at least 0")
        self._clock = clock
        self._deadline = None if seconds is None else clock() + seconds
        self.max_wait = float(max_wait)

    def remaining(self) -> Optional[float]:
        """Seconds left, never below 0; None without a deadline."""
        if self._deadline is None:
            return None
        return max(0.0, self._deadline - self._clock())

    def allowed_wait(self) -> float:
        """The longest pause a request may take now."""
        left = self.remaining()
        return self.max_wait if left is None else min(self.max_wait, left)


def _header_number(headers: Mapping[str, str], name: str) -> Optional[float]:
    raw = headers.get(name)
    if not isinstance(raw, str):
        return None
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _header_count(headers: Mapping[str, str], name: str) -> Optional[int]:
    value = _header_number(headers, name)
    if value is None or value != int(value) or value < 0:
        return None
    return int(value)


def retry_after_seconds(headers: Mapping[str, str], now: float) -> Optional[float]:
    """Seconds to wait from ``Retry-After`` (seconds or an HTTP date,
    RFC 9110) or else ``X-RateLimit-Reset`` (Unix time), or None when
    neither is usable. ``now`` is the current Unix time. The result is
    between 0 and MAX_RETRY_AFTER."""
    wait = _header_number(headers, "Retry-After")
    raw = headers.get("Retry-After")
    if wait is None and isinstance(raw, str):
        try:
            when = email.utils.parsedate_to_datetime(raw.strip())
        except (TypeError, ValueError, IndexError):
            when = None
        if when is not None and when.tzinfo is not None:
            wait = when.timestamp() - now
    if wait is None:
        reset = _header_number(headers, "X-RateLimit-Reset")
        if reset is not None:
            wait = reset - now
    if wait is None:
        return None
    return min(max(0.0, wait), MAX_RETRY_AFTER)


class RateLimiter:
    """Pacing state for one provider, shared by every request to it.

    Thread-safe. Times are on the monotonic ``clock``; ``wall`` (Unix
    time) only converts ``X-RateLimit-Reset`` and HTTP dates.
    ``min_interval`` is the smallest spacing between requests, whatever
    the responses say.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        min_interval: float = 0.0,
    ):
        if not (math.isfinite(min_interval) and min_interval >= 0):
            raise ValueError("min_interval must be a number of at least 0")
        self._clock = clock
        self.wall = wall
        self._lock = threading.Lock()
        self._blocked_until = 0.0
        # When the last request was let through, and the spacing between
        # requests: at least min_interval, wider once the provider has
        # said its limit.
        self._last_slot: Optional[float] = None
        self._min_interval = float(min_interval)
        self._interval = self._min_interval

    def _ready(self, now: float) -> float:
        ready = max(now, self._blocked_until)
        if self._last_slot is not None:
            ready = max(ready, self._last_slot + self._interval)
        return ready

    def wait_time(self) -> float:
        """Seconds until the next request may be sent."""
        with self._lock:
            now = self._clock()
            return self._ready(now) - now

    def reserve(self, allowed_wait: float) -> Tuple[bool, float]:
        """Take the next request slot when it is at most ``allowed_wait``
        seconds away. Returns ``(taken, wait)``; nothing is reserved when
        ``taken`` is False."""
        with self._lock:
            now = self._clock()
            ready = self._ready(now)
            wait = ready - now
            if wait > allowed_wait:
                return False, wait
            self._last_slot = ready
            return True, wait

    def observe(self, status: int, headers: Mapping[str, str]) -> None:
        """Update the pacing from one response. A block is at most
        MAX_BLOCK seconds."""
        limit = _header_count(headers, "X-RateLimit-Limit")
        remaining = _header_count(headers, "X-RateLimit-Remaining")
        block = None
        if status == 429 or (remaining is not None and remaining <= _LOW_REMAINING):
            wait = retry_after_seconds(headers, self.wall())
            block = min(RATE_WINDOW if wait is None else wait, MAX_BLOCK)
        with self._lock:
            now = self._clock()
            if limit is not None and limit > 0:
                self._interval = max(self._min_interval, RATE_WINDOW / limit)
            if block is not None:
                self._blocked_until = max(self._blocked_until, now + block)


_shared: Dict[str, RateLimiter] = {}
_shared_lock = threading.Lock()


def shared_limiter(provider: str) -> RateLimiter:
    """The process-wide pacing state of ``provider``: its limits apply to
    the account and the address, not to one client object."""
    check_provider(provider)
    with _shared_lock:
        if provider not in _shared:
            _shared[provider] = RateLimiter(
                min_interval=MIN_INTERVAL.get(provider, 0.0)
            )
        return _shared[provider]


@dataclass(frozen=True)
class Response:
    """A tracker response that passed the common checks: its HTTP status
    and the JSON object it held."""

    status: int
    data: Dict[str, Any]


def _reject_constant(name: str) -> Any:
    raise ValueError("not a JSON number")


def parse_object(body: bytes) -> Optional[Dict[str, Any]]:
    """``body`` as a JSON object, or None when it is not one (NaN and
    Infinity are not JSON)."""
    if not body:
        return None
    try:
        value = json.loads(body, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


# Why a request got no usable answer; fixed words, shown to the user.
_TIMED_OUT = "timed out"
_UNREACHABLE = "connection failed"
_OUT_OF_TIME = "out of time"
_TOO_LARGE = "too large"


class Transport:
    """Sends requests to one provider through a ``requests`` session.

    The session is injected (a test fake, or one shared by the caller);
    without one a private session is made. Headers are given per request,
    so the session holds no credentials of its own. Redirects are not
    followed. Without a ``limiter`` the provider's :func:`shared_limiter`
    paces the requests.
    """

    def __init__(
        self,
        provider: str,
        *,
        session: Optional[Any] = None,
        limiter: Optional[RateLimiter] = None,
        timeout: Tuple[float, float] = (CONNECT_TIMEOUT, READ_TIMEOUT),
        total_timeout: float = TOTAL_TIMEOUT,
        max_bytes: int = MAX_RESPONSE_BYTES,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.provider = check_provider(provider)
        self._label = PROVIDER_LABELS[provider]
        self._session = session if session is not None else requests.Session()
        self.limiter = limiter if limiter is not None else shared_limiter(provider)
        self._timeout = timeout
        self._total_timeout = total_timeout
        self._max_bytes = max_bytes
        self._clock = clock
        self._sleep = sleep

    def send(
        self,
        method: str,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        json_body: Any = None,
        form_body: Optional[Mapping[str, str]] = None,
        budget: Optional[Budget] = None,
    ) -> Response:
        """Make one request and return its JSON object.

        The body is ``json_body`` as JSON or ``form_body`` form-encoded,
        never both.

        Raises :class:`Transient` (offline, timeout, 5xx; :class:`OutOfTime`
        when the budget is used up), :class:`RateLimited` (429, or a pacing
        pause the budget does not allow, in which case nothing was sent),
        :class:`AuthRequired` (401 without a JSON body),
        :class:`ProviderBlocked` (403 without a JSON body) or
        :class:`Permanent` (a redirect, an oversized body, or any other
        body that is not a JSON object). Any other status is returned with
        its JSON, a JSON 401 or 403 included, for the provider client to
        classify.
        """
        if json_body is not None and form_body is not None:
            raise ValueError("send either a JSON or a form body")
        budget = budget if budget is not None else Budget()
        taken, wait = self.limiter.reserve(budget.allowed_wait())
        if not taken:
            raise RateLimited(
                f"{self._label} needs a pause before the next request",
                provider=self.provider,
                retry_after=wait,
            )
        if wait > 0:
            self._sleep(wait)
        timeout = self._timeouts(budget)
        sent: Dict[str, str] = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        sent.update(headers or {})
        start = self._clock()
        body_args: Dict[str, Any] = {"json": json_body}
        if form_body is not None:
            body_args["data"] = dict(form_body)
        status, response_headers, body, problem = self._exchange(
            method, url, sent, body_args, timeout, budget
        )
        logger.debug(
            "%s %s %s -> %s in %.1fs",
            self._label,
            method,
            urlsplit(url).hostname or "?",
            status if status is not None else problem,
            self._clock() - start,
        )
        if status is None:
            if problem == _OUT_OF_TIME:
                raise OutOfTime(
                    f"no time left to reach {self._label}", provider=self.provider
                )
            raise Transient(
                f"could not reach {self._label} ({problem})", provider=self.provider
            )
        self.limiter.observe(status, response_headers)
        if problem == _TOO_LARGE:
            raise Permanent(
                f"{self._label} sent a response that is too large",
                provider=self.provider,
            )
        return self._classify(status, response_headers, body)

    def _timeouts(self, budget: Budget) -> Tuple[float, float]:
        connect, read = self._timeout
        left = budget.remaining()
        if left is not None:
            if left <= 0:
                raise OutOfTime(
                    f"no time left to reach {self._label}", provider=self.provider
                )
            connect, read = min(connect, left), min(read, left)
        return connect, read

    def _exchange(
        self,
        method: str,
        url: str,
        headers: Dict[str, str],
        body_args: Dict[str, Any],
        timeout: Tuple[float, float],
        budget: Budget,
    ) -> Tuple[Optional[int], Mapping[str, str], bytes, str]:
        """``(status, headers, body, problem)``. ``status`` is None when no
        complete response arrived, and ``problem`` names why in fixed
        words. Exceptions end here, are not chained and are not logged: a
        requests exception holds the request, and so its headers."""
        try:
            response = self._session.request(
                method,
                url,
                headers=headers,
                **body_args,
                timeout=timeout,
                stream=True,
                allow_redirects=False,
            )
        except requests.Timeout:
            return None, {}, b"", _TIMED_OUT
        except (requests.RequestException, OSError):
            return None, {}, b"", _UNREACHABLE
        now = self._clock()
        total_deadline = now + self._total_timeout
        left = budget.remaining()
        budget_deadline = None if left is None else now + left
        try:
            status = int(response.status_code)
            response_headers = CaseInsensitiveDict(response.headers)
            if status >= 500 or status == 429 or 300 <= status < 400:
                return status, response_headers, b"", ""
            declared = _header_count(response_headers, "Content-Length")
            if declared is not None and declared > self._max_bytes:
                return status, response_headers, b"", _TOO_LARGE
            chunks = []
            size = 0
            for chunk in response.iter_content(chunk_size=65536):
                size += len(chunk)
                if size > self._max_bytes:
                    return status, response_headers, b"", _TOO_LARGE
                chunks.append(chunk)
                now = self._clock()
                if budget_deadline is not None and now > budget_deadline:
                    return None, {}, b"", _OUT_OF_TIME
                if now > total_deadline:
                    return None, {}, b"", _TIMED_OUT
            return status, response_headers, b"".join(chunks), ""
        except requests.Timeout:
            return None, {}, b"", _TIMED_OUT
        except (requests.RequestException, OSError):
            return None, {}, b"", _UNREACHABLE
        finally:
            response.close()

    def _classify(
        self, status: int, headers: Mapping[str, str], body: bytes
    ) -> Response:
        label = self._label
        if status >= 500:
            raise Transient(
                f"{label} had a problem (HTTP {status}); try again later",
                provider=self.provider,
            )
        if status == 429:
            raise RateLimited(
                f"{label} asked to slow down (HTTP 429)",
                provider=self.provider,
                retry_after=retry_after_seconds(headers, self.limiter.wall()),
            )
        if 300 <= status < 400:
            raise Permanent(
                f"{label} answered with a redirect (HTTP {status})",
                provider=self.provider,
            )
        data = parse_object(body)
        if data is None:
            # The status alone carries the meaning here: 401 is the
            # credentials, 403 a refusal for now.
            if status == 401:
                raise AuthRequired(
                    f"{label} no longer accepts the sign-in; connect again",
                    provider=self.provider,
                )
            if status == 403:
                raise ProviderBlocked(
                    f"{label} refused the connection for now (HTTP 403)",
                    provider=self.provider,
                )
            raise Permanent(
                f"{label} sent an unexpected response (HTTP {status})",
                provider=self.provider,
            )
        return Response(status, data)
