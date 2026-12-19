"""Writes to one series' config entry, with the widget series page's
roll-back rule: a failed save puts the old values back in memory, so the
interface never shows what was not saved."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("memanga.gui.quick")


def write_entry(config: Any, title: str, values: dict) -> BaseException | None:
    """Set ``values`` on the series' config entry and save. On a failed
    save the old values are put back in memory (not saved again). Returns
    the error, ``LookupError("not in the library")`` when there is no such
    series, else None."""
    missing = object()
    before: dict = {}

    def _set(entry: dict) -> None:
        for key, value in values.items():
            before[key] = entry.get(key, missing)
            entry[key] = value

    def _put_back(entry: dict) -> bool:
        for key, old in before.items():
            if old is missing:
                entry.pop(key, None)
            else:
                entry[key] = old
        return False  # no save

    try:
        found = config.update_manga(title, _set)
    except Exception as error:
        try:
            config.update_manga(title, _put_back)
        except Exception:
            logger.exception("Could not put the old values of %r back", title)
        return error
    return None if found else LookupError("not in the library")
