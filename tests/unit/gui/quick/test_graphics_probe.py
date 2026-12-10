"""The graphics probes asked before Qt Quick picks a backend: Metal for
the self-test on macOS, and GLX on X11, where Qt would stop the process
when GLX cannot draw a window."""

from __future__ import annotations

import sys

import pytest

from memanga.gui.quick.platform import graphics


class Library:
    def __init__(self, device):
        self.MTLCreateSystemDefaultDevice = Function(device)


class Function:
    def __init__(self, device):
        self.device = device
        self.restype = self.argtypes = None

    def __call__(self):
        return self.device


def _loader(device, loaded):
    def load(path):
        loaded.append(path)
        if isinstance(device, Exception):
            raise device
        return Library(device)
    return load


def test_other_systems_are_not_asked(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    loaded = []
    assert graphics.metal_device_available(_loader(1, loaded)) is None
    assert loaded == []


def test_a_device(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    loaded = []
    assert graphics.metal_device_available(_loader(0x7F00, loaded)) is True
    assert loaded == [graphics.CORE_GRAPHICS, graphics.METAL]


def test_no_device(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert graphics.metal_device_available(_loader(None, [])) is False
    assert graphics.metal_device_available(_loader(0, [])) is False


def test_metal_that_cannot_be_loaded(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert graphics.metal_device_available(_loader(OSError("no framework"), [])) is None


def test_the_software_renderer_without_metal_or_on_intel():
    assert graphics.software_reason(False, "arm64") == "no Metal device"
    assert graphics.software_reason(False, "x86_64") == "no Metal device"
    # The hosted Intel runners report a Metal device whose first frame
    # never comes back.
    assert graphics.software_reason(True, "x86_64") == "an Intel Mac"
    assert graphics.software_reason(None, "x86_64") == "an Intel Mac"


def test_qt_chooses_on_apple_silicon():
    assert graphics.software_reason(True, "arm64") is None
    assert graphics.software_reason(None, "arm64") is None


def test_the_processor_defaults_to_this_machine(monkeypatch):
    monkeypatch.setattr(graphics.platform, "machine", lambda: "x86_64")
    assert graphics.software_reason(True) == "an Intel Mac"


def test_the_offscreen_platform_on_an_intel_mac_only():
    # Even the software renderer's first frame stalls there in a window.
    assert graphics.offscreen_reason("darwin", "x86_64") == "an Intel Mac"
    assert graphics.offscreen_reason("darwin", "arm64") is None
    assert graphics.offscreen_reason("linux", "x86_64") is None
    assert graphics.offscreen_reason("win32", "x86_64") is None


def test_the_launcher_sets_the_offscreen_platform_before_the_application(monkeypatch):
    from memanga.gui.quick import launch

    said = []
    monkeypatch.setattr(launch, "_say", said.append)
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setattr(graphics, "offscreen_reason", lambda: "an Intel Mac")
    launch._choose_platform()
    assert launch.os.environ["QT_QPA_PLATFORM"] == "offscreen"
    assert said == ["an Intel Mac: the self-test runs on the offscreen platform"]
    # A platform chosen through the environment is kept.
    monkeypatch.setenv("QT_QPA_PLATFORM", "cocoa")
    launch._choose_platform()
    assert launch.os.environ["QT_QPA_PLATFORM"] == "cocoa"
    monkeypatch.delenv("QT_QPA_PLATFORM")
    monkeypatch.setattr(graphics, "offscreen_reason", lambda: None)
    launch._choose_platform()
    assert "QT_QPA_PLATFORM" not in launch.os.environ


# ── X11: GLX that cannot draw a window ──────────────────────────────


class Glx:
    """window_problem's view of a display: what each call answers."""

    def __init__(self, opens=True, glx=True, configs=(1, 2), visuals=(1, 2), contexts=(1, 2)):
        self.opens, self.glx = opens, glx
        self.configs, self.visuals, self.contexts = list(configs), visuals, contexts
        self.closed = 0
        self.tried = []

    def open(self):
        return self.opens

    def has_glx(self):
        return self.glx

    def window_configs(self):
        return self.configs

    def has_visual(self, config):
        return config in self.visuals

    def makes_context(self, config):
        self.tried.append(config)
        return config in self.contexts

    def close(self):
        self.closed += 1


def test_a_display_that_can_draw_keeps_qt_s_choice():
    glx = Glx()
    assert graphics.window_problem(glx) is None
    assert glx.closed == 1


def test_no_display_or_no_glx_is_left_to_qt():
    # Qt then uses no GLX either: it draws with software by itself.
    for glx in (Glx(opens=False), Glx(glx=False)):
        assert graphics.window_problem(glx) is None
        assert glx.closed == 1


def test_glx_without_a_window_configuration():
    # The desktop build's Xvfb: GLX offered, no GL driver behind it.
    glx = Glx(configs=())
    assert graphics.window_problem(glx) == "GLX offers no configuration for a window"
    assert glx.closed == 1


def test_glx_without_a_visual_or_a_context():
    assert graphics.window_problem(Glx(visuals=())) == "GLX offers no visual for a window"
    glx = Glx(configs=range(10), visuals=range(10), contexts=())
    assert graphics.window_problem(glx) == "GLX makes no OpenGL context"
    assert glx.tried == list(range(graphics.CONTEXT_TRIES))
    # One context is enough.
    assert graphics.window_problem(Glx(configs=(1, 2, 3), visuals=(2, 3), contexts=(3,))) \
        is None


def test_a_failing_call_still_closes_the_display():
    class Raising(Glx):
        def window_configs(self):
            raise OSError("lost the display")

    glx = Raising()
    with pytest.raises(OSError):
        graphics.window_problem(glx)
    assert glx.closed == 1


def test_libraries_that_cannot_be_loaded_are_left_to_qt():
    def load(path):
        raise OSError(f"{path}: not found")

    assert graphics.XGlx.load(load) is None
    assert graphics.glx_problem(load) is None


def test_only_x11_through_glx_is_asked():
    asked = []

    def probe():
        asked.append(1)
        return "GLX offers no configuration for a window"

    for name in ("windows", "cocoa", "wayland", "offscreen", "minimal"):
        assert graphics.display_software_reason(name, {}, probe) is None
    assert asked == []
    assert graphics.display_software_reason("xcb", {}, probe) == \
        "GLX offers no configuration for a window"
    assert graphics.display_software_reason(
        "xcb", {"QT_XCB_GL_INTEGRATION": "xcb_glx"}, probe) is not None
    # Qt's own choices are kept.
    for env in ({"QT_QUICK_BACKEND": "software"}, {"QSG_RHI_BACKEND": "opengl"},
                {"QT_XCB_GL_INTEGRATION": "xcb_egl"}, {"QT_XCB_GL_INTEGRATION": "none"}):
        assert graphics.display_software_reason("xcb", env, probe) is None
    assert len(asked) == 2


def test_the_interface_draws_with_software_where_glx_cannot(monkeypatch, caplog):
    from PySide6.QtQuick import QQuickWindow

    from memanga.gui.quick import launch

    # Software is no RHI backend: graphicsApi() never reports it. Asking
    # for it sets the scene graph backend, which windows made later use.
    before_api, before_backend = QQuickWindow.graphicsApi(), QQuickWindow.sceneGraphBackend()
    monkeypatch.setattr(graphics, "display_software_reason",
                        lambda name, env: "GLX makes no OpenGL context" if name == "xcb"
                        else None)
    try:
        assert launch.choose_renderer("cocoa") is None
        assert QQuickWindow.sceneGraphBackend() == before_backend
        with caplog.at_level("WARNING", logger="memanga.gui.quick"):
            assert launch.choose_renderer("xcb") == "GLX makes no OpenGL context"
        assert QQuickWindow.sceneGraphBackend() == "software"
        assert "drawing with the software renderer" in caplog.text
    finally:
        QQuickWindow.setSceneGraphBackend(before_backend)
        QQuickWindow.setGraphicsApi(before_api)
