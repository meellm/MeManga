"""A reload as the window shows it: the shelf's cards follow the new
library, an open dialog closes, and the page of a removed series gives
way to the library."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import install

LIBRARY = [{"title": "Akira", "status": "reading"}, {"title": "Berserk", "status": "plan"}]


class Config:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


def _titles(named_items, page):
    cards = sorted(named_items(page, "shelfCard"), key=lambda c: c.property("index"))
    return [c.property("title") for c in cards if c.property("visible")]


@pytest.fixture
def shelf(quick_services, tmp_path):
    """The library over a small controller with a reloader."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.reload import Reloader
    from memanga.gui.quick.viewmodels.library import LibraryViewModel
    from memanga.state import State

    events = EventBus()
    controller = SimpleNamespace(config=Config({"manga": [dict(m) for m in LIBRARY]}),
                                 state=State(config_dir=tmp_path / "state"), events=events,
                                 reloader=Reloader(events))
    quick_services.library.close()
    vm = LibraryViewModel(controller, quick_services.nav)
    quick_services.library = vm
    controller.reloader.register(vm.reload, 30)
    yield SimpleNamespace(vm=vm, controller=controller)
    vm.close()


# 20
def test_the_library_grid_follows_a_reload(qtbot, shelf, quick_window, find, named_items,
                                           assert_quiet):
    page = find(quick_window.window, "page_library")
    qtbot.waitUntil(lambda: _titles(named_items, page) == ["Akira", "Berserk"], timeout=2000)

    shelf.controller.config.values["manga"] = [
        {"title": "Claymore", "status": "reading"}, {"title": "Akira", "status": "reading"},
        {"title": "Dorohedoro", "status": "plan"}]
    assert shelf.controller.reloader.run("import") == 1

    qtbot.waitUntil(lambda: _titles(named_items, page) == ["Akira", "Claymore", "Dorohedoro"],
                    timeout=2000)
    assert_quiet(quick_window)


# 21
def test_an_open_dialog_is_closed_by_a_reload(qtbot, quick_window, find):
    from PySide6.QtCore import QCoreApplication, QEvent, QObject

    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.reload import Reloader

    dialogs = quick_window.services.dialogs
    answers = []
    dialogs.confirm("Remove series?", "Downloaded chapters stay on disk.", "Remove",
                    on_confirm=lambda: answers.append("confirm"),
                    on_cancel=lambda: answers.append("cancel"))
    loader = find(quick_window.window, "confirmLoader")

    def opened():
        popup = loader.findChild(QObject, "confirmDialog")
        return popup is not None and popup.property("opened") is True

    qtbot.waitUntil(opened, timeout=2000)

    events = EventBus()
    reloader = Reloader(events, before=[dialogs.close_all])
    reloader.run("import")

    qtbot.waitUntil(lambda: dialogs.depth == 0, timeout=2000)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()
    qtbot.waitUntil(lambda: loader.property("item") is None or not opened(), timeout=2000)
    assert "confirm" not in answers


@pytest.fixture
def series(quick_services, tmp_path):
    """The series page's view model over a small controller with a
    reloader, installed before the window loads."""
    from memanga.gui.quick.core.reload import Reloader
    from memanga.state import State

    made = install(quick_services, State(config_dir=tmp_path / "state"), [
        {"title": "Berserk", "status": "reading",
         "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}]}])
    made.controller.reloader = Reloader(made.controller.events)
    made.controller.reloader.register(made.vm.reload, 40)
    yield made
    made.vm.close()


# 22
def test_the_series_page_of_a_removed_series_gives_way_to_the_library(
        qtbot, series, quick_window, find):
    from memanga.gui.quick.core.reload import GONE_TEXT

    series.nav.openDetail("Berserk")
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    assert series.vm.property("title") == "Berserk"

    series.controller.config.values["manga"] = []
    series.controller.reloader.run("import")

    qtbot.waitUntil(lambda: series.nav.page == "library", timeout=2000)
    assert series.toasts == [(GONE_TEXT, "info")]
    assert series.vm.property("key") == ""
    library = find(quick_window.window, "page_library")
    qtbot.waitUntil(lambda: library.property("visible") is True, timeout=2000)
