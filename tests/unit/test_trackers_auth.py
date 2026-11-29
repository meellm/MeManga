"""Tracker sign-in steps: authorization addresses, what the user pastes,
and the MyAnimeList loopback listener.

The listener tests use real sockets on this computer's loopback
addresses only; nothing reaches a provider. Token, code and state values
are sentinels.
"""

from __future__ import annotations

import base64
import json
import os
import re
import socket
import threading
import time
from urllib.parse import parse_qsl, urlsplit

import pytest

from memanga.output import redact
from memanga.trackers import auth
from memanga.trackers.auth import (CallbackRefused, ListenerUnavailable,
                                   LoopbackListener, SignInCancelled,
                                   SignInError, SignInTimedOut)

MAL_CLIENT = "0123456789abcdef0123456789abcdef"
CODE = "def502sentinelcode0123456789"


def _b64(value):
    raw = json.dumps(value).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def jwt(payload=None, signature="sentinelsignature42"):
    header = _b64({"typ": "JWT", "alg": "RS256"})
    return f"{header}.{_b64(payload if payload is not None else {'exp': 1900000000})}.{signature}"


TOKEN = jwt({"aud": "12345", "sub": "77", "exp": 1900000000, "jti": "x"})


def assert_not_echoed(error, *values):
    for value in values:
        assert value not in str(error)


# ── AniList ─────────────────────────────────────────────────────────────

def test_anilist_authorize_address_has_exactly_the_documented_keys():
    url = auth.anilist_authorize_url("12345")
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == auth.ANILIST_AUTHORIZE_URL
    assert parse_qsl(parts.query) == [("client_id", "12345"), ("response_type", "token")]


@pytest.mark.parametrize("value", ["", "abc", "12 3", "secret-looking-value"])
def test_anilist_client_id_problems_never_echo(value):
    problem = auth.client_id_problem("anilist", value)
    assert problem is not None
    if value:
        assert value not in problem
        assert "client secret" in problem
    with pytest.raises(ValueError):
        auth.anilist_authorize_url(value)


@pytest.mark.parametrize("text", [
    TOKEN,
    f"Bearer {TOKEN}",
    f"  {TOKEN[:40]}\n{TOKEN[40:]}  ",
    f"https://anilist.co/api/v2/oauth/pin#access_token={TOKEN}&token_type=Bearer&expires_in=31536000",
    f"#access_token={TOKEN}&token_type=bearer",
    f"access_token={TOKEN}",
    # A page error while the address still holds the token (A5).
    f"https://anilist.co/api/v2/oauth/pin?error=unsupported_grant_type#access_token={TOKEN}",
])
def test_anilist_token_is_found_in_every_accepted_form(text):
    assert auth.extract_anilist_token(text) == TOKEN


@pytest.mark.parametrize("text, message", [
    ("not a token", "Not a token or a redirect address."),
    ("aaa.bbb", "Not a token or a redirect address."),
    (f"#access_token={TOKEN}&access_token={TOKEN}", "Not a token"),
    (f"#access_token={TOKEN}&token_type=mac", "Not a token"),
    (f"#access_token={TOKEN}&token_type=Bearer&token_type=Bearer", "Not a token"),
    ("https://anilist.co/api/v2/oauth/pin?error=access_denied", "AniList reported: access_denied"),
    ("#error=Bad%20Thing&error_description=x", "AniList reported an error."),
    ("https://example.invalid/cb?code=sentinelauthcode9", "authorization code"),
    ("https://example.invalid/cb?state=zzzzzz", "Not a token"),
    ("x" * (auth.MAX_INPUT + 1), "too long"),
    ("é" * (auth.MAX_INPUT // 2 + 1), "too long"),
])
def test_anilist_input_refusals_are_fixed_text(text, message):
    with pytest.raises(SignInError) as caught:
        auth.extract_anilist_token(text)
    assert message in str(caught.value)
    assert_not_echoed(caught.value, "sentinelauthcode9", TOKEN, "zzzzzz")
    if len(text) < 200:
        assert text.strip() not in str(caught.value)


def test_anilist_pasted_input_and_token_are_registered_as_secrets():
    address = f"https://anilist.co/api/v2/oauth/pin#access_token={TOKEN}&token_type=Bearer"
    auth.extract_anilist_token(address)
    assert TOKEN not in redact(f"log {TOKEN} and {address}")


def test_token_claims_are_for_display_only():
    assert auth.anilist_token_expiry(TOKEN) == 1900000000
    assert auth.token_subject(TOKEN) == "77"
    assert auth.token_claim_names(TOKEN) == ("aud", "exp", "jti", "sub")
    no_exp = jwt({"sub": 1})
    assert auth.anilist_token_expiry(no_exp) is None
    for odd in (jwt({"exp": "soon"}), jwt({"exp": True}), jwt([1]), "a.%%%.c",
                jwt({"exp": float("1e300")})):
        assert auth.anilist_token_expiry(odd) is None


def test_registration_steps_name_the_values_to_enter():
    anilist = " ".join(auth.registration_steps("anilist"))
    assert auth.ANILIST_PIN_URL in anilist and auth.ANILIST_DEVELOPER_URL in anilist
    mal = " ".join(auth.registration_steps("mal", "http://localhost:38917/oauth/callback"))
    assert "other" in mal and "http://localhost:38917/oauth/callback" in mal
    assert "secret" in mal


# ── MyAnimeList request and redirect ────────────────────────────────────

REDIRECT = "http://localhost:38917/oauth/callback"


@pytest.fixture
def sign_in():
    return auth.begin_mal(MAL_CLIENT, REDIRECT)


def test_mal_authorize_address_keys_and_pkce(sign_in):
    parts = urlsplit(sign_in.url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == auth.MAL_AUTHORIZE_URL
    query = parse_qsl(parts.query)
    assert [k for k, _ in query] == ["response_type", "client_id", "state",
                                     "redirect_uri", "code_challenge",
                                     "code_challenge_method"]
    values = dict(query)
    assert values["response_type"] == "code"
    assert values["client_id"] == MAL_CLIENT
    assert values["redirect_uri"] == REDIRECT
    assert values["code_challenge_method"] == "plain"
    assert values["code_challenge"] == sign_in.verifier
    assert values["state"] == sign_in.state
    assert len(sign_in.verifier) == 86
    assert re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", sign_in.verifier)
    assert sign_in.state != sign_in.verifier
    assert "client_secret" not in parts.query
    assert sign_in.verifier not in repr(sign_in) and sign_in.state not in repr(sign_in)


def test_every_sign_in_gets_new_random_values(sign_in):
    other = auth.begin_mal(MAL_CLIENT, REDIRECT)
    assert other.state != sign_in.state and other.verifier != sign_in.verifier


@pytest.mark.parametrize("client_id, redirect", [
    ("", REDIRECT), ("bad id!", REDIRECT), (MAL_CLIENT, ""),
    (MAL_CLIENT, "https://example.com/cb"), (MAL_CLIENT, "http://localhost/cb"),
])
def test_mal_sign_in_needs_a_client_and_a_loopback_redirect(client_id, redirect):
    with pytest.raises(ValueError):
        auth.begin_mal(client_id, redirect)


def _address(sign_in, query, base=REDIRECT):
    return f"{base}?{query}"


def test_good_redirect_gives_the_code(sign_in):
    text = f"  {_address(sign_in, f'code={CODE}&state={sign_in.state}')}\n"
    assert auth.parse_mal_redirect(text, sign_in) == CODE
    assert CODE not in redact(f"code {CODE}")


@pytest.mark.parametrize("make", [
    lambda s: _address(s, f"code={CODE}&state=wrong{s.state}"),
    lambda s: _address(s, f"code={CODE}"),
    lambda s: _address(s, f"code={CODE}&state={s.state}&state={s.state}"),
    lambda s: _address(s, f"code={CODE}&state={s.state}", "http://localhost:38917/other"),
    lambda s: _address(s, f"code={CODE}&state={s.state}", "http://evil.example:38917/oauth/callback"),
    lambda s: _address(s, f"code={CODE}&state={s.state}", "http://localhost:38918/oauth/callback"),
    lambda s: _address(s, f"code={CODE}&state={s.state}", "https://localhost:38917/oauth/callback"),
    lambda s: _address(s, f"code={CODE}&state={s.state}", "http://user@localhost:38917/oauth/callback"),
    # A wrong state is refused as such, even with an error from the provider.
    lambda s: _address(s, "error=access_denied&state=wrong"),
    lambda s: _address(s, f"code={CODE}&state={s.state}") + "x" * auth.MAX_INPUT,
    lambda s: 12,
])
def test_redirect_refusals(sign_in, make):
    text = make(sign_in)
    with pytest.raises(CallbackRefused) as caught:
        auth.parse_mal_redirect(text, sign_in)
    assert_not_echoed(caught.value, CODE, sign_in.state, "evil.example")


@pytest.mark.parametrize("query, error, message", [
    ("error=access_denied&state={state}", SignInCancelled, "declined"),
    ("error=server_error&state={state}", SignInError, "MyAnimeList reported: server_error"),
    ("error=Weird%20Text&state={state}", SignInError, "MyAnimeList reported an error."),
    ("state={state}", SignInError, "no usable sign-in code"),
    ("code=a&code=b&state={state}", SignInError, "no usable sign-in code"),
    ("code=has%20space&state={state}", SignInError, "no usable sign-in code"),
    ("code=&state={state}", SignInError, "no usable sign-in code"),
])
def test_provider_answers_after_a_good_state(sign_in, query, error, message):
    with pytest.raises(error) as caught:
        auth.parse_mal_redirect(_address(sign_in, query.format(state=sign_in.state)), sign_in)
    assert not isinstance(caught.value, CallbackRefused)
    assert message in str(caught.value)
    assert sign_in.state not in str(caught.value)


def test_redirect_on_the_ipv4_literal_is_refused_for_a_localhost_registration(sign_in):
    # The browser keeps the registered host; another one is another address.
    text = _address(sign_in, f"code={CODE}&state={sign_in.state}",
                    "http://127.0.0.1:38917/oauth/callback")
    with pytest.raises(CallbackRefused):
        auth.parse_mal_redirect(text, sign_in)


# ── Loopback listener ───────────────────────────────────────────────────

def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def port_is_free(port):
    """Nothing listens on the port: a new listener can bind it the way
    LoopbackListener does (answered connections may still be in
    TIME_WAIT), and a connection is refused."""
    with socket.socket() as probe:
        if os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return True
    return False


@pytest.fixture
def listening():
    port = free_port()
    sign_in = auth.begin_mal(MAL_CLIENT, f"http://localhost:{port}/oauth/callback")
    return sign_in, port


def request(port, raw, wait_answer=True):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
        conn.sendall(raw)
        if not wait_answer:
            return b""
        chunks = []
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)


def get(path):
    return f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode()


def run_clients(*steps, delay=0.05):
    answers = []

    def go():
        time.sleep(delay)
        for step in steps:
            answers.append(step())

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    return thread, answers


def test_refused_requests_do_not_end_the_wait(listening):
    sign_in, port = listening
    good = f"/oauth/callback?code={CODE}&state={sign_in.state}"
    with LoopbackListener(sign_in) as listener:
        assert {host for host, _ in listener.addresses} <= {"127.0.0.1", "::1"}
        assert "127.0.0.1" in {host for host, _ in listener.addresses}
        assert {p for _, p in listener.addresses} == {port}
        thread, answers = run_clients(
            lambda: request(port, get("/elsewhere")),
            lambda: request(port, f"POST {good} HTTP/1.1\r\nHost: x\r\n\r\n".encode()),
            lambda: request(port, get(f"/oauth/callback?code={CODE}&state=wrong")),
            lambda: request(port, b"garbage\r\n\r\n"),
            lambda: request(port, get(good)),
        )
        assert listener.wait(timeout=10) == CODE
        thread.join(5)
    assert [a.split(b"\r\n", 1)[0] for a in answers] == [
        b"HTTP/1.1 400 Bad Request", b"HTTP/1.1 405 Method Not Allowed",
        b"HTTP/1.1 400 Bad Request", b"HTTP/1.1 400 Bad Request", b"HTTP/1.1 200 OK"]
    for answer in answers:
        assert CODE.encode() not in answer and sign_in.state.encode() not in answer
        assert b"Referrer-Policy: no-referrer" in answer
    assert port_is_free(port)


def test_the_51st_refused_request_ends_the_wait(listening):
    sign_in, port = listening
    with LoopbackListener(sign_in) as listener:
        thread, _ = run_clients(*[lambda: request(port, get("/nope"))] * (auth.MAX_REFUSED + 1))
        with pytest.raises(SignInError, match="Too many"):
            listener.wait(timeout=30)
        thread.join(5)
    assert port_is_free(port)


def test_a_slow_or_oversized_request_is_refused_and_waiting_goes_on(listening):
    sign_in, port = listening
    good = get(f"/oauth/callback?code={CODE}&state={sign_in.state}")

    def slow():
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(b"GET /oauth/callback")
            time.sleep(0.5)
        return b""

    with LoopbackListener(sign_in, read_timeout=0.2) as listener:
        thread, _ = run_clients(
            slow,
            lambda: request(port, b"GET /" + b"a" * (auth.MAX_REQUEST_HEAD + 10),
                            wait_answer=False),
            lambda: request(port, good),
        )
        assert listener.wait(timeout=10) == CODE
        thread.join(5)


def test_a_declined_sign_in_ends_the_wait(listening):
    sign_in, port = listening
    with LoopbackListener(sign_in) as listener:
        thread, answers = run_clients(lambda: request(
            port, get(f"/oauth/callback?error=access_denied&state={sign_in.state}")))
        with pytest.raises(SignInCancelled):
            listener.wait(timeout=10)
        thread.join(5)
    assert answers[0].startswith(b"HTTP/1.1 200 OK")
    assert port_is_free(port)


def test_timeout_closes_the_port(listening):
    sign_in, port = listening
    with LoopbackListener(sign_in) as listener:
        with pytest.raises(SignInTimedOut):
            listener.wait(timeout=0.3)
    assert port_is_free(port)


def test_cancel_event_stops_the_wait(listening):
    sign_in, port = listening
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    with LoopbackListener(sign_in) as listener:
        with pytest.raises(SignInCancelled):
            listener.wait(timeout=10, cancel=cancel)
    assert port_is_free(port)


def test_ctrl_c_while_waiting_closes_the_port(listening):
    sign_in, port = listening
    calls = []

    def clock():
        calls.append(1)
        if len(calls) > 3:
            raise KeyboardInterrupt
        return time.monotonic()

    with pytest.raises(KeyboardInterrupt):
        with LoopbackListener(sign_in, clock=clock) as listener:
            listener.wait(timeout=10)
    assert port_is_free(port)


def test_port_in_use_is_reported_and_nothing_stays_open(listening):
    sign_in, port = listening
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", port))
        holder.listen(1)
        listener = LoopbackListener(sign_in)
        with pytest.raises(ListenerUnavailable) as caught:
            listener.__enter__()
        assert caught.value.in_use and caught.value.port == port
        assert listener.addresses == ()
