"""Which window chrome a run uses (S45): the decision over the
environment switch, the setting (true, false or missing), a recorded
failure, the start marker and the default of the platform and its window
system; what the settings switch shows; a backend that cannot be made;
the marker of a start that did not reach its first frame; a refused move
or resize recorded and told once. Fake settings and fake windows, no QML
engine."""

from __future__ import annotations

import itertools
import sys

import pytest
from PySide6.QtCore import QObject, Qt, Signal

from memanga.gui.quick.platform import chrome_select as cs
from memanga.gui.quick.platform.chrome import WindowChrome


class AppSettings:
    """The QSettings calls the chrome choice makes, over a dict."""

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.syncs = 0

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 (QSettings' name)
        self.values[key] = value

    def remove(self, key):
        self.values.pop(key, None)

    def sync(self):
        self.syncs += 1


class Config:
    def __init__(self, native=None):
        self.data = {} if native is None else {"gui.native_title_bar": native}

    def get(self, key, default=None):
        return self.data.get(key, default)


class Window(QObject):
    """A window whose system move and resize answer ``answer``."""

    windowStateChanged = Signal(object)
    frameSwapped = Signal()

    def __init__(self, answer=True):
        super().__init__()
        self.answer = answer
        self.moves = []
        self.resizes = []

    def windowStates(self):  # noqa: N802 (QWindow's name)
        return Qt.WindowState.WindowNoState

    def startSystemMove(self):  # noqa: N802
        self.moves.append(True)
        return self.answer

    def startSystemResize(self, edges):  # noqa: N802
        self.resizes.append(edges)
        return self.answer


class Custom(WindowChrome):
    """A backend for the tests: custom mode, frameless."""

    def _get_mode(self):
        return cs.CUSTOM

    def _get_frameless(self):
        return True


# The window systems ``QGuiApplication.platformName()`` names.
SESSIONS = ("xcb", "wayland", "windows", "cocoa", "offscreen", "")
CHOICES = (None, False, True)


# S45 1
@pytest.mark.parametrize("platform", ["linux", "win32", "darwin", "freebsd"])
def test_decide_over_every_row(platform):
    backend = platform in cs.BACKENDS
    for session, env, choice, failed, starting in itertools.product(
            SESSIONS, (None, "native", "custom", "other"), CHOICES, (False, True),
            (False, True)):
        got = cs.decide(platform, session, {cs.ENV: env} if env else {}, choice, failed,
                        starting)
        if env == "native":
            want = (cs.NATIVE, "env")
        elif env == "custom":
            want = (cs.CUSTOM, "env") if backend else (cs.NATIVE, "no_backend")
        elif choice is True:
            want = (cs.NATIVE, "setting")
        elif failed:
            want = (cs.NATIVE, "failed")
        elif starting:
            want = (cs.NATIVE, "crashed")
        elif not backend:
            want = (cs.NATIVE, "no_backend")
        elif choice is False:
            want = (cs.CUSTOM, "setting")
        else:
            xcb = platform == "linux" and session == "xcb"
            want = (cs.CUSTOM if xcb else cs.NATIVE, "default")
        assert got == want, (platform, session, env, choice, failed, starting)


def test_shipped_defaults_are_custom_only_on_x11_and_the_backends_exist():
    assert cs.DEFAULTS == {("linux", "xcb"): "custom"}
    assert cs.has_backend("linux") and cs.has_backend("win32") and cs.has_backend("darwin")
    assert not cs.has_backend("freebsd")
    assert cs.default_for("linux", "xcb") == cs.CUSTOM
    for platform, session in (("linux", "wayland"), ("linux", "offscreen"), ("linux", ""),
                              ("win32", "windows"), ("darwin", "cocoa"), ("win32", "xcb")):
        assert cs.default_for(platform, session) == cs.NATIVE, (platform, session)
    # With the key missing: MeManga's own bar on X11 only.
    assert cs.decide("linux", "xcb", {}, None, False, False) == (cs.CUSTOM, "default")
    assert cs.decide("linux", "wayland", {}, None, False, False) == (cs.NATIVE, "default")
    assert cs.decide("win32", "windows", {}, None, False, False) == (cs.NATIVE, "default")
    assert cs.decide("darwin", "cocoa", {}, None, False, False) == (cs.NATIVE, "default")
    # Turned off, it is MeManga's own bar on all three; a failure still wins.
    for platform, session in (("linux", "wayland"), ("win32", "windows"),
                              ("darwin", "cocoa")):
        assert cs.decide(platform, session, {}, False, False, False) == (cs.CUSTOM, "setting")
        assert cs.decide(platform, session, {}, False, True, False) == (cs.NATIVE, "failed")
        assert cs.decide(platform, session, {}, False, False, True) == (cs.NATIVE, "crashed")
    # The environment beats everything.
    assert cs.decide("linux", "xcb", {cs.ENV: "native"}, False, False, False) == (
        cs.NATIVE, "env")
    assert cs.decide("win32", "windows", {cs.ENV: " Custom "}, True, True, True) == (
        cs.CUSTOM, "env")


def test_the_key_is_read_by_presence():
    assert cs.config_choice(None) is None
    assert cs.config_choice(Config()) is None
    assert cs.config_choice(Config(native=True)) is True
    assert cs.config_choice(Config(native=False)) is False
    # A value that is not true or false counts as missing.
    assert cs.config_choice(Config(native="yes")) is None
    assert cs.config_choice(Config(native=0)) is None


@pytest.mark.parametrize("platform", ["linux", "win32", "darwin"])
def test_the_switch_shows_what_the_next_start_uses(platform):
    for session, choice, failed in itertools.product(SESSIONS, CHOICES, (False, True)):
        settings = AppSettings({cs.FAILED_KEY: "move"} if failed else {})
        shown = cs.effective_native(platform, session, Config(native=choice), settings)
        mode, _reason = cs.decide(platform, session, {}, choice, failed, False)
        assert shown is (mode == cs.NATIVE), (platform, session, choice, failed)
    # The environment switch is not what the switch shows.
    assert cs.effective_native("linux", "xcb", Config(), AppSettings()) is False
    assert cs.effective_native("win32", "windows", Config(), AppSettings()) is True


# S45 2
class Broken(WindowChrome):
    def __init__(self):
        raise RuntimeError("could not hook the window")


def _loading_fails(_path):
    raise RuntimeError("the backend module failed")


@pytest.mark.parametrize("load", [_loading_fails, lambda _path: Broken],
                         ids=["loading fails", "making fails"])
def test_a_backend_that_cannot_be_made_gives_the_native_chrome(load):
    settings = AppSettings()
    chrome = cs.make("linux", "xcb", {}, Config(), settings, load=load)
    assert type(chrome) is WindowChrome
    assert chrome.mode == "native"
    assert chrome.fallback == "install"
    assert settings.values == {cs.FAILED_KEY: "install"}
    # The next start does not try again, even with the key false.
    assert cs.decide("linux", "xcb", {}, None, True, False) == (cs.NATIVE, "failed")
    assert cs.decide("linux", "xcb", {}, False, True, False) == (cs.NATIVE, "failed")


def test_a_backend_missing_from_the_build_is_not_recorded(caplog):
    settings = AppSettings()

    def missing(path):
        raise ModuleNotFoundError(f"No module named {path.partition(':')[0]!r}")

    with caplog.at_level("INFO", logger="memanga.gui.quick"):
        chrome = cs.make("linux", "xcb", {}, Config(), settings, load=missing)
    assert type(chrome) is WindowChrome and chrome.mode == "native"
    assert chrome.fallback == cs.FAILED_MISSING == "missing"
    assert cs.recorded_failure(settings) == ""
    assert cs.is_starting(settings) is False and settings.values == {}
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1 and not errors[0].exc_info
    assert errors[0].getMessage().startswith(
        "The window chrome backend is not in this build: No module named")
    # A fixed build is tried again at the next start.
    again = cs.make("linux", "xcb", {}, Config(), settings, load=lambda _path: Custom)
    assert isinstance(again, Custom)


def test_backend_problem_imports_only(caplog):
    made = []

    class Counted(WindowChrome):
        def __init__(self):
            made.append(True)
            super().__init__()

    def missing(path):
        raise ModuleNotFoundError("No module named 'x'\n  (second line)")

    assert cs.backend_problem("linux", load=lambda _path: Counted) == ""
    assert made == []
    assert cs.backend_problem("linux", load=missing) == (
        "memanga.gui.quick.platform.chrome_linux: ModuleNotFoundError: "
        "No module named 'x' (second line)")
    assert cs.backend_problem("freebsd", load=missing) == ""
    # The real backend of this checkout's platform loads.
    assert cs.backend_problem(sys.platform) == ""


def test_make_returns_the_backend_and_sets_the_marker():
    settings = AppSettings()
    chrome = cs.make("linux", "xcb", {}, Config(), settings, load=lambda _path: Custom)
    assert isinstance(chrome, Custom) and chrome.fallback == ""
    assert cs.is_starting(settings) and settings.syncs == 1
    # The setting wins over the default, both ways.
    native = cs.make("linux", "xcb", {}, Config(native=True), AppSettings(),
                     load=lambda _path: Custom)
    assert type(native) is WindowChrome
    chosen = cs.make("win32", "windows", {}, Config(native=False), AppSettings(),
                     load=lambda _path: Custom)
    assert isinstance(chosen, Custom)
    kept = cs.make("win32", "windows", {}, Config(), AppSettings(),
                   load=lambda _path: Custom)
    assert type(kept) is WindowChrome and kept.fallback == ""


# S45 3
def test_the_marker_is_set_cleared_and_read():
    settings = AppSettings()
    assert cs.is_starting(settings) is False
    cs.mark_starting(settings)
    assert cs.is_starting(settings) is True
    cs.mark_started(settings)
    assert cs.is_starting(settings) is False and settings.values == {}
    # QSettings gives the stored 1 back as text.
    assert cs.is_starting(AppSettings({cs.STARTING_KEY: "1"})) is True
    assert cs.is_starting(None) is False


def test_a_marker_found_at_start_gives_native_mode_and_records_start():
    settings = AppSettings({cs.STARTING_KEY: 1})
    chrome = cs.make("linux", "xcb", {}, Config(), settings, load=lambda _path: Custom)
    assert type(chrome) is WindowChrome and chrome.fallback == "start"
    assert settings.values == {cs.FAILED_KEY: "start"}
    # The environment switch still forces the backend (and a new marker).
    settings = AppSettings({cs.STARTING_KEY: 1})
    chrome = cs.make("linux", "xcb", {cs.ENV: "custom"}, Config(), settings,
                     load=lambda _path: Custom)
    assert isinstance(chrome, Custom) and settings.values == {cs.STARTING_KEY: 1}
    # A stale marker under the setting is cleared, nothing recorded.
    settings = AppSettings({cs.STARTING_KEY: 1})
    chrome = cs.make("linux", "xcb", {}, Config(native=True), settings,
                     load=lambda _path: Custom)
    assert chrome.fallback == "" and settings.values == {}


def test_the_first_frame_clears_the_marker(qapp):
    from PySide6.QtCore import QCoreApplication

    settings = AppSettings({cs.STARTING_KEY: 1})
    chrome, window, told = Custom(), Window(), []
    watch = cs.ChromeWatch(chrome, settings, told.append, parent=chrome)
    chrome.attach(window)
    watch.watch_start(window)
    window.frameSwapped.emit()
    window.frameSwapped.emit()
    QCoreApplication.processEvents()
    assert settings.values == {} and told == []
    # The native chrome does not watch frames.
    settings = AppSettings({cs.STARTING_KEY: 1})
    native, other = WindowChrome(), Window()
    cs.ChromeWatch(native, settings, told.append, parent=native).watch_start(other)
    other.frameSwapped.emit()
    QCoreApplication.processEvents()
    assert settings.values == {cs.STARTING_KEY: 1}


def test_a_fallback_made_at_start_is_told_once(qapp):
    for kind in ("start", "install", "missing"):
        chrome, told = WindowChrome(), []
        chrome.fallback = kind
        watch = cs.ChromeWatch(chrome, AppSettings(), told.append, parent=chrome)
        watch.watch_start(Window())
        assert told == [cs.FALLBACK_TEXTS[kind]]
    # A missing backend speaks of this build, never of a run before.
    assert cs.FALLBACK_TEXTS["missing"] == (
        "MeManga's own title bar is missing from this build, so the system title bar is used.")
    assert "last time" not in cs.FALLBACK_TEXTS["missing"]
    assert "missing" not in cs.FAILURE_TEXTS


# S45 4
@pytest.mark.parametrize("kind", ["move", "resize"])
def test_a_refused_move_or_resize_is_recorded_and_told_once(qapp, kind):
    settings, told, seen = AppSettings(), [], []
    chrome, window = Custom(), Window(answer=False)
    chrome.failed.connect(seen.append)
    cs.ChromeWatch(chrome, settings, told.append, parent=chrome)
    chrome.attach(window)

    def act():
        return chrome.startMove() if kind == "move" else chrome.startResize(Qt.Edge.TopEdge.value)

    assert act() is False
    assert act() is False
    assert chrome.startMove() is False and chrome.startResize(1) is False
    assert seen == [kind]
    assert settings.values == {cs.FAILED_KEY: kind}
    assert told == [cs.FAILURE_TEXTS[kind]]
    assert told[0].endswith("The system title bar is used from the next start.")


def test_an_accepted_move_and_resize_report_nothing(qapp):
    settings, told = AppSettings(), []
    chrome, window = Custom(), Window(answer=True)
    cs.ChromeWatch(chrome, settings, told.append, parent=chrome)
    chrome.attach(window)
    assert chrome.startMove() is True
    assert chrome.startResize((Qt.Edge.LeftEdge | Qt.Edge.TopEdge).value) is True
    assert window.moves == [True] and len(window.resizes) == 1
    assert settings.values == {} and told == []


def test_an_install_that_raises_is_reported(qapp):
    class Raising(Custom):
        def install(self, window):
            raise RuntimeError("no frame")

    settings, told = AppSettings(), []
    chrome = Raising()
    cs.ChromeWatch(chrome, settings, told.append, parent=chrome)
    chrome.attach(Window())
    assert settings.values == {cs.FAILED_KEY: "install"}
    assert told == [cs.FAILURE_TEXTS["install"]]
