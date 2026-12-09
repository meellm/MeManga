"""The Metal probe the self-test asks before Qt Quick picks a backend."""

from __future__ import annotations

import sys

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
