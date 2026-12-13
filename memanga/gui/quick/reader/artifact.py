"""Finding a chapter's file or image folder in the download directory.

The rules are the widget reader's (``ReaderPage._resolve_chapter_artifact``
and ``_is_inside_download_dir``): the downloader saves under the sanitised
title folder with sort-formatted chapter labels ("2" is "0002.000"), and
older downloads (the raw title folder, the older label forms) stay
reachable. Nothing outside the download directory is ever returned, and
nothing is read: these functions only look.
"""

from __future__ import annotations

from pathlib import Path

ARCHIVE_SUFFIXES = (".pdf", ".epub", ".cbz", ".zip")


def is_inside(candidate: Path, download_dir: Path) -> bool:
    """True when ``candidate`` resolves strictly inside ``download_dir``.

    The download root itself does not qualify. Either path may be missing;
    an error while resolving counts as outside.
    """
    try:
        resolved = candidate.resolve()
        root = download_dir.resolve()
    except OSError:
        return False
    return resolved != root and resolved.is_relative_to(root)


def series_dirs(download_dir: Path, title: str) -> list[Path]:
    """The series' folders: the sanitised title folder, then the raw title
    folder, each when it is a directory inside the download directory."""
    from ....downloader import _sanitize_filename

    found: list[Path] = []
    for folder in (download_dir / _sanitize_filename(title), download_dir / title):
        if folder.is_dir() and folder not in found and is_inside(folder, download_dir):
            found.append(folder)
    return found


def resolve(download_dir: Path, title: str, chapter: str) -> tuple[Path, bool] | None:
    """The chapter's file or image folder and whether it is a folder; None
    when there is none."""
    from ....downloader import _sanitize_filename
    from ....downloader.naming import (DEFAULT_NAMING_TEMPLATE, _chapter_base_name,
                                       _chapter_filename_labels)

    chapter = str(chapter)
    labels = _chapter_filename_labels(chapter)
    folders = series_dirs(download_dir, title)
    for series in folders:
        for label in labels:
            # The current naming shortens a long title so the chapter text
            # stays whole (labels[0] is the current form); older versions
            # sanitised the whole "{title} - Chapter {label}" and cut its
            # end, kept for the older label forms and the raw label.
            bases = []
            if label == labels[0]:
                bases.append(_chapter_base_name(DEFAULT_NAMING_TEMPLATE, title, label))
            if label != labels[0] or label == chapter:
                bases.append(_sanitize_filename(f"{title} - Chapter {label}"))
            for base in dict.fromkeys(bases):
                for suffix in ARCHIVE_SUFFIXES:
                    path = series / f"{base}{suffix}"
                    if path.exists():
                        return path, False
            # The downloader writes only a single-component "Chapter
            # <label>" folder: require that shape for image folders.
            folder = series / f"Chapter {label}"
            if (folder.parent == series and is_inside(folder, download_dir)
                    and folder.is_dir()):
                return folder, True
    # Anything chapter-shaped in the series folders.
    for series in folders:
        for item in series.iterdir():
            if item.is_file() and any(f"chapter {label.lower()}" in item.stem.lower()
                                      for label in labels):
                return item, False
            if item.is_dir() and any(label in item.name for label in labels):
                return item, True
    return None


def looked_in(download_dir: Path | None, title: str) -> Path:
    """The folder a failure message names: the sanitised title folder, the
    one the downloader writes to."""
    from ....downloader import _sanitize_filename

    return Path(download_dir or "") / _sanitize_filename(title)
