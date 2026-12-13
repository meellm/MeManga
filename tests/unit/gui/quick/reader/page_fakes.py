"""A page loader that records what the reader's page window asks for,
and pages and images for its tests. Results are handed in by calling
the window's ``_on_page_ready`` directly."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QImage

from memanga.gui.quick.reader.page_files import PageRef


class FakeLoader(QObject):
    """Records ``request`` keys in ``requests``, the wanted sets given to
    ``cancel_outside`` in ``cancels`` and ``reset`` / ``shutdown`` in
    ``calls``. ``finish`` is true for the current token only."""

    page_ready = Signal(int, int, int, int, int, int, QImage, str)

    def __init__(self):
        super().__init__()
        self.token = 1
        self.requests: list[tuple] = []
        self.cancels: list[set] = []
        self.calls: list[str] = []
        self.pending: set[tuple] = set()

    def request(self, index, ref, width, height):
        key = (index, width, height)
        if key in self.pending:
            return False
        self.pending.add(key)
        self.requests.append(key)
        return True

    def cancel_outside(self, wanted):
        wanted = set(wanted)
        self.cancels.append(wanted)
        self.pending &= wanted

    def finish(self, token, key):
        if token != self.token:
            return False
        self.pending.discard(key)
        return True

    def reset(self):
        self.calls.append("reset")
        self.token += 1
        self.pending.clear()
        return self.token

    def shutdown(self):
        self.calls.append("shutdown")
        self.reset()


def pages(count: int, width: int = 800, height: int = 1200) -> list[PageRef]:
    return [PageRef(Path("chapter.cbz"), "zip", f"{i:03d}.png", i, width, height)
            for i in range(count)]


def image(width: int, height: int, colour: str = "#336699") -> QImage:
    result = QImage(width, height, QImage.Format.Format_RGB32)
    result.fill(QColor(colour))
    return result


def deliver(window, loader, key, natural=None, *, token=None, failed=False, reason=""):
    """The worker's result for ``key`` = (page, width, height)."""
    page, width, height = key
    if natural is None:
        ref = window.pages[page]
        natural = (ref.width, ref.height)
    picture = QImage() if failed else image(width, height)
    window._on_page_ready(loader.token if token is None else token, page, width, height,
                          natural[0], natural[1], picture, reason)
