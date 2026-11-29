"""The Trackers block, Link, Unlink, Choose source and the Auto starting
point on a series' Detail page, in the real window, offscreen (six
windows).

The providers are the engine tests' fake at the requests boundary, guarded
so that any request must come from the tracker thread; tokens live in an
in-memory keyring with the same guard. Nothing on Detail may use either.
The source search is a fake at ``get_scraper``; checks, downloads, chapter
counts, covers and pings are recorded and never run. After the fixture's
one normal show of the main window, the tests send keys and clicks. Ids,
titles and names are invented.
"""

from __future__ import annotations

import gc
import json
import threading
from types import SimpleNamespace

import pytest
import requests
import yaml

from memanga.gui import tracker_service as ts
from memanga.gui import tracker_texts as tt
from memanga.trackers import importer
from memanga.trackers.model import ANILIST, MAL, PROVIDERS, RemoteEntry, snapshot_record
from memanga.trackers.tokens import Tokens

from test_trackers_sync import (
    ACCOUNT_IDS,
    ACCOUNT_NAME,
    ANILIST_TOKEN,
    CIDS,
    FETCHED,
    MAL_CLIENT,
    MAL_TOKENS,
)

from ..components.test_source_chooser import finished_sweep, item_point, spy
from ..components.test_tracker_import_dialog import (
    MANGAPILL, Sources, click, focused, key, show_window, tab_to, visible_tops,
)
from ..test_tracker_sync_requests import GuardedKeyring, GuardedTrackers

DROPPED = "Dropped Along"
TARGET = "Read Along"
OWNED = "Owned One"
FREE_AUTO = "Free Auto"
SOURCED = "Sourced One"
OWNED_URL = "https://mangapill.com/manga/9009/owned-one"
SOURCED_URL = "https://mangapill.com/manga/9010/sourced-one"
PICKED_URL = "https://mangapill.com/manga/9011/dropped-along"
OTHER_URL = "https://mangapill.com/manga/9012/dropped-along-again"
LIBRARY = [
    {"title": DROPPED, "status": "plan", "mode": "manual", "sources": [],
     "trackers": {ANILIST: {"id": 30001}, MAL: {"id": 40001}}},
    {"title": TARGET, "status": "reading", "mode": "manual", "sources": [],
     "trackers": {ANILIST: {"id": 30002}, MAL: {"id": 40002}}},
    {"title": OWNED, "status": "reading", "mode": "manual",
     "sources": [{"url": OWNED_URL, "source": MANGAPILL}],
     "trackers": {ANILIST: {"id": 30009}}},
    {"title": FREE_AUTO, "status": "reading", "sources": []},
    {"title": SOURCED, "status": "reading", "mode": "manual",
     "sources": [{"url": SOURCED_URL, "source": MANGAPILL}]},
]
MARK = {"since": "2026-11-28T10:00:00+00:00", "state": "pending", "attempts": 0}
NOT_RUN = ("check_updates", "download_chapter", "count_chapters", "fetch_cover",
           "ping_sources")


def _snapshot(state, title, provider, media_id, status, progress, total=None):
    remote = RemoteEntry(provider, media_id, status, progress, total, False, None, None)
    state.trackers.set_snapshot(title, provider, snapshot_record(remote, FETCHED))


@pytest.fixture
def detail_home(isolated_home, monkeypatch):
    """Both trackers connected; the library above with stored entries and
    one waiting mark; a fake source sweep. Listed before ``app_window`` so
    the window reads it."""
    from memanga import scrapers, search
    from memanga.config import Config
    from memanga.state import State
    from memanga.trackers import http, tokens
    from memanga.trackers.tokens import TokenStore

    monkeypatch.setattr(ts, "START_DELAY_MS", 10 ** 8)  # no start drain
    root = isolated_home / ".config" / "memanga"
    config = Config(config_dir=root)
    for key_ in ("gui.network_check", "gui.auto_check", "gui.mangadex_cover_fallback",
                 "gui.search_chapter_counts"):
        config.set(key_, False)
    config.set("trackers.mal.client_id", MAL_CLIENT)
    config.set("manga", [json.loads(json.dumps(m)) for m in LIBRARY])
    config.save()
    state = State(config_dir=root)
    for provider in PROVIDERS:
        state.trackers.connect_account(provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                                       connection_id=CIDS[provider], auth_state="ok")
    for title, upto in ((DROPPED, 20), (TARGET, 5), (FREE_AUTO, 40), (SOURCED, 40)):
        state.library.raise_read_elsewhere_upto(title, upto)
    _snapshot(state, DROPPED, ANILIST, 30001, "DROPPED", 20)
    _snapshot(state, DROPPED, MAL, 40001, "dropped", 20)
    _snapshot(state, TARGET, ANILIST, 30002, "CURRENT", 5)
    _snapshot(state, TARGET, MAL, 40002, "reading", 5, 147)
    state.trackers.set_pending(TARGET, MAL, 40002, MARK)
    state.save()
    keyring = GuardedKeyring()
    monkeypatch.setattr(tokens, "_system_keyring", lambda: keyring)
    store = TokenStore(root)
    store.save(ANILIST, CIDS[ANILIST], Tokens(ANILIST_TOKEN))
    store.save(MAL, CIDS[MAL], MAL_TOKENS)
    keyring.strict = True
    keyring_calls = []
    check = keyring._check

    def counted():
        keyring_calls.append(threading.current_thread().name)
        check()
    keyring._check = counted
    fake = GuardedTrackers()
    fake.add(MAL, 40002, "reading", 5, 147)
    fake.add(ANILIST, 30001, "DROPPED", 20)
    home = SimpleNamespace(root=root, fake=fake, keyring=keyring, sources=Sources(),
                           keyring_calls=keyring_calls)
    monkeypatch.setattr(requests, "Session",
                        lambda: SimpleNamespace(request=fake.request, close=lambda: None))
    monkeypatch.setattr(http, "_shared", {})
    monkeypatch.setattr(scrapers, "get_scraper", home.sources.scraper)
    monkeypatch.setattr(search, "compute_search_sources",
                        lambda config: list(home.sources.enabled))
    yield home
    fake.gate.set()
    keyring.gate.set()


@pytest.fixture(autouse=True)
def _no_dialog_outlives_its_test(detail_home, app_window, qtbot):
    yield
    from PySide6.QtWidgets import QApplication

    from memanga.gui.components.source_chooser import SourceChooserDialog
    from memanga.gui.components.tracker_link_dialogs import _LinkRequestDialog

    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, (_LinkRequestDialog, SourceChooserDialog)) and widget.isVisible():
            if isinstance(widget, _LinkRequestDialog):
                widget._rid = None
                widget._started = False
            widget.reject()
    qtbot.wait(50)


@pytest.fixture
def guarded(detail_home, app_window, monkeypatch):
    """Record the worker calls that must not happen, the searches that may,
    the toasts and the cover requests."""
    from memanga.gui.pages import detail as detail_mod

    found = SimpleNamespace(calls={name: [] for name in NOT_RUN}, toasts=[], covers=[])
    for name in NOT_RUN:
        monkeypatch.setattr(app_window.worker, name,
                            lambda *a, _n=name, **k: found.calls[_n].append((a, k)))
    found.searches = spy(monkeypatch, app_window.worker, "search_manga")
    real_toast = detail_mod.Toast

    def toast(parent, message, kind="info", **kwargs):
        found.toasts.append((message, kind))
        return real_toast(parent, message, kind=kind, **kwargs)
    monkeypatch.setattr(detail_mod, "Toast", toast)
    app_window.events.subscribe("cover_fetch_request", found.covers.append)
    return found


# ── Helpers ─────────────────────────────────────────────────────────────

def files(home):
    return {n: (home.root / n).read_bytes() for n in ("config.yaml", "state.json")}


def disk_entry(home, title):
    data = yaml.safe_load((home.root / "config.yaml").read_text())
    return next(m for m in data["manga"] if m["title"] == title)


def disk_state(home, title):
    return json.loads((home.root / "state.json").read_text())["manga"].get(title, {})


def label_contrast(button):
    """The contrast of a button's label as drawn: its most common colour
    (the fill) against the colour that differs most from it (the text),
    from a render of the button with the styles in effect."""
    from collections import Counter

    from ..theme.test_tokens import _contrast

    image = button.grab().toImage()
    inset = 4  # inside the border
    colours = Counter()
    for y in range(inset, image.height() - inset):
        for x in range(inset, image.width() - inset):
            c = image.pixelColor(x, y)
            colours[(c.red(), c.green(), c.blue())] += 1
    fill = colours.most_common(1)[0][0]
    return max(_contrast(fill, rgb) for rgb in colours)


def nothing_ran(home, guarded, window):
    assert home.fake.calls == [] and home.keyring_calls == []
    assert all(calls == [] for calls in guarded.calls.values()), guarded.calls
    assert guarded.covers == []
    assert not window.trackers.busy and list(window.trackers._jobs) == []
    assert home.fake.violations == [] and home.keyring.violations == []


def open_detail(window, qtbot, title):
    entry = next(m for m in window.config.get("manga") if m["title"] == title)
    window.show_page("detail", manga=entry)
    page = window._pages["detail"]
    qtbot.waitUntil(lambda: page._tracker_block is not None
                    and page._tracker_block.isVisible(), timeout=5000)
    qtbot.wait(50)
    return page


def block_line(page, provider):
    return page._tracker_block.rows[provider].line.text()


def block_state(page, provider):
    return page._tracker_block.rows[provider].state.text()


def press(button, qtbot):
    """Space on ``button``, reached by Tab while the main window is the
    active one. Offscreen no window manager hands the activation back
    after a dialog closes, so after one the key goes to the button."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    assert button.isVisible() and button.isEnabled()
    if QApplication.activeWindow() is button.window():
        tab_to(button, qtbot)
    key(button, Qt.Key.Key_Space)


def window_focus(window):
    """The control the main window gives the focus to (asked without
    asking for an active window)."""
    from PySide6.QtWidgets import QApplication

    assert QApplication.activeModalWidget() is None
    assert QApplication.activeWindow() in (None, window)
    return window.focusWidget()


def open_dialog(page, qtbot, provider, action):
    from PySide6.QtWidgets import QApplication

    press(page._tracker_block.button(provider, action), qtbot)
    qtbot.waitUntil(lambda: page._tracker_dialog is not None
                    and page._tracker_dialog.isVisible(), timeout=5000)
    dialog = page._tracker_dialog
    # The platform activates a newly shown dialog; the focus is asked for
    # only once it has (nothing here activates it).
    qtbot.waitUntil(lambda: QApplication.activeWindow() is dialog, timeout=5000)
    assert visible_tops() == {page.window(), dialog}
    return dialog


def type_in(field, text):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    key(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(field, text)


def link_by_keyboard(dialog, qtbot, text):
    from PySide6.QtCore import Qt

    assert focused() is dialog.field
    type_in(dialog.field, text)
    key(dialog.field, Qt.Key.Key_Return)


def closed(page, qtbot, dialog):
    qtbot.waitUntil(lambda: page._tracker_dialog is None, timeout=10000)
    qtbot.wait(50)
    assert visible_tops() == {page.window()}


def back_to_enter(dialog, qtbot, sentence):
    qtbot.waitUntil(lambda: dialog.step == "enter" and dialog.message.isVisible(),
                    timeout=10000)
    assert dialog.message.text() == sentence
    assert focused() is dialog.field and dialog.field.text()


def visible_labels(widget):
    from PySide6.QtWidgets import QLabel
    return [lbl for lbl in widget.findChildren(QLabel) if lbl.isVisible()]


def whole(widget, viewport):
    """Every visible label and button of ``widget`` shows all of its text
    inside the page's width."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QPushButton

    for label in visible_labels(widget):
        left = label.mapTo(viewport, QPoint(0, 0)).x()
        assert left >= 0 and left + label.width() <= viewport.width(), label.text()
        if label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
        else:
            assert label.fontMetrics().horizontalAdvance(label.text()) <= label.width()
    for button in widget.findChildren(QPushButton):
        if button.isVisible():
            assert button.width() >= button.sizeHint().width(), button.text()
            assert button.accessibleName(), button.text()


def tab_sequence(start, count):
    from PySide6.QtCore import Qt
    tab = (Qt.FocusPolicy.TabFocus, Qt.FocusPolicy.StrongFocus, Qt.FocusPolicy.WheelFocus)
    seen, widget = [], start
    while len(seen) < count:
        widget = widget.nextInFocusChain()
        assert widget is not start, "focus chain ended early"
        if widget.focusPolicy() in tab and widget.isVisible() and widget.isEnabled():
            seen.append(widget)
    return seen


def shown_buttons(page):
    block = page._tracker_block
    return [block.button(p, a) for p in PROVIDERS for a in ("link", "open", "unlink")
            if not block.button(p, a).isHidden()]


def library_updates(window):
    seen = []
    window.events.subscribe("library_updated", seen.append)
    return seen


def bus_events(window, qtbot):
    """The three events the page listens to, as the service sends them."""
    window.events.publish("library_updated", {"action": "tracker_link", "title": TARGET})
    window.events.publish(ts.EVENT_FINISHED, {
        "reason": "timer", "title": None, "skipped": None, "error": None,
        "pairs": [], "summary": {}, "next_due": None})
    window.events.publish(ts.EVENT_ACCOUNTS_CHANGED,
                          {"provider": MAL, "change": "disconnected"})
    qtbot.wait(150)


# ── the block ───────────────────────────────────────────────────────

def test_the_block_shows_what_is_stored_and_asks_no_tracker(
        detail_home, app_window, guarded, qtbot):
    from PySide6.QtWidgets import QLabel

    show_window(app_window, qtbot, size=(900, 600))
    page = open_detail(app_window, qtbot, DROPPED)
    block = page._tracker_block
    assert page._status_combo.text().strip() == "Plan to read"
    for provider in PROVIDERS:
        line = block_line(page, provider)
        assert line.startswith(f"{tt.label(provider)}: Dropped · chapter 20 · read from "
                               f"{tt.label(provider)} on "), line
        assert block_state(page, provider) == "Up to date."
    assert block.hint.text() == tt.SYNC_HINT
    stats = page._stats_label.text()
    assert stats.startswith("Downloaded: 0 chapters") and stats.endswith("Read to chapter 20")
    assert "Last: Ch. 20" not in stats
    assert tt.NO_SOURCE_CHAPTERS in [lbl.text() for lbl in visible_labels(page)]
    assert page._choose_source_btn.isVisible()
    assert page._choose_source_btn.accessibleName() == tt.CHOOSE_SOURCE_NAME

    # The page fits at 900 × 600: whole labels, named controls, Tab in
    # the order shown.
    viewport = page._scroll.viewport()
    page._scroll.ensureWidgetVisible(block)
    qtbot.wait(50)
    whole(block, viewport)
    buttons = shown_buttons(page)
    assert [b.text() for b in buttons] == [tt.OPEN_LABEL, tt.UNLINK_LABEL] * 2
    assert tab_sequence(buttons[0], len(buttons) - 1) == buttons[1:]
    assert buttons[0].toolTip() == "https://anilist.co/manga/30001"
    assert "https://anilist.co/manga/30001" in buttons[0].accessibleDescription()

    # Refreshed in place by the three events: the same block and buttons,
    # no job. Each sync state the block can show, from what is stored.
    edit = page._edit_btn
    state = app_window.app_state
    state.library.raise_read_elsewhere_upto(DROPPED, 25)
    app_window.events.publish("library_updated", {"action": "tracker_link", "title": DROPPED})
    qtbot.waitUntil(lambda: block_state(page, ANILIST) == "25 here, 20 there. Not sent.")
    state.trackers.set_pending(DROPPED, ANILIST, 30001, MARK)
    app_window.events.publish(ts.EVENT_FINISHED, {
        "reason": "timer", "title": None, "skipped": None, "error": None,
        "pairs": [], "summary": {}, "next_due": None})
    qtbot.waitUntil(lambda: block_state(page, ANILIST) == "Queued to send.")
    state.trackers.set_pending(DROPPED, ANILIST, 30001,
                               {**MARK, "state": "failed", "last_error": "unreachable"})
    with state._locked() as data:
        data["manga"][DROPPED]["tracker_sync"][MAL]["remote_status"] = 7
    state.trackers.disconnect(ANILIST)
    app_window.events.publish(ts.EVENT_ACCOUNTS_CHANGED,
                              {"provider": ANILIST, "change": "disconnected"})
    qtbot.waitUntil(lambda: block_line(page, ANILIST).endswith("AniList is not connected."))
    assert block_line(page, MAL) == (
        "MyAnimeList: linked (id 40001). The stored details cannot be read.")
    assert block_state(page, ANILIST) == "" and block_state(page, MAL) == ""
    assert page._tracker_block is block and page._edit_btn is edit

    # The other series: a total, a waiting mark, nothing read yet.
    page = open_detail(app_window, qtbot, TARGET)
    assert block_line(page, MAL).startswith("MyAnimeList: Reading · chapter 5 of 147 · ")
    assert block_state(page, MAL) == "Queued to send."
    # AniList was disconnected above: its line says so, not what was stored.
    assert block_line(page, ANILIST) == (
        "AniList: linked (id 30002). AniList is not connected.")
    page = open_detail(app_window, qtbot, SOURCED)
    for provider in PROVIDERS:
        assert block_line(page, provider) == f"{tt.label(provider)}: not linked"
        assert not page._tracker_block.rows[provider].state.isVisible()
    assert [b.text() for b in shown_buttons(page)] == [tt.LINK_LABEL] * 2
    assert not page._tracker_block.hint.isVisible()

    secrets = (ACCOUNT_NAME, str(ACCOUNT_IDS[ANILIST]), str(ACCOUNT_IDS[MAL]),
               CIDS[ANILIST], CIDS[MAL])
    texts = [lbl.text() for lbl in page.findChildren(QLabel)]
    assert not any(s in t for s in secrets for t in texts)
    nothing_ran(detail_home, guarded, app_window)


# ── Link ────────────────────────────────────────────────────────────

def test_link_by_keyboard_offline(detail_home, app_window, guarded, qtbot, theme, qapp):
    show_window(app_window, qtbot)
    updates = library_updates(app_window)
    page = open_detail(app_window, qtbot, SOURCED)
    dialog = open_dialog(page, qtbot, ANILIST, "link")
    assert dialog.intro.text() == tt.link_intro(ANILIST)
    assert dialog.field.accessibleName() == "AniList id or page address"
    assert not dialog.link_btn.isEnabled()
    before = files(detail_home)
    for text, sentence in (
        ("https://myanimelist.net/manga/40001",
         "That address is on MyAnimeList; give the AniList page or id."),
        ("https://anilist.co/anime/30001",
         "That is an anime page; give the AniList manga page."),
        ("http://anilist.co/manga/30001", "Use the https address of the AniList page."),
        ("read along",
         "Expected the AniList id of the series, or the address of its AniList manga page."),
        ("30009", "That AniList entry is already linked to ‘Owned One’. Unlink it there first."),
    ):
        link_by_keyboard(dialog, qtbot, text)
        back_to_enter(dialog, qtbot, sentence)
        assert files(detail_home) == before
    # Link, enabled, has a readable label (dark theme here, light below).
    assert dialog.link_btn.isEnabled() and dialog.link_btn.isVisible()
    assert label_contrast(dialog.link_btn) >= 4.5
    link_by_keyboard(dialog, qtbot, "30010")
    closed(page, qtbot, dialog)
    assert block_line(page, ANILIST) == "AniList: linked (id 30010). Not read from AniList yet."
    assert block_state(page, ANILIST) == "40 here. Not sent."
    assert window_focus(app_window) is page._tracker_block.button(ANILIST, "open")
    assert guarded.toasts[-1] == ("Linked to AniList. Nothing was sent.", "success")
    after = disk_entry(detail_home, SOURCED)
    assert after.pop("trackers") == {ANILIST: {"id": 30010}}
    assert after == next(m for m in LIBRARY if m["title"] == SOURCED)
    assert files(detail_home)["state.json"] == before["state.json"]  # no entry, no mark
    qtbot.waitUntil(lambda: len(updates) == 1)
    assert updates == [{"action": "tracker_link", "title": SOURCED}]

    # MyAnimeList by its page address.
    dialog = open_dialog(page, qtbot, MAL, "link")
    link_by_keyboard(dialog, qtbot, "https://www.myanimelist.net/manga/40010/sourced-one")
    closed(page, qtbot, dialog)
    assert disk_entry(detail_home, SOURCED)["trackers"] == {
        ANILIST: {"id": 30010}, MAL: {"id": 40010}}

    # Linked meanwhile (as from a second window of the same library) to
    # the same id: said so, files unchanged; to another id: asked first.
    from memanga.trackers.model import set_binding
    page = open_detail(app_window, qtbot, FREE_AUTO)
    dialog = open_dialog(page, qtbot, ANILIST, "link")
    app_window.config.update_manga(FREE_AUTO, lambda e: set_binding(e, ANILIST, 30020))
    before = files(detail_home)
    link_by_keyboard(dialog, qtbot, "30020")
    closed(page, qtbot, dialog)
    assert guarded.toasts[-1] == ("Already linked to that AniList entry.", "success")
    assert files(detail_home) == before

    app_window.config.update_manga(FREE_AUTO, lambda e: e.pop("trackers"))
    page = open_detail(app_window, qtbot, FREE_AUTO)
    dialog = open_dialog(page, qtbot, MAL, "link")
    app_window.config.update_manga(FREE_AUTO, lambda e: set_binding(e, MAL, 40020))
    state = app_window.app_state
    _snapshot(state, FREE_AUTO, MAL, 40020, "reading", 12)
    state.trackers.set_pending(FREE_AUTO, MAL, 40020, MARK)
    state.save()
    before = files(detail_home)
    link_by_keyboard(dialog, qtbot, "40021")
    qtbot.waitUntil(lambda: dialog.step == "replace", timeout=10000)
    assert dialog.question.text() == tt.replace_question(FREE_AUTO, MAL, 40020, 40021)
    assert focused() is dialog.back_btn
    from PySide6.QtCore import Qt
    key(dialog.back_btn, Qt.Key.Key_Space)
    assert dialog.step == "enter" and files(detail_home) == before
    link_by_keyboard(dialog, qtbot, "40021")
    qtbot.waitUntil(lambda: dialog.step == "replace", timeout=10000)
    tab_to(dialog.replace_btn, qtbot)
    key(dialog.replace_btn, Qt.Key.Key_Space)
    closed(page, qtbot, dialog)
    assert guarded.toasts[-1] == ("Link replaced. Nothing was sent.", "success")
    entry = disk_entry(detail_home, FREE_AUTO)
    assert entry["trackers"] == {MAL: {"id": 40021}}
    assert (entry["status"], entry.get("mode"), entry["sources"]) == ("reading", None, [])
    assert MAL not in (disk_state(detail_home, FREE_AUTO).get("tracker_sync") or {})
    assert block_line(page, MAL) == (
        "MyAnimeList: linked (id 40021). Not read from MyAnimeList yet.")
    # A mark for the old id, set late, is not read for the new link.
    state.trackers.set_pending(FREE_AUTO, MAL, 40020, MARK)
    app_window.events.publish("library_updated", {"action": "x", "title": FREE_AUTO})
    qtbot.wait(150)
    assert block_state(page, MAL) == "40 here. Not sent."

    # In the light theme too, on a dialog made after the switch.
    from PySide6.QtCore import Qt
    theme.set_theme("light", qapp)
    dialog = open_dialog(page, qtbot, ANILIST, "link")
    type_in(dialog.field, "30040")
    assert dialog.link_btn.isEnabled() and dialog.link_btn.isVisible()
    assert label_contrast(dialog.link_btn) >= 4.5
    key(dialog, Qt.Key.Key_Escape)
    closed(page, qtbot, dialog)
    nothing_ran(detail_home, guarded, app_window)


# ── Unlink and Open page ────────────────────────────────────────────

def test_unlink_asks_and_open_page_hands_over_the_built_address(
        detail_home, app_window, guarded, qtbot, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QDesktopServices

    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl",
                        staticmethod(lambda url: opened.append(url.toString()) or True))
    show_window(app_window, qtbot)
    page = open_detail(app_window, qtbot, TARGET)
    before = files(detail_home)

    dialog = open_dialog(page, qtbot, ANILIST, "unlink")
    assert dialog.question.text() == tt.unlink_question(TARGET, ANILIST, False)
    key(dialog.cancel_btn, Qt.Key.Key_Escape)
    closed(page, qtbot, dialog)

    dialog = open_dialog(page, qtbot, MAL, "unlink")
    assert dialog.question.text().endswith(" An update waiting to be sent is dropped.")
    assert focused() is dialog.cancel_btn
    key(dialog.cancel_btn, Qt.Key.Key_Space)
    closed(page, qtbot, dialog)
    assert files(detail_home) == before

    dialog = open_dialog(page, qtbot, MAL, "unlink")
    tab_to(dialog.unlink_btn, qtbot)
    key(dialog.unlink_btn, Qt.Key.Key_Space)
    closed(page, qtbot, dialog)
    assert guarded.toasts[-1] == ("Unlinked from MyAnimeList. Nothing was sent.", "success")
    assert disk_entry(detail_home, TARGET)["trackers"] == {ANILIST: {"id": 30002}}
    assert MAL not in disk_state(detail_home, TARGET)["tracker_sync"]
    assert block_line(page, MAL) == "MyAnimeList: not linked"
    assert window_focus(app_window) is page._tracker_block.button(MAL, "link")

    press(page._tracker_block.button(ANILIST, "open"), qtbot)
    assert opened == ["https://anilist.co/manga/30002"]
    nothing_ran(detail_home, guarded, app_window)


# ── Choose source ───────────────────────────────────────────────────

def test_choose_source_writes_the_source_only(
        detail_home, app_window, guarded, qtbot, monkeypatch):
    from PySide6.QtCore import Qt

    detail_home.sources.hits[MANGAPILL] = [(DROPPED, PICKED_URL),
                                           ("Dropped Along Again", OTHER_URL)]
    show_window(app_window, qtbot)
    page = open_detail(app_window, qtbot, DROPPED)
    before = files(detail_home)
    choose = page._choose_source_btn
    assert "Manual" in choose.accessibleDescription()

    def open_chooser():
        press(page._choose_source_btn, qtbot)
        qtbot.waitUntil(lambda: page._chooser is not None and page._chooser.isVisible(),
                        timeout=5000)
        assert visible_tops() == {app_window, page._chooser}
        return page._chooser

    # Esc and Cancel: nothing.
    chooser = open_chooser()
    key(chooser.query, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: page._chooser is None)
    assert window_focus(app_window) is page._choose_source_btn
    chooser = open_chooser()
    click(chooser.cancel_btn)
    qtbot.waitUntil(lambda: page._chooser is None)
    # A pasted address on no supported source is refused; the dialog stays.
    chooser = open_chooser()
    click(chooser.address)
    from PySide6.QtTest import QTest
    QTest.keyClicks(chooser.address, "https://example.org/manga/1")
    click(chooser.use_address_btn)
    assert chooser.isVisible() and chooser.message.isVisible()
    key(chooser.query, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: page._chooser is None)
    assert files(detail_home) == before and guarded.searches == []

    # One press, one sweep; nothing selected; the user's own choice.
    chooser = open_chooser()
    assert guarded.searches == []
    click(chooser.search_btn)
    finished_sweep(chooser, qtbot)
    assert len(guarded.searches) == 1
    assert guarded.searches[0][1].get("channel") == "source_choice"
    assert chooser.results.count() == 2 and chooser.results.selectedItems() == []
    assert not chooser.use_btn.isEnabled()
    click(chooser.results.viewport(), item_point(chooser.results, 0))
    click(chooser.use_btn)
    qtbot.waitUntil(lambda: page._chooser is None, timeout=5000)
    qtbot.wait(50)
    entry = disk_entry(detail_home, DROPPED)
    assert entry.pop("sources") == [{"url": PICKED_URL, "source": MANGAPILL}]
    original = dict(next(m for m in LIBRARY if m["title"] == DROPPED))
    original.pop("sources")
    assert entry == original
    assert files(detail_home)["state.json"] == before["state.json"]
    assert guarded.toasts[-1] == (
        "Source set. Nothing downloads by itself: this series is on Manual.", "success")
    assert window_focus(app_window) is page._edit_btn and page._choose_source_btn is None

    # An Auto series read to 40: the start is on disk before the source.
    saves = []
    state, config = app_window.app_state, app_window.config
    real_state_save, real_config_save = state.save, config.save

    def state_save():
        real_state_save()
        saves.append(("state", disk_state(detail_home, FREE_AUTO).get("last_chapter")))

    def config_save():
        saves.append(("config", disk_state(detail_home, FREE_AUTO).get("last_chapter")))
        real_config_save()
    monkeypatch.setattr(state, "save", state_save)
    monkeypatch.setattr(config, "save", config_save)
    detail_home.sources.hits[MANGAPILL] = [(FREE_AUTO, OTHER_URL)]
    page = open_detail(app_window, qtbot, FREE_AUTO)
    hint = "Auto: once a source is chosen, the next check downloads chapters after 40"
    assert page._mode_hint.text() == hint
    assert hint in page._choose_source_btn.accessibleDescription()
    chooser = open_chooser()
    click(chooser.search_btn)
    finished_sweep(chooser, qtbot)
    click(chooser.results.viewport(), item_point(chooser.results, 0))
    click(chooser.use_btn)
    qtbot.waitUntil(lambda: page._chooser is None, timeout=5000)
    assert ("state", "40") in saves
    assert next(v for k, v in saves if k == "config") == "40"  # start on disk first
    assert disk_entry(detail_home, FREE_AUTO)["sources"] == [
        {"url": OTHER_URL, "source": MANGAPILL}]
    assert guarded.toasts[-1][0].startswith(
        "Source set. The next check downloads chapters after 40. A first batch")
    assert window_focus(app_window) is page._edit_btn
    assert not any("will download" in text for text, _k in guarded.toasts)
    nothing_ran(detail_home, guarded, app_window)


# ── Auto and its starting point ─────────────────────────────────────

def test_auto_records_its_start_before_the_mode(
        detail_home, app_window, guarded, qtbot, monkeypatch):
    show_window(app_window, qtbot)
    page = open_detail(app_window, qtbot, SOURCED)
    state, config = app_window.app_state, app_window.config
    saves = []
    real_state_save, real_config_save = state.save, config.save

    def state_save():
        real_state_save()
        saves.append(("state", disk_state(detail_home, SOURCED).get("last_chapter")))

    def config_save():
        real_config_save()
        saves.append(("config", disk_entry(detail_home, SOURCED).get("mode")))
    monkeypatch.setattr(state, "save", state_save)
    monkeypatch.setattr(config, "save", config_save)

    def pick(mode):
        # What Enter on the highlighted menu item runs (see the dropdown's
        # keyboard test); the dropdown has the focus as a user's Tab left it.
        combo = page._mode_combo
        tab_to(combo, qtbot)
        index = 0 if mode == "auto" else 1
        combo._menu.actions()[index].trigger()
        qtbot.wait(50)

    before = disk_state(detail_home, SOURCED)
    # A failing state save first: nothing changes, and it says so.
    def refuse():
        raise OSError("disk full")
    monkeypatch.setattr(state, "save", refuse)
    pick("auto")
    assert guarded.toasts[-1] == ("The mode was not changed (OSError).", "error")
    assert disk_entry(detail_home, SOURCED)["mode"] == "manual"
    assert config.get("manga")[4]["mode"] == "manual"
    assert page._mode_combo.value() == "manual"
    assert state.library.get_last_chapter(SOURCED) is None
    monkeypatch.setattr(state, "save", state_save)

    pick("auto")
    assert saves[0] == ("state", "40") and ("config", "auto") in saves
    after = disk_state(detail_home, SOURCED)
    assert after.pop("last_chapter") == "40" and after.pop("last_updated")
    before.pop("last_chapter"), before.pop("last_updated")
    assert after == before  # no other state key
    hint = ("Auto: the next check downloads chapters after 40. A first batch that looks "
            "too large is held back instead.")
    assert page._mode_hint.text() == hint
    assert guarded.toasts[-1] == (f"Mode: {hint}", "info")
    assert page._stats_label.text().startswith(
        "Downloaded: 0 chapters  |  New chapters start after Ch. 40  |  Updated: ")
    assert page._stats_label.text().endswith("Read to chapter 40")

    # To Manual and back: the mode only.
    saves.clear()
    pick("manual")
    pick("auto")
    assert saves == [("config", "manual"), ("config", "auto")]

    # With a download already there: the mode only, no start.
    page = open_detail(app_window, qtbot, OWNED)
    state.library.raise_read_elsewhere_upto(OWNED, 30)
    state.library.add_downloaded(OWNED, "31")
    state.save()
    saves.clear()
    pick("auto")
    assert [s[0] for s in saves] == ["config"]
    assert state.library.get_last_chapter(OWNED) == "31"

    # No progress: no start, and the "every chapter" sentence.
    config.update_manga(TARGET, lambda e: e.__setitem__(
        "sources", [{"url": SOURCED_URL + "-b", "source": MANGAPILL}]))
    with state._locked() as data:
        data["manga"][TARGET].pop("read_elsewhere_upto")
    page = open_detail(app_window, qtbot, TARGET)
    saves.clear()
    pick("auto")
    assert [s[0] for s in saves] == ["config"]
    assert page._mode_hint.text() == "Auto: the next check downloads every chapter the source lists"

    # The Edit form's first address on a source-free Auto series.
    # Recorded for this series: its start on disk after the state save,
    # and on disk when the config save begins.
    def edit_state_save():
        real_state_save()
        saves.append(("state", disk_state(detail_home, FREE_AUTO).get("last_chapter")))

    def edit_config_save():
        saves.append(("config", disk_state(detail_home, FREE_AUTO).get("last_chapter")))
        real_config_save()
    monkeypatch.setattr(state, "save", edit_state_save)
    monkeypatch.setattr(config, "save", edit_config_save)
    page = open_detail(app_window, qtbot, FREE_AUTO)
    saves.clear()
    from PySide6.QtTest import QTest
    click(page._edit_btn)
    qtbot.waitUntil(lambda: page._edit_frame.isVisible())
    qtbot.wait(300)  # the slide-down
    click(page._edit_url)
    QTest.keyClicks(page._edit_url, "https://mangapill.com/manga/9013/free-auto")
    monkeypatch.setattr(page, "_refetch_cover", lambda *a: None)
    save_btn = next(b for b in page._edit_frame.findChildren(type(page._edit_btn))
                    if b.text() == "Save Changes")
    click(save_btn)
    qtbot.wait(50)
    assert state.library.get_last_chapter(FREE_AUTO) == "40"
    assert saves == [("state", "40"), ("config", "40")]  # the start, then the form
    assert not any("will download" in text for text, _k in guarded.toasts)
    nothing_ran(detail_home, guarded, app_window)


# ── late work and lifetimes ─────────────────────────────────────────

def test_a_link_waits_for_a_drain_and_nothing_outlives_its_dialog(
        detail_home, app_window, guarded, qtbot, monkeypatch):
    from PySide6.QtCore import QPoint, Qt

    home = detail_home
    show_window(app_window, qtbot)
    svc = app_window.trackers
    state = app_window.app_state
    state.trackers.set_pending(DROPPED, ANILIST, 30001, MARK)
    state.save()
    page = open_detail(app_window, qtbot, SOURCED)

    def blocked_drain():
        home.fake.gate.clear()
        home.fake.started.clear()
        assert svc.request_drain("timer")
        assert home.fake.started.wait(5)

    # Asked during a drain: it waits; Cancel then changes nothing.
    blocked_drain()
    config_before = (home.root / "config.yaml").read_bytes()
    dialog = open_dialog(page, qtbot, ANILIST, "link")
    link_by_keyboard(dialog, qtbot, "30030")
    assert dialog.status.text() == tt.LINK_WAITING
    assert visible_tops() == {app_window, dialog}
    click(dialog.cancel_btn)
    closed(page, qtbot, dialog)
    assert (home.root / "config.yaml").read_bytes() == config_before
    home.fake.gate.set()
    qtbot.waitUntil(lambda: not svc.busy, timeout=10000)
    assert svc._active is None

    # Asked again during a drain: the drain ends between series, nothing
    # counted as an attempt, then the link is written.
    state.trackers.set_pending(DROPPED, ANILIST, 30001, MARK)
    state.trackers.set_pending(TARGET, MAL, 40002, MARK)
    state.save()
    blocked_drain()
    dialog = open_dialog(page, qtbot, ANILIST, "link")
    link_by_keyboard(dialog, qtbot, "30030")
    home.fake.gate.set()
    closed(page, qtbot, dialog)
    assert disk_entry(home, SOURCED)["trackers"] == {ANILIST: {"id": 30030}}
    qtbot.waitUntil(lambda: not svc.busy, timeout=10000)
    for title, provider, media_id in ((DROPPED, ANILIST, 30001), (TARGET, MAL, 40002)):
        mark = state.trackers.get_pending(title, provider, media_id)
        assert mark is None or mark["attempts"] == 0

    # A save that started cannot be closed away; its result is shown. Held
    # after the job started and before it takes the library locks, which
    # the window's own timers need.
    gate, inside = threading.Event(), threading.Event()
    real_parse = importer.parse_media_ref

    def held(*args, **kwargs):
        inside.set()
        assert gate.wait(10)
        return real_parse(*args, **kwargs)
    monkeypatch.setattr(importer, "parse_media_ref", held)
    dialog = open_dialog(page, qtbot, MAL, "link")
    link_by_keyboard(dialog, qtbot, "40030")
    assert inside.wait(5)
    qtbot.waitUntil(lambda: dialog._started, timeout=5000)
    key(dialog, Qt.Key.Key_Escape)
    click(dialog._close_btn)
    click(dialog, QPoint(2, 2))  # outside the panel
    qtbot.wait(100)
    assert dialog.isVisible() and visible_tops() == {app_window, dialog}
    gate.set()
    closed(page, qtbot, dialog)
    assert guarded.toasts[-1] == ("Linked to MyAnimeList. Nothing was sent.", "success")
    monkeypatch.setattr(importer, "parse_media_ref", real_parse)

    # Busy against an open sign-in: said, and nothing written.
    sign_in = svc.begin_mal(listen=False)
    qtbot.waitUntil(lambda: svc._active is not None, timeout=5000)
    page = open_detail(app_window, qtbot, FREE_AUTO)
    dialog = open_dialog(page, qtbot, ANILIST, "link")
    link_by_keyboard(dialog, qtbot, "30031")
    back_to_enter(dialog, qtbot, tt.SYNC_BUSY)
    svc.cancel(sign_in)
    key(dialog, Qt.Key.Key_Escape)
    closed(page, qtbot, dialog)
    svc._signin_thread.join(5)

    # After the dialogs and three rebuilds, a forced collection: the
    # events find nothing stale, and no window is left.
    for _ in range(3):
        page._rebuild()
        qtbot.wait(20)
    gc.collect()
    bus_events(app_window, qtbot)
    gc.collect()
    bus_events(app_window, qtbot)
    assert visible_tops() == {app_window}
    assert page._tracker_dialog is None and page._chooser is None
    assert block_line(page, ANILIST) == "AniList: not linked"
    assert home.fake.violations == [] and home.keyring.violations == []
    assert all(calls == [] for calls in guarded.calls.values())
