"""Readers over the test chapter of ``test_reader_strip`` for the engine
tests of the paged layouts and the View menu: the series' stored layout,
an optional saved place and wide page, and a record of the decodes the
page loader queued."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

from .series_fakes import Config
from .test_reader_strip import LIBRARY, PAGES, TITLE, _cbz


def wide_png() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (1600, 1200), (90, 90, 90)).save(buffer, "PNG")
    return buffer.getvalue()


class Readers:
    """``make(mode, page=None, wide=None, chrome=None, special=None,
    clock=None, fs_timer=None, second=False)``: the reader over chapter 1
    of the test series (page ``wide`` 1600 x 1200, pages by index replaced
    by the bytes of ``special``; with ``second`` a plain chapter 2 is
    downloaded too), the layout ``mode`` stored for the series
    (nothing for None), with ``page`` a saved place there, the window
    ``chrome``, and the fullscreen ``clock`` and poll ``fs_timer`` given to
    it (the real ones for None). ``queued`` records the decodes queued as
    (page, width, height). ``close()`` closes every reader made."""

    def __init__(self, quick_services, tmp_path, monkeypatch):
        from memanga.gui.quick.reader import page_files

        self._services = quick_services
        self._tmp_path = tmp_path
        self._made = []
        self.queued = []
        real_request = page_files.PageLoader.request
        queued = self.queued

        def request(loader, index, ref, width, height):
            taken = real_request(loader, index, ref, width, height)
            if taken:
                queued.append((index, width, height))
            return taken

        monkeypatch.setattr(page_files.PageLoader, "request", request)

    def make(self, mode="continuous", page=None, wide=None, chrome=None, special=None,
             clock=None, fs_timer=None, second=False):
        from memanga.gui.quick.viewmodels.reader import ReaderViewModel
        from memanga.state import State

        entry = {} if mode is None else {"reader_mode": mode}
        config = Config({"manga": [dict(m, **entry) for m in LIBRARY]})
        config.save_later = lambda: None
        config.download_dir = str(self._tmp_path / "downloads")
        config.reader_click_zones = True  # the real default
        state = State(config_dir=self._tmp_path / "state")
        folder = Path(config.download_dir) / TITLE
        folder.mkdir(parents=True)
        special = dict(special or {})
        if wide is not None:
            special[wide] = wide_png()
        _cbz(folder / f"{TITLE} - Chapter 1.cbz", special)
        state.add_downloaded_chapter(TITLE, "1")
        if second:
            _cbz(folder / f"{TITLE} - Chapter 2.cbz")
            state.add_downloaded_chapter(TITLE, "2")
        if page is not None:
            state.set_reader_position(TITLE, "1", mode=mode or "continuous", page_index=page,
                                      page_count=PAGES)
        controller = SimpleNamespace(config=config, state=state)
        self._services.reader.close()
        vm = ReaderViewModel(controller, self._services.nav, chrome=chrome, clock=clock,
                             fs_timer=fs_timer)
        self._services.reader = vm
        self._made.append(vm)
        return SimpleNamespace(vm=vm, config=config, state=state, queued=self.queued,
                               nav=self._services.nav)

    def close(self):
        for vm in self._made:
            vm.close()


def write_pages(folder, count):
    """Write ``count`` plain pages ("001.jpg" …) into ``folder``."""
    from PySide6.QtGui import QColor, QImage

    folder.mkdir(parents=True, exist_ok=True)
    for number in range(1, count + 1):
        image = QImage(200, 300, QImage.Format.Format_RGB32)
        image.fill(QColor("#F4EFE6"))
        assert image.save(str(folder / f"{number:03d}.jpg"), "JPG")
