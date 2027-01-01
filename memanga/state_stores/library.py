"""Library and download state: what is saved on disk for each manga."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from ..backup import merge_backup_state, without_remote_state
from ..chapters import chapter_sort_key, chapter_value
from ..trackers.mapping import (MAX_PROGRESS, covered, download_baseline, local_target,
                                mark_read_elsewhere, read_elsewhere_marks, valid_progress)
from ._base import StateDomain, snapshot, without_groups


@lru_cache(maxsize=4096)
def _label_value(label: str) -> Optional[float]:
    """``chapter_value`` of a label, kept: the shelf asks for every read
    chapter of every series on each refresh. Only for ``str`` labels, as
    1 and True would share an entry."""
    return chapter_value(label)


def _give_back(entry: Dict[str, Any], before: Dict[str, Any], keys: Tuple[str, ...]) -> None:
    """Give ``keys`` of ``entry`` the values of ``before`` again."""
    for key in keys:
        entry.pop(key, None)
        if key in before:
            entry[key] = before[key]


class LibraryStore(StateDomain):
    """Manga entries, downloaded and read-elsewhere chapters, saved
    chapter groups, and whole-entry operations (reset, rename, remove,
    backup import)."""

    __slots__ = ()

    def get_entry(self, manga_title: str) -> Dict[str, Any]:
        """Get full state for a manga (a snapshot, not the live entry)."""
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title, {})
            return {k: snapshot(v) for k, v in entry.items()}

    def get_last_chapter(self, manga_title: str) -> Optional[str]:
        """The latest chapter downloaded, whatever was downloaded after it."""
        return self._backend._entry_value(manga_title, "last_chapter")

    def set_last_chapter(self, manga_title: str, chapter: Optional[str]) -> None:
        """Set the last downloaded chapter for a manga.

        Marks dirty rather than syncing — the app's 5s flush timer + the
        closeEvent flush cover durability without thrashing disk on
        every per-chapter update.
        """
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            data["manga"][manga_title]["last_chapter"] = chapter
            data["manga"][manga_title]["last_updated"] = datetime.now().isoformat()
            self._backend._mark_dirty()

    def get_downloaded(self, manga_title: str) -> List[str]:
        """Get list of all downloaded chapter numbers for a manga."""
        return self._backend._entry_value(manga_title, "downloaded", [])

    def add_downloaded(self, manga_title: str, chapter: str) -> None:
        """Mark a chapter as downloaded. It becomes the last chapter, where
        later checks start, unless a later one is that already."""
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]

            if "downloaded" not in entry:
                entry["downloaded"] = []

            chapter_str = str(chapter)
            if chapter_str not in entry["downloaded"]:
                entry["downloaded"].append(chapter_str)
                entry["downloaded"].sort(key=chapter_sort_key)

            if entry.get("new_chapters"):
                entry["new_chapters"] = [
                    c for c in entry["new_chapters"] if c.get("number") != chapter_str]
                entry["new_chapters_available"] = len(entry["new_chapters"])
            last = entry.get("last_chapter")
            if not last or chapter_sort_key(chapter_str) >= chapter_sort_key(last):
                entry["last_chapter"] = chapter_str
            entry["last_updated"] = datetime.now().isoformat()
            self._backend._mark_dirty()

    def is_downloaded(self, manga_title: str, chapter: str) -> bool:
        """Check if a chapter has been downloaded."""
        return str(chapter) in self.get_downloaded(manga_title)

    def remove_downloaded(self, manga_title: str, chapter: str) -> bool:
        """Drop a single chapter from the downloaded list (issue #104).

        Deliberately narrow: it touches only ``downloaded`` and leaves
        ``read_chapters`` alone, so removing a chapter's local file after
        it is read returns the Detail row to the Download state without
        losing read progress. Returns True if the chapter was present.
        No-op for unknown manga or chapters not marked downloaded.
        """
        with self._backend._locked() as data:
            manga_state = data.get("manga", {}).get(manga_title)
            if not manga_state:
                return False
            downloaded = manga_state.get("downloaded", [])
            chapter_str = str(chapter)
            if chapter_str not in downloaded:
                return False
            downloaded.remove(chapter_str)
            manga_state.get("saved_chapter_groups", {}).pop(chapter_str, None)
            self._backend._mark_dirty()
            return True

    def set_chapter_groups(self, manga_title: str, chapter: str, source: str,
                           group_ids: List[str], group_names: List[str]) -> None:
        """Record the scanlation group(s) of a saved chapter (issue #400).

        Kept apart from ``available_chapters`` so a later check, which may
        drop a removed group's upload from the feed, can't erase who the
        saved file came from.
        """
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            entry.setdefault("saved_chapter_groups", {})[str(chapter)] = {
                "source": source,
                "group_ids": list(group_ids or []),
                "group_names": list(group_names or []),
            }
            self._backend._mark_dirty()

    def get_chapter_groups(self, manga_title: str, chapter: str) -> Dict[str, Any]:
        """Saved chapter's group record, or an empty dict if none was kept."""
        groups = self._backend._entry_value(manga_title, "saved_chapter_groups", {}) or {}
        return groups.get(str(chapter), {})

    # ── External chapters (already read outside the app) ───────────────

    def mark_external(self, manga_title: str, chapter: str) -> None:
        """Record a chapter that was read outside MeManga.

        Stored separately from `downloaded` so the app never lies about what's
        on disk; the Detail page renders these as "Read elsewhere" rows.
        """
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            if "external_chapters" not in entry:
                entry["external_chapters"] = []
            ch_str = str(chapter)
            if ch_str not in entry["external_chapters"]:
                entry["external_chapters"].append(ch_str)
                entry["external_chapters"].sort(key=chapter_sort_key)
                self._backend._mark_dirty()

    def get_external(self, manga_title: str) -> List[str]:
        """Get the chapters the user marked as already read elsewhere."""
        return self._backend._entry_value(manga_title, "external_chapters", [])

    def is_external(self, manga_title: str, chapter: str) -> bool:
        """Whether a chapter was previously marked as read-elsewhere."""
        return str(chapter) in self.get_external(manga_title)

    def get_marked_unread(self, manga_title: str) -> List[str]:
        """Get the chapters marked unread by hand that
        ``read_elsewhere_upto`` reaches."""
        return self._backend._entry_value(manga_title, "unread_chapters", []) or []

    # ── Progress read elsewhere, from a tracker ────────────────────────
    # ``read_elsewhere_upto`` is the user's reading progress as a tracker
    # reported it ("chapters up to N were read elsewhere"). It is reading
    # data, exported like ``external_chapters``, and becomes
    # ``external_chapters`` once the chapter list is known.

    def get_read_elsewhere_upto(self, manga_title: str) -> Optional[int]:
        """The progress read elsewhere, or None when none was recorded."""
        return valid_progress(
            self._backend._entry_value(manga_title, "read_elsewhere_upto"))

    def raise_read_elsewhere_upto(self, manga_title: str, upto: int) -> bool:
        """Record that chapters up to ``upto`` were read elsewhere, and
        mark the listed and the new ones the rise adds.

        Only ever raises the recorded value. Returns whether it changed.
        Marks the state dirty.
        """
        value = valid_progress(upto)
        if value is None:
            raise ValueError(
                f"progress must be a whole number from 0 to {MAX_PROGRESS}")
        with self._backend._locked() as data:
            current = valid_progress(
                data.get("manga", {}).get(manga_title, {}).get("read_elsewhere_upto"))
            if value == 0 or (current is not None and value <= current):
                return False
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            before = covered(entry)
            entry["read_elsewhere_upto"] = value
            mark_read_elsewhere(entry, before)
            new = [c.get("number") for c in entry.get("new_chapters") or []]
            earlier = [*read_elsewhere_marks(current, new), *(entry.get("read_chapters") or [])]
            external = entry.get("external_chapters") or []
            risen = read_elsewhere_marks(value, new, earlier, external)
            if risen:
                entry["external_chapters"] = sorted([*external, *risen], key=chapter_sort_key)
            self._backend._mark_dirty()
            return True

    def get_progress(self, manga_title: str) -> Optional[int]:
        """The series' read progress: the highest finished or
        read-elsewhere chapter, or ``read_elsewhere_upto`` when higher
        (see :func:`memanga.trackers.mapping.local_target`). None when
        nothing counts. Not the download count, not the reading cursor."""
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title)
            if not isinstance(entry, dict):
                return None
            read = entry.get("read_chapters")
            external = entry.get("external_chapters")
            return local_target(read if isinstance(read, list) else [],
                                external if isinstance(external, list) else [],
                                entry.get("read_elsewhere_upto"))

    def get_read_counts(self, manga_title: str) -> Tuple[int, int]:
        """(read, total) chapters of a series, counted without a snapshot.

        A chapter is read when it was finished here or marked as read
        elsewhere. ``read_elsewhere_upto`` N stands for N chapters, listed
        or not, less the unread ones up to N, plus the read ones past N.
        ``total`` is the read chapters and the unread ones (listed or
        downloaded), so ``total - read`` is always the number unread, also
        when the source no longer lists what was read; it is 0 while there
        is no chapter list. Chapters of ``hidden_groups`` count only when
        they are read or downloaded.
        """
        hidden = self._backend.hidden_groups()
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title) or {}
            done = {str(label) for key in ("read_chapters", "external_chapters")
                    for label in entry.get(key) or []}
            listed = {str(chapter["number"])
                      for chapter in without_groups(entry.get("available_chapters"), hidden)}
            has_list = bool(without_groups(entry.get("available_chapters"), ()))
            if has_list:
                listed.update(str(label) for label in entry.get("downloaded") or [])
            unread = listed - done
            read = len(done)
            upto = valid_progress(entry.get("read_elsewhere_upto"))
            if upto:
                past = sum(1 for v in map(_label_value, done) if v is None or v > upto)
                skipped = sum(1 for v in map(_label_value, unread)
                              if v is not None and 0 <= v <= upto)
                read = max(read, upto - skipped + past)
            return read, read + len(unread) if has_list else 0

    def ensure_download_baseline(self, manga_title: str) -> Optional[str]:
        """Record where automatic downloads of a series start, from the
        progress a tracker reported, and save the state.

        ``last_chapter`` becomes ``download_baseline(read_elsewhere_upto,
        last_chapter)``: the progress, when there is one and no
        ``last_chapter`` is set yet (it is never lowered or replaced).
        Returns the value written, or None when nothing was written. Only
        ``last_chapter`` and ``last_updated`` change; if the save raises,
        both are put back in memory and the error is raised.
        """
        missing = object()
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title)
            if not isinstance(entry, dict):
                return None
            value = download_baseline(entry.get("read_elsewhere_upto"),
                                      entry.get("last_chapter"))
            if value is None:
                return None
            before: Dict[str, Any] = {key: entry.get(key, missing)
                                      for key in ("last_chapter", "last_updated")}
            entry["last_chapter"] = value
            entry["last_updated"] = datetime.now().isoformat()
            try:
                self._backend.save()
            except BaseException:
                for key, old in before.items():
                    if old is missing:
                        entry.pop(key, None)
                    else:
                        entry[key] = old
                raise
            return value

    def drop_read_elsewhere_from(self, manga_title: str,
                                 stated: Optional[float]) -> Callable[[], None]:
        """Take back the "read elsewhere" marks from chapter ``stated`` on
        (all of them, for None), and save the state.

        A chapter that a tracker's progress covers keeps its mark, and so
        does a label without a number. Nothing else changes. Returns a call
        that puts the marks back; if the save raises they are back.
        """
        keys = ("external_chapters", "last_updated")
        start = float("-inf") if stated is None else stated
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title)
            if not isinstance(entry, dict):
                return lambda: None
            before = {key: entry[key] for key in keys if key in entry}
            marked = entry.get("external_chapters") or []
            tracked = read_elsewhere_marks(entry.get("read_elsewhere_upto"), marked)
            entry["external_chapters"] = [
                label for label in marked
                if (value := chapter_value(label)) is None or value < start
                or str(label) in tracked]
            entry["last_updated"] = datetime.now().isoformat()

            def put_back() -> None:
                with self._backend._locked():
                    _give_back(entry, before, keys)
                    self._backend.save()

            try:
                self._backend.save()
            except BaseException:
                _give_back(entry, before, keys)
                raise
            return put_back

    # ── Whole-entry operations ─────────────────────────────────────────

    def reset_progress(self, manga_title: str, from_chapter: float = 0) -> None:
        """Reset a manga's download progress to re-download from a specific chapter.
        If from_chapter is 0, clears everything for a full re-download.
        If from_chapter is N, keeps chapters < N downloaded and re-downloads N onwards.
        """
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            if from_chapter == 0:
                entry["last_chapter"] = None
                entry["downloaded"] = []
                entry["partial_chapters"] = {}
            else:
                # Keep only chapters before from_chapter, remove the rest.
                # Labelled chapters (e.g. "Chapter 3" or "3 Part 1") compare
                # by their embedded chapter number. Labels with no number are preserved
                # because they cannot be ordered safely against the threshold.
                def _keep_downloaded(ch):
                    num = chapter_value(ch)
                    return num is None or num < from_chapter

                entry["downloaded"] = [
                    ch for ch in entry.get("downloaded", [])
                    if _keep_downloaded(ch)
                ]
                entry["partial_chapters"] = {
                    ch: info
                    for ch, info in entry.get("partial_chapters", {}).items()
                    if _keep_downloaded(ch)
                }
                entry["last_chapter"] = None
            entry["last_updated"] = datetime.now().isoformat()
            self._backend.save()

    def rename(self, old_title: str, new_title: str) -> bool:
        """Move a manga's state entry to a new title (edit/rename flows).

        Issue #110: replaces the GUI's direct ``_data`` pokes so renames go
        through the lock like every other mutation.

        Issue #392: its download-history rows move with it, so deleting
        its history later finds them. A manga added under the old title
        afterwards logs new rows, which stay its own. The rows move even
        without a state entry (history kept from an earlier removal);
        returns whether anything moved. A rename that cannot be saved is
        undone before the error goes on.
        """
        with self._backend._locked() as data:
            manga = data.get("manga", {})
            rows = [row for row in data.get("download_history", [])
                    if row.get("title") == old_title]
            replaced, entry = manga.get(new_title), manga.pop(old_title, None)
            if entry is None and not rows:
                return False
            if entry is not None:
                manga[new_title] = entry
            for row in rows:
                row["title"] = new_title
            saved = False
            try:
                self._backend.save()
                saved = True
            finally:
                if not saved:
                    for row in rows:
                        row["title"] = old_title
                    for title, value in ((old_title, entry), (new_title, replaced)):
                        manga.pop(title, None)
                        if value is not None:
                            manga[title] = value
                    self._backend._mark_dirty()
            return True

    def has_history(self, manga_title: str) -> bool:
        """Whether anything is still saved under ``manga_title``: a state
        entry or download-history rows (issue #392).

        Renaming a manga onto such a title would mix its history with
        records that can't be told apart from it, so rename flows refuse.
        """
        with self._backend._locked() as data:
            return (manga_title in data.get("manga", {})
                    or any(e.get("title") == manga_title
                           for e in data.get("download_history", [])))

    def remove(self, manga_title: str) -> bool:
        """Remove a manga from state."""
        with self._backend._locked() as data:
            if manga_title in data.get("manga", {}):
                del data["manga"][manga_title]
                self._backend.save()
                return True
            return False

    def merge_missing(
        self,
        imported_state: Dict[str, Any],
        *,
        merge_existing_downloaded: bool = False,
        title_aliases: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Merge imported manga state entries without replacing local state.

        Issue #110: Settings backup import used to build a snapshot with
        get("manga"), mutate it, then set("manga") wholesale. A worker update
        between those calls could be overwritten. Keep the read/merge/save under
        the State lock so local worker mutations serialize with import.
        """
        if imported_state is None:
            imported_state = {}
        if not isinstance(imported_state, dict):
            raise TypeError("imported_state must be a dict")
        with self._backend._locked() as data:
            manga = data.setdefault("manga", {})
            if merge_existing_downloaded:
                data["manga"] = snapshot(
                    merge_backup_state(
                        manga,
                        imported_state,
                        title_aliases=title_aliases,
                    )
                )
            else:
                for title, state_data in imported_state.items():
                    if not manga.get(title):
                        manga[title] = snapshot(without_remote_state(state_data))
            self._backend.save()
