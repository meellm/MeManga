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
