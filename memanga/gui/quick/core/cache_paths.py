"""Where the app keeps its per-library cache folders: the reader's online
pages (``online/<namespace>``) and the download queue's work folders
(``work/<namespace>``), both in the user's cache location
(``QStandardPaths.CacheLocation``)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QStandardPaths

WORK_NAME = "work"


def cache_location() -> Path:
    return Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.CacheLocation))


def namespace(controller: Any) -> str:
    """The cache folder of the library ``controller`` opened: the first 16
    hex digits of SHA-256 of its config folder (made absolute, nothing
    read from disk), or "default" without one. The config folder's lock
    lets one app run per library, so each name has one owner."""
    config = getattr(controller, "config", None)
    folder = getattr(config, "config_dir", None)
    if not folder or not isinstance(folder, (str, os.PathLike)):
        return "default"
    path = os.path.abspath(os.fspath(folder))
    return hashlib.sha256(path.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def work_root(controller: Any, cache: Path | None = None) -> Path:
    """The download work folder of the library ``controller`` opened."""
    base = cache_location() if cache is None else Path(cache)
    return base / WORK_NAME / namespace(controller)
