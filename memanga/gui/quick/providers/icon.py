"""The ``image://icon/<name>/<color>/<px>`` provider (see :mod:`.icon_render`)."""

from __future__ import annotations

from PySide6.QtQuick import QQuickImageProvider

from . import icon_render


class IconProvider(QQuickImageProvider):
    """Synchronous provider; images are cached by id in icon_render."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, id, size, requestedSize):  # noqa: A002 (Qt's signature)
        # The id fixes the size; requestedSize is ignored.
        return icon_render.cached(id)
