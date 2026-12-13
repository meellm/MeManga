"""Navigation state: destinations, the highlighted tab, back rules and the
page hooks."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick.core.nav import Nav

FIELDS = ("page", "tab", "mangaKey", "chapter", "settingsTab", "canGoBack", "serial")


@pytest.fixture
def nav(qapp_session):
    state = Nav()
    yield state
    state.deleteLater()


def _state(nav):
    return {name: getattr(nav, name) for name in FIELDS}


def _signals(nav):
    seen = []
    nav.changed.connect(lambda: seen.append(nav.page))
    return seen


def test_starts_on_the_library(nav):
    assert _state(nav) == {"page": "library", "tab": "library", "mangaKey": "",
                           "chapter": "", "settingsTab": "general", "canGoBack": False,
                           "serial": 0}


@pytest.mark.parametrize("page", ["search", "downloads", "sources", "settings",
                                  "notifications"])
def test_go_accepts_top_level_pages(nav, page):
    nav.go(page)
    assert nav.page == page


@pytest.mark.parametrize("page", ["detail", "reader", "", "x"])
def test_go_ignores_other_names(nav, page, caplog):
    nav.go("search")
    seen = _signals(nav)
    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        nav.go(page)
    assert nav.page == "search" and seen == []
    assert len([r for r in caplog.records if "ignored" in r.getMessage()]) == 1


def test_go_clears_the_series_and_chapter(nav):
    nav.openReader("one-piece", "1100")
    nav.go("search")
    assert (nav.mangaKey, nav.chapter) == ("", "")


def test_same_destination_is_a_no_op(nav):
    calls = []
    nav.register("detail", activate=calls.append, deactivate=lambda: calls.append("off"))
    nav.openDetail("berserk")
    serial = nav.serial
    seen = _signals(nav)
    nav.openDetail("berserk")
    nav.go("library")
    nav.go("library")
    assert seen == ["library"]
    assert nav.serial == serial + 1
    assert calls == [{"mangaKey": "berserk", "chapter": "", "settingsTab": "general"}, "off"]


def test_open_detail_keeps_the_library_tab(nav):
    nav.openDetail("berserk")
    assert (nav.page, nav.tab, nav.mangaKey) == ("detail", "library", "berserk")


def test_open_detail_ignores_an_empty_key(nav):
    seen = _signals(nav)
    nav.openDetail("")
    assert nav.page == "library" and seen == []


def test_notifications_highlights_no_tab(nav):
    nav.go("notifications")
    assert nav.tab == ""


@pytest.mark.parametrize("key, chapter", [("", "12"), ("berserk", ""), ("", "")])
def test_open_reader_needs_key_and_chapter(nav, key, chapter):
    seen = _signals(nav)
    nav.openReader(key, chapter)
    assert nav.page == "library" and seen == []


def test_open_reader_keeps_the_library_tab(nav):
    nav.openReader("berserk", "12")
    assert _state(nav) == {"page": "reader", "tab": "library", "mangaKey": "berserk",
                           "chapter": "12", "settingsTab": "general", "canGoBack": True,
                           "serial": 1}


def test_open_settings_remembers_the_tab(nav):
    nav.openSettings("kindle")
    nav.go("library")
    nav.go("settings")
    assert (nav.page, nav.settingsTab) == ("settings", "kindle")


@pytest.mark.parametrize("tab", ["", "x", "General"])
def test_unknown_settings_tab_keeps_the_current_one(nav, tab):
    nav.openSettings("about")
    nav.go("library")
    nav.openSettings(tab)
    assert (nav.page, nav.settingsTab) == ("settings", "about")


def test_back_from_reader_detail_and_notifications(nav):
    nav.openReader("berserk", "12")
    nav.back()
    assert (nav.page, nav.mangaKey, nav.chapter) == ("detail", "berserk", "")
    nav.back()
    assert (nav.page, nav.mangaKey) == ("library", "")
    nav.go("downloads")
    nav.go("notifications")
    nav.back()
    assert nav.page == "downloads"


def test_back_from_notifications_restores_the_series(nav):
    nav.openDetail("berserk")
    nav.go("notifications")
    assert nav.mangaKey == ""
    nav.back()
    assert (nav.page, nav.mangaKey) == ("detail", "berserk")


def test_back_from_notifications_opened_first_goes_to_the_library(nav):
    nav.go("search")
    nav.go("notifications")
    nav.go("notifications")
    nav.back()
    assert nav.page == "search"
    fresh = Nav()
    fresh.go("notifications")
    fresh.back()
    assert fresh.page == "library"
    fresh.deleteLater()


@pytest.mark.parametrize("page", ["library", "search", "downloads", "sources", "settings"])
def test_back_does_nothing_elsewhere(nav, page):
    nav.go(page)
    seen = _signals(nav)
    nav.back()
    assert nav.page == page and seen == []


def test_can_go_back_flags(nav):
    flags = {}
    for page in ("library", "search", "downloads", "sources", "settings", "notifications"):
        nav.go(page)
        flags[page] = nav.canGoBack
    nav.openDetail("berserk")
    flags["detail"] = nav.canGoBack
    nav.openReader("berserk", "1")
    flags["reader"] = nav.canGoBack
    assert {p for p, flag in flags.items() if flag} == {"detail", "reader", "notifications"}


def test_serial_grows_only_on_changes(nav):
    serials = []
    for step in (lambda: nav.go("search"), lambda: nav.go("search"),
                 lambda: nav.openSettings("reader"), lambda: nav.openSettings(""),
                 lambda: nav.openSettings("kindle"), nav.back):
        step()
        serials.append(nav.serial)
    assert serials == [1, 1, 2, 2, 3, 3]


def test_changed_is_emitted_once_per_change(nav):
    seen = _signals(nav)
    nav.openDetail("a")
    nav.openDetail("b")
    nav.back()
    assert seen == ["detail", "detail", "library"]


def test_hooks_run_in_order(nav):
    events = []
    nav.register("library", deactivate=lambda: events.append(("off", nav.page)))
    nav.register("detail", activate=lambda params: events.append(("on", nav.page, params)))
    nav.changed.connect(lambda: events.append(("changed", nav.page)))
    nav.openDetail("berserk")
    assert events == [
        ("off", "library"),
        ("on", "detail", {"mangaKey": "berserk", "chapter": "", "settingsTab": "general"}),
        ("changed", "detail"),
    ]


def test_parameter_change_on_the_same_page_reactivates_without_deactivating(nav):
    events = []
    nav.register("settings", activate=lambda params: events.append(params["settingsTab"]),
                 deactivate=lambda: events.append("off"))
    nav.openSettings("general")
    nav.openSettings("kindle")
    assert events == ["general", "kindle"]


def test_register_replaces_and_removes_hooks(nav):
    events = []
    nav.register("search", activate=lambda params: events.append("first"))
    nav.register("search", activate=lambda params: events.append("second"))
    nav.go("search")
    nav.register("search")
    nav.go("library")
    nav.go("search")
    assert events == ["second"]
    with pytest.raises(ValueError):
        nav.register("x")


def test_failing_hook_does_not_block_navigation(nav, caplog):
    def broken(*_args):
        raise RuntimeError("hook broke")

    nav.register("library", deactivate=broken)
    nav.register("search", activate=broken)
    seen = _signals(nav)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        nav.go("search")
    assert nav.page == "search" and seen == ["search"]
    assert len([r for r in caplog.records if r.exc_info]) == 2
