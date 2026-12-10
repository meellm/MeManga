"""Scraper updates for the Sources page: whether a newer MeManga release
exists, its download page, and which sources the last update added.

The scrapers ship inside MeManga, so newer scrapers arrive with a newer
release. :class:`ReleaseScraperUpdates` asks the code host for the latest
release only when the user presses Check (one request, a generic client
name, nothing that identifies the user); "Update now" opens that
release's page. After the user has updated, the sources that are new
since the version they ran before are the summary. What it remembers is
in the application settings (group ``scrapers/``), never in the config.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from datetime import datetime
from typing import Any, Callable, Iterable, Protocol
from urllib.parse import urlsplit

# done(status)
Done = Callable[[dict], None]
# run(fn, done(result), failed(error)): background work, answers on the GUI thread
Run = Callable[[Callable[[], Any], Callable[[Any], None], Callable[[BaseException], None]], Any]

STATES = ("idle", "checking", "available", "done", "uptodate")
GROUP = "scrapers/"
# The code host's REST API: the newest release that is neither a draft
# nor a pre-release, with ``tag_name`` and ``html_url``.
LATEST_RELEASE = "https://api.github.com/repos/{owner}/{repo}/releases/latest"
API_HOST = "github.com"
# The only host the check asks (the one LATEST_RELEASE names).
RELEASE_HOST = "api.github.com"
TIMEOUT_S = 10
# The answer is a few kilobytes: a larger or slower one is refused.
MAX_BYTES = 262144
DEADLINE_S = 20
CLIENT = "MeManga"


class ScraperUpdates(Protocol):
    """``status()`` is ``{"state", "checked_at", "fixes", "added",
    "version"}``. ``check`` changes the state to "checking" at once and
    answers later through ``done(status)`` (with ``"error"`` when it
    failed; the state is then what it was). ``apply`` opens the newer
    release's page and answers at once; it raises when it cannot.
    ``last_summary()`` is ``{"updated", "fixed": [], "added": [{"domain",
    "language"}, ...], "version"}`` or None."""

    def status(self) -> dict: ...

    def check(self, done: Done) -> None: ...

    def apply(self, done: Done) -> None: ...

    def last_summary(self) -> dict | None: ...

    def close(self) -> None: ...


def _catalog() -> list:
    from ....scrapers.catalog import source_catalog

    return source_catalog()


def _language(info: Any) -> str:
    from .languages import label_for, primary

    code = primary(getattr(info, "language", None))
    return label_for(code) if code else ""


def _version() -> str:
    from .... import __version__

    return str(__version__)


def _repository() -> str:
    from ... import _repository_url

    return str(_repository_url() or "")


def _no_login(request: Any) -> Any:
    """Sends the request as it is: no login from a .netrc file is added."""
    return request


def _fetch_json(url: str, *, session: Any = None,
                clock: Callable[[], float] = time.monotonic,
                deadline_s: float = DEADLINE_S, timeout_s: float = TIMEOUT_S) -> dict:
    """The JSON object of one GET of ``url``, which must be https on
    RELEASE_HOST (else nothing is sent, checked here on the calling
    thread). Only HTTP 200 is read; a redirect is a failure, never
    followed. The answer is refused past MAX_BYTES, and the call ends
    ``deadline_s`` seconds after the request began whatever the server
    does (see ``_within``). Raises on any failure; the response is always
    closed."""
    try:
        parts = urlsplit(str(url))
        port = parts.port
    except ValueError:
        raise ValueError("the release address is not MeManga's") from None
    if (parts.scheme != "https" or parts.hostname != RELEASE_HOST or port is not None
            or "@" in parts.netloc):
        raise ValueError("the release address is not MeManga's")
    return _within(url, session=session, clock=clock, deadline_s=deadline_s,
                   timeout_s=timeout_s)


class _Box:
    """What the request's helper thread hands back, under ``lock``: the
    response once its headers came, then the body or the error, then
    ``finished``. ``abandoned``: the caller gave up; the helper keeps
    nothing then."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.finished = threading.Event()
        self.abandoned = False
        self.response: Any = None
        self.body: bytes | None = None
        self.error: BaseException | None = None


# The helper thread of the last check and its box; at most one is ever
# left waiting.
_helper_lock = threading.Lock()
_helper: threading.Thread | None = None
_helper_box: _Box | None = None


def _within(url: str, *, session: Any = None, clock: Callable[[], float] = time.monotonic,
            deadline_s: float = DEADLINE_S, timeout_s: float = TIMEOUT_S) -> dict:
    """The request and its body read run on a helper thread; the caller
    waits for it ``deadline_s`` seconds at most, then cuts the response and
    raises ``TimeoutError``. So the check's job, its "checking" state, its
    worker slot and a closing app's wait end at the deadline in every case.

    A body read is cut at once (``_cut``) and its helper ends. A helper
    still waiting for the headers cannot be reached through the HTTP
    library: it ends when the server answers or one read waits
    ``timeout_s``. Until then it is a daemon thread nothing waits for, and
    the next check refuses to start while it is alive, so at most one is
    ever left. The helper never touches Qt; a late result is dropped."""
    global _helper, _helper_box
    if session is None:
        import requests

        session = requests
    box = _Box()
    start = clock()
    with _helper_lock:
        if (_helper is not None and _helper.is_alive() and _helper_box is not None
                and not _helper_box.finished.is_set()):
            raise TimeoutError("the release check is still waiting for the server")
        _helper = threading.Thread(target=_read, args=(url, session, clock, start, box,
                                                       deadline_s, timeout_s),
                                   name="release-check", daemon=True)
        _helper_box = box
        _helper.start()
    box.finished.wait(deadline_s)
    with box.lock:
        finished = box.finished.is_set()
        response = None
        if not finished:
            box.abandoned = True
            response, box.response = box.response, None
    if response is not None:
        _cut(response)
    if not finished:
        raise TimeoutError("the release check took too long")
    if box.error is not None:
        raise box.error
    data = json.loads(box.body or b"")
    if not isinstance(data, dict):
        raise ValueError("the release answer was not understood")
    return data


def _read(url: str, session: Any, clock: Callable[[], float], start: float, box: _Box,
          deadline_s: float, timeout_s: float) -> None:
    """The helper thread: one GET of ``url`` and its body, into ``box``.
    The total time is also checked between chunks (``in_time``)."""

    def in_time() -> None:
        if clock() - start > deadline_s:
            raise TimeoutError("the release check took too long")

    body = bytearray()
    failure: BaseException | None = None
    try:
        in_time()
        response = session.get(url, headers={"Accept": "application/vnd.github+json",
                                             "User-Agent": CLIENT},
                               timeout=(timeout_s, timeout_s), allow_redirects=False,
                               stream=True, auth=_no_login)
        with box.lock:
            if box.abandoned:
                response.close()
                return  # nothing kept
            box.response = response
        try:
            in_time()
            if response.status_code != 200:
                raise OSError(
                    f"the release check was answered with HTTP {response.status_code}")
            declared = str(response.headers.get("Content-Length") or "").strip()
            if declared.isdigit() and int(declared) > MAX_BYTES:
                raise OSError("the release answer is too large")
            for chunk in response.iter_content(chunk_size=16384):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise OSError("the release answer is too large")
                in_time()
        finally:
            response.close()
    except BaseException as error:  # noqa: BLE001 (handed to the caller)
        failure = error
    finally:
        with box.lock:
            box.response = None
            if not box.abandoned:
                if failure is not None:
                    box.error = failure
                else:
                    box.body = bytes(body)
            box.finished.set()


def _cut(response: Any) -> None:
    """End a body read in progress: shut the connection's socket down for
    both directions, then close the response. Best effort, never raises.
    The socket is the connection's (``response.raw.connection.sock``);
    after an answer that closes the connection, the HTTP client keeps it on
    the response only (``response.raw._fp.fp.raw._sock``), and newer HTTP
    libraries can shut its reading side down themselves."""
    raw = getattr(response, "raw", None)
    try:
        connection = getattr(raw, "connection", None) or getattr(raw, "_connection", None)
        sock = getattr(connection, "sock", None)
        if sock is None:
            fp = getattr(getattr(raw, "_fp", None), "fp", None)
            sock = getattr(getattr(fp, "raw", None), "_sock", None)
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
        elif callable(getattr(raw, "shutdown", None)):
            raw.shutdown()
    except Exception:  # noqa: BLE001 (best effort)
        pass
    try:
        response.close()
    except Exception:  # noqa: BLE001 (best effort)
        pass


def parse_version(text: Any) -> tuple[int, ...] | None:
    """``"v1.2.3"`` as ``(1, 2, 3)``; None when a part is not a number."""
    text = str(text or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    try:
        parts = tuple(int(part) for part in text.split("."))
    except ValueError:
        return None
    return parts or None


def newer(candidate: Any, running: Any) -> bool:
    """Whether version ``candidate`` is after ``running``; a version that
    does not parse is never newer."""
    a, b = parse_version(candidate), parse_version(running)
    return a is not None and b is not None and a > b


def release_endpoint(repository: str) -> str | None:
    """The latest-release address for a repository on the code host, or
    None for any other address."""
    try:
        parts = urlsplit(str(repository or ""))
    except ValueError:
        return None
    path = [part for part in parts.path.split("/") if part]
    if parts.scheme != "https" or parts.hostname != API_HOST or len(path) != 2:
        return None
    owner, repo = path[0], path[1].removesuffix(".git")
    return LATEST_RELEASE.format(owner=owner, repo=repo)


class _Failed:
    """A fetch that failed, answered as the job's result."""

    def __init__(self, error: BaseException) -> None:
        self.error = error


class _MemorySettings:
    """Settings that live as long as the object (no application settings)."""

    def __init__(self) -> None:
        self._values: dict[str, Any] = {}

    def value(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802 (QSettings)
        self._values[key] = value


class ReleaseScraperUpdates:
    """The real seam. ``settings`` is the application's QSettings (or the
    same interface); ``version``, ``catalog``, ``repository``, ``fetch``
    (address -> parsed JSON), ``opener`` (address -> whether it opened),
    ``run`` and ``now`` are arguments for tests. Nothing touches the
    network until ``check``."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, controller: Any = None, settings: Any = None, *,
                 version: str | None = None,
                 catalog: Callable[[], Iterable[Any]] | None = None,
                 repository: str | None = None,
                 fetch: Callable[[str], Any] | None = None,
                 opener: Callable[[str], bool] | None = None,
                 run: Run | None = None,
                 now: Callable[[], datetime] | None = None) -> None:
        self._controller = controller
        self._settings = settings if settings is not None else _MemorySettings()
        self._version = version if version is not None else _version()
        self._repository = repository
        self._fetch = fetch if fetch is not None else _fetch_json
        self._opener = opener
        self._run = run
        self._now = now if now is not None else datetime.now
        # A check answered after close() (or after a newer one) does nothing.
        self._generation = 0
        self._state = self._settle(list((catalog or _catalog)()))

    # ── what is remembered ──────────────────────────────────────────

    def _get(self, key: str, default: Any = None) -> Any:
        return self._settings.value(GROUP + key, default)

    def _set(self, key: str, value: Any) -> None:
        self._settings.setValue(GROUP + key, value)

    def _get_json(self, key: str, default: Any) -> Any:
        try:
            value = json.loads(str(self._get(key, "") or ""))
        except ValueError:
            return default
        return value if isinstance(value, type(default)) else default

    def _settle(self, catalog: list) -> str:
        """The state at start, from what the version before left (no
        network): the sources new since that version are the summary."""
        domains = sorted(str(info.domain) for info in catalog)
        seen = str(self._get("seen_version", "") or "")
        if seen and seen != self._version:
            before = set(self._get_json("seen_sources", []))
            added = [{"domain": str(info.domain), "language": _language(info)}
                     for info in catalog
                     if str(info.domain) not in before and not getattr(info, "nsfw", False)]
            self._set("summary_version", self._version)
            self._set("summary_added", json.dumps(added))
        if seen != self._version:
            self._set("seen_version", self._version)
            self._set("seen_sources", json.dumps(domains))
            if seen:
                return "done"
        return self._rest_state()

    def _rest_state(self) -> str:
        if newer(self._get("latest_version", ""), self._version):
            return "available"
        return "uptodate" if self._checked_at() is not None else "idle"

    def _checked_at(self) -> datetime | None:
        try:
            return datetime.fromisoformat(str(self._get("checked_at", "") or ""))
        except ValueError:
            return None

    def _summary_added(self) -> list[dict]:
        return [dict(item) for item in self._get_json("summary_added", [])
                if isinstance(item, dict)]

    # ── the protocol ────────────────────────────────────────────────

    def status(self) -> dict:
        state = self._state
        version = (str(self._get("latest_version", "") or "") if state == "available"
                   else self._version if state == "done" else "")
        return {"state": state, "checked_at": self._checked_at(), "fixes": 0,
                "added": len(self._summary_added()) if state == "done" else 0,
                "version": version}

    def last_summary(self) -> dict | None:
        version = str(self._get("summary_version", "") or "")
        if not version:
            return None
        added = self._summary_added()
        return {"updated": len(added), "fixed": [], "added": added, "version": version}

    def check(self, done: Done) -> None:
        """Ask the code host for the latest release (in the background)."""
        if self._state == "checking":
            return
        repository = self._repository if self._repository is not None else _repository()
        url = release_endpoint(repository)
        if url is None:
            raise RuntimeError("MeManga's release address is not known")
        run = self._run
        if run is None:
            tasks = getattr(self._controller, "tasks", None)
            run = tasks.run if tasks is not None else None
        if run is None:
            raise RuntimeError("nothing can check in the background")
        previous = self._state
        self._state = "checking"
        self._generation += 1
        generation = self._generation
        fetch = self._fetch

        def job() -> Any:
            # A failure is answered, not raised: the task runner would log
            # it again, with its traceback.
            try:
                return fetch(url)
            except Exception as error:  # noqa: BLE001 (answered to failed)
                return _Failed(error)

        def answered(data: Any) -> None:
            if generation != self._generation:
                return
            if isinstance(data, _Failed):
                failed(data.error)
                return
            try:
                version, page = self._read(data, urlsplit(repository).hostname)
            except ValueError as error:
                failed(error)
                return
            self._set("checked_at", self._now().isoformat(timespec="seconds"))
            self._set("latest_version", version)
            self._set("latest_url", page)
            self._state = "available" if newer(version, self._version) else "uptodate"
            done(self.status())

        def failed(error: BaseException) -> None:
            if generation != self._generation:
                return
            self._state = previous
            done({**self.status(), "error": str(error) or type(error).__name__,
                  "exception": error})

        run(job, answered, failed)

    @staticmethod
    def _read(data: Any, host: str | None) -> tuple[str, str]:
        """The release's version and page; its page must be on the
        repository's own host."""
        if not isinstance(data, dict):
            raise ValueError("the release answer was not understood")
        tag, page = data.get("tag_name"), data.get("html_url")
        if not isinstance(tag, str) or not isinstance(page, str) or not tag.strip():
            raise ValueError("the release answer was not understood")
        parts = urlsplit(page)
        if parts.scheme != "https" or not host or parts.hostname != host:
            raise ValueError("the release page is not on MeManga's site")
        tag = tag.strip()
        return (tag[1:] if tag[:1] in ("v", "V") else tag), page

    def apply(self, done: Done) -> None:
        """Open the newer release's page; nothing is installed here."""
        if self._state != "available":
            return
        page = str(self._get("latest_url", "") or "")
        if not page or self._opener is None or not self._opener(page):
            raise RuntimeError("the release page could not be opened")
        done({**self.status(), "opened": True})

    def close(self) -> None:
        self._generation += 1


class FakeScraperUpdates:
    """Tests: the protocol, answered at once (or held with ``hold`` until
    ``release()``). A check finds ``latest`` (None: up to date) or answers
    ``error``; ``fail`` makes ``check`` and ``apply`` raise before anything
    changes. With ``updated`` it starts in "done", ``added`` being what the
    update to ``version`` added. Calls go to ``calls``, opened pages to
    ``opened``."""

    STUB = False
    available = True
    reason = ""

    def __init__(self, added: list[dict] | None = None, checked_at: datetime | None = None,
                 *, latest: str | None = "0.7.0", version: str = "0.6.0",
                 updated: bool = False) -> None:
        self.added = [dict(item) for item in added or []]
        self.checked_at = checked_at
        # The time a check's answer records, when set.
        self.answered_at: datetime | None = None
        self.latest = latest
        self.version = version
        self.state = "done" if updated else "idle"
        self.summary_version = version if updated else None
        self.fail: BaseException | None = None
        self.error: BaseException | None = None
        self.held: list[Callable[[], None]] = []
        self.hold = False
        self.calls: list[str] = []
        self.opened: list[str] = []

    def status(self) -> dict:
        version = (self.latest or "" if self.state == "available"
                   else self.version if self.state == "done" else "")
        return {"state": self.state, "checked_at": self.checked_at, "fixes": 0,
                "added": len(self.added) if self.state == "done" else 0, "version": version}

    def last_summary(self) -> dict | None:
        if self.summary_version is None:
            return None
        return {"updated": len(self.added), "fixed": [],
                "added": [dict(item) for item in self.added],
                "version": self.summary_version}

    def check(self, done: Done) -> None:
        self.calls.append("check")
        if self.fail is not None:
            raise self.fail
        if self.state == "checking":
            return
        previous = self.state
        self.state = "checking"

        def answer() -> None:
            if self.error is not None:
                self.state = previous
                done({**self.status(), "error": str(self.error), "exception": self.error})
                return
            self.state = "available" if self.latest else "uptodate"
            if self.answered_at is not None:
                self.checked_at = self.answered_at
            done(self.status())

        if self.hold:
            self.held.append(answer)
        else:
            answer()

    def apply(self, done: Done) -> None:
        self.calls.append("apply")
        if self.fail is not None:
            raise self.fail
        if self.state != "available":
            return
        self.opened.append(str(self.latest))
        done({**self.status(), "opened": True})

    def close(self) -> None:
        self.calls.append("close")
        self.held.clear()

    def release(self) -> None:
        """Gives the held answers."""
        held, self.held = self.held, []
        for answer in held:
            answer()
