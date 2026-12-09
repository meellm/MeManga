"""Which window chrome a run uses (S45): the decision over the
environment switch, the setting, a recorded failure, the start marker and
the platform's default; a backend that cannot be made; the marker of a
start that did not reach its first frame; a refused move or resize
recorded and told once. Fake settings and fake windows, no QML engine."""

from __future__ import annotations

import itertools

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


def _custom_defaults(monkeypatch):
    monkeypatch.setitem(cs.DEFAULTS, "linux", cs.CUSTOM)


# S45 1
@pytest.mark.parametrize("platform", ["linux", "win32", "darwin"])
def test_decide_over_every_row(platform, monkeypatch):
    backend = platform in cs.BACKENDS
    for default in (cs.NATIVE, cs.CUSTOM):
        monkeypatch.setitem(cs.DEFAULTS, platform, default)
        for env, native, failed, starting in itertools.product(
                (None, "native", "custom", "other"), (False, True), (False, True),
                (False, True)):
            got = cs.decide(platform, {cs.ENV: env} if env else {}, native, failed, starting)
            if env == "native":
                want = (cs.NATIVE, "env")
            elif env == "custom":
                want = (cs.CUSTOM, "env") if backend else (cs.NATIVE, "no_backend")
            elif native:
                want = (cs.NATIVE, "setting")
            elif failed:
                want = (cs.NATIVE, "failed")
            elif starting:
                want = (cs.NATIVE, "crashed")
            elif not backend:
                want = (cs.NATIVE, "no_backend")
            else:
                want = (default, "default")
            assert got == want, (platform, default, env, native, failed, starting)


def test_shipped_defaults_are_native_and_the_backends_exist():
    assert cs.DEFAULTS == {"linux": "native", "win32": "native", "darwin": "native"}
    assert cs.has_backend("linux") and cs.has_backend("win32") and cs.has_backend("darwin")
    assert not cs.has_backend("freebsd")
    assert cs.decide("linux", {}, False, False, False) == (cs.NATIVE, "default")
    assert cs.decide("linux", {cs.ENV: " Custom "}, False, False, False) == (cs.CUSTOM, "env")


# S45 2
def test_a_backend_that_cannot_be_made_gives_the_native_chrome(monkeypatch):
    _custom_defaults(monkeypatch)
    settings = AppSettings()

    def broken(_path):
        raise ImportError("no backend")

    chrome = cs.make("linux", {}, Config(), settings, load=broken)
    assert type(chrome) is WindowChrome
    assert chrome.mode == "native"
    assert chrome.fallback == "install"
    assert settings.values == {cs.FAILED_KEY: "install"}
    # The next start does not try again.
    assert cs.decide("linux", {}, False, True, False) == (cs.NATIVE, "failed")


def test_make_returns_the_backend_and_sets_the_marker(monkeypatch):
    _custom_defaults(monkeypatch)
    settings = AppSettings()
    chrome = cs.make("linux", {}, Config(), settings, load=lambda _path: Custom)
    assert isinstance(chrome, Custom) and chrome.fallback == ""
    assert cs.is_starting(settings) and settings.syncs == 1
    # The setting wins over the default.
    native = cs.make("linux", {}, Config(native=True), AppSettings(),
                     load=lambda _path: Custom)
    assert type(native) is WindowChrome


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


def test_a_marker_found_at_start_gives_native_mode_and_records_start(monkeypatch):
    _custom_defaults(monkeypatch)
    settings = AppSettings({cs.STARTING_KEY: 1})
    chrome = cs.make("linux", {}, Config(), settings, load=lambda _path: Custom)
    assert type(chrome) is WindowChrome and chrome.fallback == "start"
    assert settings.values == {cs.FAILED_KEY: "start"}
    # The environment switch still forces the backend (and a new marker).
    settings = AppSettings({cs.STARTING_KEY: 1})
    chrome = cs.make("linux", {cs.ENV: "custom"}, Config(), settings, load=lambda _path: Custom)
    assert isinstance(chrome, Custom) and settings.values == {cs.STARTING_KEY: 1}
    # A stale marker under the setting is cleared, nothing recorded.
    settings = AppSettings({cs.STARTING_KEY: 1})
    chrome = cs.make("linux", {}, Config(native=True), settings, load=lambda _path: Custom)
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
    for kind in ("start", "install"):
        chrome, told = WindowChrome(), []
        chrome.fallback = kind
        watch = cs.ChromeWatch(chrome, AppSettings(), told.append, parent=chrome)
        watch.watch_start(Window())
        assert told == [cs.FALLBACK_TEXTS[kind]]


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
