"""Looking a series' cover up in the background: after it was added, or
after an edit gave a series without a cover a new title or address.

The lookup is the widget's chain (``cover_fallback.find_cover``: the
source's scraper, then MangaDex). A cover found is stored only when the
series still has none; the negative-lookup flag is cleared with it. No Qt.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("memanga.gui.quick")


def look_up(controller: Any, title: str, url: str, host: str) -> int:
    """Start the lookup for ``title`` at ``url`` on ``host``. Returns the
    task id, or 0 when nothing was started."""
    config = controller.config

    def find() -> Any:
        from ...cover_fallback import find_cover

        return find_cover(config, host, url, title)

    def done(cover: Any) -> None:
        if not cover or controller.closing:
            return
        changed = []

        def set_cover(entry: dict) -> bool:
            if entry.get("cover_url"):
                return False
            entry["cover_url"] = cover
            entry.pop("cover_lookup_failed", None)
            changed.append(True)
            return True

        try:
            config.update_manga(title, set_cover)
        except Exception:
            logger.debug("Could not store the cover of %r", title, exc_info=True)
            return
        if changed:
            controller.events.publish("library_updated", {"title": title})

    def failed(error: BaseException) -> None:
        logger.debug("No cover found for %r: %s", title, error)

    return controller.tasks.run(find, done, failed)
