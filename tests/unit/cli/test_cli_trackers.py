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
    """Replies for requests made by any session; records each call."""

    def __init__(self):
        self.replies = []
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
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
    assert termios.tcgetattr(slave) == before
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
    assert termios.tcgetattr(slave) == before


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
    assert termios.tcgetattr(slave) == before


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
    assert termios.tcgetattr(slave) == before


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
    assert "chapters after 40 will download" in capsys.readouterr().out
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
