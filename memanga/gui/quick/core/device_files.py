"""What a series has on this device (the "N on this device" fact): its
chapter files and image folders in the series folders, their formats and
their size. ``look`` walks folders, so it runs on a worker, never on the
interface thread. No Qt.

A chapter file is a PDF, EPUB, CBZ or ZIP file; an image chapter is a
"Chapter <label>" folder (the downloader's names, see
``reader/artifact.py``). Other files (covers, notes) are not counted.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

# Suffix -> name, in the order the label lists them; image folders last.
FORMATS = ((".pdf", "PDF"), (".epub", "EPUB"), (".cbz", "CBZ"), (".zip", "ZIP"))
IMAGES = "Images"
FOLDER_PREFIX = "Chapter "
MB = 1024 * 1024
SEP = " · "


@dataclass(frozen=True)
class OnDevice:
    """``folders``: series folders looked in; ``found``: chapter files
    and folders in them; ``size``: their bytes; ``kinds``: the names of
    the formats found, in label order."""

    folders: int = 0
    found: int = 0
    size: int = 0
    kinds: tuple[str, ...] = ()


def _folder_size(path: str) -> int:
    total = 0
    with os.scandir(path) as entries:
        for entry in entries:
            try:
                if entry.is_file():
                    total += entry.stat().st_size
            except OSError:
                continue
    return total


def look(folders: Iterable[Path]) -> OnDevice:
    """The chapter files and image folders directly in ``folders``. An
    entry that cannot be read is skipped; a folder that cannot be listed
    counts as looked in, with nothing found."""
    suffixes = dict(FORMATS)
    looked = found = size = 0
    seen: set[str] = set()
    for folder in folders:
        looked += 1
        try:
            with os.scandir(folder) as entries:
                listed = list(entries)
        except OSError:
            continue
        for entry in listed:
            try:
                if entry.is_file():
                    name = suffixes.get(os.path.splitext(entry.name)[1].lower())
                    if name is None:
                        continue
                    size += entry.stat().st_size
                elif entry.is_dir() and entry.name.startswith(FOLDER_PREFIX):
                    name = IMAGES
                    size += _folder_size(entry.path)
                else:
                    continue
            except OSError:
                continue
            found += 1
            seen.add(name)
    kinds = tuple(name for name in [*(n for _s, n in FORMATS), IMAGES] if name in seen)
    return OnDevice(folders=looked, found=found, size=size, kinds=kinds)


def size_text(size: int) -> str:
    """"126 MB", "1.4 GB"; under 1 MB in KB ("640 KB")."""
    if size < MB:
        return f"{math.ceil(max(0, size) / 1024)} KB"
    megabytes = size / MB
    return f"{megabytes:.0f} MB" if megabytes < 1024 else f"{megabytes / 1024:.1f} GB"


def label(on_device: OnDevice | None, recorded: int) -> str:
    """The fact's label for ``recorded`` downloaded chapters: "126 MB ·
    PDF, CBZ", then " · 2 not found" when fewer are on disk. Empty before
    the look, and when no series folder exists (never a guessed format)."""
    if on_device is None or on_device.folders == 0:
        return ""
    parts = []
    if on_device.found:
        parts += [size_text(on_device.size), ", ".join(on_device.kinds)]
    missing = max(0, int(recorded)) - on_device.found
    if missing > 0:
        parts.append(f"{missing} not found")
    return SEP.join(parts)
