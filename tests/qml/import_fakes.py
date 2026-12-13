"""Fakes for the import dialog's tests: the engine's import session over
lists made in memory (both trackers connected with sentinel accounts),
the tracker service's import requests and the view-model over them.
Titles and ids are invented; nothing is fetched."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from .test_settings_kindle import Events
from .test_settings_trackers import Accounts, Service, connected

NOW = datetime(2026, 11, 29, 3, 10, tzinfo=timezone.utc)
CIDS = {"anilist": "a" * 32, "mal": "b" * 32}
SOURCE = "https://mangadex.org/title/abc/example"
LOCAL = (
    {"title": "Bound", "sources": [], "trackers": {"anilist": {"id": 1}}},
    {"title": "Match Me", "status": "on-hold", "mode": "auto",
     "sources": [{"url": SOURCE, "source": "mangadex.org"}]},
    {"title": "Twice A", "sources": []},
    {"title": "twice-a", "sources": []},
)
# (media id, status, progress, total, title, MyAnimeList id)
REMOTE = (
    (1, "CURRENT", 0, None, "Bound", None),
    (2, "CURRENT", 50, None, "Match me!", None),
    (3, "CURRENT", 0, None, "Twice A", None),
    (4, "CURRENT", 7, 120, "Blue Lock", None),
    (6, "PLANNING", 0, None, "Kagurabachi", None),
    (7, "DROPPED", 4, None, "Gone", None),
    (10, "CURRENT", 3, None, "Merged", 700),
)
# The MyAnimeList entries (the same shape).
REMOTE_MAL = ((700, "reading", 5, None, "Merged", None),)
LINKED, CHOICE, NEW, MERGED = "anilist:1", "anilist:3", "anilist:4", "anilist:10+mal:700"


def remote(count=0):
    """:data:`REMOTE`, then ``count`` more series being read."""
    extra = tuple((100 + n, "CURRENT", n + 1, None, f"Series {n:03d}", None)
                  for n in range(count))
    return REMOTE + extra


def make_session(root, items=REMOTE, manga=LOCAL):
    """The engine's session over AniList entries ``items`` and
    :data:`REMOTE_MAL`."""
    from memanga.config import Config
    from memanga.gui import tracker_import as ti
    from memanga.state import State
    from memanga.trackers.importer import Fetched
    from memanga.trackers.model import ListItem, MangaList, MediaInfo, RemoteEntry

    config = Config(config_dir=root)
    config.set("manga", copy.deepcopy(list(manga)))
    config.save()
    state = State(config_dir=root)
    for n, provider in enumerate(("anilist", "mal")):
        state.trackers.connect_account(provider, 424242 + n, "sentinel-reader-name",
                                       connection_id=CIDS[provider], auth_state="ok")
    def entries(provider, rows, fmt):
        return MangaList(tuple(
            ListItem(RemoteEntry(provider, media, status, progress, total, False, None,
                                 media + 5000),
                     MediaInfo(titles=(title,), mal_id=mal_id, format=fmt))
            for media, status, progress, total, title, mal_id in rows))

    fetched = Fetched({"anilist": entries("anilist", items, "MANGA"),
                       "mal": entries("mal", REMOTE_MAL, "manga")}, dict(CIDS))
    return config, state, ti.make_session(config, state, fetched, NOW)


class ImportService(Service):
    """The service's import requests besides the account ones."""

    def __init__(self):
        super().__init__()
        self.sessions = {}
        self.apply_answer = True

    def import_fetch(self, providers):
        return self._new("import_fetch", list(providers))

    def import_session(self, rid):
        return self.sessions.get(rid)

    def import_apply(self, rid):
        self.calls.append(("import_apply", rid))
        return self.apply_answer


class Wrapped:
    """The session, with some methods answered by the test."""

    def __init__(self, session, /, **answers):
        self._session = session
        self.__dict__.update(answers)

    def __getattr__(self, name):
        return getattr(self._session, name)


def bring(qtbot, item):
    """Scrolls the dialog body that holds ``item`` the least distance that
    shows it and waits until it is in view: a click lands only on what the
    window shows."""
    from PySide6.QtCore import QPointF

    body = item.parentItem()
    while body is not None and body.objectName() != "dialogBody":
        body = body.parentItem()
    assert body is not None, "no dialog body holds " + item.objectName()

    def span():
        top = item.mapToItem(body, QPointF(0, 0)).y()
        return top, top + item.height()

    top, bottom = span()
    offset, height = body.property("contentY"), body.height()
    most = max(0.0, body.property("contentHeight") - height)
    target = offset
    if top < 0:
        target = max(0.0, offset + top - 8)
    elif bottom > height:
        target = min(most, offset + bottom + 8 - height)
    body.setProperty("contentY", target)
    qtbot.waitUntil(lambda: span()[0] >= -0.5 and span()[1] <= height + 0.5, timeout=2000)


class Trackers:
    """``App.trackers`` as the import sees it: no tracker dialog open."""

    def __init__(self):
        self.connects = []
        self.asked = 0

    def may_open(self):
        return True

    def connectAccount(self, provider):  # noqa: N802 (the slot's name)
        self.connects.append(provider)

    def ask_status_again(self):
        self.asked += 1


def install(quick_services, root, items=REMOTE, blocks=("anilist",)):
    """The import view-model over a fake service, in place of the one the
    services were made with (before the window is built); the dark
    theme."""
    from memanga.gui.quick.core.tracker_requests import TrackerRequests
    from memanga.gui.quick.seams.add_by_name import FakeAddByName
    from memanga.gui.quick.viewmodels.tracker_import import TrackerImportViewModel

    config, state, session = make_session(root, items)
    events, service, accounts = Events(), ImportService(), Accounts()
    accounts.blocks.update({provider: connected() for provider in blocks})
    toasts = []
    controller = SimpleNamespace(
        config=config, state=SimpleNamespace(trackers=accounts, library=state.library),
        events=events, trackers=service, tracker_requests=TrackerRequests(service),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)))
    trackers = Trackers()
    quick_services.tracker_import.close()
    vm = TrackerImportViewModel(controller, quick_services.dialogs, trackers,
                                quick_services.edit_series.finder,
                                SimpleNamespace(add_by_name=FakeAddByName()))
    quick_services.tracker_import = vm
    quick_services.appearance.setTheme("dark")

    def deliver():
        events.deliver()
        for rid in list(service.mail):
            controller.tracker_requests.on_request({"request": rid})

    def read(answer=None):
        """Answer the open read with the plan."""
        rid = service.last("import_fetch")[-1]
        service.sessions[rid] = answer if answer is not None else session
        service.post(rid, "plan", kind="import", truncated=[])
        deliver()
        return rid

    return SimpleNamespace(vm=vm, session=session, service=service, accounts=accounts,
                           trackers=trackers, toasts=toasts, deliver=deliver, read=read)


@pytest.fixture
def importer(quick_services, tmp_path):
    made = install(quick_services, tmp_path)
    yield made
    quick_services.dialogs.close_all()
    made.vm.close()


@pytest.fixture
def many(quick_services, tmp_path):
    """As :func:`importer`, with 40 more series on the list."""
    made = install(quick_services, tmp_path, remote(40))
    yield made
    quick_services.dialogs.close_all()
    made.vm.close()
