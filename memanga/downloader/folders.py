"""Managed download folders: rename, locate and delete a manga's files."""

import functools
import os
import shutil
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from .naming import (DEFAULT_NAMING_TEMPLATE, _chapter_base_name,
                     _chapter_filename_labels, _sanitize_filename)

# Extensions download_chapter gives one-file chapters.
_CHAPTER_FILE_SUFFIXES = (".pdf", ".epub", ".cbz", ".zip")


def rename_manga_downloads(download_dir, old_title: str, new_title: str) -> List[Path]:
    """Move a manga's downloaded files when the manga is renamed.

    Downloads live under ``<download_dir>/<sanitized title>/`` and the
    default naming template embeds the title in each file
    (``{title} - Chapter N``). The reader derives both the folder and the
    file name from the manga's current title, so a rename leaves the old
    files unreachable — the chapter shows as downloaded but "Read" finds
    nothing.

    This moves the per-manga folder to the new title and rewrites the
    title prefix on any contained file or folder name so the reader's
    lookup matches again. Existing files at the destination are left
    untouched rather than overwritten.

    Returns the chapters left in the old folder because their new name is
    taken; empty when all of them moved or there was nothing to move.
    """
    old_safe = _sanitize_filename(old_title)
    new_safe = _sanitize_filename(new_title)
    if not old_safe or not new_safe or old_safe == new_safe:
        return []

    base = Path(download_dir)
    old_dir = base / old_safe
    if not old_dir.is_dir():
        return []

    new_dir = base / new_safe
    new_dir.mkdir(parents=True, exist_ok=True)

    left = []
    for entry in list(old_dir.iterdir()):
        name = entry.name
        # Swap the leading title prefix (e.g. "Old - Chapter 5.cbz" ->
        # "New - Chapter 5.cbz"). Names that don't start with the title
        # (e.g. image-format "Chapter 5" folders) are moved as-is.
        if name.startswith(old_safe):
            name = new_safe + name[len(old_safe):]
        target = new_dir / name
        if target.exists():
            if _is_chapter(entry) and not target.samefile(entry):
                left.append(entry)
            continue
        shutil.move(str(entry), str(target))

    # Drop the old folder if it's now empty; leave it if collisions
    # forced some files to stay behind.
    try:
        old_dir.rmdir()
    except OSError:
        pass

    return left


def _is_chapter(entry: Path) -> bool:
    """Whether ``entry`` of a manga's folder is a chapter, and not a file the
    system keeps there, such as .DS_Store or Thumbs.db."""
    return not entry.name.startswith("._") and (
        entry.is_dir() or entry.suffix.lower() in _CHAPTER_FILE_SUFFIXES)


class UnsafeDownloadPathError(Exception):
    """A manga's download folder can't be deleted safely."""


def find_manga_downloads(download_dir, title: str) -> Optional[Path]:
    """Return the manga's managed download folder, or ``None`` if absent.

    Only ``<download_dir>/<sanitized title>`` is considered — the folder
    ``download_chapter`` writes to. Raises ``UnsafeDownloadPathError``
    when that entry is a symlink, not a directory, or resolves anywhere
    but directly inside the download root (issue #349).
    """
    root = Path(download_dir).expanduser()
    if not root.is_dir():
        return None
    name = _sanitize_filename(title)
    if name in ("", ".", "..") or "/" in name or "\\" in name:
        raise UnsafeDownloadPathError(f"unusable folder name for {title!r}")
    target = root / name
    if not os.path.lexists(target):
        return None
    if target.is_symlink():
        raise UnsafeDownloadPathError(f"{target} is a symlink")
    if not target.is_dir():
        raise UnsafeDownloadPathError(f"{target} is not a directory")
    if target.resolve(strict=True).parent != root.resolve(strict=True):
        raise UnsafeDownloadPathError(f"{target} is outside {root}")
    return target


@functools.lru_cache(maxsize=4096)
def _chapter_file_names(title: str, chapter: str, templates: Tuple[str, ...],
                        sources: Tuple[str, ...]) -> Tuple[str, ...]:
    """Names download_chapter writes, or older versions wrote, for
    ``chapter`` with each of ``templates`` and ``sources``.

    Pure, so the result is cached: pass tuples. An image folder's raw
    ``Chapter <label>`` name is kept after its safe form for folders saved
    by older versions."""
    labels = _chapter_filename_labels(str(chapter))
    bases = []
    for label in labels:
        for template in templates:
            for source in sources:
                bases.append(_chapter_base_name(template, title, label, source))
                # Older versions cut the whole name at the length cap.
                bases.append(_sanitize_filename(
                    template.replace("{title}", title)
                            .replace("{chapter}", label)
                            .replace("{source}", source)))
    names = []
    for base in dict.fromkeys(bases):
        names.extend(f"{base}{suffix}" for suffix in _CHAPTER_FILE_SUFFIXES)
    for label in labels:
        folder = f"Chapter {label}"
        safe = _sanitize_filename(folder)
        names.append(safe)
        if folder != safe and "\0" not in folder:
            names.append(folder)
    return tuple(names)


def _plain_name(name: str) -> bool:
    """True for a single path component that names an entry."""
    return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name


def find_chapter_downloads(download_dir, title: str, chapter: str, *,
                           templates: Iterable[str] = (),
                           sources: Iterable[str] = (),
                           recorded: Iterable[str] = (),
                           others: Iterable[str] = (),
                           claimed: Iterable[str] = ()) -> List[Path]:
    """Saved copies of one chapter, best match first (issue #355).

    Only entries directly inside the manga's managed folder count (see
    ``find_manga_downloads``; its ``UnsafeDownloadPathError`` propagates).
    ``recorded`` are paths from the download history, newest first; one
    elsewhere is ignored. Then come the names download_chapter writes for
    this chapter with ``templates`` (the default template is always
    tried) and ``sources`` (for ``{source}``; no source is always
    tried), in the current and older label forms: a file per one-file
    format, or an image format's ``Chapter <label>`` folder.

    A file must belong to this chapter. ``others`` are the manga's other
    chapter labels and ``claimed`` the history paths of those chapters: a
    name another chapter could have been saved under ("2.0" is an older
    name of chapter "2" and of chapter "2.0") is left out unless the
    history records it for this chapter, and a name recorded for another
    chapter is always left out. Nothing is matched loosely, and symlinks
    are never returned.

    The lookup inside the folder is ``chapter_downloads_in``.
    """
    folder = find_manga_downloads(download_dir, title)
    if folder is None:
        return []
    return chapter_downloads_in(folder, title, chapter, templates=templates,
                                sources=sources, recorded=recorded,
                                others=others, claimed=claimed)


def chapter_downloads_in(folder: Path, title: str, chapter: str, *,
                         templates: Iterable[str] = (),
                         sources: Iterable[str] = (),
                         recorded: Iterable[str] = (),
                         others: Iterable[str] = (),
                         claimed: Iterable[str] = ()) -> List[Path]:
    """Saved copies of one chapter in ``folder``, best match first.

    The caller vouches for ``folder``: a real directory it is allowed to
    read. Only entries directly inside it are returned, and symlinks are
    never returned. ``templates``, ``sources``, ``recorded``, ``others``
    and ``claimed`` follow the rules of ``find_chapter_downloads``.
    """
    folder = Path(folder)
    resolved_folder = folder.resolve()

    def in_folder(paths):
        names = []
        for path in paths:
            path = Path(path)
            try:
                if path.parent.resolve() == resolved_folder:
                    names.append(path.name)
            except OSError:
                continue
        return names

    chapter = str(chapter)
    templates = tuple(dict.fromkeys([*templates, DEFAULT_NAMING_TEMPLATE]))
    sources = tuple(dict.fromkeys([*sources, ""]))
    claimed_names = set(in_folder(claimed))
    own = _chapter_file_names(title, chapter, templates, sources)
    shared = set(claimed_names)
    # The other chapters' names only ever leave out own names: none of
    # those on disk, nothing to leave out.
    if any(_plain_name(name) and os.path.lexists(folder / name) for name in own):
        for other in dict.fromkeys(str(o) for o in others):
            if other != chapter:
                shared.update(_chapter_file_names(title, other, templates, sources))
    names = [name for name in in_folder(recorded) if name not in claimed_names]
    names += [name for name in own if name not in shared]

    found = []
    for name in dict.fromkeys(names):
        if not _plain_name(name):
            continue
        candidate = folder / name
        if candidate.is_symlink() or candidate in found:
            continue
        if candidate.is_file() or candidate.is_dir():
            found.append(candidate)
    return found


def delete_manga_downloads(download_dir, title: str) -> Optional[Path]:
    """Delete the manga's managed download folder; return what was removed.

    Returns ``None`` when there is nothing to delete. Symlinks inside the
    folder are unlinked, never followed.
    """
    target = find_manga_downloads(download_dir, title)
    if target is None:
        return None
    shutil.rmtree(target)
    return target
