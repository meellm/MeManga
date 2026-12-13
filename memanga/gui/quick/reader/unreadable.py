"""Keep the pages the indexer could not read (no Qt).

The shared indexer leaves out an archive member or image file it cannot
read, so a corrupt page in the middle of a chapter would vanish and the
chapter would show one page fewer. The reader keeps such a page in its
place instead: it gets no size and fails to load, so the reader shows
its failure box with Retry and the page count stays right.

Only image archives (.cbz, .zip) and image folders are listed again;
PDF and EPUB pages come from the document itself. When nothing was
readable the chapter stays empty (the "could not be read" message).

``chapter_signature`` tells whether the chapter's file or folder changed
since it was indexed: a damaged chapter replaced on disk is then read
again, as its pages may have other names now.
"""

from __future__ import annotations

import logging
import os
import zipfile
from pathlib import Path

from .page_files import (
    IMAGE_EXTENSIONS,
    KIND_IMAGE,
    KIND_ZIP,
    PageRef,
    archive_member_extensions,
)

logger = logging.getLogger(__name__)

ARCHIVES = (".cbz", ".zip")


def _stat_key(st: os.stat_result) -> tuple[int, int, int]:
    return (st.st_ino, st.st_size, st.st_mtime_ns)


def chapter_signature(path: Path, is_folder: bool) -> tuple | None:
    """What changes when the chapter on disk is replaced or written again:
    the (inode, size, modification time) of a file; of a folder, the same
    for each entry by name, so a page written again in place shows too.
    None when it cannot be read (gone). Detection, not a guarantee."""
    try:
        if not is_folder:
            return _stat_key(os.stat(path))
        with os.scandir(path) as entries:
            return tuple(sorted((entry.name, *_stat_key(entry.stat())) for entry in entries))
    except OSError:
        return None


def _archive_names(path: Path) -> list[str]:
    accepted = archive_member_extensions()
    with zipfile.ZipFile(path, "r") as archive:
        return sorted(name for name in archive.namelist()
                      if not name.startswith("__")
                      and Path(name).suffix.lower() in accepted)


def _folder_files(folder: Path) -> list[Path]:
    return sorted(entry for entry in folder.iterdir()
                  if entry.suffix.lower() in IMAGE_EXTENSIONS)


def _merge(pages: list[PageRef], found: dict, listed: list,
           missing: list[PageRef]) -> list[PageRef]:
    """The listed entries in order: an indexed page where there is one,
    else its sizeless stand-in. The pages as they are when the listing no
    longer holds every indexed page (the chapter changed meanwhile)."""
    if len(found) != len(pages) or not set(found) <= set(listed):
        return list(pages)
    return [found.get(key) or stand_in for key, stand_in in zip(listed, missing)]


def keep_unreadable(pages: list[PageRef], path: Path | None,
                    is_folder: bool) -> list[PageRef]:
    """``pages`` with every page the indexer left out put back in its
    place (no size); ``pages`` as they are when none was readable, for
    other kinds of chapter or when the chapter can't be listed again."""
    if not pages or path is None:
        return list(pages)
    try:
        if is_folder:
            if any(page.kind != KIND_IMAGE for page in pages):
                return list(pages)
            found = {Path(page.source): page for page in pages}
            listed = _folder_files(Path(path))
            missing = [PageRef(entry, KIND_IMAGE) for entry in listed]
            return _merge(pages, found, listed, missing)
        if Path(path).suffix.lower() not in ARCHIVES:
            return list(pages)
        if any(page.kind != KIND_ZIP for page in pages):
            return list(pages)
        found = {page.member: page for page in pages}
        names = _archive_names(Path(path))
        missing = [PageRef(path, KIND_ZIP, member=name) for name in names]
        return _merge(pages, found, names, missing)
    except Exception:
        logger.exception("Couldn't list chapter %s again; showing the "
                         "readable pages only", path)
        return list(pages)
