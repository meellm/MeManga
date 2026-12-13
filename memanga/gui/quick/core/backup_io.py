"""The library backup as files (the widget's ``_export``, ``_import`` and
``_import_write``): written as JSON, read and checked, and written into
the config and the state in place, by replacing the library or adding the
series it does not have. No Qt; the reading and writing of files runs in
the background, the writes into the objects on the GUI thread.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ....backup import (BackupVersionError, export_payload, validate_backup,
                        validate_tracker_fields)

NOT_JSON = "This file is not valid JSON."
NOT_A_BACKUP = "This is not a MeManga backup."


class BackupProblem(Exception):
    """A file that is not a backup this version can read; ``text`` is what
    the user reads."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


def export_to(path: Any, config: Any, state: Any) -> int:
    """Write the library and its state to ``path`` (through a temporary
    file beside it, moved into place); returns the series written."""
    data = export_payload(config.get("manga", []), state.get("manga", {}))
    target = Path(path)
    handle, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp",
                                         dir=str(target.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, default=str)
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return len(data["manga"])


def read_backup(path: Any) -> tuple[list, dict]:
    """The series and their checked state of the backup at ``path``.
    Raises :class:`BackupProblem` for a file that is not one."""
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise BackupProblem(NOT_JSON) from None
    try:
        data = validate_backup(data)
    except BackupVersionError as error:
        raise BackupProblem(str(error)) from None
    manga = data.get("manga", [])
    if not isinstance(manga, list):
        raise BackupProblem(NOT_A_BACKUP)
    # Tracker links are checked and remote snapshots dropped before
    # anything is written.
    try:
        manga_state = validate_tracker_fields(manga, data.get("state", {}))
    except BackupVersionError as error:
        raise BackupProblem(str(error)) from None
    return manga, manga_state


def _save_list(config: Any, manga: list) -> None:
    """Set the library and save; a failed save puts the old list back in
    memory and raises."""
    old = config.get("manga", [])
    config.set("manga", manga)
    try:
        config.save()
    except BaseException:
        config.set("manga", old)
        raise


def write_replace(config: Any, state: Any, manga: list, manga_state: dict) -> int:
    """The backup becomes the library: the config first (saved), then the
    state. Returns the series in it."""
    _save_list(config, list(manga))
    state.set("manga", manga_state)
    return len(manga)


def write_merge(config: Any, state: Any, manga: list, manga_state: dict) -> int:
    """Add the series the library does not have (titles compared without
    case) and merge the state of all of them. Returns the series added."""
    existing = list(config.get("manga", []) or [])
    titles = {str(entry.get("title", "")).lower(): str(entry.get("title", ""))
              for entry in existing}
    aliases: dict[str, str] = {}
    added = 0
    for entry in manga:
        title = str(entry.get("title", ""))
        known = titles.get(title.lower())
        if known is not None:
            if title != known:
                aliases[title] = known
            continue
        existing.append(entry)
        titles[title.lower()] = title
        added += 1
    _save_list(config, existing)
    state.merge_missing_manga_state(manga_state, merge_existing_downloaded=True,
                                    title_aliases=aliases)
    return added
