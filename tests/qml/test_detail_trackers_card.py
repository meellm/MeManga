"""The series page's Trackers card at 1100 x 750 in the
dark theme: its place between the sources card and Edit/Remove, its two
rows and their buttons, its geometry, and the focus going back to the
pressed button when the tracker dialog closes. The state is real; the
tracker service and the search are fakes. Titles and ids are invented."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import chapters, install
from .test_edit_series_dialog import wait_dialog
from .test_library_shelf import _activate, _click, _laid_out, _scene
from .test_settings_general import _focused
from .test_settings_trackers import Service

TITLE = "Berserk"
MAL_ID = 40001
LIBRARY = [
    {"title": TITLE, "status": "reading", "author": "Kentaro Miura",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}],
     "trackers": {"mal": {"id": MAL_ID}}},
]


class LinkService(Service):
    """The account fake with the link jobs."""

    busy = False

    def link(self, title, provider, text, replace_id=None):
        return self._new("link", title, provider, text, replace_id)

    def unlink(self, title, provider):
        return self._new("unlink", title, provider)

    def search(self, provider, text):
        return self._new("search", provider, text)


@pytest.fixture
def links(quick_services, tmp_path):
    """The series page of Berserk (linked to MyAnimeList, AniList
    connected) and the tracker view-model over the same config and state,
    installed before the window is built; the dark theme."""
    from memanga.gui.quick.core.tracker_requests import TrackerRequests
    from memanga.gui.quick.seams.tracker_matches import Match
    from quick_fakes import FakeTrackerMatches
    from memanga.gui.quick.viewmodels.trackers import TrackersViewModel
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters(TITLE, chapters(*range(1, 13)))
    state.trackers.connect_account("anilist", 515151, "Sentinel Name",
                                   connection_id="a" * 32, auth_state="ok")
    series = install(quick_services, state, LIBRARY)
    service, toasts, opened = LinkService(), [], []
    matches = FakeTrackerMatches([Match(TITLE, "Manga · 12 chapters", ref="30001"),
                                  Match(f"{TITLE} (Light Novel)", "Light novel", ref="30002")])
    controller = SimpleNamespace(
        config=series.controller.config, state=state, events=series.controller.events,
        trackers=service, tracker_requests=TrackerRequests(service),
        notifier=SimpleNamespace(add=lambda *a, **k: None),
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind)),
        on_reload=lambda method, order=0: None)
    quick_services.tracker_accounts.close()
    vm = TrackersViewModel(controller, quick_services.dialogs, None, open_url=opened.append,
                           matches=matches)
    quick_services.tracker_accounts = vm
    series.vm.set_tracker_links(vm.links_flow())
    quick_services.appearance.setTheme("dark")

    def deliver(rid=None):
        for each in ([rid] if rid is not None else list(service.mail)):
            controller.tracker_requests.on_request({"request": each})

    # The flows from Python, not through QObject-typed property reads.
    yield SimpleNamespace(vm=vm, flow=vm._links, connect=vm._connect, series=series,
                          state=state, config=series.controller.config, service=service,
                          matches=matches, toasts=toasts, opened=opened, deliver=deliver)
    quick_services.dialogs.close_all()
    vm.close()
    series.vm.close()


def show_page(qtbot, links, quick_window, find):
    """The series page shown and laid out; its Trackers card."""
    links.series.nav.openDetail(TITLE)
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    page = find(quick_window.window, "page_detail")
    card = find(page, "detailTrackers")
    qtbot.waitUntil(lambda: card.property("width") > 0 and card.property("height") > 0,
                    timeout=2000)
    return page, card


def _closed(dialog):
    """The dialog is hidden, or already gone with its request."""
    from shiboken6 import isValid

    return not isValid(dialog) or dialog.property("visible") is False


def open_dialog(qtbot, quick_window, find, named_items, reveal, links, provider):
    """The tracker dialog opened from the card's button for ``provider``
    (the card starts below the window at 1100 x 750)."""
    page, card = show_page(qtbot, links, quick_window, find)
    _activate(qtbot, quick_window)
    button = row_button(named_items, card, provider)
    _laid_out(quick_window)
    reveal(button)
    _click(quick_window, button)
    dialog = wait_dialog(qtbot, quick_window, find, "trackerLoader", "trackerDialog")
    return page, button, dialog


def _named(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def row_button(named_items, card, provider):
    return _named(named_items, card, "trackerOpen_" + provider)


# 17
def test_the_card_sits_between_sources_and_the_actions(qtbot, links, quick_window, find,
                                                       named_items, assert_quiet):
    page, card = show_page(qtbot, links, quick_window, find)
    sources = find(page, "sourcesCard")
    actions = find(page, "detailActions")
    assert _scene(sources).y() + sources.property("height") < _scene(card).y()
    assert _scene(card).y() + card.property("height") < _scene(actions).y()
    anilist = _named(named_items, card, "trackerRow_anilist")
    mal = _named(named_items, card, "trackerRow_mal")
    assert _scene(anilist).y() < _scene(mal).y()
    assert row_button(named_items, card, "anilist").property("text") == "Link"
    assert row_button(named_items, card, "mal").property("text") == "Manage"
    subs = [s.property("text") for s in named_items(card, "trackerSub")]
    assert subs == ["Not linked", "Linked · account not connected"]


def test_a_button_follows_its_row(qtbot, links, quick_window, find, named_items):
    _page, card = show_page(qtbot, links, quick_window, find)
    button = row_button(named_items, card, "anilist")
    entry = links.config.values["manga"][0]
    entry["trackers"] = {"anilist": {"id": 30001}, "mal": {"id": MAL_ID}}
    links.flow.watch(TITLE)
    qtbot.waitUntil(lambda: button.property("text") == "Manage", timeout=2000)


def test_a_press_opens_the_dialog_for_that_tracker(qtbot, links, quick_window, find,
                                                   named_items, reveal):
    _page, _button, dialog = open_dialog(qtbot, quick_window, find, named_items, reveal,
                                         links, "anilist")
    assert links.vm.step == "link_pick"
    assert find(dialog, "dialogTitle").property("text") == "Link to AniList"
    assert links.matches.finds == [("anilist", TITLE, 12)]


# 18
def test_the_card_keeps_its_measures(qtbot, links, quick_window, find, named_items):
    page, card = show_page(qtbot, links, quick_window, find)
    column = find(page, "detailCover")
    assert card.property("width") == pytest.approx(column.property("width"), abs=1)
    heading = find(card, "trackersHeading")
    assert _scene(heading).x() - _scene(card).x() == pytest.approx(18, abs=2)
    assert _scene(heading).y() - _scene(card).y() == pytest.approx(16, abs=2)
    button = row_button(named_items, card, "anilist")
    assert button.property("height") == pytest.approx(25, abs=2)
    row = _named(named_items, card, "trackerRow_anilist")
    assert row.property("height") == pytest.approx(34, abs=3)
    right = _scene(card).x() + card.property("width")
    assert _scene(button).x() + button.property("width") == pytest.approx(right - 18, abs=2)
    mal = _named(named_items, card, "trackerRow_mal")
    assert _scene(mal).y() - (_scene(row).y() + row.property("height")) == \
        pytest.approx(10, abs=1)
    bottom = _scene(mal).y() + mal.property("height")
    assert _scene(card).y() + card.property("height") - bottom == pytest.approx(16, abs=2)


# 19
def test_the_focus_returns_to_the_pressed_button(qtbot, links, quick_window, find,
                                                 named_items, reveal):
    _page, button, dialog = open_dialog(qtbot, quick_window, find, named_items, reveal,
                                        links, "mal")
    assert links.vm.step == "link_manage"
    _click(quick_window, find(dialog, "trackerDone"))
    loader = find(quick_window.window, "trackerLoader")
    # Each request has its own dialog: closed, it goes with its request.
    qtbot.waitUntil(lambda: loader.property("item") is None and _closed(dialog), timeout=2000)
    qtbot.waitUntil(lambda: _focused(quick_window) == "trackerOpen_mal", timeout=2000)
    assert button.property("activeFocus") is True
