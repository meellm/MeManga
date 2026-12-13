"""Make primary (S23, DT07): the first two usable sources change places as
stored, the pending-backup records are cleared and nothing else changes;
no check or download is started."""

from __future__ import annotations

import pytest

from memanga.gui.quick.seams import primary_swap as ps
from memanga.gui.quick.seams.primary_swap import PrimarySwap

from .test_detail_vm import make_vm, nav  # noqa: F401  (fixtures)

TITLE = "One Piece"
PILL = "https://mangapill.com/manga/2/one-piece"
DEX = "https://mangadex.org/title/abc/one-piece"
FIRST = {"url": PILL, "source": "mangapill.com", "note": "kept"}
SECOND = {"url": DEX, "source": "mangadex.org"}


def _series(**extra):
    return {"title": TITLE, "status": "reading", "mode": "manual",
            "sources": [dict(FIRST), dict(SECOND)], "fallback_delay_days": 4, **extra}


def _entry(controller):
    return next(m for m in controller.config.get("manga") if m["title"] == TITLE)


@pytest.fixture
def swap(controller):
    controller.config.set("manga", [_series()])
    return PrimarySwap(controller)


@pytest.mark.parametrize("manga, expected", [
    (_series(), True),
    ({"title": TITLE, "sources": [dict(FIRST)]}, False),
    ({"title": TITLE, "url": PILL, "source": "mangapill.com"}, False),
    ({"title": TITLE, "sources": [dict(FIRST), {"url": "ftp://x/y"}]}, False),
    ({"title": TITLE, "sources": [dict(FIRST), {"url": ""}, dict(SECOND), {"url": DEX}]}, True),
    ({"title": TITLE, "sources": [dict(FIRST), dict(SECOND), {"url": DEX}]}, True),
    (None, False),
])
def test_can_swap(controller, manga, expected):
    assert PrimarySwap(controller).can_swap(manga) is expected


def test_swap_exchanges_the_first_two_and_keeps_the_rest(swap, controller):
    controller.config.set("manga", [_series(sources=[dict(FIRST), {"url": ""}, dict(SECOND),
                                                     {"url": "https://mangadex.org/x"}])])
    assert swap.swap(TITLE) == (True, "mangadex.org is now the primary source")
    entry = _entry(controller)
    assert entry["sources"] == [dict(SECOND), {"url": ""}, dict(FIRST),
                                {"url": "https://mangadex.org/x"}]
    assert entry["fallback_delay_days"] == 4


def test_swap_clears_the_pending_records_and_nothing_else(swap, controller, event_bus):
    state = controller.state
    state.set_pending_backup(TITLE, "5", "mangadex.org", DEX + "/5")
    state.add_downloaded_chapter(TITLE, "1")
    state.mark_chapter_read(TITLE, "1")
    state.set_reading_progress(TITLE, "1")
    state.add_download_history(TITLE, "1", "pdf")
    published = []
    controller.events.subscribe("library_updated", published.append)
    swap.swap(TITLE)
    assert state.get_all_pending_backups(TITLE) == {}
    assert state.get_downloaded_chapters(TITLE) == ["1"]
    assert state.is_chapter_read(TITLE, "1")
    assert state.get_reading_progress(TITLE)["last_chapter"] == "1"
    assert [h["chapter"] for h in state.get_download_history(10)] == ["1"]
    event_bus.poll()
    assert published == [{"title": TITLE, "action": "edit"}]


def test_swap_twice_restores_the_order(swap, controller):
    swap.swap(TITLE)
    assert swap.swap(TITLE) == (True, "mangapill.com is now the primary source")
    assert _entry(controller)["sources"] == [dict(FIRST), dict(SECOND)]


def test_a_failed_write_changes_nothing(swap, controller, event_bus, monkeypatch):
    def broken():
        raise OSError("disk full")

    controller.state.set_pending_backup(TITLE, "5", "mangadex.org", DEX + "/5")
    published = []
    controller.events.subscribe("library_updated", published.append)
    monkeypatch.setattr(controller.config, "save", broken)
    assert swap.swap(TITLE) == (False, "The sources were not changed (OSError).")
    assert _entry(controller)["sources"] == [dict(FIRST), dict(SECOND)]
    assert list(controller.state.get_all_pending_backups(TITLE)) == ["5"]
    event_bus.poll()
    assert published == []


def test_no_backup_says_so(controller):
    controller.config.set("manga", [{"title": TITLE, "sources": [dict(FIRST)]}])
    assert PrimarySwap(controller).swap(TITLE) == (False, ps.NO_BACKUP)
    assert PrimarySwap(controller).swap("Gone") == (False, ps.NO_BACKUP)


def test_no_check_and_no_download_is_started(swap, controller):
    swap.swap(TITLE)
    assert controller.worker.checks == [] and controller.worker.downloads == []


def test_the_controller_has_it(controller):
    assert isinstance(controller.primary_swap, PrimarySwap)
    assert (PrimarySwap.available, PrimarySwap.reason) == (True, "")


def test_make_primary_toasts_the_new_host(make_vm, controller, nav):
    vm = make_vm([_series()])
    nav.open(TITLE)
    assert vm.property("sources")["canSwap"] is True
    vm.makePrimary()
    assert controller.toasts.shown == [("mangadex.org is now the primary source", "success")]
    assert (vm.property("sources")["primary"], vm.property("sources")["backup"]) == (
        "mangadex.org", "mangapill.com")


def test_the_card_offers_it_only_with_a_backup(make_vm, controller, nav):
    vm = make_vm([{"title": TITLE, "status": "reading", "sources": [dict(FIRST)]}])
    nav.open(TITLE)
    assert vm.property("sources")["canSwap"] is False
    vm.makePrimary()
    assert controller.toasts.shown == [(ps.NO_BACKUP, "error")]
