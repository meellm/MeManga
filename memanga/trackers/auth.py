"""Signing in to a tracker: the provider's authorization steps, without
storage, printing or prompting.

Shared by the CLI and the desktop app. Nothing here reads or writes the
config folder; :mod:`memanga.trackers.accounts` checks the account and
stores the result.

**AniList** offers the implicit grant only for a client without a
secret: the user opens :func:`anilist_authorize_url` (exactly
``client_id`` and ``response_type=token``), approves, and the provider
redirects with the token in the address fragment. With the registered
pin page as the redirect the page shows the token to copy. What the user
pastes, a bare token or the whole address, goes through
:func:`extract_anilist_token`. The provider's ``Viewer`` answer is the
only check of a token; its claims are read for display only.

**MyAnimeList** uses the authorization code grant with PKCE. The
provider supports only the ``plain`` method, so the challenge is the
verifier itself. :func:`begin_mal` makes the random ``state`` and
verifier and the authorization address; the browser comes back to the
registered loopback address, received by :class:`LoopbackListener`, or
the user pastes that address (a machine without a browser). Both go
through :func:`parse_mal_redirect`, which checks the address and the
``state`` before anything else. The code is then exchanged by
:func:`memanga.trackers.mal.exchange_code`.

Every pasted text, address, code, state and verifier is registered with
:func:`memanga.output.register_secret` before it is handled, and no
message here contains any of them.
"""

from __future__ import annotations

import base64
import binascii
import errno
import hmac
import json
import logging
import math
import os
import re
import secrets
import selectors
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlsplit

from ..output import register_secret
from .model import (
    ANILIST,
    MAL,
    PROVIDER_LABELS,
    TrackerError,
    anilist_client_id_problem,
    check_provider,
    mal_client_id_problem,
    redirect_uri_problem,
)

logger = logging.getLogger(__name__)

ANILIST_AUTHORIZE_URL = "https://anilist.co/api/v2/oauth/authorize"
# The redirect URL to register for an AniList client: a page that shows
# the token to copy.
ANILIST_PIN_URL = "https://anilist.co/api/v2/oauth/pin"
ANILIST_DEVELOPER_URL = "https://anilist.co/settings/developer"
MAL_AUTHORIZE_URL = "https://myanimelist.net/v1/oauth2/authorize"
MAL_API_CONFIG_URL = "https://myanimelist.net/apiconfig"

# Longest text accepted as a pasted token or sign-in address, in bytes.
MAX_INPUT = 8192
# Longest authorization code accepted.
MAX_CODE = 4096

# How long the loopback listener waits for the browser by default.
LISTEN_TIMEOUT = 300.0
# A request to the listener: its head must arrive within this time and
# size; a body is never read.
REQUEST_READ_TIMEOUT = 5.0
MAX_REQUEST_HEAD = 16 * 1024
# Refused requests the listener answers before it gives up.
MAX_REFUSED = 50

# The provider's error code, shown only when it is a plain word.
_ERROR_CODE = re.compile(r"[a-z_]{1,40}")
# A JWT: three base64url segments.
_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_BEARER = re.compile(r"(?i)bearer\s+")
_CODE = re.compile(r"[\x21-\x7e]{1,%d}" % MAX_CODE)
_CLAIM = re.compile(r"[A-Za-z0-9_.:-]{1,40}")

_NOT_ANILIST_TOKEN = "Not a token or a redirect address."
_TOO_LONG = "That is too long to be a token or a sign-in address."
_ANILIST_CODE = (
    "That is an authorization code. MeManga does not use that flow. "
    "Open the link MeManga printed and try again."
)
_NOT_THIS_SIGN_IN = "That address is not from the MyAnimeList sign-in MeManga started."


# ── Errors ──────────────────────────────────────────────────────────────


class SignInError(TrackerError):
    """A sign-in step did not succeed. The message is fixed text and
    never holds what was pasted or received."""


class SignInCancelled(SignInError):
    """The user declined at the provider, or the sign-in was cancelled."""


class SignInTimedOut(SignInError):
    """The browser did not come back in time."""


class CallbackRefused(SignInError):
    """An address that is not this sign-in's redirect (wrong place, or a
    missing or wrong ``state``). The listener answers it and keeps
    waiting."""


class ListenerUnavailable(SignInError):
    """The loopback port could not be opened. ``in_use`` is True when
    another program holds it."""

    def __init__(self, message: str, *, port: int, in_use: bool):
        super().__init__(message, provider=MAL)
        self.port = port
        self.in_use = in_use


# ── Client IDs and registration ─────────────────────────────────────────


def client_id_problem(provider: str, value: str) -> Optional[str]:
    """Why ``value`` cannot be used as the provider's client ID, or None.
    The value is never part of the message."""
    check_provider(provider)
    if not isinstance(value, str) or not value:
        return f"No {PROVIDER_LABELS[provider]} client ID is set."
    if provider == ANILIST:
        if anilist_client_id_problem(value) is not None:
            return (
                "This is not an AniList client ID. MeManga never needs "
                "the client secret."
            )
        return None
    if mal_client_id_problem(value) is not None:
        return (
            "This is not a MyAnimeList client ID. MeManga never needs a client secret."
        )
    return None


def registration_steps(provider: str, redirect_uri: str = "") -> Tuple[str, ...]:
    """How to register a client of your own, as short lines. The front
    end adds how to save the client ID."""
    check_provider(provider)
    if provider == ANILIST:
        return (
            f"Create a client at {ANILIST_DEVELOPER_URL}",
            f"Redirect URL: {ANILIST_PIN_URL}",
            "Copy its client ID (digits only). MeManga never needs the client secret.",
        )
    return (
        f"Create an ID at {MAL_API_CONFIG_URL}",
        "App Type: other (no client secret; this cannot be changed later)",
        f"App Redirect URL: {redirect_uri}",
        "Copy its Client ID. MeManga never needs a client secret.",
    )


# ── AniList ─────────────────────────────────────────────────────────────


def anilist_authorize_url(client_id: str) -> str:
    """The address the user opens to approve MeManga on AniList."""
    if client_id_problem(ANILIST, client_id) is not None:
        raise ValueError("not an AniList client ID")
    query = urlencode([("client_id", client_id), ("response_type", "token")])
    return f"{ANILIST_AUTHORIZE_URL}?{query}"


def _too_long(text: str) -> bool:
    return len(text) > MAX_INPUT or len(text.encode("utf-8", "replace")) > MAX_INPUT


def extract_anilist_token(text: Any) -> str:
    """The AniList access token in ``text``.

    ``text`` is a bare token (``Bearer `` allowed), a whole redirect
    address with the token in its fragment, or the fragment alone (with
    or without ``#``). Whitespace anywhere is ignored (a copied token may
    be wrapped). A fragment must hold exactly one ``access_token``, and
    ``token_type``, when given, must be ``bearer``. When the fragment
    holds a token it is used, whatever else the address says: the
    provider's answer to the token decides. Otherwise an ``error`` is
    reported by its code, and an authorization ``code`` is refused.

    Raises :class:`SignInError` with fixed text; the input is never
    echoed. The result has the three-part shape of a JWT; nothing else
    about it is checked here.
    """
    if not isinstance(text, str):
        raise SignInError(_NOT_ANILIST_TOKEN, provider=ANILIST)
    register_secret(text)
    if _too_long(text):
        raise SignInError(_TOO_LONG, provider=ANILIST)
    value = text.strip()
    bearer = _BEARER.match(value)
    if bearer:
        value = value[bearer.end() :]
    value = "".join(value.split())
    register_secret(value)
    fragment = query = None
    if "#" in value:
        head, _, fragment = value.partition("#")
        query = head.partition("?")[2]
    elif "?" in value:
        query = value.partition("?")[2]
    elif "=" in value:
        fragment = value
    if fragment is None and query is None:
        token = value
    else:
        token = _token_from_address(fragment or "", query or "")
    if not _JWT.fullmatch(token):
        raise SignInError(_NOT_ANILIST_TOKEN, provider=ANILIST)
    register_secret(token)
    return token


def _form(text: str) -> Dict[str, List[str]]:
    try:
        return parse_qs(text, keep_blank_values=True, max_num_fields=100)
    except ValueError:
        raise SignInError(_NOT_ANILIST_TOKEN, provider=ANILIST) from None


def _token_from_address(fragment: str, query: str) -> str:
    in_fragment = _form(fragment)
    in_query = _form(query)
    for values in (*in_fragment.values(), *in_query.values()):
        for item in values:
            register_secret(item)
    tokens = in_fragment.get("access_token", [])
    if tokens:
        types = in_fragment.get("token_type")
        if len(tokens) != 1 or (
            types is not None and (len(types) != 1 or types[0].casefold() != "bearer")
        ):
            raise SignInError(_NOT_ANILIST_TOKEN, provider=ANILIST)
        return tokens[0]
    errors = in_fragment.get("error") or in_query.get("error")
    if errors:
        raise SignInError(_reported("AniList", errors[0]), provider=ANILIST)
    if "code" in in_fragment or "code" in in_query:
        raise SignInError(_ANILIST_CODE, provider=ANILIST)
    raise SignInError(_NOT_ANILIST_TOKEN, provider=ANILIST)


def _reported(label: str, code: str) -> str:
    if _ERROR_CODE.fullmatch(code):
        return f"{label} reported: {code}"
    return f"{label} reported an error."


def _jwt_payload(token: str) -> Optional[Dict[str, Any]]:
    """The unverified payload of a JWT, or None when it is not readable."""
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 3:
        return None
    segment = parts[1]
    try:
        raw = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        value = json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, binascii.Error, UnicodeDecodeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _no_constant(name: str) -> Any:
    raise ValueError("not a JSON number")


def anilist_token_expiry(token: str) -> Optional[int]:
    """When the token says it expires (its ``exp`` claim, Unix seconds),
    or None when it does not say. For display only: the signature is not
    checked, and the provider's answer decides whether a token works."""
    payload = _jwt_payload(token)
    exp = payload.get("exp") if payload else None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    if not math.isfinite(exp) or not 0 < exp < 2**53:
        return None
    return int(exp)


def token_subject(token: str) -> Optional[str]:
    """The token's ``sub`` claim as text, or None. Not a check."""
    payload = _jwt_payload(token)
    sub = payload.get("sub") if payload else None
    if isinstance(sub, bool) or not isinstance(sub, (str, int)):
        return None
    return str(sub)


def token_claim_names(token: str) -> Tuple[str, ...]:
    """The names of the token's claims, sorted; never their values."""
    payload = _jwt_payload(token) or {}
    return tuple(
        sorted(k for k in payload if isinstance(k, str) and _CLAIM.fullmatch(k))
    )


# ── MyAnimeList ─────────────────────────────────────────────────────────


@dataclass(frozen=True, repr=False)
class MalSignIn:
    """One MyAnimeList sign-in in progress. ``url`` is the address the
    user opens; it holds ``state`` and the challenge, which with the
    ``plain`` method is the verifier itself. None of them is shown in the
    repr."""

    client_id: str
    redirect_uri: str
    state: str
    verifier: str
    url: str

    def __repr__(self) -> str:
        return "MalSignIn()"

    @property
    def port(self) -> int:
        port = urlsplit(self.redirect_uri).port
        assert port is not None  # checked by begin_mal
        return port


def begin_mal(client_id: str, redirect_uri: str) -> MalSignIn:
    """Start a MyAnimeList sign-in: a new random ``state`` and verifier.

    The verifier is 86 characters of the RFC 7636 alphabet and is sent as
    the challenge with ``code_challenge_method=plain``, the only method
    the provider supports. ``redirect_uri`` must be a loopback address
    registered for the client; it is sent so the provider can check it.
    """
    if client_id_problem(MAL, client_id) is not None:
        raise ValueError("not a MyAnimeList client ID")
    if (
        not isinstance(redirect_uri, str)
        or not redirect_uri
        or redirect_uri_problem(redirect_uri) is not None
    ):
        raise ValueError("not a loopback redirect address")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    register_secret(state)
    register_secret(verifier)
    query = urlencode(
        [
            ("response_type", "code"),
            ("client_id", client_id),
            ("state", state),
            ("redirect_uri", redirect_uri),
            ("code_challenge", verifier),
            ("code_challenge_method", "plain"),
        ]
    )
    url = f"{MAL_AUTHORIZE_URL}?{query}"
    register_secret(url)
    return MalSignIn(client_id, redirect_uri, state, verifier, url)


def _place(url: str) -> Optional[Tuple[str, str, int, str]]:
    """Scheme, host, port and path of ``url``, or None."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if "@" in parts.netloc or parts.hostname is None:
        return None
    if port is None:
        port = {"http": 80, "https": 443}.get(parts.scheme.lower(), -1)
    return parts.scheme.lower(), parts.hostname.lower(), port, parts.path


def parse_mal_redirect(text: Any, sign_in: MalSignIn) -> str:
    """The authorization code in the address the browser was sent back to.

    In order: over :data:`MAX_INPUT` is refused; the scheme, host, port
    and path must be the redirect address; exactly one ``state`` equal to
    the sign-in's (compared in constant time) must be present. Failing
    any of these raises :class:`CallbackRefused`, which says nothing
    about the provider's answer. Only then is ``error`` read
    (``access_denied`` → :class:`SignInCancelled`, any other →
    :class:`SignInError` naming a plain-word code), and exactly one
    ``code`` of 1 to :data:`MAX_CODE` printable characters without
    spaces is required.
    """
    if not isinstance(text, str):
        raise CallbackRefused(_NOT_THIS_SIGN_IN, provider=MAL)
    register_secret(text)
    if _too_long(text):
        raise CallbackRefused(_TOO_LONG, provider=MAL)
    address = text.strip()
    register_secret(address)
    if any(c.isspace() for c in address):
        raise CallbackRefused(_NOT_THIS_SIGN_IN, provider=MAL)
    expected = _place(sign_in.redirect_uri)
    if expected is None or _place(address) != expected:
        raise CallbackRefused(_NOT_THIS_SIGN_IN, provider=MAL)
    try:
        query = parse_qs(
            urlsplit(address).query, keep_blank_values=True, max_num_fields=100
        )
    except ValueError:
        raise CallbackRefused(_NOT_THIS_SIGN_IN, provider=MAL) from None
    for values in query.values():
        for item in values:
            register_secret(item)
    states = query.get("state", [])
    if len(states) != 1 or not hmac.compare_digest(
        states[0].encode("utf-8", "replace"), sign_in.state.encode("utf-8")
    ):
        raise CallbackRefused(_NOT_THIS_SIGN_IN, provider=MAL)
    errors = query.get("error")
    if errors:
        if errors[0] == "access_denied":
            raise SignInCancelled("The MyAnimeList sign-in was declined.", provider=MAL)
        raise SignInError(_reported("MyAnimeList", errors[0]), provider=MAL)
    codes = query.get("code", [])
    if len(codes) != 1 or not _CODE.fullmatch(codes[0]):
        raise SignInError(
            "MyAnimeList sent no usable sign-in code. Start again.", provider=MAL
        )
    return codes[0]


# ── Loopback listener ───────────────────────────────────────────────────

_PAGE = "<!doctype html><meta charset=utf-8><title>MeManga</title><p>{text}</p>"
_DONE = "MeManga received the sign-in. You can close this tab."
_STOPPED = "The sign-in did not finish. Return to MeManga for details."
_REFUSED = "This address is not part of a MeManga sign-in."


def _answer(status: str, text: str, extra: str = "") -> bytes:
    body = _PAGE.format(text=text).encode("utf-8")
    head = (
        f"HTTP/1.1 {status}\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Cache-Control: no-store\r\n"
        "Referrer-Policy: no-referrer\r\n"
        "X-Content-Type-Options: nosniff\r\n"
        "Content-Security-Policy: default-src 'none'\r\n"
        f"{extra}"
        "Connection: close\r\n\r\n"
    )
    return head.encode("ascii") + body


_IN_USE = {errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE)}
# Windows answers a port it reserved for itself with "access denied".
_WINDOWS_RESERVED = {getattr(errno, "WSAEACCES", -1)} - {-1}


class LoopbackListener:
    """Receives the browser's return from MyAnimeList on this computer.

    A context manager: entering binds ``127.0.0.1`` and, when the system
    has it, ``::1`` on the redirect address's port, whatever host name
    the address uses (the browser may resolve ``localhost`` to either).
    Nothing else is bound. Leaving closes every socket, on every path.

    :meth:`wait` blocks, so the desktop app runs it on a worker thread
    and stops it through ``cancel``. A request that is not ``GET``, or
    whose address or ``state`` is wrong, gets a fixed answer and the wait
    goes on; after :data:`MAX_REFUSED` of them the wait gives up. Request
    heads are read for at most :data:`REQUEST_READ_TIMEOUT` seconds and
    :data:`MAX_REQUEST_HEAD` bytes, bodies never. Nothing received is
    logged or shown in an answer.
    """

    def __init__(
        self,
        sign_in: MalSignIn,
        *,
        max_refused: int = MAX_REFUSED,
        read_timeout: float = REQUEST_READ_TIMEOUT,
        head_limit: int = MAX_REQUEST_HEAD,
        clock: Callable[[], float] = time.monotonic,
        poll: float = 0.2,
    ):
        if not isinstance(sign_in, MalSignIn):
            raise ValueError("sign_in must come from begin_mal")
        self._sign_in = sign_in
        self._port = sign_in.port
        self._origin = "http://" + urlsplit(sign_in.redirect_uri).netloc
        self._max_refused = max_refused
        self._read_timeout = read_timeout
        self._head_limit = head_limit
        self._clock = clock
        self._poll = poll
        self._sockets: List[socket.socket] = []

    def __repr__(self) -> str:
        return f"LoopbackListener(port={self._port})"

    @property
    def addresses(self) -> Tuple[Tuple[str, int], ...]:
        """The bound ``(host, port)`` pairs."""
        return tuple((s.getsockname()[0], s.getsockname()[1]) for s in self._sockets)

    def __enter__(self) -> "LoopbackListener":
        try:
            self._sockets.append(self._bind(socket.AF_INET, "127.0.0.1"))
            if socket.has_ipv6:
                try:
                    self._sockets.append(self._bind(socket.AF_INET6, "::1"))
                except ListenerUnavailable as e:
                    if e.in_use:
                        raise
                    logger.debug("No IPv6 loopback for the sign-in listener")
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        sockets, self._sockets = self._sockets, []
        for sock in sockets:
            try:
                sock.close()
            except OSError:
                pass

    def _bind(self, family: int, host: str) -> socket.socket:
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            raise ListenerUnavailable(
                f"could not listen on port {self._port}", port=self._port, in_use=False
            ) from None
        try:
            if family == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            if os.name == "nt":
                exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
                if exclusive is not None:
                    sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            else:
                # Lets a second try bind while an answered connection is
                # still in TIME_WAIT; never shares a listening port.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, self._port))
            sock.listen(8)
            sock.setblocking(False)
        except OSError as e:
            sock.close()
            in_use = e.errno in _IN_USE or (
                os.name == "nt" and e.errno in _WINDOWS_RESERVED
            )
            raise ListenerUnavailable(
                f"port {self._port} is in use"
                if in_use
                else f"could not listen on port {self._port}",
                port=self._port,
                in_use=in_use,
            ) from None
        return sock

    def wait(
        self,
        timeout: float = LISTEN_TIMEOUT,
        cancel: Optional[threading.Event] = None,
    ) -> str:
        """Wait for the browser and return the authorization code.

        Raises :class:`SignInTimedOut` after ``timeout`` seconds,
        :class:`SignInCancelled` when ``cancel`` is set or the user
        declined, :class:`SignInError` for any other answer from the
        provider or too many refused requests. A KeyboardInterrupt
        passes through; leaving the context closes the sockets.
        """
        if not self._sockets:
            raise RuntimeError("the listener is not open")
        deadline = self._clock() + timeout
        refused = 0
        with selectors.DefaultSelector() as selector:
            for sock in self._sockets:
                selector.register(sock, selectors.EVENT_READ)
            while True:
                if cancel is not None and cancel.is_set():
                    raise SignInCancelled("The sign-in was cancelled.", provider=MAL)
                left = deadline - self._clock()
                if left <= 0:
                    raise SignInTimedOut(
                        "The browser did not come back in time. Start again.",
                        provider=MAL,
                    )
                for key, _events in selector.select(min(self._poll, left)):
                    listening = key.fileobj
                    assert isinstance(listening, socket.socket)
                    try:
                        conn, _peer = listening.accept()
                    except OSError:
                        # Includes a connection that went away before
                        # it was accepted (BlockingIOError).
                        continue
                    with conn:
                        code = self._handle(conn)
                    if code is not None:
                        return code
                    refused += 1
                    if refused > self._max_refused:
                        raise SignInError(
                            "Too many unexpected requests reached the sign-in "
                            "listener. Start again.",
                            provider=MAL,
                        )

    def _handle(self, conn: socket.socket) -> Optional[str]:
        """The code from one connection, or None when it was refused.
        Raises SignInError when the provider's answer ends the sign-in."""
        head = self._read_head(conn)
        if head is None:
            return None
        line = head.split(b"\r\n", 1)[0]
        parts = line.split(b" ")
        if len(parts) != 3 or not parts[2].startswith(b"HTTP/"):
            self._send(conn, _answer("400 Bad Request", _REFUSED))
            return None
        method, target = parts[0], parts[1]
        if method != b"GET":
            self._send(
                conn, _answer("405 Method Not Allowed", _REFUSED, "Allow: GET\r\n")
            )
            return None
        try:
            text = target.decode("ascii")
        except UnicodeDecodeError:
            self._send(conn, _answer("400 Bad Request", _REFUSED))
            return None
        register_secret(text)
        if not text.startswith("/"):
            self._send(conn, _answer("400 Bad Request", _REFUSED))
            return None
        try:
            code = parse_mal_redirect(self._origin + text, self._sign_in)
        except CallbackRefused:
            self._send(conn, _answer("400 Bad Request", _REFUSED))
            return None
        except SignInError:
            self._send(conn, _answer("200 OK", _STOPPED))
            raise
        self._send(conn, _answer("200 OK", _DONE))
        return code

    def _read_head(self, conn: socket.socket) -> Optional[bytes]:
        deadline = self._clock() + self._read_timeout
        data = b""
        try:
            conn.setblocking(True)
            while b"\r\n\r\n" not in data:
                left = deadline - self._clock()
                if left <= 0 or len(data) > self._head_limit:
                    return None
                conn.settimeout(left)
                chunk = conn.recv(4096)
                if not chunk:
                    return None
                data += chunk
        except OSError:
            return None
        head = data.split(b"\r\n\r\n", 1)[0]
        return head if len(head) <= self._head_limit else None

    def _send(self, conn: socket.socket, payload: bytes) -> None:
        try:
            conn.settimeout(self._read_timeout)
            conn.sendall(payload)
        except OSError:
            pass
