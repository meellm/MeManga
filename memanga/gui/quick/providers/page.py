"""The ``image://page/<serial>/<page>/<w>/<h>/<tile>`` and
``image://pagefill/<first>/<second>`` providers of the reader.

Both are synchronous: ``requestImage`` runs on the thread that asks (the
interface thread) and only looks an image up (and cuts a tile). Pages are
decoded on the reader's worker pool before an item ever asks.
"""

from __future__ import annotations

import logging
from typing import Callable

from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider

from . import page_maths

logger = logging.getLogger("memanga.gui.quick")


class PageProvider(QQuickImageProvider):
    """Hands over a page tile that is already in memory; ``lookup(id)``
    returns it, or None. A miss or an error gives a transparent pixel."""

    def __init__(self, lookup: Callable[[str], QImage | None]) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._lookup = lookup
        self._logged: set[str] = set()

    def requestImage(self, id, size, requestedSize):  # noqa: A002 (Qt's signature)
        # The id fixes the size; requestedSize is ignored.
        try:
            image = self._lookup(id)
        except Exception:
            if id not in self._logged:
                self._logged.add(id)
                logger.exception("The page image %s could not be looked up", id)
            image = None
        return image if image is not None else page_maths.blank()


class PageFillProvider(QQuickImageProvider):
    """The stand-in's band tile; the id is the two colours, hex without
    "#"."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, id, size, requestedSize):  # noqa: A002 (Qt's signature)
        parts = str(id).split("/")
        if len(parts) != 2 or not all(parts):
            return page_maths.blank()
        return page_maths.band_tile("#" + parts[0], "#" + parts[1])
