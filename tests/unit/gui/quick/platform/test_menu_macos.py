"""The macOS menu bar (S111): its menus, items, roles and keys, what each
item does, when About, Settings, Minimize and Zoom do nothing, and that
only macOS gets one. The session's application, offscreen: the bar is
never shown and every bar made here is deleted before its test ends.
Fakes for the navigation, the dialog stack and the window; no engine."""

from __future__ import annotations

import gc
import inspect
import logging
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMetaMethod, QObject, Signal
from PySide6.QtGui import QAction, QKeySequence, QWindow
from PySide6.QtWidgets import QMenuBar

from memanga.gui.quick import launch
from memanga.gui.quick.platform import menu_macos

_V = QWindow.Visibility
_Role = QAction.MenuRole


class Nav:
    def __init__(self):
        self.opened = []

    def openSettings(self, tab):  # noqa: N802 (Nav's name)
        self.opened.append(tab)


class Dialogs(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.depth = 0

    def set_depth(self, depth):
        self.depth = depth
        self.changed.emit()


class Window:
    def __init__(self, visibility=_V.Windowed):
        self.state = visibility
        self.calls = []
        self.fail = False

    def visibility(self):
        return self.state

    def _call(self, name):
        if self.fail:
            raise RuntimeError(f"{name} failed")
        self.calls.append(name)

    def close(self):
        self._call("close")

    def showMinimized(self):  # noqa: N802 (QWindow's names)
        self._call("showMinimized")

    def showMaximized(self):  # noqa: N802
        self._call("showMaximized")

    def showNormal(self):  # noqa: N802
        self._call("showNormal")


def _delete(bar):
    bar.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def menu(qapp):
    nav, dialogs, window = Nav(), Dialogs(), Window()
    flow = SimpleNamespace(state="idle")
    bar = menu_macos.build(nav=nav, dialogs=dialogs, window=window, close_flow=flow)
    try:
        actions = bar.menu_actions
        yield SimpleNamespace(bar=bar, actions=actions, nav=nav, dialogs=dialogs,
                              window=window, flow=flow, items=actions.items)
    finally:
        _delete(bar)


def test_the_menus_items_roles_and_keys(menu):
    menus = menu.actions.menus
    assert [each.title() for each in menus] == ["File", "Window"]
    assert [action.text() for action in menu.bar.actions()] == ["File", "Window"]
    assert menu.bar.actions() == [each.menuAction() for each in menus]
    assert all(each.parent() is menu.bar for each in menus)
    found = [[(action.text(), action.menuRole(), action.shortcut().toString())
              for action in each.actions()] for each in menus]
    assert found == [
        [("About MeManga", _Role.AboutRole, ""),
         ("Settings…", _Role.PreferencesRole, ""),
         ("Close Window", _Role.NoRole, QKeySequence("Ctrl+W").toString())],
        [("Minimize", _Role.NoRole, QKeySequence("Ctrl+M").toString()),
         ("Zoom", _Role.NoRole, "")],
    ]
    every = [action for each in menus for action in each.actions()]
    assert sorted(menu.items) == sorted(action.text() for action in every)
    assert not any(action.isSeparator() for action in every)
    roles = {action.menuRole() for action in every}
    assert _Role.TextHeuristicRole not in roles
    assert _Role.QuitRole not in roles


def test_the_bar_has_no_parent(menu):
    assert menu.bar.parent() is None
    assert isinstance(menu.bar, QMenuBar)


def test_the_menus_outlive_the_build_and_a_collection(menu):
    gc.collect()
    assert [action.text() for action in menu.bar.actions()] == ["File", "Window"]
    assert [each.title() for each in menu.actions.menus] == ["File", "Window"]
    assert [len(each.actions()) for each in menu.actions.menus] == [3, 2]
    menu.items["Zoom"].trigger()
    assert menu.window.calls == ["showMaximized"]


@pytest.mark.parametrize("item, opened", [("About MeManga", ["about"]), ("Settings…", [""])])
def test_about_and_settings_open_the_settings(menu, item, opened):
    menu.items[item].trigger()
    assert menu.nav.opened == opened


def test_close_window_asks_the_window_to_close_once(menu):
    menu.items["Close Window"].trigger()
    assert menu.window.calls == ["close"]


def test_minimize_minimises(menu):
    menu.items["Minimize"].trigger()
    assert menu.window.calls == ["showMinimized"]


@pytest.mark.parametrize("visibility, call", [(_V.Windowed, "showMaximized"),
                                              (_V.Maximized, "showNormal")])
def test_zoom_toggles_the_maximised_state(menu, visibility, call):
    menu.window.state = visibility
    menu.items["Zoom"].trigger()
    assert menu.window.calls == [call]


def test_about_and_settings_are_off_while_a_dialog_is_open(menu):
    about, settings = menu.items["About MeManga"], menu.items["Settings…"]
    menu.dialogs.set_depth(1)
    assert not about.isEnabled() and not settings.isEnabled()
    about.trigger()
    settings.trigger()
    # The handlers check too: a key that reaches them does nothing.
    menu.actions.about()
    menu.actions.settings()
    assert menu.nav.opened == []
    # The other items stay on.
    assert menu.items["Close Window"].isEnabled() and menu.items["Minimize"].isEnabled()
    menu.dialogs.set_depth(0)
    assert about.isEnabled() and settings.isEnabled()
    about.trigger()
    assert menu.nav.opened == ["about"]


def test_about_and_settings_do_nothing_while_a_close_is_under_way(menu):
    menu.flow.state = "asking_downloads"
    menu.items["About MeManga"].trigger()
    menu.items["Settings…"].trigger()
    assert menu.nav.opened == []
    menu.items["Close Window"].trigger()
    assert menu.window.calls == ["close"]


def test_without_a_close_flow_about_works(qapp):
    nav, dialogs = Nav(), Dialogs()
    bar = menu_macos.build(nav=nav, dialogs=dialogs, window=Window())
    try:
        bar.menu_actions.about()
        assert nav.opened == ["about"]
    finally:
        _delete(bar)


def test_minimize_and_zoom_do_nothing_in_full_screen(menu):
    menu.window.state = _V.FullScreen
    menu.items["Minimize"].trigger()
    menu.items["Zoom"].trigger()
    assert menu.window.calls == []


def test_a_handler_whose_target_raises_logs_and_returns(menu, caplog):
    menu.window.fail = True
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        menu.items["Close Window"].trigger()
        menu.items["Minimize"].trigger()
    assert len(caplog.records) == 2
    assert all("Unhandled error in MenuActions." in record.getMessage()
               for record in caplog.records)


@pytest.mark.parametrize("platform", ["linux", "win32", "cygwin"])
def test_only_macos_gets_a_menu_bar(qapp, monkeypatch, platform):
    def refuse(**_parts):
        pytest.fail("no menu bar is made here")

    monkeypatch.setattr(menu_macos, "build", refuse)
    assert menu_macos.menu_for(platform, nav=Nav(), dialogs=Dialogs(), window=Window()) is None


def test_macos_gets_a_menu_bar_that_is_deleted_cleanly(qapp):
    dialogs = Dialogs()
    bar = menu_macos.menu_for("darwin", nav=Nav(), dialogs=dialogs, window=Window())
    assert isinstance(bar, QMenuBar)
    changed = QMetaMethod.fromSignal(dialogs.changed)
    assert dialogs.isSignalConnected(changed)
    gone = []
    bar.destroyed.connect(lambda *_args: gone.append(True))
    _delete(bar)
    assert gone == [True]
    # Nothing is left connected to the deleted items.
    assert not dialogs.isSignalConnected(changed)
    dialogs.set_depth(1)


def test_a_menu_bar_that_cannot_be_made_is_logged_and_left_out(qapp, monkeypatch, caplog):
    def broken(**_parts):
        raise RuntimeError("no menu bar")

    monkeypatch.setattr(menu_macos, "build", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert menu_macos.menu_for("darwin", nav=Nav()) is None
    assert [record.getMessage() for record in caplog.records] == [
        "The menu bar could not be made"]


def test_the_run_makes_the_menu_bar_after_the_chrome_and_deletes_it_before_the_engine():
    source = inspect.getsource(launch._run)
    made = source.index("menu_for(sys.platform,")
    assert source.index("services.chrome.attach(roots[0])") < made
    assert made < source.index("del roots") < source.index("qapp.exec()")
    assert source.index("qapp.exec()") < source.index("menu_bar.deleteLater()") \
        < source.rindex("_dispose(engine)")
    assert "menu_for" not in inspect.getsource(launch.verify)
