"""Catalogue state: what the sources offer for each manga."""

from __future__ import annotations

from typing import Any, Collection, Dict, Iterable, List, Optional, Set

from ..chapters import chapter_sort_key
from ..trackers.mapping import covered, mark_read_elsewhere
from ._base import StateDomain, in_groups, snapshot, without_groups


class CatalogueStore(StateDomain):
    """Available-chapter cache, trusted catalogue baseline and the
    new-chapter badge count."""

    __slots__ = ()

    def set_available(self, manga_title: str, chapters: Optional[List[Dict[str, Any]]],
                      found_on_backup: Iterable[Dict[str, Any]] = (),
                      backups: Collection[str] = ()) -> None:
        """Cache the full list of chapters from the last check (for both modes).

        Each entry should contain: number, title, source, source_url, is_backup.
        Used by the Detail page to show every chapter as 'Read' (downloaded) or
        'Download' (available) without re-scraping. Chapters new in the
        list are marked read elsewhere up to ``read_elsewhere_upto``.
        A source leaves out the chapters of ``hidden_groups``: those it
        listed before stay, for when their group is shown again.

        ``chapters`` is the primary source's list; None, if it did not
        answer, keeps the one saved before. Where that has no chapter of a
        number, the one in ``found_on_backup`` is listed, then one saved
        from a backup before; both only from an address in ``backups``.
        """
        hidden = set(self._backend.hidden_groups())
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            # Keep the group of chapters saved before their record existed:
            # the new list may no longer include that group's upload.
            downloaded = set(entry.get("downloaded", []))
            for old in entry.get("available_chapters", []) or []:
                num = str(old.get("number", ""))
                if (num in downloaded
                        and num not in entry.get("saved_chapter_groups", {})
                        and (old.get("group_ids") or old.get("group_names"))):
                    entry.setdefault("saved_chapter_groups", {})[num] = {
                        "source": old.get("source", ""),
                        "group_ids": list(old.get("group_ids", [])),
                        "group_names": list(old.get("group_names", [])),
                    }
            before = covered(entry)
            saved = without_groups(entry.get("available_chapters"), ())
            of_primary = [old for old in saved if not old.get("is_backup")]
            sources = {chapter.get("source_url")
                       for chapter in (of_primary if chapters is None else chapters)}
            listed = without_groups(of_primary, hidden) if chapters is None else list(chapters)
            for more in (
                    [new for new in found_on_backup if new.get("source_url") in backups],
                    [old for old in saved
                     if old.get("is_backup") and old.get("source_url") in backups],
                    [old for old in of_primary
                     if in_groups(old, hidden) and old.get("source_url") in sources]):
                numbers = {str(chapter.get("number")) for chapter in listed}
                listed += [chapter for chapter in more if str(chapter["number"]) not in numbers]
            entry["available_chapters"] = snapshot(listed)
            mark_read_elsewhere(entry, before)
            self._backend._mark_dirty()

    def get_available(self, manga_title: str) -> List[Dict[str, Any]]:
        """Get the cached chapter list for a manga (empty list if never checked)."""
        return self._backend._entry_value(manga_title, "available_chapters", [])

    def get_listed(self, manga_title: str) -> List[Dict[str, Any]]:
        """The cached chapters a user can open: numbered, and not of a
        translation group in ``hidden_groups``."""
        return without_groups(self.get_available(manga_title), self._backend.hidden_groups())

    def get_available_count(self, manga_title: str) -> int:
        """Number of chapters in :meth:`get_listed`, without a snapshot.

        Callers that only need the total (Library cards' "Read X/N"
        line) would otherwise deep-copy the whole cached list - per
        card, per refresh - just to call len() on it.
        """
        hidden = self._backend.hidden_groups()
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title, {})
            return len(without_groups(entry.get("available_chapters"), hidden))

    def get_hidden(self, manga_title: str) -> Set[str]:
        """The numbers that cannot be opened, listed or downloaded: chapters
        of ``hidden_groups``. The group of a downloaded one is that of its
        file, which the list may no longer hold."""
        hidden = set(self._backend.hidden_groups())
        if not hidden:
            return set()
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title) or {}
            available = entry.get("available_chapters")
            open_ones = {str(c["number"]) for c in without_groups(available, hidden)}
            found = {str(c["number"]) for c in without_groups(available, ())} - open_ones
            for number, saved in (entry.get("saved_chapter_groups") or {}).items():
                (found.add if in_groups(saved, hidden) else found.discard)(number)
            return found

    def get_baseline(self, manga_title: str) -> Optional[float]:
        """Highest chapter number the source has legitimately exposed so far.

        This "last seen available chapter" high-water mark lets the
        suspicious-batch guard tell an existing-but-undownloaded backlog
        apart from a genuine source jump (#102). Returns ``None`` when no
        trusted snapshot has been recorded yet.
        """
        value = self._backend._entry_value(manga_title, "catalogue_baseline")
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def set_baseline(self, manga_title: str, highest: float) -> None:
        """Record the trusted catalogue high-water mark for a manga (#102).

        Only ever called with a value the source has actually shown and that
        the guard did not hold back, so it never advances past an unverified
        suspicious jump.
        """
        # Issue #224: update checks call this from background workers, so
        # it needs the same shared lock as every other mutator (#110).
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            try:
                data["manga"][manga_title]["catalogue_baseline"] = float(highest)
            except (TypeError, ValueError):
                return
            self._backend._mark_dirty()

    # ── New-chapter badges ─────────────────────────────────────────────

    def set_new_count(
        self, manga_title: str, count: int,
        chapters: Optional[List[Dict[str, Any]]] = None, add: bool = False,
    ) -> None:
        """Set the number of new chapters available for a manga, or with
        ``chapters`` (number, group_ids) which ones those are. ``add`` keeps
        the ones known before, and a bare number that is not lower. Those of
        ``hidden_groups`` and those read here always stay: a check leaves
        them out, and they count again once shown or marked unread."""
        hidden = set(self._backend.hidden_groups())
        with self._backend._locked() as data:
            self._backend._ensure_manga_entry(manga_title)
            entry = data["manga"][manga_title]
            known = entry.get("new_chapters")
            if add and known is None and entry.get("new_chapters_available", 0) >= count:
                return
            entry.pop("new_chapters", None)
            if chapters is not None:
                read = set(entry.get("read_chapters") or [])
                found = {chapter["number"] for chapter in chapters}
                entry["new_chapters"] = snapshot(chapters) + [
                    chapter for chapter in without_groups(known, ())
                    if (add or in_groups(chapter, hidden) or chapter["number"] in read) and chapter["number"] not in found]
                count = len(entry["new_chapters"])
            entry["new_chapters_available"] = count
            self._backend._mark_dirty()

    def get_new_count(self, manga_title: str) -> int:
        """Get the number of new chapters available: those a check counted,
        less the ones downloaded or read, here or elsewhere, and those of
        ``hidden_groups`` or no longer in a saved chapter list. A bare
        number stands for the highest chapters that were not downloaded:
        those of them read since are taken off."""
        hidden = self._backend.hidden_groups()
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title) or {}
            if entry.get("new_chapters") is None:
                count = entry.get("new_chapters_available", 0)
                gone = {*entry.get("downloaded", []), *entry.get("external_chapters", [])}
                listed = sorted(
                    {str(chapter.get("number")) for chapter in entry.get("available_chapters") or []} - gone,
                    key=chapter_sort_key, reverse=True)
                return max(0, count - len(set(entry.get("read_chapters") or []).intersection(listed[:count])))
            settled = {
                number for key in ("downloaded", "external_chapters", "read_chapters")
                for number in entry.get(key) or []}
            counted = without_groups(entry["new_chapters"], hidden)
            rows = {str(chapter.get("number")) for chapter in entry.get("available_chapters") or []}
            return sum(
                chapter["number"] not in settled and (not rows or str(chapter["number"]) in rows)
                for chapter in counted)

    def decrement_new_count(self, manga_title: str) -> None:
        """Take one downloaded chapter off a bare number of new chapters. The
        known ones leave the badge themselves, once downloaded."""
        with self._backend._locked() as data:
            entry = data.get("manga", {}).get(manga_title, {})
            current = entry.get("new_chapters_available", 0)
            if current > 0 and entry.get("new_chapters") is None:
                entry["new_chapters_available"] = current - 1
                self._backend._mark_dirty()
