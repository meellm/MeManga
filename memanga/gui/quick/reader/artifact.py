"""Finding a chapter's file or image folder in the download directory.

A chapter resolves by the names the downloader writes or wrote (the
sanitised title folder first, then the raw title folder; the current and
older label forms; the configured naming template and the series'
sources), by the download history, and, for a chapter the state records
as downloaded, by a bounded lookup for a file renamed by hand. A name that
could belong to another downloaded chapter is not taken for this one.
Nothing outside the download directory and no symbolic link is ever
returned, and nothing is read: these functions only look.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ARCHIVE_SUFFIXES = (".pdf", ".epub", ".cbz", ".zip")

# A chapter marker and its number: "Chapter 5", "ch5", "ch.5", "CH_05.5".
# Not inside a word ("March 5", "sketch5"), and not part of a longer
# number ("Chapter 50", "Chapter 5.5.1").
_MARKED = re.compile(r"(?<![A-Za-z])(?:chapter|ch)[\s._-]*(\d+)(?:\.(\d+))?(?!\d)",
                     re.ASCII | re.IGNORECASE)
# What after a marked number says it is not that whole chapter (a letter or
# other alphanumeric character right after it, as in "5a" or "5v2", is
# checked apart): a part word after any run of punctuation or spaces
# ("5 Part 2", "5 (Part II)", "5 - Part 2", not "5 partial"), or a further
# number anywhere later in the name, one that does not follow a letter or
# digit ("5.5.1", "5-8", "5 to 8", "5, 6", "5 (2 of 2)", "5 (2026)"; not
# the 2 of "5 v2"), or a number right after "to" or "and" ("5 to8", "5 and6").
_NOT_THIS = re.compile(
    r"[\W_]*(?:part|pt)(?![A-Za-z])"
    r"|[\W_]*(?:to|and)\d"
    r"|.*?(?<![A-Za-z\d])\d",
    re.ASCII | re.IGNORECASE | re.DOTALL)
# Any number in a chapter label: "5", "05", "5.5", the 2 and 5 of "Vol.2 Ch.5".
_ANY_NUMBER = re.compile(r"(\d+)(?:\.(\d+))?", re.ASCII)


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
    folder, each when it is a directory inside the download directory. A
    folder that is the same directory as one already listed is listed once."""
    from ....downloader import _sanitize_filename

    found: list[Path] = []
    for folder in (download_dir / _sanitize_filename(title), download_dir / title):
        if (folder.is_dir() and not any(_same_dir(folder, seen) for seen in found)
                and is_inside(folder, download_dir)):
            found.append(folder)
    return found


def _same_dir(folder: Path, other: Path) -> bool:
    """True when both paths are the same directory; an error counts as not."""
    try:
        return os.path.samefile(folder, other)
    except OSError:
        return False


def known_for(config, state, manga: dict, chapter: str) -> dict:
    """What ``resolve`` needs to know about ``chapter`` of ``manga``: the
    configured naming template, the series' sources, the download history
    of this chapter (``recorded``, newest first) and of the series' other
    chapters (``claimed``), the series' downloaded chapters (``others``)
    and whether this chapter is one of them (``downloaded``)."""
    from ....downloader.sources import _get_sources_from_manga

    chapter = str(chapter)
    title = str(manga.get("title", ""))
    key = title.casefold()
    recorded: list[str] = []
    claimed: list[str] = []
    for entry in state.get_download_history(limit=state.activity.MAX_DOWNLOADS):
        if str(entry.get("title", "")).casefold() != key or not entry.get("path"):
            continue
        if str(entry.get("chapter")) == chapter:
            recorded.append(str(entry["path"]))
        else:
            claimed.append(str(entry["path"]))
    template = config.delivery.naming_template
    sources = [source.get("source") for source in _get_sources_from_manga(manga)]
    sources.append(manga.get("source"))
    return {
        "templates": [template] if isinstance(template, str) and template else [],
        "sources": [s for s in sources if isinstance(s, str) and s],
        "recorded": recorded,
        "claimed": claimed,
        "others": [str(other) for other in state.get_downloaded_chapters(title)],
        "downloaded": state.is_chapter_downloaded(title, chapter),
    }


def _acceptable(path: Path, download_dir: Path) -> bool:
    """A chapter the reader can open: not a symbolic link, inside the
    download directory (this also leaves out a Windows junction that leads
    outside it), and a folder or a regular file with an archive suffix."""
    if path.is_symlink() or not is_inside(path, download_dir):
        return False
    if path.is_dir():
        return True
    return path.is_file() and path.suffix.lower() in ARCHIVE_SUFFIXES


def _number(label: str) -> tuple[int, str] | None:
    """The value of a numeric chapter label ("5", "05" and "5.0" are one
    value, "5.5" another); None for any other label."""
    from ....downloader.naming import _NUMBER_RE

    match = _NUMBER_RE.fullmatch(label)
    if match is None:
        return None
    whole, fraction = match.groups()
    return int(whole), (fraction or "").rstrip("0")


def _numbers(label: str) -> set[tuple[int, str]]:
    """The values of every number in a chapter label, valued as by
    ``_number``."""
    return {(int(whole), (fraction or "").rstrip("0"))
            for whole, fraction in _ANY_NUMBER.findall(label)}


def _marked(text: str) -> tuple[int, str] | None:
    """The one chapter number ``text`` names after a marker; None when it
    names none, more than one, or a part or range of one, or names another
    number after it."""
    values = set()
    for match in _MARKED.finditer(text):
        if text[match.end():match.end() + 1].isalnum():
            return None
        if _NOT_THIS.match(text, match.end()):
            return None
        whole, fraction = match.groups()
        values.add((int(whole), (fraction or "").rstrip("0")))
    return values.pop() if len(values) == 1 else None


def resolve(download_dir: Path, title: str, chapter: str, *,
            templates=(), sources=(), recorded=(), others=(), claimed=(),
            downloaded: bool = False) -> tuple[Path, bool] | None:
    """The chapter's file or image folder and whether it is a folder; None
    when there is none.

    First the names the downloader writes or wrote and the history paths
    (see ``chapter_downloads_in``); ``templates``, ``sources``,
    ``recorded``, ``others`` and ``claimed`` are as there (``known_for``
    gives them). Then, only for a ``downloaded`` chapter with a numeric
    label of a series whose title marks no chapter number, the one entry
    of the series' folders whose name marks this chapter's number and no
    other, when there is exactly one.

    A file the history records for another chapter (``claimed``) is never
    returned, under whatever spelling. When another downloaded label
    differs from this one only in letter case ("5a", "5A"), a file that a
    name of that label also reaches is not returned unless the history
    records it for this chapter.
    """
    from ....downloader.folders import chapter_downloads_in
    from ....downloader.naming import DEFAULT_NAMING_TEMPLATE

    chapter = str(chapter)
    others = tuple(str(o) for o in others)
    lookup = dict(templates=tuple(dict.fromkeys([*templates, DEFAULT_NAMING_TEMPLATE])),
                  sources=tuple(dict.fromkeys([*sources, ""])),
                  recorded=tuple(recorded), others=others, claimed=tuple(claimed))
    twins = tuple(other for other in dict.fromkeys(others)
                  if other != chapter and other.casefold() == chapter.casefold())
    folders = series_dirs(download_dir, title)
    for series in folders:
        try:
            paths = chapter_downloads_in(series, title, chapter, **lookup)
        except OSError:
            continue
        for path in paths:
            try:
                if (_acceptable(path, download_dir)
                        and not _is_claimed(path, lookup["claimed"])
                        and not _is_twins(path, title, twins, lookup["templates"],
                                          lookup["sources"], lookup["recorded"])):
                    return path, path.is_dir()
            except OSError:
                continue
    if not downloaded:
        return None
    return _renamed(download_dir, folders, title, chapter, **lookup)


def _renamed(download_dir: Path, folders: list[Path], title: str, chapter: str, *,
             templates, sources, recorded, others, claimed) -> tuple[Path, bool] | None:
    """The bounded lookup of ``resolve``: a downloaded chapter's file or
    image folder renamed by hand. ``templates`` and ``sources`` already
    hold the default template and the empty source."""
    from ....downloader import _sanitize_filename
    from ....downloader.folders import _chapter_file_names

    target = _number(chapter)
    if target is None:
        return None
    # A title that itself marks a chapter number ("Ch 5 Squad") puts that
    # number in every file name of the series, whatever chapter it holds.
    if any(_MARKED.search(name) for name in (_sanitize_filename(title), title)):
        return None
    # Another downloaded chapter whose label holds the same number ("5.0",
    # "5a", "5 Part 2", "Vol.2 Ch.5" beside "5"): a name cannot say which
    # one it is.
    if any(other != chapter and target in _numbers(other) for other in others):
        return None

    found: list[tuple[Path, bool]] = []
    for series in folders:
        try:
            entries = list(series.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or not _MARKED.search(entry.name):
                continue
            try:
                if not _acceptable(entry, download_dir):
                    continue
                is_folder = entry.is_dir()
            except OSError:
                continue
            if _marked(entry.name if is_folder else entry.stem) == target:
                found.append((entry, is_folder))
    if not found:
        return None

    # Names another downloaded chapter is saved under, and files the
    # history records for one, belong to that chapter.
    taken: set[str] = set()
    for other in dict.fromkeys(others):
        if other != chapter:
            taken.update(_chapter_file_names(title, other, templates, sources))
    candidates = []
    for entry, is_folder in found:
        if entry.name in taken or _is_claimed(entry, claimed):
            continue
        candidates.append((entry, is_folder))
    return candidates[0] if len(candidates) == 1 else None


def _is_twins(path: Path, title: str, twins, templates, sources, recorded) -> bool:
    """True when ``path`` is also the file a name of a ``twins`` label
    reaches (labels that differ only in letter case, on a file system that
    ignores it) and the history does not record it for this chapter."""
    from ....downloader.folders import _chapter_file_names, _plain_name

    if not twins or _is_claimed(path, recorded):
        return False
    names: set[str] = set()
    for twin in twins:
        names.update(_chapter_file_names(title, twin, templates, sources))
    names.discard(path.name)
    return _is_claimed(path, [path.parent / name for name in names if _plain_name(name)])


def _is_claimed(entry: Path, claimed) -> bool:
    """True when a ``claimed`` history path names this very file, under
    whatever spelling (letter case, another route to the folder, a hard
    link). A claimed path that is no longer there claims nothing."""
    try:
        own = os.stat(entry)
    except OSError:
        return False
    for path in claimed:
        try:
            if os.path.samestat(own, os.stat(path)):
                return True
        except OSError:
            continue
    return False


def looked_in(download_dir: Path | None, title: str) -> Path:
    """The folder a failure message names: the sanitised title folder, the
    one the downloader writes to."""
    from ....downloader import _sanitize_filename

    return Path(download_dir or "") / _sanitize_filename(title)
