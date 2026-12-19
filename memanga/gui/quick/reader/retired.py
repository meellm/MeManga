"""Worker owners that outlive the reader parts that made them.

The chapter indexer and the page loader emit their results from worker
threads, and their ``shutdown()`` does not wait for those threads. A
worker may still be inside an emit when the session or window that owned
it is deleted; deleting the owner's children then frees the object the
worker is emitting on. :func:`retire` takes a shut owner away from its
parent and keeps it, with no receivers left, until the process ends.
There is one session and one window per application, so this keeps two
small objects.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import QObject

logger = logging.getLogger(__name__)

_RETIRED: list[QObject] = []


def retire(owner: QObject, signal: Any, slot: Callable) -> None:
    """Disconnect ``slot`` from ``owner``'s ``signal`` and keep ``owner``
    (already shut down) for the rest of the process."""
    try:
        signal.disconnect(slot)
    except (RuntimeError, TypeError):
        pass  # not connected
    try:
        owner.setParent(None)
    except RuntimeError:
        logger.debug("A retired worker owner was already deleted")
        return
    _RETIRED.append(owner)
