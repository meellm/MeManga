"""The ``image://shadow/...`` provider: CSS box-shadow layers as nine-slice
images (see :mod:`.shadow_maths` for the id format)."""

from __future__ import annotations

from PySide6.QtQuick import QQuickImageProvider

from . import shadow_maths


class ShadowProvider(QQuickImageProvider):
    """Synchronous provider; images are cached by id in shadow_maths."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, id, size, requestedSize):  # noqa: A002 (Qt's signature)
        # The id fixes the size; requestedSize is ignored.
        return shadow_maths.cached(id)
