"""The ``image://cover/...`` provider: cached covers and the striped
placeholder, with rounded corners (see :mod:`.cover_maths` for the id
format).

Images load on Qt's image loading thread, never on the GUI thread. The
provider reads only cover files and draws QImages: it never touches the
cache object's state, the config or the event bus.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtGui import QImage
from PySide6.QtQml import QQmlImageProviderBase
from PySide6.QtQuick import QQuickImageProvider

from . import cover_maths

logger = logging.getLogger("memanga.gui.quick")


class CoverProvider(QQuickImageProvider):
    """Asynchronous provider; ``Image`` caches the result by id."""

    def __init__(self, path_for_key: Callable[[str], Path] | None = None) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image,
                         QQmlImageProviderBase.Flag.ForceAsynchronousImageLoading)
        self._path_for_key = path_for_key
        # Ids whose failure was logged (any loading thread).
        self._logged: set[str] = set()
        self._lock = threading.Lock()

    def requestImage(self, id, size, requestedSize):  # noqa: A002 (Qt's signature)
        # The id fixes the size; requestedSize is ignored.
        spec = None
        try:
            spec = cover_maths.parse(id)
            if spec is None:
                return QImage()
            if spec.kind == "u" and self._path_for_key is not None:
                image = cover_maths.read_scaled(str(self._path_for_key(spec.key)), spec)
                if image is not None:
                    return image
            # No cache, a missing or trimmed file, or bytes that are not an
            # image: the placeholder.
            return cover_maths.placeholder(spec)
        except Exception:
            self._log_once(id)
        try:
            return cover_maths.placeholder(spec) if spec is not None else QImage()
        except Exception:
            return QImage()

    def _log_once(self, id_: str) -> None:
        with self._lock:
            if id_ in self._logged:
                return
            self._logged.add(id_)
        logger.exception("The cover image %s could not be drawn", id_)
