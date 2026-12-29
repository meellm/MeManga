"""`memanga tracker status | connect | disconnect` through the real CLI.

Requests are faked at the requests boundary (any unexpected request
fails the test), tokens go to an in-memory keyring, and the browser is
never opened. The hidden prompt is tested on a real pseudo-terminal.
Every token, code and account value is a sentinel.
"""

from __future__ import annotations

import base64
import io
import json
import os
import select
import socket
import sys
import threading
import time
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga import cli_trackers
from memanga.process_lock import LOCK_FILENAME
from memanga.trackers import auth, http, tokens

posix_only = pytest.mark.skipif(os.name == "nt", reason="needs a POSIX terminal")


def _b64(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def jwt(sub, signature):
    return f"{_b64({'alg': 'RS256'})}.{_b64({'sub': str(sub), 'exp': 1_900_000_000})}.{signature}"


TOKEN_A = jwt(1, "sentinel-signature-aaaa")
TOKEN_B = jwt(2, "sentinel-signature-bbbb")
MAL_ACCESS = "mal-access-sentinel-5555"
MAL_REFRESH = "mal-refresh-sentinel-6666"
MAL_CLIENT = "0123456789abcdef0123456789abcdef"
CODE = "def502codesentinel0123456789"
STATE = "S" * 43
VERIFIER = "v" * 86
SECRETS = (TOKEN_A, TOKEN_B, MAL_ACCESS, MAL_REFRESH, CODE, STATE, VERIFIER)


# ── Fixtures ────────────────────────────────────────────────────────────

@pytest.fixture
def cfg_dir(isolated_home):
    return isolated_home / ".config" / "memanga"


@pytest.fixture
def run_cli(monkeypatch, cfg_dir):
    def _run(*argv):
        monkeypatch.setattr(sys, "argv", ["memanga", "--config-dir", str(cfg_dir), *argv])
        from memanga import cli
        try:
            cli.main()
        except SystemExit as exc:
            return exc.code or 0
        return 0
    return _run


class MemoryKeyring:
    def __init__(self):
        self.values = {}
        self.log = []

    def get_password(self, service, key):
        self.log.append(("get", key))
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.log.append(("set", key))
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self.log.append(("delete", key))
        if (service, key) not in self.values:
            raise RuntimeError("not there")
        del self.values[(service, key)]

    def writes(self):
        return [entry for entry in self.log if entry[0] != "get"]


@pytest.fixture(autouse=True)
def keyring(monkeypatch):
    store = MemoryKeyring()
    monkeypatch.setattr(tokens, "_system_keyring", lambda: store)
    return store


def reply(payload, status=200):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


class Net:
    """Replies for requests made by any session; records each call. A
    ``responder`` answers instead of the queued replies when set."""

    def __init__(self):
        self.replies = []
        self.calls = []
        self.responder = None

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if self.responder is not None:
            return self.responder(method, url, **kwargs)
        if not self.replies:
            raise AssertionError(f"unexpected request: {method} {urlsplit(url).netloc}")
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def net(monkeypatch):
    fake = Net()
    session = type("FakeSession", (), {"request": lambda self, *a, **k: fake.request(*a, **k)})
    monkeypatch.setattr(requests, "Session", session)
    monkeypatch.setattr(http, "_shared", {})
    monkeypatch.setattr(http, "MIN_INTERVAL", {})
    return fake


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    import webbrowser
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url, new=0: opened.append(url) or True)
    return opened


@pytest.fixture
def tty(monkeypatch):
    from memanga import cli
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)


def files(root):
    skip = {LOCK_FILENAME, "memanga.log"}
    return {p.name: p.read_bytes() for p in sorted(root.iterdir())
            if p.is_file() and p.name not in skip}


def viewer(user_id=1, name="reader"):
    return reply({"data": {"Viewer": {"id": user_id, "name": name}}})


def set_client(run_cli, provider="anilist", value="12345"):
    assert run_cli("config", "set", f"trackers.{provider}.client_id", value) == 0


def state_data(cfg_dir):
    return json.loads((cfg_dir / "state.json").read_text())


def assert_secret_free(*texts):
    for text in texts:
        for secret in SECRETS:
            assert secret not in text


def token_file(tmp_path, text, name="token.txt"):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def connect_anilist(run_cli, net, tmp_path, token=TOKEN_A, user_id=1, name="reader", *extra):
    net.replies.append(viewer(user_id, name))
    return run_cli("tracker", "connect", "anilist", "--token-file",
                   token_file(tmp_path, token, f"t{user_id}.txt"), *extra)


# ── Usage errors ────────────────────────────────────────────────────────

@pytest.mark.parametrize("argv, message", [
    (["tracker"], "choose an action"),
    (["tracker", "connect", "mal", "--token-file", "x"], "needs the browser step"),
    (["tracker", "connect", "mal", "--token-file", "-", "--paste"], "use --paste"),
    (["tracker", "connect", "anilist", "--paste"], "--paste is for MyAnimeList"),
    (["tracker", "connect", "kitsu"], "invalid choice"),
    (["tracker", "disconnect"], "PROVIDER"),
])
def test_wrong_combinations_exit_2_before_anything_happens(
        run_cli, cfg_dir, net, keyring, capsys, argv, message):
    before = files(cfg_dir)
    assert run_cli(*argv) == 2
    assert message in capsys.readouterr().err
    assert files(cfg_dir) == before and not (cfg_dir / LOCK_FILENAME).exists()
    assert net.calls == [] and keyring.log == []


@pytest.mark.parametrize("provider, expected", [
    ("anilist", [auth.ANILIST_PIN_URL, auth.ANILIST_DEVELOPER_URL,
                 "memanga config set trackers.anilist.client_id ID"]),
    ("mal", ["App Type: other", "http://localhost:38917/oauth/callback",
             "memanga config set trackers.mal.client_id ID"]),
])
def test_no_client_id_explains_registration_and_changes_nothing(
        run_cli, cfg_dir, net, keyring, no_browser, capsys, provider, expected):
    run_cli("tracker", "status")
    before = files(cfg_dir)
    capsys.readouterr()
    assert run_cli("tracker", "connect", provider) == 1
    captured = capsys.readouterr()
    for text in expected:
        assert text in captured.err
    assert captured.out == ""
    assert files(cfg_dir) == before
    assert net.calls == [] and keyring.log == [] and no_browser == []


# ── AniList connect ─────────────────────────────────────────────────────

def test_anilist_token_file_with_the_whole_address(run_cli, cfg_dir, net, keyring,
                                                   no_browser, tmp_path, capsys):
    set_client(run_cli)
    capsys.readouterr()
    address = (f"https://anilist.co/api/v2/oauth/pin#access_token={TOKEN_A}"
               "&token_type=Bearer&expires_in=31536000")
    net.replies.append(viewer(1, "reader"))
    assert run_cli("tracker", "connect", "anilist", "--token-file",
                   token_file(tmp_path, address + "\n")) == 0
    out, err = capsys.readouterr()
    assert "Connected to AniList as reader." in out
    assert "may appear in your public activity there" in out
    printed = next(line for line in out.splitlines() if line.startswith("https://"))
    assert parse_qsl(urlsplit(printed).query) == [("client_id", "12345"),
                                                  ("response_type", "token")]
    assert no_browser == []  # a token file needs no browser
    assert len(net.calls) == 1
    block = state_data(cfg_dir)["trackers"]["anilist"]
    assert block["account"] == {"id": 1, "name": "reader"}
    assert (block["auth_state"], block["token_store"]) == ("ok", "keyring")
    key = ("memanga", f"tracker:anilist:{block['connection_id']}:access")
    assert keyring.values[key] == TOKEN_A
    on_disk = "".join(p.read_text(errors="replace") for p in cfg_dir.iterdir() if p.is_file())
    assert_secret_free(on_disk, out, err)


def test_anilist_token_from_stdin(run_cli, cfg_dir, net, monkeypatch, capsys):
    set_client(run_cli)
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"Bearer {TOKEN_A}\n"))
    net.replies.append(viewer())
    assert run_cli("tracker", "connect", "anilist", "--token-file", "-") == 0
    assert "Connected to AniList as reader." in capsys.readouterr().out


def test_anilist_hidden_prompt(run_cli, cfg_dir, net, tty, no_browser, monkeypatch, capsys):
    set_client(run_cli)
    prompts = []
    monkeypatch.setattr(cli_trackers, "read_hidden",
                        lambda prompt, **kw: prompts.append(prompt) or TOKEN_A)
    net.replies.append(viewer())
    assert run_cli("tracker", "connect", "anilist") == 0
    out, err = capsys.readouterr()
    assert "paste the token it shows" in err and prompts == ["Token (hidden): "]
    assert "Connected to AniList as reader." in out
    assert_secret_free(out, err)


def test_anilist_hidden_prompt_end_of_input_cancels(run_cli, cfg_dir, net, keyring, tty,
                                                    monkeypatch, capsys):
    set_client(run_cli)
    before = files(cfg_dir)
    monkeypatch.setattr(cli_trackers, "read_hidden", lambda prompt, **kw: None)
    assert run_cli("tracker", "connect", "anilist", "--no-browser") == 1
    assert "Cancelled. Nothing was changed." in capsys.readouterr().err
    assert files(cfg_dir) == before and net.calls == [] and keyring.writes() == []


def test_anilist_without_a_terminal_needs_a_token_file(run_cli, cfg_dir, net, capsys):
    set_client(run_cli)
    assert run_cli("tracker", "connect", "anilist") == 1
    assert "--token-file" in capsys.readouterr().err
    assert net.calls == []


@pytest.mark.parametrize("content, message", [
    ("garbage", "Not a token or a redirect address."),
    ("x" * (auth.MAX_INPUT + 1), "too long"),
    ("https://anilist.co/api/v2/oauth/pin?code=authcodesentinel99", "authorization code"),
])
def test_anilist_bad_input_is_refused_without_a_request(
        run_cli, cfg_dir, net, keyring, tmp_path, capsys, content, message):
    set_client(run_cli)
    before = files(cfg_dir)
    assert run_cli("tracker", "connect", "anilist", "--token-file",
                   token_file(tmp_path, content)) == 1
    err = capsys.readouterr().err
    assert message in err and "authcodesentinel99" not in err
    assert files(cfg_dir) == before and net.calls == [] and keyring.writes() == []


def test_rejected_anilist_token_stores_nothing(run_cli, cfg_dir, net, keyring, tmp_path, capsys):
    set_client(run_cli)
    before = files(cfg_dir)
    net.replies.append(reply({"data": None,
                              "errors": [{"message": "Invalid token", "status": 400}]}, 400))
    assert run_cli("tracker", "connect", "anilist", "--token-file",
                   token_file(tmp_path, TOKEN_A)) == 1
    err = capsys.readouterr().err
    assert "rejected" in err and "Nothing was changed." in err
    assert_secret_free(err)
    assert files(cfg_dir) == before and keyring.writes() == []


def test_reconnecting_the_same_account_keeps_the_connection(run_cli, cfg_dir, net, tmp_path,
                                                            capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    first = state_data(cfg_dir)["trackers"]["anilist"]
    capsys.readouterr()
    assert connect_anilist(run_cli, net, tmp_path, TOKEN_B, 1, "renamed") == 0
    assert "Reconnected to AniList as renamed." in capsys.readouterr().out
    second = state_data(cfg_dir)["trackers"]["anilist"]
    assert second["connection_id"] == first["connection_id"]
    assert second["connected_at"] == first["connected_at"]


def test_switching_account_without_a_terminal_needs_yes(run_cli, cfg_dir, net, keyring,
                                                        tmp_path, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    before = files(cfg_dir)
    keyring.log.clear()
    capsys.readouterr()
    assert connect_anilist(run_cli, net, tmp_path, TOKEN_B, 2, "other") == 1
    assert "--yes" in capsys.readouterr().err
    assert files(cfg_dir) == before and keyring.writes() == []


def test_switch_declined_at_the_question_changes_nothing(run_cli, cfg_dir, net, keyring, tty,
                                                         tmp_path, monkeypatch, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    before = files(cfg_dir)
    keyring.log.clear()
    questions = []
    monkeypatch.setattr(cli_trackers, "_confirm", lambda q: questions.append(q) or False)
    assert connect_anilist(run_cli, net, tmp_path, TOKEN_B, 2, "other") == 0
    assert questions == ["AniList is connected as reader. Switch to other? Saved sync "
                         "details for 0 series will be rebuilt."]
    assert "Nothing was changed." in capsys.readouterr().out
    assert files(cfg_dir) == before and keyring.writes() == []


def test_switch_with_yes_replaces_the_old_connection(run_cli, cfg_dir, net, keyring, tmp_path):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    old = state_data(cfg_dir)["trackers"]["anilist"]["connection_id"]
    assert connect_anilist(run_cli, net, tmp_path, TOKEN_B, 2, "other", "--yes") == 0
    block = state_data(cfg_dir)["trackers"]["anilist"]
    assert block["account"]["id"] == 2 and block["connection_id"] != old
    assert all(old not in key for _service, key in keyring.values)


# ── status ──────────────────────────────────────────────────────────────

def test_status_when_nothing_is_connected(run_cli, capsys):
    assert run_cli("tracker", "status") == 0
    out = capsys.readouterr().out
    assert "AniList: Not connected. Run `memanga tracker connect anilist`." in out
    assert "MyAnimeList: Not connected." in out


def test_status_json_reads_only_and_holds_no_secret(run_cli, cfg_dir, net, keyring, tmp_path,
                                                    lock_holder, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    path = cfg_dir / "state.json"
    before = (path.read_bytes(), path.stat().st_mtime_ns, files(cfg_dir))
    keyring.log.clear()
    net.calls.clear()
    capsys.readouterr()
    lock_holder.hold(cfg_dir)  # status needs no lock
    assert run_cli("tracker", "status", "--json") == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    anilist, mal = payload["trackers"]
    assert payload["schema_version"] == 1
    assert {k: anilist[k] for k in ("provider", "connected", "account", "auth_state",
                                    "reason", "token_store", "client_id", "bound")} == {
        "provider": "anilist", "connected": True, "account": "reader", "auth_state": "ok",
        "reason": None, "token_store": "keyring", "client_id": "set", "bound": 0}
    assert anilist["expires_at"].startswith("2030-03-17")
    assert mal["connected"] is False and "access_expires_at" in mal
    assert_secret_free(out)
    assert (path.read_bytes(), path.stat().st_mtime_ns, files(cfg_dir)) == before
    assert net.calls == [] and {op for op, _ in keyring.log} <= {"get"}


def test_status_reports_a_missing_sign_in_without_repairing_it(run_cli, cfg_dir, net, keyring,
                                                               tmp_path, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    keyring.values.clear()
    before = files(cfg_dir)
    capsys.readouterr()
    assert run_cli("tracker", "status", "--json") == 0
    anilist = json.loads(capsys.readouterr().out)["trackers"][0]
    assert (anilist["auth_state"], anilist["reason"], anilist["token_store"]) == (
        "reauth_required", "sign-in not found", None)
    assert files(cfg_dir) == before
    assert run_cli("tracker", "status") == 0
    assert "tracker connect anilist" in capsys.readouterr().out


def test_status_with_a_locked_keyring_does_not_ask_for_a_new_sign_in(
        run_cli, cfg_dir, net, keyring, tmp_path, monkeypatch, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0

    def locked(service, key):
        raise RuntimeError("locked")
    monkeypatch.setattr(keyring, "get_password", locked)
    capsys.readouterr()
    assert run_cli("tracker", "status") == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "Make sure that the system keyring is unlocked and that tracker_tokens.json" in out
    assert "tracker connect anilist" not in out


def test_connect_needs_the_lock_status_does_not(run_cli, cfg_dir, lock_holder, capsys):
    lock_holder.hold(cfg_dir)
    assert run_cli("tracker", "connect", "anilist") == 1
    assert "another MeManga process" in capsys.readouterr().err
    assert run_cli("tracker", "status") == 0


# ── disconnect ──────────────────────────────────────────────────────────

def _link(cfg_dir, run_cli):
    from memanga.config import Config
    config = Config(cfg_dir)
    config.set("manga", [{"title": "A", "trackers": {"anilist": {"id": 9}}}])
    config.save()


def test_disconnect_without_a_terminal_needs_yes(run_cli, cfg_dir, net, keyring, tmp_path,
                                                 capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    before = files(cfg_dir)
    keyring.log.clear()
    assert run_cli("tracker", "disconnect", "anilist") == 1
    assert "--yes" in capsys.readouterr().err
    assert files(cfg_dir) == before and keyring.writes() == []


def test_disconnect_removes_the_sign_in_and_keeps_links(run_cli, cfg_dir, net, keyring,
                                                        tmp_path, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    _link(cfg_dir, run_cli)
    capsys.readouterr()
    net.calls.clear()
    assert run_cli("tracker", "disconnect", "anilist", "--yes") == 0
    out = capsys.readouterr().out
    assert ("Disconnected from AniList. Removed sync details for 0 series. "
            "1 link kept.") in out
    assert "To revoke access, remove MeManga in your AniList account settings." in out
    assert keyring.values == {} and net.calls == []
    assert "trackers" not in state_data(cfg_dir)
    from memanga.config import Config
    assert Config(cfg_dir).get("manga")[0]["trackers"] == {"anilist": {"id": 9}}


def test_disconnect_says_when_the_sign_in_may_be_left(run_cli, cfg_dir, net, keyring,
                                                      tmp_path, capsys, monkeypatch):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    cid = state_data(cfg_dir)["trackers"]["anilist"]["connection_id"]
    capsys.readouterr()

    def closed(service, key):
        raise RuntimeError("backend detail")
    monkeypatch.setattr(keyring, "get_password", closed)
    monkeypatch.setattr(keyring, "delete_password", closed)
    assert run_cli("tracker", "disconnect", "anilist", "--yes") == 0
    got = capsys.readouterr()
    said = " ".join((got.out + got.err).split())
    assert "Disconnected from AniList." in said
    assert "The old AniList sign-in may still be in the system keyring" in said
    assert f"tracker:anilist:{cid[:8]}." in said
    assert cid not in said and "backend detail" not in said
    assert "To revoke access" in got.out


def test_disconnect_forget_links(run_cli, cfg_dir, net, tmp_path, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    _link(cfg_dir, run_cli)
    assert run_cli("tracker", "disconnect", "anilist", "--forget-links", "--yes") == 0
    assert "1 link removed." in capsys.readouterr().out
    from memanga.config import Config
    assert "trackers" not in Config(cfg_dir).get("manga")[0]


def test_disconnect_when_not_connected(run_cli, cfg_dir, keyring, capsys):
    run_cli("tracker", "status")
    before = files(cfg_dir)
    assert run_cli("tracker", "disconnect", "mal") == 0
    assert "MyAnimeList is not connected." in capsys.readouterr().out
    assert files(cfg_dir) == before and keyring.log == []


def test_disconnect_declined(run_cli, cfg_dir, net, keyring, tty, tmp_path, monkeypatch,
                             capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    before = files(cfg_dir)
    keyring.log.clear()
    monkeypatch.setattr(cli_trackers, "_confirm", lambda q: False)
    assert run_cli("tracker", "disconnect", "anilist") == 0
    assert "Nothing was changed." in capsys.readouterr().out
    assert files(cfg_dir) == before and keyring.writes() == []


def test_disconnect_input_ends_at_the_question(run_cli, cfg_dir, net, keyring, tty,
                                               tmp_path, monkeypatch, capsys):
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path) == 0
    before = files(cfg_dir)
    keyring.log.clear()
    capsys.readouterr()

    def end_of_input(*a, **k):
        raise EOFError
    monkeypatch.setattr(cli_trackers.Confirm, "ask", end_of_input)
    assert run_cli("tracker", "disconnect", "anilist") == 1
    captured = capsys.readouterr()
    assert captured.err.endswith("error: input closed; stopped.\n")
    assert "Traceback" not in captured.out + captured.err
    assert files(cfg_dir) == before and keyring.writes() == []


# ── MyAnimeList connect ─────────────────────────────────────────────────

@pytest.fixture
def fixed_secrets(monkeypatch):
    values = {32: STATE, 64: VERIFIER}
    monkeypatch.setattr(auth.secrets, "token_urlsafe", lambda n: values[n])


def mal_replies(net):
    net.replies += [
        reply({"token_type": "Bearer", "expires_in": 2592000,
               "access_token": MAL_ACCESS, "refresh_token": MAL_REFRESH}),
        reply({"id": 7, "name": "reader", "birthday": "x"}),
    ]


def test_mal_paste_from_stdin(run_cli, cfg_dir, net, keyring, fixed_secrets, monkeypatch,
                              capsys):
    set_client(run_cli, "mal", MAL_CLIENT)
    capsys.readouterr()
    monkeypatch.setattr(sys, "stdin", io.StringIO(
        f"http://localhost:38917/oauth/callback?code={CODE}&state={STATE}\n"))
    mal_replies(net)
    started = time.time()
    assert run_cli("tracker", "connect", "mal", "--paste", "--no-browser") == 0
    out, err = capsys.readouterr()
    assert "Connected to MyAnimeList as reader." in out
    printed = next(line for line in out.splitlines() if line.startswith("https://"))
    query = dict(parse_qsl(urlsplit(printed).query))
    assert query["code_challenge_method"] == "plain" and query["code_challenge"] == VERIFIER
    exchange = net.calls[0]
    assert exchange["method"] == "POST" and exchange["url"].endswith("/v1/oauth2/token")
    assert exchange["data"] == {
        "client_id": MAL_CLIENT, "grant_type": "authorization_code", "code": CODE,
        "code_verifier": VERIFIER, "redirect_uri": "http://localhost:38917/oauth/callback"}
    assert exchange["headers"].get("Authorization") is None
    block = state_data(cfg_dir)["trackers"]["mal"]
    assert block["account"] == {"id": 7, "name": "reader"}
    assert started + 2592000 - 5 <= block["expires_at"] <= time.time() + 2592000
    cid = block["connection_id"]
    assert keyring.values[("memanga", f"tracker:mal:{cid}:refresh")] == MAL_REFRESH
    on_disk = "".join(p.read_text(errors="replace") for p in cfg_dir.iterdir() if p.is_file())
    assert_secret_free(on_disk, err)


def test_mal_paste_with_a_wrong_state_sends_nothing(run_cli, cfg_dir, net, keyring,
                                                    fixed_secrets, monkeypatch, capsys):
    set_client(run_cli, "mal", MAL_CLIENT)
    before = files(cfg_dir)
    monkeypatch.setattr(sys, "stdin", io.StringIO(
        f"http://localhost:38917/oauth/callback?code={CODE}&state=wrong\n"))
    assert run_cli("tracker", "connect", "mal", "--paste", "--no-browser") == 1
    err = capsys.readouterr().err
    assert "not from the MyAnimeList sign-in MeManga started" in err
    assert CODE not in err
    assert files(cfg_dir) == before and net.calls == [] and keyring.writes() == []


def test_mal_refused_code_exchange_stores_nothing(run_cli, cfg_dir, net, keyring,
                                                  fixed_secrets, monkeypatch, capsys):
    set_client(run_cli, "mal", MAL_CLIENT)
    before = files(cfg_dir)
    monkeypatch.setattr(sys, "stdin", io.StringIO(
        f"http://localhost:38917/oauth/callback?code={CODE}&state={STATE}\n"))
    net.replies.append(reply({"error": "invalid_grant", "message": "x"}, 400))
    assert run_cli("tracker", "connect", "mal", "--paste", "--no-browser") == 1
    err = capsys.readouterr().err
    assert "MyAnimeList did not accept the sign-in. Start again." in err
    assert len(net.calls) == 1
    assert files(cfg_dir) == before and keyring.writes() == []


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _port_is_free(port):
    with socket.socket() as probe:
        if os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


@pytest.fixture
def mal_port(run_cli):
    set_client(run_cli, "mal", MAL_CLIENT)
    port = _free_port()
    assert run_cli("config", "set", "trackers.mal.redirect_uri",
                   f"http://localhost:{port}/oauth/callback") == 0
    return port


def test_mal_browser_comes_back_to_the_listener(run_cli, cfg_dir, net, no_browser, mal_port,
                                                monkeypatch, capsys):
    real_show = cli_trackers._show_address

    def show_then_return(url, *, open_browser):
        real_show(url, open_browser=open_browser)
        state = parse_qs(urlsplit(url).query)["state"][0]

        def browser():
            time.sleep(0.1)
            with socket.create_connection(("127.0.0.1", mal_port), timeout=5) as conn:
                conn.sendall(f"GET /oauth/callback?code={CODE}&state={state} HTTP/1.1\r\n"
                             "Host: localhost\r\n\r\n".encode())
                conn.recv(65536)
        threading.Thread(target=browser, daemon=True).start()

    monkeypatch.setattr(cli_trackers, "_show_address", show_then_return)
    mal_replies(net)
    assert run_cli("tracker", "connect", "mal", "--no-browser") == 0
    assert "Connected to MyAnimeList as reader." in capsys.readouterr().out
    assert no_browser == []
    assert _port_is_free(mal_port)


def test_mal_port_in_use(run_cli, cfg_dir, net, keyring, mal_port, capsys):
    before = files(cfg_dir)
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", mal_port))
        holder.listen(1)
        assert run_cli("tracker", "connect", "mal") == 1
    err = capsys.readouterr().err
    assert f"Port {mal_port} is in use. Close the program using it, or run again with --paste." in err
    assert files(cfg_dir) == before and net.calls == [] and keyring.writes() == []


def test_ctrl_c_while_waiting_exits_130_and_frees_the_port(run_cli, cfg_dir, net, keyring,
                                                           mal_port, monkeypatch, capsys):
    before = files(cfg_dir)

    def interrupted(self, timeout=None, cancel=None):
        raise KeyboardInterrupt
    monkeypatch.setattr(auth.LoopbackListener, "wait", interrupted)
    assert run_cli("tracker", "connect", "mal", "--no-browser") == 130
    assert _port_is_free(mal_port)
    assert files(cfg_dir) == before and net.calls == [] and keyring.writes() == []


# ── Hidden prompt on a real terminal ────────────────────────────────────

@pytest.fixture
def pty_pair():
    import pty
    master, slave = pty.openpty()
    yield master, slave
    for fd in (master, slave):
        try:
            os.close(fd)
        except OSError:
            pass


def _type_when_raw(master, slave, data):
    """Write ``data`` once the reader has left canonical mode, so the
    terminal's own line limit cannot apply."""
    import termios

    def go():
        deadline = time.monotonic() + 5
        while termios.tcgetattr(slave)[3] & termios.ICANON and time.monotonic() < deadline:
            time.sleep(0.01)
        view = memoryview(data)
        while view:
            written = os.write(master, view)
            view = view[written:]
    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    return thread


def _echoed(master):
    ready, _, _ = select.select([master], [], [], 0.1)
    return os.read(master, 65536) if ready else b""


def _settings(attrs):
    """Terminal settings without PENDIN. macOS sets that state bit itself
    when canonical mode comes back, to retype input still waiting, so it
    is not a setting the reader changed."""
    import termios
    attrs = list(attrs)
    attrs[3] &= ~getattr(termios, "PENDIN", 0)
    return attrs


@posix_only
@pytest.mark.parametrize("length", [1084, 2000, 5000])
def test_long_pastes_arrive_whole_and_unechoed(pty_pair, length):
    import termios
    master, slave = pty_pair
    before = termios.tcgetattr(slave)
    text = ("abcdefghij" * (length // 10 + 1))[:length]
    out = io.StringIO()
    thread = _type_when_raw(master, slave, text.encode() + b"\r")
    assert cli_trackers.read_hidden("Token: ", fd=slave, out=out) == text
    thread.join(5)
    assert _settings(termios.tcgetattr(slave)) == _settings(before)
    assert out.getvalue() == "Token: \n"
    assert _echoed(master) == b""


@posix_only
def test_backspace_and_enter(pty_pair):
    master, slave = pty_pair
    thread = _type_when_raw(master, slave, b"abc\x7fd\x08e\n")
    assert cli_trackers.read_hidden("", fd=slave, out=io.StringIO()) == "abe"
    thread.join(5)


@posix_only
def test_end_of_input_on_an_empty_line_cancels(pty_pair):
    import termios
    master, slave = pty_pair
    before = termios.tcgetattr(slave)
    thread = _type_when_raw(master, slave, b"\x04")
    assert cli_trackers.read_hidden("", fd=slave, out=io.StringIO()) is None
    thread.join(5)
    assert _settings(termios.tcgetattr(slave)) == _settings(before)


@posix_only
def test_ctrl_c_restores_the_terminal(pty_pair):
    import signal
    import termios
    master, slave = pty_pair
    before = termios.tcgetattr(slave)
    main = threading.main_thread().ident

    def press_ctrl_c():
        deadline = time.monotonic() + 5
        while termios.tcgetattr(slave)[3] & termios.ICANON and time.monotonic() < deadline:
            time.sleep(0.01)
        os.write(master, b"partial")
        time.sleep(0.05)
        signal.pthread_kill(main, signal.SIGINT)
    thread = threading.Thread(target=press_ctrl_c, daemon=True)
    thread.start()
    with pytest.raises(KeyboardInterrupt):
        cli_trackers.read_hidden("", fd=slave, out=io.StringIO())
    thread.join(5)
    assert _settings(termios.tcgetattr(slave)) == _settings(before)


@posix_only
def test_input_over_the_limit_is_cut_and_refused(pty_pair):
    import termios
    master, slave = pty_pair
    before = termios.tcgetattr(slave)
    out = io.StringIO()
    thread = _type_when_raw(master, slave, b"x" * (auth.MAX_INPUT + 500) + b"\r")
    text = cli_trackers.read_hidden("Token: ", fd=slave, out=out)
    thread.join(5)
    assert len(text) == auth.MAX_INPUT + 1
    with pytest.raises(auth.SignInError, match="too long") as caught:
        auth.extract_anilist_token(text)
    assert "xxxxxx" not in str(caught.value)
    assert out.getvalue() == "Token: \n"
    assert _settings(termios.tcgetattr(slave)) == _settings(before)


def test_without_a_terminal_getpass_is_used(monkeypatch):
    calls = []
    monkeypatch.setattr(cli_trackers.getpass, "getpass",
                        lambda prompt, stream=None: calls.append(prompt) or "typed")
    read, write = os.pipe()
    try:
        assert cli_trackers.read_hidden("Token: ", fd=read, out=io.StringIO()) == "typed"
    finally:
        os.close(read)
        os.close(write)
    assert calls == ["Token: "]


# ── Import, link and unlink ─────────────────────────────────────────────

IMPORT_NAME = "sentinel-account-name"
SOURCE_URL = "https://mangadex.org/title/abc/example"


def chunk(*entries, user_id=1):
    return reply({"data": {"MediaListCollection": {
        "hasNextChunk": False, "user": {"id": user_id},
        "lists": [{"entries": [
            {"id": media_id + 9000, "userId": user_id, "mediaId": media_id,
             "status": status, "progress": progress, "updatedAt": 1_700_000_100,
             "media": {"id": media_id, "type": "MANGA", "format": "MANGA",
                       "chapters": None, "idMal": None, "isAdult": False,
                       "synonyms": [], "title": {"userPreferred": title},
                       "coverImage": {"large": None}}}
            for media_id, status, progress, title in entries]}]}}})


READING_ROW = (30002, "CURRENT", 40, "Read Along")
PLANNED_ROW = (30003, "PLANNING", 0, "Later On")


@pytest.fixture
def imported(run_cli, net, tmp_path):
    """AniList connected; each call queues one fetch of the list."""
    set_client(run_cli)
    assert connect_anilist(run_cli, net, tmp_path, TOKEN_A, 1, IMPORT_NAME) == 0

    def queue(*entries):
        net.replies.extend([viewer(1, IMPORT_NAME), chunk(*entries)])
    return queue


def series(cfg_dir, title):
    from memanga.config import Config
    return next(m for m in Config(config_dir=cfg_dir).get("manga") if m["title"] == title)


def no_writes(net):
    for call in net.calls:
        assert call["method"] in ("POST", "GET")
        body = call.get("json") or {}
        assert "mutation" not in json.dumps(body)


@pytest.mark.parametrize("argv, message", [
    (["tracker", "import", "--apply", "p.json", "--provider", "anilist"], "--apply cannot"),
    (["tracker", "import", "--apply", "p.json", "--status", "reading"], "--apply cannot"),
    (["tracker", "import", "--apply", "p.json", "--prefer", "mal"], "--apply cannot"),
    (["tracker", "import", "--apply", "p.json", "--plan-out", "q.json"], "--apply cannot"),
    (["tracker", "import", "--json"], "--json needs --dry-run"),
    (["tracker", "import", "--plan-out", "q.json", "--dry-run"], "--plan-out"),
    (["tracker", "import", "--plan-out", "q.json", "--yes"], "--plan-out"),
    (["tracker", "import", "--dry-run", "--yes"], "--dry-run cannot"),
    (["tracker", "import", "--status", "reading,dropped"], "expected one or more"),
    (["tracker", "link", "Solo", "anilist"], "ID_OR_URL"),
    (["tracker", "unlink", "Solo", "kitsu"], "invalid choice"),
])
def test_import_wrong_combinations_exit_2(run_cli, cfg_dir, net, keyring, capsys,
                                          argv, message):
    before = files(cfg_dir)
    assert run_cli(*argv) == 2
    assert message in capsys.readouterr().err
    assert files(cfg_dir) == before and net.calls == []


def test_import_without_a_connection_says_connect_first(run_cli, cfg_dir, net, capsys):
    assert run_cli("tracker", "import", "--dry-run") == 1
    assert "No tracker is connected" in capsys.readouterr().err
    assert net.calls == []


def test_dry_run_plan_out_and_apply_by_file(run_cli, cfg_dir, net, imported, tmp_path,
                                           capsys):
    before = files(cfg_dir)
    imported(READING_ROW, PLANNED_ROW)
    capsys.readouterr()
    assert run_cli("tracker", "import", "--dry-run", "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"]["new"] == 2
    assert [r["key"] for r in payload["plan"]["rows"]] == ["anilist:30002", "anilist:30003"]
    assert files(cfg_dir) == before

    plan_file = tmp_path / "plans" / "p1.json"
    plan_file.parent.mkdir()
    imported(READING_ROW, PLANNED_ROW)
    assert run_cli("tracker", "import", "--plan-out", str(plan_file)) == 0
    assert files(cfg_dir) == before
    if os.name != "nt":
        assert (plan_file.stat().st_mode & 0o777) == 0o600
    text = plan_file.read_text()
    assert IMPORT_NAME not in text and TOKEN_A not in text
    assert all(r["source_url"] is None and not r["auto_download"]
               for r in json.loads(text)["rows"])

    capsys.readouterr()
    assert run_cli("tracker", "import", "--apply", str(plan_file), "--dry-run") == 0
    assert "Dry run: nothing was changed." in capsys.readouterr().out
    assert run_cli("tracker", "import", "--apply", str(plan_file)) == 1
    assert "needs confirmation" in capsys.readouterr().err
    assert files(cfg_dir) == before

    calls = len(net.calls)
    assert run_cli("tracker", "import", "--apply", str(plan_file), "--yes") == 0
    assert len(net.calls) == calls  # applying makes no request
    entry = series(cfg_dir, "Read Along")
    assert (entry["sources"], entry["mode"], entry["status"]) == ([], "manual", "reading")
    assert series(cfg_dir, "Later On")["status"] == "plan"
    data = state_data(cfg_dir)
    assert data["manga"]["Read Along"]["read_elsewhere_upto"] == 40
    assert '"pending"' not in json.dumps(data)
    no_writes(net)


def test_yes_applies_the_default_plan_and_list_shows_progress(
        run_cli, cfg_dir, net, imported, monkeypatch, capsys):
    from memanga import cli
    imported(READING_ROW)
    capsys.readouterr()
    assert run_cli("tracker", "import", "--yes") == 0
    out = capsys.readouterr().out
    assert "New 1" in out and "Added 1" in out
    assert run_cli("list", "--json") == 0
    [entry] = json.loads(capsys.readouterr().out)["manga"]
    assert (entry["progress"], entry["last_chapter"], entry["downloaded_count"]) == (40, None, 0)
    assert run_cli("list") == 0
    assert "read to 40" in capsys.readouterr().out

    checked = []
    monkeypatch.setattr(cli, "check_for_updates", lambda manga, *a, **k: checked.append(manga))
    calls = len(net.calls)
    assert run_cli("check", "--dry-run") == 0
    assert checked == [] and len(net.calls) == calls

    imported(READING_ROW)
    before = files(cfg_dir)["config.yaml"]
    assert run_cli("tracker", "import", "--yes") == 0
    assert "Already imported 1" in capsys.readouterr().out
    assert files(cfg_dir)["config.yaml"] == before


def test_no_terminal_and_no_yes_applies_nothing(run_cli, cfg_dir, net, imported, capsys):
    before = files(cfg_dir)
    imported(READING_ROW)
    assert run_cli("tracker", "import") == 1
    assert "needs confirmation" in capsys.readouterr().err
    assert files(cfg_dir) == before


class Answers:
    """Scripted answers for Confirm.ask and Prompt.ask, in order. An
    exception instance is raised instead of answering."""

    def __init__(self, monkeypatch, *answers):
        self.answers = list(answers)
        self.questions = []
        monkeypatch.setattr(cli_trackers.Confirm, "ask", self.ask)
        monkeypatch.setattr(cli_trackers.Prompt, "ask", self.ask)

    def ask(self, question, *args, **kwargs):
        self.questions.append(str(question))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.mark.parametrize("answers, code", [
    ([False, False], 0),                                      # no sources, decline apply
    ([KeyboardInterrupt()], 130),                             # at "choose sources?"
    ([True, KeyboardInterrupt()], 130),                       # at the source prompt
    ([True, "u", SOURCE_URL, KeyboardInterrupt()], 130),      # at the auto-download prompt
    ([True, "u", SOURCE_URL, "1", False], 0),                 # decline the final question
    ([True, "u", SOURCE_URL, "1", KeyboardInterrupt()], 130),  # interrupt it
    ([True, EOFError()], 0),                                  # input ends
], ids=["decline", "sources", "source", "auto", "final", "final-interrupt", "eof"])
def test_cancel_at_each_prompt_changes_nothing(run_cli, cfg_dir, net, imported, tty,
                                               monkeypatch, answers, code):
    before = files(cfg_dir)
    imported(READING_ROW)
    script = Answers(monkeypatch, *answers)
    assert run_cli("tracker", "import") == code
    assert script.answers == []
    assert files(cfg_dir) == before


def test_interactive_source_and_auto_download(run_cli, cfg_dir, net, imported, tty,
                                              monkeypatch, capsys):
    imported(READING_ROW)
    script = Answers(monkeypatch, True, "u", SOURCE_URL, "1", True)
    assert run_cli("tracker", "import") == 0
    assert script.answers == []
    from memanga import cli
    out = " ".join(capsys.readouterr().out.split())
    assert ("chapters after 40 count as new; a large first batch is held until you "
            f"run `memanga check {cli._quoted_title('Read Along')} --download "
            "--force-suspicious`") in out
    entry = series(cfg_dir, "Read Along")
    assert entry["mode"] == "auto"
    assert entry["sources"] == [{"url": SOURCE_URL, "source": "mangadex.org"}]
    data = state_data(cfg_dir)["manga"]["Read Along"]
    assert (data["last_chapter"], data["downloaded"]) == ("40", [])


def test_one_search_hit_and_the_default_answer_leave_no_source(
        run_cli, cfg_dir, net, imported, tty, monkeypatch):
    from memanga.search import SearchResult
    searches = []

    def fake_sweep(query, sources, limit=None, **kwargs):
        searches.append((query, sources, limit))
        return [SearchResult(title="Read Along", url=SOURCE_URL, source="mangadex.org")], []
    monkeypatch.setattr(cli_trackers, "sweep", fake_sweep)
    monkeypatch.setattr(cli_trackers, "compute_search_sources", lambda config: ["mangadex.org"])
    imported(READING_ROW)
    # sources? yes · search · (one hit) Enter · apply? yes
    script = Answers(monkeypatch, True, "s", "", True)
    assert run_cli("tracker", "import") == 0
    assert script.answers == []
    assert searches == [("Read Along", ["mangadex.org"], 5)]
    entry = series(cfg_dir, "Read Along")
    assert (entry["sources"], entry["mode"]) == ([], "manual")


@pytest.fixture
def library(cfg_dir):
    from memanga.config import Config
    config = Config(config_dir=cfg_dir)
    config.set("manga", [
        {"title": "Solo", "status": "on-hold", "mode": "auto",
         "sources": [{"url": SOURCE_URL, "source": "mangadex.org"}]},
        {"title": "Other", "sources": [], "trackers": {"anilist": {"id": 7}}},
    ])
    config.save()


def test_link_and_unlink_make_no_request(run_cli, cfg_dir, net, library, capsys):
    before = series(cfg_dir, "Solo")
    assert run_cli("tracker", "link", "Solo", "anilist",
                   "https://anilist.co/manga/30002/Example/") == 0
    assert "Linked 'Solo' to AniList 30002" in capsys.readouterr().out
    assert series(cfg_dir, "Solo") == {**before, "trackers": {"anilist": {"id": 30002}}}
    assert run_cli("tracker", "link", "#1", "anilist", "30002") == 0
    assert "already linked" in capsys.readouterr().out
    assert run_cli("tracker", "link", "Solo", "anilist", "31") == 1
    assert "--replace" in capsys.readouterr().err
    assert run_cli("tracker", "link", "Solo", "anilist", "7") == 1
    assert "'Other'" in capsys.readouterr().err
    assert run_cli("tracker", "link", "Solo", "anilist", "https://myanimelist.net/manga/2") == 1
    assert "is on MyAnimeList" in capsys.readouterr().err
    assert run_cli("tracker", "link", "Solo", "anilist", "31", "--replace") == 0
    assert series(cfg_dir, "Solo")["trackers"] == {"anilist": {"id": 31}}
    assert run_cli("tracker", "unlink", "Solo", "anilist") == 0
    assert series(cfg_dir, "Solo") == before
    assert run_cli("tracker", "unlink", "Solo", "anilist") == 0
    assert "is not linked" in capsys.readouterr().out
    assert run_cli("tracker", "link", "Missing", "mal", "2") == 1
    assert net.calls == []
    state_file = cfg_dir / "state.json"
    assert not state_file.exists() or '"pending"' not in state_file.read_text()


# ── tracker sync, status counts and disconnect ────────────────

SYNC_IDS = {"anilist": 515151, "mal": 525252}
SYNC_NAME = "sentinel-sync-account"
SYNC_CIDS = {"anilist": "c" * 32, "mal": "d" * 32}
SYNC_ANILIST = "sentinel.sync.token"
SYNC_MAL = ("sentinel-sync-access", "sentinel-sync-refresh")
SYNC_SENTINELS = (SYNC_NAME, SYNC_ANILIST, *SYNC_MAL, *map(str, SYNC_IDS.values()))
SYNC_UPDATED = "2026-11-01T10:00:00+00:00"


class Remote:
    """Both providers' list entries, answering MeManga's requests the way
    the providers document them. ``script`` puts answers (a response, or
    an exception to raise) ahead of the normal one."""

    def __init__(self):
        self.entries = {}
        self.kinds = []
        self.scripted = {}
        self.series = {}      # AniList chapter counts of series not on the list
        self.completes = set()  # saves to these come back completed
        self.bodies = []

    def add(self, provider, media_id, status, progress=0, total=None, rereading=False):
        self.entries[(provider, media_id)] = {"status": status, "progress": progress,
                                              "total": total, "rereading": rereading}

    def script(self, provider, kind, *answers):
        self.scripted.setdefault((provider, kind), []).extend(answers)

    def writes(self):
        return [k for k in self.kinds if k[1] == "save"]

    def request(self, method, url, **kwargs):
        parts = urlsplit(url)
        if parts.hostname == "graphql.anilist.co":
            provider, query = "anilist", kwargs["json"]["query"]
            kind = ("save" if "SaveMediaListEntry" in query else
                    "viewer" if "Viewer" in query else
                    "totals" if "Page(" in query else
                    "list" if "MediaListCollection" in query else "entry")
        else:
            provider = "mal"
            kind = ("user" if parts.path == "/v2/users/@me" else
                    "list" if parts.path.endswith("/mangalist") else
                    "save" if method == "PATCH" else "entry")
        self.kinds.append((provider, kind))
        if kind == "save":
            sent = kwargs["json"]["variables"] if provider == "anilist" else kwargs["data"]
            assert sent.get("status") not in ("COMPLETED", "completed")
            self.bodies.append((provider, dict(sent)))
        queue = self.scripted.get((provider, kind))
        if queue:
            answer = queue.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return getattr(self, f"_{provider}_{kind}")(parts, kwargs)

    def _al(self, media_id):
        e = self.entries[("anilist", media_id)]
        return {"id": media_id + 9000, "userId": SYNC_IDS["anilist"], "mediaId": media_id,
                "status": e["status"], "progress": e["progress"], "updatedAt": 1_700_000_100,
                "media": {"id": media_id, "type": "MANGA", "chapters": e["total"],
                          "format": "MANGA", "idMal": None, "isAdult": False, "synonyms": [],
                          "title": {"userPreferred": f"Series {media_id}"},
                          "coverImage": {"large": None}}}

    def _anilist_viewer(self, parts, kwargs):
        return reply({"data": {"Viewer": {"id": SYNC_IDS["anilist"], "name": SYNC_NAME}}})

    def _anilist_list(self, parts, kwargs):
        entries = [self._al(m) for (p, m) in sorted(self.entries) if p == "anilist"]
        return reply({"data": {"MediaListCollection": {
            "hasNextChunk": False, "user": {"id": SYNC_IDS["anilist"]},
            "lists": [{"entries": entries}]}}})

    def _anilist_entry(self, parts, kwargs):
        media_id = kwargs["json"]["variables"]["mediaId"]
        if ("anilist", media_id) not in self.entries:
            return reply({"errors": [{"message": "Not Found.", "status": 404}],
                          "data": {"MediaList": None}}, 404)
        return reply({"data": {"MediaList": self._al(media_id)}})

    def _anilist_totals(self, parts, kwargs):
        ids = kwargs["json"]["variables"]["ids"]
        return reply({"data": {"Page": {"media": [
            {"id": i, "type": "MANGA", "chapters": self.series[i]}
            for i in ids if i in self.series]}}})

    def _anilist_save(self, parts, kwargs):
        v = kwargs["json"]["variables"]
        if ("anilist", v["mediaId"]) not in self.entries:
            self.add("anilist", v["mediaId"], v.get("status", "CURRENT"),
                     total=self.series.get(v["mediaId"]))
        entry = self.entries[("anilist", v["mediaId"])]
        entry["progress"] = v["progress"]
        entry["status"] = v.get("status", entry["status"])
        if ("anilist", v["mediaId"]) in self.completes:
            entry["status"] = "COMPLETED"
        return reply({"data": {"SaveMediaListEntry": self._al(v["mediaId"])}})

    def _ls(self, media_id):
        e = self.entries[("mal", media_id)]
        return {"status": e["status"], "num_chapters_read": e["progress"],
                "is_rereading": e["rereading"], "updated_at": SYNC_UPDATED}

    def _mal_user(self, parts, kwargs):
        return reply({"id": SYNC_IDS["mal"], "name": SYNC_NAME})

    def _mal_list(self, parts, kwargs):
        return reply({"data": [
            {"node": {"id": m, "title": f"Series {m}",
                      "num_chapters": self.entries[(p, m)]["total"] or 0},
             "list_status": self._ls(m)}
            for (p, m) in sorted(self.entries) if p == "mal"], "paging": {}})

    def _mal_entry(self, parts, kwargs):
        media_id = int(parts.path.split("/")[3])
        if ("mal", media_id) not in self.entries:
            return reply({"id": media_id, "num_chapters": 0})
        return reply({"id": media_id, "num_chapters": self.entries[("mal", media_id)]["total"] or 0,
                      "my_list_status": self._ls(media_id)})

    def _mal_save(self, parts, kwargs):
        media_id, form = int(parts.path.split("/")[3]), kwargs["data"]
        if ("mal", media_id) not in self.entries:
            self.add("mal", media_id, form.get("status", "plan_to_read"))
        entry = self.entries[("mal", media_id)]
        entry["progress"] = int(form["num_chapters_read"])
        entry["status"] = form.get("status", entry["status"])
        return reply(self._ls(media_id))


def _series(title, links, status="reading"):
    return {"title": title, "status": status, "mode": "manual", "sources": [],
            "trackers": {p: {"id": i} for p, i in links.items()}}


@pytest.fixture
def remote(net):
    found = Remote()
    net.responder = found.request
    return found


@pytest.fixture
def connected_folder(cfg_dir, keyring):
    """A config folder with both trackers connected; returns a function
    that writes the library and gives the State to set up."""
    from memanga.config import Config
    from memanga.state import State
    from memanga.trackers.tokens import Tokens, TokenStore

    def make(*manga):
        cfg_dir.mkdir(parents=True, exist_ok=True)
        config = Config(config_dir=cfg_dir)
        config.set("manga", [dict(m) for m in manga])
        config.save()
        state = State(config_dir=cfg_dir)
        for p in ("anilist", "mal"):
            state.trackers.connect_account(p, SYNC_IDS[p], SYNC_NAME,
                                           connection_id=SYNC_CIDS[p], auth_state="ok")
        store = TokenStore(cfg_dir)
        store.save("anilist", SYNC_CIDS["anilist"], Tokens(SYNC_ANILIST))
        store.save("mal", SYNC_CIDS["mal"], Tokens(*SYNC_MAL))
        keyring.log.clear()
        return state
    return make


def _snapshot(state, title, provider, media_id, status, progress):
    from memanga.trackers.model import RemoteEntry, snapshot_record
    entry = RemoteEntry(provider, media_id, status, progress)
    state.trackers.set_snapshot(title, provider,
                                snapshot_record(entry, "2026-11-28T10:00:00+00:00"))


@pytest.fixture
def to_sync(connected_folder, remote):
    """Pulled (AniList 50, here 12, MyAnimeList 40), Removed (gone from
    MyAnimeList), Dropped (dropped on AniList, Reading here)."""
    state = connected_folder(
        _series("Pulled", {"anilist": 30001, "mal": 40001}),
        _series("Removed", {"mal": 40005}),
        _series("Dropped", {"anilist": 30006}))
    for title, value in (("Pulled", 12), ("Removed", 6), ("Dropped", 4)):
        state.library.raise_read_elsewhere_upto(title, value)
    _snapshot(state, "Removed", "mal", 40005, "reading", 5)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 50)
    remote.add("mal", 40001, "reading", 40)
    remote.add("anilist", 30006, "DROPPED", 2)
    return state


def _rows(payload, kind):
    return [(r["kind"], r["title"], r["provider"], r["send"], r["tag"])
            for r in payload[kind]]


@pytest.mark.parametrize("argv, message", [
    (["tracker", "sync", "--json"], "--json needs --dry-run"),
    (["tracker", "sync", "--dry-run", "--yes"], "--dry-run sends nothing"),
    (["tracker", "sync", "--dry-run", "--include-held"], "--dry-run sends nothing"),
    (["tracker", "sync", "--include-held"], "--include-held needs --yes"),
    (["tracker", "sync", "--provider", "kitsu"], "invalid choice"),
])
def test_sync_wrong_combinations_exit_2(run_cli, cfg_dir, net, keyring, capsys, argv,
                                        message):
    before = files(cfg_dir)
    assert run_cli(*argv) == 2
    assert message in capsys.readouterr().err
    assert files(cfg_dir) == before and not (cfg_dir / LOCK_FILENAME).exists()
    assert net.calls == [] and keyring.log == []


def test_sync_without_a_terminal_needs_yes_and_asks_nothing(run_cli, cfg_dir, net,
                                                            to_sync, capsys):
    before = files(cfg_dir)
    assert run_cli("tracker", "sync") == 1
    assert "needs confirmation" in capsys.readouterr().err
    assert net.calls == [] and files(cfg_dir) == before


def test_sync_dry_run_shows_every_kind_and_changes_nothing(run_cli, cfg_dir, remote,
                                                          to_sync, capsys):
    before = files(cfg_dir)
    assert run_cli("tracker", "sync", "--dry-run", "--json") == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert _rows(payload, "pull") == [("pull", "Pulled", "anilist", 50, None)]
    assert _rows(payload, "push") == [("push", "Pulled", "mal", 50, "after_pull"),
                                      ("push", "Dropped", "anilist", 4, "ahead")]
    assert _rows(payload, "held") == [("add_again", "Removed", "mal", 6, None),
                                      ("resume", "Dropped", "anilist", 4, None)]
    for sentinel in SYNC_SENTINELS:
        assert sentinel not in out
    assert run_cli("tracker", "sync", "--dry-run") == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "Pulled: here 12 → 50 (AniList)" in text
    assert "Pulled: MyAnimeList 40 → 50 (after the pull)" in text
    assert "Removed: no longer on your MyAnimeList list; add it again as Reading at 6?" in text
    assert "Dry run: nothing was sent or changed." in text
    assert remote.writes() == []
    assert files(cfg_dir) == before


def test_sync_yes_sends_and_holds_and_include_held_applies(run_cli, cfg_dir, remote,
                                                          to_sync, capsys):
    from memanga.state import State
    assert run_cli("tracker", "sync", "--yes") == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "Held, not applied: 2 updates." in out
    assert remote.entries[("mal", 40001)]["progress"] == 50
    assert remote.entries[("anilist", 30001)]["progress"] == 50
    assert remote.entries[("anilist", 30006)] == {"status": "DROPPED", "progress": 4,
                                                  "total": None, "rereading": False}
    assert ("mal", 40005) not in remote.entries
    assert ("anilist", "save") in remote.writes() and len(remote.writes()) == 2
    assert State(config_dir=cfg_dir).library.get_read_elsewhere_upto("Pulled") == 50

    state = State(config_dir=cfg_dir)
    state.library.raise_read_elsewhere_upto("Dropped", 5)
    state.save()
    assert run_cli("tracker", "sync", "--yes", "--include-held") == 0
    assert remote.entries[("anilist", 30006)]["status"] == "CURRENT"
    assert remote.entries[("mal", 40005)]["progress"] == 6
    assert '"pending"' not in (cfg_dir / "state.json").read_text()


@pytest.mark.parametrize("answers, code", [
    ([False, False, False], 0),  # pull, push, add again; no resume after no push
    ([EOFError()], 0),
    ([True, KeyboardInterrupt()], 130),
], ids=["decline-all", "eof", "ctrl-c"])
def test_sync_declined_at_the_questions_changes_nothing(run_cli, cfg_dir, remote, to_sync,
                                                       tty, monkeypatch, answers, code):
    before = files(cfg_dir)
    script = Answers(monkeypatch, *answers)
    assert run_cli("tracker", "sync") == code
    assert script.answers == []
    assert remote.writes() == []
    assert files(cfg_dir) == before


def test_sync_questions_and_one_held_row(run_cli, cfg_dir, remote, to_sync, tty, monkeypatch):
    script = Answers(monkeypatch, False, False, True)
    assert run_cli("tracker", "sync") == 0
    # The push was declined, so the resume row (a status for that push) is
    # not asked; add again names its own chapter and is.
    assert [q.split("?")[0] for q in script.questions] == [
        "Raise the progress here for 1 series",
        "Send 1 update",
        "Removed: no longer on your MyAnimeList list; add it again as Reading at 6",
    ]
    assert remote.writes() == [("mal", "save")]
    assert remote.entries[("mal", 40005)]["progress"] == 6
    assert remote.entries[("anilist", 30006)]["progress"] == 2


def test_sync_reports_a_confirmed_update_it_could_not_send(run_cli, cfg_dir, remote,
                                                          to_sync, capsys):
    from memanga.state import State
    remote.script("mal", "entry", requests.ConnectionError("offline"))
    assert run_cli("tracker", "sync", "--yes") == 3
    assert "it will be tried again" in " ".join(capsys.readouterr().err.split())
    mark = State(config_dir=cfg_dir).trackers.get_pending("Pulled", "mal", 40001)
    assert mark["state"] == "retrying" and mark["attempts"] == 1
    assert run_cli("tracker", "sync", "--yes") == 0
    assert remote.entries[("mal", 40001)]["progress"] == 50


def test_sync_one_series_that_is_not_linked(run_cli, cfg_dir, remote, connected_folder,
                                            capsys):
    connected_folder(_series("Plain", {}))
    assert run_cli("tracker", "sync", "Plain", "--dry-run") == 1
    assert "is not linked" in capsys.readouterr().err
    assert remote.kinds == []


def test_status_shows_the_sync_counts_and_only_reads(run_cli, cfg_dir, net, keyring,
                                                     connected_folder, capsys):
    import time as _time
    state = connected_folder(_series("Queued", {"anilist": 1}),
                             _series("Stuck", {"anilist": 2}),
                             _series("Ahead", {"anilist": 3}))
    mark = {"since": "2026-11-28T10:00:00+00:00", "state": "pending", "attempts": 0}
    state.trackers.set_pending("Queued", "anilist", 1, mark)
    state.trackers.set_pending("Stuck", "anilist", 2, {**mark, "state": "needs_attention",
                                                      "last_error": "unreachable"})
    state.library.raise_read_elsewhere_upto("Ahead", 9)
    _snapshot(state, "Ahead", "anilist", 3, "CURRENT", 5)
    state.trackers.update_account("anilist", backoff_until=int(_time.time()) + 300,
                                  backoff_kind="rate")
    state.save()
    state_file = cfg_dir / "state.json"
    before, mtime = state_file.read_bytes(), state_file.stat().st_mtime_ns
    keyring.log.clear()
    assert run_cli("tracker", "status", "--json") == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    row = payload["trackers"][0]
    assert (row["pending"], row["needs_attention"], row["failed"], row["ahead"]) == (1, 1, 0, 1)
    assert row["backoff_until"] is not None and payload["auto_sync"] is True
    assert payload["trackers"][1]["pending"] == 0
    assert run_cli("tracker", "status") == 0
    text = " ".join(capsys.readouterr().out.split())
    assert ("1 update queued · 1 needs attention · 1 ahead locally "
            "(run `memanga tracker sync`)") in text
    assert "AniList asked MeManga to wait until" in text
    for sentinel in (SYNC_ANILIST, *SYNC_MAL):
        assert sentinel not in out + text
    assert net.calls == [] and keyring.writes() == []
    assert state_file.read_bytes() == before and state_file.stat().st_mtime_ns == mtime


def test_disconnect_reports_the_dropped_queued_updates(run_cli, cfg_dir, connected_folder,
                                                       capsys):
    state = connected_folder(_series("Queued", {"anilist": 1}))
    state.trackers.set_pending("Queued", "anilist", 1, {"state": "pending", "attempts": 0})
    state.save()
    assert run_cli("tracker", "disconnect", "anilist", "--yes") == 0
    assert "Dropped 1 queued update." in capsys.readouterr().out
    assert '"pending"' not in (cfg_dir / "state.json").read_text()


def test_import_says_how_to_send_a_series_ahead_locally(run_cli, cfg_dir, net, imported,
                                                       capsys):
    from memanga.config import Config
    from memanga.state import State
    config = Config(config_dir=cfg_dir)
    config.set("manga", [{"title": "Read Along", "sources": []}])
    config.save()
    state = State(config_dir=cfg_dir)
    state.library.raise_read_elsewhere_upto("Read Along", 50)
    state.save()
    imported(READING_ROW)
    capsys.readouterr()
    assert run_cli("tracker", "import", "--yes") == 0
    out = " ".join(capsys.readouterr().out.split())
    assert ("1 series is ahead locally of a tracker; nothing was sent for it. Run "
            "`memanga tracker sync` to send it.") in out
    assert '"pending"' not in (cfg_dir / "state.json").read_text()


@pytest.fixture
def dropped_reading(connected_folder, remote):
    """Dropped on AniList at 2, Reading here at 4: a push and a resume row."""
    state = connected_folder(_series("Dropped", {"anilist": 30006}))
    state.library.raise_read_elsewhere_upto("Dropped", 4)
    state.save()
    remote.add("anilist", 30006, "DROPPED", 2)


def test_a_declined_push_takes_its_resume_row_with_it(run_cli, cfg_dir, remote,
                                                      dropped_reading, tty, monkeypatch,
                                                      capsys):
    before = files(cfg_dir)
    script = Answers(monkeypatch, False)
    assert run_cli("tracker", "sync") == 0
    assert script.questions == ["Send 1 update?"] and script.answers == []
    assert "Nothing was changed." in capsys.readouterr().out
    assert remote.writes() == [] and files(cfg_dir) == before
    assert remote.entries[("anilist", 30006)]["progress"] == 2


def test_a_confirmed_push_asks_its_resume_row(run_cli, cfg_dir, remote, dropped_reading,
                                              tty, monkeypatch):
    script = Answers(monkeypatch, True, False)
    assert run_cli("tracker", "sync") == 0
    assert [q.split(";")[0] for q in script.questions] == [
        "Send 1 update?", "Dropped: dropped on AniList, Reading here"]
    assert remote.entries[("anilist", 30006)] == {"status": "DROPPED", "progress": 4,
                                                  "total": None, "rereading": False}


@pytest.mark.parametrize("argv", [["--yes"], ["--dry-run", "--json"]])
def test_sync_with_every_tracker_unreachable_exits_1_and_marks_nothing(
        run_cli, cfg_dir, remote, to_sync, capsys, argv):
    before = files(cfg_dir)
    remote.script("anilist", "viewer", requests.ConnectionError("offline"))
    remote.script("mal", "user", requests.ConnectionError("offline"))
    assert run_cli("tracker", "sync", *argv) == 1
    seen = capsys.readouterr()
    assert "could not reach" in " ".join((seen.out + seen.err).split())
    assert remote.kinds == [("anilist", "viewer"), ("mal", "user")]
    assert files(cfg_dir) == before
    assert '"pending"' not in (cfg_dir / "state.json").read_text()


def test_sync_goes_on_with_the_tracker_it_can_read(run_cli, cfg_dir, remote,
                                                   connected_folder, capsys):
    from memanga.state import State
    state = connected_folder(_series("A", {"anilist": 30001}), _series("B", {"mal": 40002}))
    for title in "AB":
        state.library.raise_read_elsewhere_upto(title, 5)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 1)
    remote.add("mal", 40002, "reading", 1)
    remote.script("anilist", "viewer", requests.ConnectionError("offline"))
    assert run_cli("tracker", "sync", "--yes") == 0
    assert "could not reach AniList" in " ".join(capsys.readouterr().err.split())
    assert remote.writes() == [("mal", "save")]
    assert remote.entries[("mal", 40002)]["progress"] == 5
    assert remote.entries[("anilist", 30001)]["progress"] == 1
    assert State(config_dir=cfg_dir).trackers.pending_pairs("anilist") == []


# ── The last chapter ────────────────────────────────────────────────────

def _al_entry(media_id, status, progress, total):
    return reply({"data": {"MediaList": {
        "id": media_id + 9000, "userId": SYNC_IDS["anilist"], "mediaId": media_id,
        "status": status, "progress": progress, "updatedAt": 1_700_000_100,
        "media": {"id": media_id, "type": "MANGA", "chapters": total}}}})


@pytest.fixture
def last_chapters(connected_folder, remote):
    """Last: AniList and MyAnimeList both one below their 17 chapters.
    Removed: gone from AniList after MeManga saw it, at its last chapter."""
    state = connected_folder(_series("Last", {"anilist": 30001, "mal": 40001}),
                             _series("Removed", {"anilist": 30005}))
    for title in ("Last", "Removed"):
        state.library.raise_read_elsewhere_upto(title, 17)
    _snapshot(state, "Removed", "anilist", 30005, "CURRENT", 5)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 16, total=17)
    remote.add("mal", 40001, "reading", 16, total=17)
    remote.series[30005] = 17
    return state


def _out(capsys):
    seen = capsys.readouterr()
    return " ".join(seen.out.split()), " ".join(seen.err.split())


@pytest.mark.parametrize("argv, message", [
    (["--complete-and-set-volumes"], "--complete-and-set-volumes needs --yes"),
    (["--include-held", "--complete-and-set-volumes"], "needs --yes"),
    (["--dry-run", "--complete-and-set-volumes"], "--dry-run sends nothing"),
])
def test_the_last_chapter_flag_needs_yes(run_cli, cfg_dir, net, keyring, capsys, argv,
                                         message):
    before = files(cfg_dir)
    assert run_cli("tracker", "sync", *argv) == 2
    assert message in capsys.readouterr().err
    assert files(cfg_dir) == before and net.calls == [] and keyring.log == []


def test_each_held_row_needs_every_flag_for_what_it_does(run_cli, remote, last_chapters,
                                                         capsys):
    assert run_cli("tracker", "sync", "--yes") == 0
    out, _err = _out(capsys)
    assert remote.bodies == [("mal", {"num_chapters_read": "17"})]
    assert ("Held, not applied: 2 updates. Add --include-held for Removed; add "
            "--complete-and-set-volumes for the last chapter of Last, Removed; or "
            "answer each on a terminal.") in out
    assert ("MyAnimeList: Last chapter 17 sent. That is the last chapter there. MeManga "
            "does not mark it Completed on MyAnimeList, because MyAnimeList then also "
            "changes the volumes read; set it there yourself when you want.") in out

    assert run_cli("tracker", "sync", "--yes", "--include-held") == 0
    out, _err = _out(capsys)
    assert len(remote.bodies) == 1
    assert ("Held, not applied: 2 updates. Add --complete-and-set-volumes for the last "
            "chapter of Last, Removed") in out

    assert run_cli("tracker", "sync", "--yes", "--complete-and-set-volumes") == 0
    out, _err = _out(capsys)
    assert remote.bodies[1:] == [("anilist", {"mediaId": 30001, "progress": 17})]
    assert "AniList: Last chapter 17 sent. That is the last chapter there." in out
    assert "Add --include-held for Removed" in out

    assert run_cli("tracker", "sync", "--yes", "--include-held",
                   "--complete-and-set-volumes") == 0
    assert remote.bodies[2:] == [("anilist", {"mediaId": 30005, "progress": 17,
                                              "status": "CURRENT"})]
    assert ("anilist", "totals") in remote.kinds


@pytest.fixture
def anilist_last(connected_folder, remote):
    state = connected_folder(_series("Last", {"anilist": 30001}))
    state.library.raise_read_elsewhere_upto("Last", 17)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 16, total=17)


@pytest.mark.parametrize("answer", [False, True])
def test_the_last_chapter_question_names_what_anilist_does(run_cli, cfg_dir, remote,
                                                           anilist_last, tty, monkeypatch,
                                                           capsys, answer):
    before = files(cfg_dir)
    remote.completes.add(("anilist", 30001))
    script = Answers(monkeypatch, answer)
    assert run_cli("tracker", "sync") == 0
    [question] = script.questions
    assert "marks the series Completed" in question and "volumes read" in question
    if not answer:
        assert remote.bodies == [] and files(cfg_dir) == before
        return
    assert remote.bodies == [("anilist", {"mediaId": 30001, "progress": 17})]
    out, _err = _out(capsys)
    assert ("AniList: Last chapter 17 sent. AniList marked it Completed and sets the "
            "volumes read with that, as shown before you confirmed.") in out


def test_the_preview_shows_what_a_last_chapter_also_changes(run_cli, cfg_dir, remote,
                                                            last_chapters, capsys):
    before = files(cfg_dir)
    assert run_cli("tracker", "sync", "--dry-run", "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    [mal_row] = payload["push"]
    assert (mal_row["provider"], mal_row["at_total"], mal_row["status_to"],
            mal_row["also_changes"]) == ("mal", True, None, [])
    held = {r["title"]: r for r in payload["held"]}
    assert (held["Last"]["kind"], held["Last"]["at_total"], held["Last"]["status_to"],
            held["Last"]["also_changes"], held["Last"]["send"]) == (
        "last_chapter", True, None, ["status", "volumes"], 17)
    assert (held["Removed"]["kind"], held["Removed"]["also_changes"]) == (
        "add_again", ["status", "volumes"])
    assert run_cli("tracker", "sync", "--dry-run") == 0
    out, _err = _out(capsys)
    assert "Held, each asked on its own (--yes skips these):" in out
    assert "Last: MyAnimeList 16 → 17 (ahead) (last chapter; the status is left to you)" in out
    assert ("Last: chapter 17 is the last chapter on AniList. If it is sent, AniList "
            "marks the series Completed and sets your volumes read there to the full "
            "count, replacing the number you have. Send it?") in out
    assert ("Removed: no longer on your AniList list. Chapter 17 is its last chapter: "
            "AniList may mark it Completed and set the volumes read to the full count. "
            "Add it again as Reading at 17?") in out
    assert remote.bodies == [] and files(cfg_dir) == before


def test_an_ordinary_push_held_at_the_write_exits_3(run_cli, remote, connected_folder,
                                                    capsys):
    state = connected_folder(_series("Grown", {"anilist": 30001}))
    state.library.raise_read_elsewhere_upto("Grown", 17)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 16, total=20)  # the preview: not the last
    remote.script("anilist", "entry", _al_entry(30001, "CURRENT", 16, 17))
    assert run_cli("tracker", "sync", "--yes") == 3
    _out_text, err = _out(capsys)
    assert remote.bodies == []
    assert ("AniList: Grown not sent: chapter 17 is the last chapter there, and AniList "
            "would mark the series Completed and set the volumes read. Run memanga "
            'tracker sync "Grown" to confirm it.') in err


def test_a_last_chapter_that_moved_since_the_preview_is_not_sent(run_cli, remote,
                                                                 anilist_last, capsys):
    remote.script("anilist", "entry", _al_entry(30001, "CURRENT", 15, 16))
    assert run_cli("tracker", "sync", "--yes", "--complete-and-set-volumes") == 3
    _out_text, err = _out(capsys)
    assert remote.bodies == []
    assert ("AniList: Last not sent: the last chapter changed since the preview. Run "
            "it again.") in err


def test_a_provider_completing_by_itself_is_a_warning(run_cli, remote, connected_folder,
                                                      capsys):
    state = connected_folder(_series("Open", {"anilist": 30001}))
    state.library.raise_read_elsewhere_upto("Open", 9)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 5)  # total unknown
    remote.completes.add(("anilist", 30001))
    assert run_cli("tracker", "sync", "--yes") == 0
    _out_text, err = _out(capsys)
    assert ("AniList: Open chapter 9 sent. AniList marked it Completed by itself and "
            "may have changed the volumes read there.") in err


# ── After `memanga read` and `memanga check` ────────────────────────────

def _chapters(state, title, *labels):
    state.set_available_chapters(title, [{"number": label} for label in labels])


@pytest.fixture
def reading(connected_folder, remote):
    """The series Reading, linked to both trackers, both at chapter 40
    there; chapters 41 to 45 and "Extra" can be marked read."""
    state = connected_folder(_series("Reading", {"anilist": 30001, "mal": 40001}))
    _chapters(state, "Reading", "41", "42", "43", "44", "45", "Extra")
    _snapshot(state, "Reading", "anilist", 30001, "CURRENT", 40)
    _snapshot(state, "Reading", "mal", 40001, "reading", 40)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 40)
    remote.add("mal", 40001, "reading", 40)
    return state


def _state(cfg_dir):
    from memanga.state import State
    return State(config_dir=cfg_dir)


def _mark(cfg_dir, title, provider):
    return _state(cfg_dir).trackers.get_pending(
        title, provider, {"anilist": 30001, "mal": 40001}[provider])


def _assert_no_secrets(cfg_dir, *texts):
    log = cfg_dir / "diagnostics.log"
    every = list(texts) + ([log.read_text()] if log.exists() else [])
    for text in every:
        for sentinel in SYNC_SENTINELS:
            assert sentinel not in text


def test_read_sends_the_highest_new_chapter_once(run_cli, cfg_dir, remote, reading,
                                                 capsys):
    assert run_cli("--log-file", "read", "Reading", "41", "42", "43") == 0
    assert remote.kinds == [("anilist", "entry"), ("anilist", "save"),
                            ("mal", "entry"), ("mal", "save")]
    assert remote.bodies == [("anilist", {"mediaId": 30001, "progress": 43}),
                             ("mal", {"num_chapters_read": "43"})]
    out, err = _out(capsys)
    assert "AniList: Reading chapter 43 sent." in out
    assert "MyAnimeList: Reading chapter 43 sent." in out
    assert '"pending"' not in (cfg_dir / "state.json").read_text()
    _assert_no_secrets(cfg_dir, out, err)


@pytest.mark.parametrize("labels", [("41",), ("Extra",)], ids=["not-above", "no-number"])
def test_read_marks_nothing_it_does_not_move(run_cli, cfg_dir, remote, reading, capsys,
                                             labels):
    if labels == ("41",):
        _snapshot(reading, "Reading", "anilist", 30001, "CURRENT", 41)
        _snapshot(reading, "Reading", "mal", 40001, "reading", 41)
        reading.mark_chapter_read("Reading", "45")
        reading.save()
    assert run_cli("read", "Reading", *labels) == 0
    out, err = _out(capsys)
    assert remote.kinds == [] and "AniList" not in out + err
    assert '"pending"' not in (cfg_dir / "state.json").read_text()


def test_read_asks_a_tracker_that_already_has_the_chapter(run_cli, cfg_dir, remote, reading, capsys):
    remote.add("anilist", 30001, "CURRENT", 41)
    _snapshot(reading, "Reading", "anilist", 30001, "CURRENT", 41)
    reading.trackers.disconnect("mal")
    reading.save()
    assert run_cli("read", "Reading", "41") == 0
    assert remote.kinds == [("anilist", "entry")]
    assert "already up to date" in _out(capsys)[0]
    assert '"pending"' not in (cfg_dir / "state.json").read_text()


def test_read_marks_only_connected_trackers(run_cli, cfg_dir, remote, reading, capsys):
    reading.trackers.disconnect("mal")
    reading.save()
    assert run_cli("read", "Reading", "41") == 0
    assert remote.kinds == [("anilist", "entry"), ("anilist", "save")]
    assert "MyAnimeList" not in " ".join(_out(capsys))


def test_read_with_a_sign_in_needed_queues_and_names_the_command(run_cli, cfg_dir, remote,
                                                                 reading, capsys):
    reading.trackers.update_account("anilist", auth_state="reauth_required")
    reading.save()
    assert run_cli("read", "Reading", "41") == 0
    assert ("anilist", "entry") not in remote.kinds
    out, _err = _out(capsys)
    assert "AniList: Reading: queued (" in out and "memanga tracker connect anilist" in out
    assert _mark(cfg_dir, "Reading", "anilist")["state"] == "pending"


def test_the_read_set_and_the_marks_are_saved_before_any_request(
        run_cli, cfg_dir, remote, reading, monkeypatch):
    from memanga.state import State
    real = State.save

    def save(self):
        real(self)
        entry = json.loads((cfg_dir / "state.json").read_text())["manga"]["Reading"]
        remote.kinds.append(("local", "save", "41" in entry.get("read_chapters", []),
                             '"pending"' in json.dumps(entry)))
    monkeypatch.setattr(State, "save", save)
    assert run_cli("read", "Reading", "41") == 0
    first_request = next(i for i, k in enumerate(remote.kinds) if k[0] != "local")
    assert ("local", "save", True, True) in remote.kinds[:first_request]


def test_unread_a_repeated_read_and_check_mark_nothing(run_cli, cfg_dir, remote, reading,
                                                       capsys):
    reading.mark_chapter_read("Reading", "41")
    reading.save()
    assert run_cli("read", "Reading", "41") == 0
    assert run_cli("unread", "Reading", "41") == 0
    assert run_cli("check") == 0
    # Ahead here (45 > 40) without a mark: check sends nothing either.
    state = _state(cfg_dir)
    state.library.raise_read_elsewhere_upto("Reading", 45)
    state.save()
    assert run_cli("check") == 0
    assert remote.kinds == [] and remote.bodies == []
    assert '"pending"' not in (cfg_dir / "state.json").read_text()
    out, _err = _out(capsys)
    assert "Tracker updates" not in out


def test_auto_sync_off_queues_and_tracker_sync_sends(run_cli, cfg_dir, remote, reading,
                                                     capsys):
    assert run_cli("config", "set", "trackers.auto_sync", "false") == 0
    capsys.readouterr()
    assert run_cli("read", "Reading", "41") == 0
    assert run_cli("check") == 0
    assert remote.kinds == []
    out, _err = _out(capsys)
    assert ("Tracker update queued; auto-sync is off. Send it with memanga tracker "
            "sync.") in out
    assert "Tracker updates" not in out
    assert _mark(cfg_dir, "Reading", "anilist")["state"] == "pending"
    assert run_cli("tracker", "sync", "--yes") == 0
    assert remote.bodies == [("anilist", {"mediaId": 30001, "progress": 41}),
                             ("mal", {"num_chapters_read": "41"})]


def test_an_offline_read_exits_0_and_queues(run_cli, cfg_dir, remote, reading, capsys):
    remote.script("anilist", "entry", requests.ConnectionError("offline"))
    remote.script("mal", "entry", requests.ConnectionError("offline"))
    assert run_cli("--log-file", "read", "Reading", "41") == 0
    out, err = _out(capsys)
    assert err.count("it will be tried again.") == 2
    assert "41" in _state(cfg_dir).get_read_chapters("Reading")
    for provider in ("anilist", "mal"):
        mark = _mark(cfg_dir, "Reading", provider)
        assert (mark["state"], mark["attempts"]) == ("retrying", 1)
    _assert_no_secrets(cfg_dir, out, err)


def _summary(out):
    return [line for line in out.splitlines() if line.startswith("Summary:")]


def test_check_sends_due_marks_only_and_keeps_its_summary_and_exit(
        run_cli, cfg_dir, remote, connected_folder, capsys):
    state = connected_folder(_series("A", {"anilist": 30001}), _series("B", {"anilist": 30002}),
                             _series("C", {"mal": 40003}), _series("D", {"anilist": 30004}))
    mark = {"since": "2026-11-28T10:00:00+00:00", "state": "pending", "attempts": 0}
    for title, provider, media_id, value in (("A", "anilist", 30001, 41),
                                             ("B", "anilist", 30002, 41),
                                             ("C", "mal", 40003, 41),
                                             ("D", "anilist", 30004, 17)):
        state.library.raise_read_elsewhere_upto(title, value)
        state.trackers.set_pending(title, provider, media_id, mark)
    state.trackers.set_pending("B", "anilist", 30002, {
        **mark, "state": "retrying", "attempts": 1,
        "next_attempt_at": "2099-01-01T00:00:00+00:00", "last_error": "unreachable"})
    state.save()
    remote.add("anilist", 30001, "CURRENT", 40)
    remote.add("anilist", 30004, "CURRENT", 16, total=17)
    remote.add("mal", 40003, "reading", 40)
    remote.script("mal", "entry", requests.ConnectionError("offline"))

    assert run_cli("check", "--dry-run") == 0
    assert remote.kinds == []
    capsys.readouterr()

    first = run_cli("check")
    out1 = capsys.readouterr().out
    assert remote.kinds == [("anilist", "entry"), ("anilist", "save"),
                            ("anilist", "entry"), ("mal", "entry")]
    assert ("Tracker updates: 1 sent, 1 queued, 1 not sent; run memanga tracker "
            "status.") in out1
    second = run_cli("check")
    out2 = capsys.readouterr().out
    assert len(remote.kinds) == 4 and "Tracker updates" not in out2
    assert first == second == 0
    assert _summary(out1) == _summary(out2) and _summary(out1)


def test_a_new_chapter_re_arms_only_a_mark_that_could_not_reach(
        run_cli, cfg_dir, remote, connected_folder, capsys):
    state = connected_folder(_series("A", {"anilist": 30001}), _series("B", {"anilist": 30002}),
                             _series("C", {"anilist": 30003}))
    base = {"since": "2026-11-28T10:00:00+00:00", "attempts": 10}
    for title, media_id, mark in (
            ("A", 30001, {**base, "state": "needs_attention", "last_error": "unreachable"}),
            ("B", 30002, {**base, "state": "failed", "last_error": "refused"}),
            ("C", 30003, {**base, "state": "needs_attention", "last_error": "not_on_list"})):
        _chapters(state, title, "41")
        state.trackers.set_pending(title, "anilist", media_id, mark)
    state.save()
    remote.add("anilist", 30001, "CURRENT", 40)
    assert run_cli("read", "A", "41") == 0
    assert remote.bodies == [("anilist", {"mediaId": 30001, "progress": 41})]
    for title in ("B", "C"):
        assert run_cli("read", title, "41") == 0
    assert len(remote.kinds) == 2
    out, _err = _out(capsys)
    assert "AniList: B: queued (needs `memanga tracker sync`)." in out
    assert "AniList: C: queued (needs `memanga tracker sync`)." in out


def test_the_last_chapter_after_read_and_after_check(run_cli, cfg_dir, remote,
                                                     connected_folder, capsys):
    state = connected_folder(_series("Last", {"anilist": 30001, "mal": 40001}),
                             _series("Kept", {"anilist": 30002}))
    _chapters(state, "Last", "17")
    state.library.raise_read_elsewhere_upto("Kept", 17)
    state.trackers.set_pending("Kept", "anilist", 30002, {"state": "pending", "attempts": 0})
    state.save()
    remote.add("anilist", 30001, "CURRENT", 16, total=17)
    remote.add("mal", 40001, "reading", 16, total=17)
    remote.add("anilist", 30002, "CURRENT", 16, total=17)
    assert run_cli("read", "Last", "17") == 0
    assert remote.bodies == [("mal", {"num_chapters_read": "17"})]
    out, err = _out(capsys)
    assert ('AniList: Last not sent: chapter 17 is the last chapter there, and AniList '
            'would mark the series Completed and set the volumes read. Run memanga '
            'tracker sync "Last" to confirm it.') in err
    assert ("MyAnimeList: Last chapter 17 sent. That is the last chapter there. "
            "MeManga does not mark it Completed on MyAnimeList") in out
    assert run_cli("check") == 0
    out, _err = _out(capsys)
    assert ("Tracker updates: 0 sent, 0 queued, 1 not sent; run memanga tracker "
            "status.") in out
    assert [k for k in remote.kinds if k[0] == "anilist"] == [("anilist", "entry")] * 2
    assert run_cli("tracker", "status", "--json") == 0
    row = json.loads(capsys.readouterr().out)["trackers"][0]
    assert (row["ahead"], row["pending"]) == (2, 0)


def test_a_re_read_entry_is_not_sent_after_read(run_cli, cfg_dir, remote, connected_folder,
                                                capsys):
    state = connected_folder(_series("Again", {"anilist": 30001}),
                             _series("Ending", {"anilist": 30002}))
    _chapters(state, "Again", "3")
    _chapters(state, "Ending", "17")
    state.save()
    remote.add("anilist", 30001, "REPEATING", 2)
    remote.add("anilist", 30002, "REPEATING", 2, total=17)
    assert run_cli("read", "Again", "3") == 0
    assert run_cli("read", "Ending", "17") == 0
    out, _err = _out(capsys)
    assert remote.bodies == []
    assert ('AniList: Again: being re-read there; not sent. Run memanga tracker sync '
            '"Again" to send it.') in out
    assert ("AniList: Ending: being re-read there and at its last chapter; not sent. "
            "Finish the re-read on AniList.") in out


def test_an_unlisted_anilist_series_after_read(run_cli, cfg_dir, remote, connected_folder,
                                               capsys):
    state = connected_folder(_series("Fresh", {"anilist": 30001}),
                             _series("Short", {"anilist": 30002}),
                             _series("Unknown", {"anilist": 30003}))
    for title, label in (("Fresh", "1"), ("Short", "17"), ("Unknown", "1")):
        _chapters(state, title, label)
    state.save()
    remote.series.update({30001: 40, 30002: 17})
    for title, label in (("Fresh", "1"), ("Short", "17"), ("Unknown", "1")):
        assert run_cli("read", title, label) == 0
    assert remote.kinds == [("anilist", "entry"), ("anilist", "totals"), ("anilist", "save"),
                            ("anilist", "entry"), ("anilist", "totals"),
                            ("anilist", "entry"), ("anilist", "totals")]
    assert remote.bodies == [("anilist", {"mediaId": 30001, "progress": 1,
                                          "status": "CURRENT"})]
    out, err = _out(capsys)
    assert "AniList: Fresh added at chapter 1 as Reading." in out
    assert "Now Reading there" not in out
    assert "AniList: Short not sent: chapter 17 is the last chapter there" in err
    assert "AniList: Unknown: not sent (AniList did not return the linked series)." in err


def test_an_entry_removed_after_it_was_seen(run_cli, cfg_dir, remote, connected_folder,
                                            capsys):
    state = connected_folder(_series("Gone", {"anilist": 30001}))
    _chapters(state, "Gone", "6", "7")
    _snapshot(state, "Gone", "anilist", 30001, "CURRENT", 5)
    state.save()
    assert run_cli("read", "Gone", "6") == 0
    assert run_cli("read", "Gone", "7") == 0
    assert remote.kinds == [("anilist", "entry")] and remote.bodies == []
    out, _err = _out(capsys)
    assert "AniList: Gone: no longer on your list; not sent." in out
    assert "AniList: Gone: queued (needs `memanga tracker sync`)." in out
    mark = _mark(cfg_dir, "Gone", "anilist")
    assert (mark["state"], mark["last_error"]) == ("needs_attention", "not_on_list")


def test_the_hooks_drain_automatically_without_consents(run_cli, remote, reading,
                                                        monkeypatch):
    from memanga.trackers import sync
    calls = []
    real = sync.drain

    def spy(config, state, mode, **kwargs):
        calls.append((mode, kwargs))
        return real(config, state, mode, **kwargs)
    monkeypatch.setattr(sync, "drain", spy)
    assert run_cli("read", "Reading", "41") == 0
    assert run_cli("check") == 0
    (read_mode, read_kwargs), (check_mode, check_kwargs) = calls
    assert read_mode == check_mode == sync.AUTO
    assert read_kwargs == {"pairs": [("Reading", "anilist"), ("Reading", "mal")],
                           "limits": sync.READ_LIMITS}
    assert check_kwargs == {"limits": sync.CHECK_LIMITS}


def _raise(error):
    def fail(*args, **kwargs):
        raise error
    return fail


def test_a_fault_while_marking_keeps_the_read_set(run_cli, cfg_dir, remote, reading,
                                                  monkeypatch, capsys):
    from memanga.trackers import sync
    monkeypatch.setattr(sync, "mark_finished", _raise(RuntimeError("sentinel-detail")))
    assert run_cli("read", "Reading", "41") == 0
    out, err = _out(capsys)
    assert "Tracker update not queued (internal error: RuntimeError)." in err
    assert "sentinel-detail" not in out + err
    assert "41" in _state(cfg_dir).get_read_chapters("Reading")
    assert remote.kinds == []


@pytest.mark.parametrize("error, code", [
    (RuntimeError("sentinel-detail"), 0),
    ("save", 1),
    (KeyboardInterrupt(), 130),
], ids=["internal", "save-error", "ctrl-c"])
def test_a_fault_in_the_drain_after_read(run_cli, cfg_dir, remote, reading, monkeypatch,
                                         capsys, error, code):
    from pathlib import Path

    from memanga.persist import SaveError
    from memanga.trackers import sync
    if error == "save":
        error = SaveError(Path("state.json"), OSError(28, "No space left on device"))
    monkeypatch.setattr(sync, "drain", _raise(error))
    assert run_cli("read", "Reading", "41") == code
    out, err = _out(capsys)
    assert "41" in _state(cfg_dir).get_read_chapters("Reading")
    mark = _mark(cfg_dir, "Reading", "anilist")
    assert (mark["state"], mark["attempts"]) == ("pending", 0)
    assert "sentinel-detail" not in out + err
    if code == 0:
        assert ("Tracker update not sent (internal error: RuntimeError); it stays "
                "queued.") in err


@pytest.mark.parametrize("count, word, text", [
    (1, "series", "1 series"),
    (2, "series", "2 series"),
    (2, "series link", "2 series links"),
    (1, "day", "1 day"),
    (2, "day", "2 days"),
])
def test_plural(count, word, text):
    # "series" is its own plural.
    assert cli_trackers._plural(count, word) == text
