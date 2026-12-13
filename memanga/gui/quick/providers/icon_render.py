"""Icons for the Qt Quick interface: the bundled 16 px stroke SVGs rendered
in one colour at an exact physical pixel size.

An image id names one rendering: ``<name>/<color>/<px>`` (icon name from
ICON_NAMES, colour as hex without "#", edge length in physical pixels).
Only listed names are read, so no file path is ever built from the id.

No QtQuick import: the engine-free tests use this module directly.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

logger = logging.getLogger("memanga.gui.quick")

# Adding an icon: add its file to icons_dir() and its name here.
ICON_NAMES = ("bell", "check", "chevron-down", "chevron-left", "chevron-right", "close", "copy",
              "download", "external", "folder", "fullscreen", "fullscreen-exit", "grid",
              "layout-continuous", "layout-double", "layout-single", "list", "minus", "more",
              "pencil", "plus", "retry", "search", "window-close", "window-maximize",
              "window-minimize", "window-restore")
MAX_PX = 512
CACHE_SIZE = 256

_HEX = re.compile(r"(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})\Z")
_PX = re.compile(r"[0-9]{1,3}\Z")


def icons_dir() -> Path:
    """The folder of the icon files."""
    return Path(__file__).resolve().parents[2] / "qml" / "MeManga" / "Controls" / "icons"


def parse(id_: str) -> tuple[str, str, int] | None:
    """(name, colour, px) for a valid image id, else None."""
    parts = str(id_).split("/")
    if len(parts) != 3:
        return None
    name, color, px = parts
    if name not in ICON_NAMES or not _HEX.match(color) or not _PX.match(px):
        return None
    size = int(px)
    if not 1 <= size <= MAX_PX:
        return None
    return name, color, size


_lock = threading.RLock()
_svg_bytes: dict[str, bytes] = {}
_cache: OrderedDict[str, QImage] = OrderedDict()
_warned: set[str] = set()


def _svg(name: str) -> bytes:
    with _lock:
        data = _svg_bytes.get(name)
        if data is None:
            data = (icons_dir() / f"{name}.svg").read_bytes()
            _svg_bytes[name] = data
        return data


def render(name: str, color: str, px: int) -> QImage:
    """``name`` drawn at ``px`` x ``px`` physical pixels in ``color``
    (premultiplied ARGB32). Raises ValueError for an invalid SVG and
    OSError for a missing file."""
    renderer = QSvgRenderer(QByteArray(_svg(name)))  # one per render: not thread-safe
    if not renderer.isValid():
        raise ValueError(f"invalid SVG icon: {name}")
    image = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, px, px))
    # The shape gives the coverage, the colour (with its alpha) the pixels.
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(image.rect(), QColor("#" + color))
    painter.end()
    return image


def _empty() -> QImage:
    image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


def _warn_once(id_: str, reason: str) -> None:
    if id_ not in _warned:
        _warned.add(id_)
        logger.warning("Icon %r not drawn: %s", id_, reason)


def cached(id_: str) -> QImage:
    """The image for ``id_``, rendered once (LRU of CACHE_SIZE images). An
    invalid id, a missing file or an invalid SVG gives a 1x1 transparent
    image and one warning. Never raises."""
    with _lock:
        image = _cache.get(id_)
        if image is not None:
            _cache.move_to_end(id_)
            return image
        parsed = parse(id_)
        if parsed is None:
            _warn_once(id_, "invalid id")
            return _empty()
        try:
            image = render(*parsed)
        except (OSError, ValueError) as error:
            _warn_once(id_, str(error))
            return _empty()
        _cache[id_] = image
        if len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
        return image
