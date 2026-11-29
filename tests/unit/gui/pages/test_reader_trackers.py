"""The reader's completion point sends tracker progress, and nothing else
does (the real window, offscreen).

Requests are faked at the requests boundary and tokens live in an
in-memory keyring; every provider request is checked to come from the
tracker thread, never the Qt thread. Ids, titles and tokens are invented.
"""

from __future__ import annotations

import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.trackers.tokens import Tokens

TITLE = "Reading Here"
IDS = {"anilist": 30001, "mal": 40001}
ACCOUNTS = {"anilist": 717171, "mal": 727272}
CIDS = {"anilist": "1" * 32, "mal": "2" * 32}
ENTRY = {"title": TITLE, "status": "reading", "mode": "manual", "sources": [],
         "reader_mode": "single",
         "trackers": {"anilist": {"id": 30001}, "mal": {"id": 40001}}}


def _reply(payload, status=200):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


class Remote:
    """Both providers' entries for the one series; other hosts get 404."""

    def __init__(self):
        self.progress = {"anilist": 5, "mal": 5}
        self.calls = []
        self.violations = []

    def request(self, method, url, **kwargs):
        host = urlsplit(url).hostname
        if host not in ("graphql.anilist.co", "api.myanimelist.net"):
            return _reply({}, 404)
        thread = threading.current_thread()
        if thread.name != "memanga-tracker" or thread is threading.main_thread():
            self.violations.append(thread.name)
        if host == "graphql.anilist.co":
            provider = "anilist"
            body = kwargs["json"]
            kind = "save" if "SaveMediaListEntry" in body["query"] else "entry"
            sent = dict(body["variables"])
        else:
            provider = "mal"
            kind = "save" if method == "PATCH" else "entry"
            sent = dict(kwargs.get("data") or {})
        self.calls.append((provider, kind, sent))
        if kind == "save":
            self.progress[provider] = int(sent.get("progress",
                                                   sent.get("num_chapters_read")))
        n = self.progress[provider]
        if provider == "anilist":
            record = {"id": 39001, "userId": ACCOUNTS["anilist"], "mediaId": 30001,
                      "status": "CURRENT", "progress": n, "updatedAt": 1_700_000_100,
                      "media": {"id": 30001, "type": "MANGA", "chapters": None}}
            key = "SaveMediaListEntry" if kind == "save" else "MediaList"
            return _reply({"data": {key: record}})
        status = {"status": "reading", "num_chapters_read": n, "is_rereading": False,
                  "updated_at": "2026-11-01T10:00:00+00:00"}
        if kind == "save":
            return _reply(status)
        return _reply({"id": 40001, "num_chapters": 0, "my_list_status": status})

    def writes(self):
        return [(p, sent) for p, kind, sent in self.calls if kind == "save"]


class Keyring:
    def __init__(self):
        self.values = {}

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self.values.pop((service, key), None)


@pytest.fixture
def tracker_home(isolated_home, monkeypatch):
    """A config folder with one linked series at chapter 5 on both
    trackers, both connected; requests and the keyring are faked. Listed
    before ``app_window`` so the window reads it."""
    from memanga.config import Config
    from memanga.state import State
    from memanga.trackers import http, tokens
    from memanga.trackers.model import RemoteEntry, snapshot_record
    from memanga.trackers.tokens import TokenStore

    root = isolated_home / ".config" / "memanga"
    config = Config(config_dir=root)
    config.set("gui.network_check", False)
    config.set("gui.auto_check", False)
    config.set("gui.mangadex_cover_fallback", False)
    config.set("manga", [dict(ENTRY)])
    config.save()
    state = State(config_dir=root)
    for provider in ("anilist", "mal"):
        state.trackers.connect_account(provider, ACCOUNTS[provider], "sentinel-name",
                                       connection_id=CIDS[provider], auth_state="ok")
        entry = RemoteEntry(provider, IDS[provider],
                            "CURRENT" if provider == "anilist" else "reading", 5)
        state.trackers.set_snapshot(TITLE, provider,
                                    snapshot_record(entry, "2026-11-28T10:00:00+00:00"))
    state.save()
    keyring = Keyring()
    monkeypatch.setattr(tokens, "_system_keyring", lambda: keyring)
    store = TokenStore(root)
    store.save("anilist", CIDS["anilist"], Tokens("sentinel.window.token"))
    store.save("mal", CIDS["mal"], Tokens("sentinel-window-access", "sentinel-window-refresh"))
    remote = Remote()
    monkeypatch.setattr(requests, "Session",
                        lambda: SimpleNamespace(request=remote.request, close=lambda: None))
    monkeypatch.setattr(http, "_shared", {})
    monkeypatch.setattr(http, "MIN_INTERVAL", {})
    return SimpleNamespace(root=root, remote=remote)


def _open(app_window, make_cbz, chapter):
    """A downloaded three-page chapter, opened in the reader."""
    entry = next(m for m in app_window.config.get("manga") if m["title"] == TITLE)
    folder = Path(app_window.config.download_dir) / TITLE
    folder.mkdir(parents=True, exist_ok=True)
    cbz = make_cbz(pages=3, name=f"ch{chapter}.cbz")
    (folder / f"{TITLE} - Chapter {chapter}.cbz").write_bytes(cbz.read_bytes())
    app_window.app_state.add_downloaded_chapter(TITLE, chapter)
    app_window.show_page("reader", manga=entry, chapter=chapter)
    reader = app_window._pages["reader"]
    assert reader._view_mode == "single" and len(reader._images) == 3
    return reader


def test_reaching_the_last_page_sends_the_chapter_once(tracker_home, app_window, qtbot,
                                                       make_cbz):
    remote = tracker_home.remote
    reader = _open(app_window, make_cbz, "6")
    reader._go_to_page(2)  # the last page: the reader's completion point
    assert "6" in app_window.app_state.get_read_chapters(TITLE)
    qtbot.waitUntil(lambda: len(remote.writes()) == 2, timeout=10000)
    assert remote.writes() == [("anilist", {"mediaId": 30001, "progress": 6}),
                               ("mal", {"num_chapters_read": "6"})]
    assert [kind for _p, kind, _s in remote.calls] == ["entry", "save", "entry", "save"]
    assert remote.violations == []


def test_reopening_a_finished_chapter_sends_nothing(tracker_home, app_window, qtbot,
                                                    make_cbz, monkeypatch):
    remote = tracker_home.remote
    reader = _open(app_window, make_cbz, "6")
    reader._go_to_page(2)
    qtbot.waitUntil(lambda: len(remote.writes()) == 2, timeout=10000)
    asked = []
    monkeypatch.setattr(app_window.trackers, "chapter_finished",
                        lambda *a, **k: asked.append(a) or True)
    app_window.show_page("library")
    reader = _open(app_window, make_cbz, "6")
    reader._go_to_page(2)
    qtbot.wait(300)
    assert asked == [] and len(remote.calls) == 4


def test_opening_moving_downloading_and_navigating_send_nothing(tracker_home, app_window,
                                                                qtbot, make_cbz,
                                                                monkeypatch):
    remote = tracker_home.remote
    asked = []
    monkeypatch.setattr(app_window.trackers, "chapter_finished",
                        lambda *a, **k: asked.append(a) or True)
    for chapter in ("5", "7"):
        _open(app_window, make_cbz, chapter)
    reader = _open(app_window, make_cbz, "6")
    reader._go_to_page(1)  # moving within the chapter, not to its end
    app_window.app_state.set_reading_progress(TITLE, "6")
    app_window.events.publish("download_complete", {"title": TITLE, "chapter": "8"})
    reader._go_next_chapter()
    reader._go_prev_chapter()
    qtbot.wait(300)
    assert asked == [] and remote.calls == []
    state = json.loads(json.dumps(app_window.app_state.get("manga")))
    assert '"pending"' not in json.dumps(state)
    assert app_window.app_state.get_read_chapters(TITLE) == []
