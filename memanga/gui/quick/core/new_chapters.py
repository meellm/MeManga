"""New-chapter badges and the "I'm on chapter N" threshold.

Ported from the widget interface's window (same bodies), so both
interfaces settle badges alike. Runs on the GUI thread only.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from ....chapters import chapter_sort_key, chapter_value, format_chapter_value
from ....read_elsewhere import not_read

_THRESHOLD_KEYS = ("external_threshold", "external_threshold_attempts",
                   "external_threshold_marked", "external_threshold_reached")


def stated_chapter(entry: Any) -> float | None:
    """The "I'm on chapter N" of a library entry, still waiting for the
    source or reached by it; None without one."""
    return (chapter_value(entry.get("external_threshold"))
            or chapter_value(entry.get("external_threshold_reached")) or None)


def restate_chapter(entry: dict, stated: float | None, listed: Iterable[Any], *,
                    same_source: bool = True) -> None:
    """Give ``entry`` another "I'm on chapter N" (None: none). The ``listed``
    chapters below it that the old number handled are not marked again, so
    one marked unread by hand stays unread; the list of another source is
    marked from its beginning. None is kept as 0 until the next
    check, which then starts at the beginning."""
    handled = chapter_value(entry.get("external_threshold_marked"))
    reached = chapter_value(entry.get("external_threshold_reached"))
    for key in _THRESHOLD_KEYS:
        entry.pop(key, None)
    entry["external_threshold"] = stated or 0
    if stated is None or not same_source:
        return
    below = [value for value in map(chapter_value, listed) if value is not None and value < stated]
    if reached is not None:
        below = [0.0, *(value for value in below if value < reached)]
    else:
        below = [value for value in below if handled is not None and value <= handled]
    if below:
        entry["external_threshold_marked"] = format_chapter_value(max(below))


class NewChapters:
    """Badge bookkeeping of auto-mode batches, on the current config and
    state (``config_of()``, ``state_of()``; both objects can be replaced)."""

    def __init__(self, *, config_of: Callable[[], Any], state_of: Callable[[], Any]) -> None:
        self._config_of = config_of
        self._state_of = state_of
        self._new_chapter_batches: dict[str, dict[str, set[str]]] = {}

    def register_new_chapter_batch(
        self,
        title: str,
        task_ids,
        already_resolved: int = 0,
    ) -> None:
        """Track an auto-mode batch so badges clear only after it settles."""
        if not title or self.manga_mode(title) != "auto":
            return

        state = self._state_of()
        for _ in range(already_resolved):
            state.decrement_new_chapters(title)

        accepted = set(task_ids)
        if not accepted:
            return

        batch = self._new_chapter_batches.setdefault(
            title, {"pending": set(), "failed": set()}
        )
        batch["pending"].update(accepted)

    def settle_new_chapter_download(
        self, title: str, task_id: str | None, failed: bool
    ) -> None:
        """Update new-chapter badges when a queued chapter reaches terminal
        state. One read elsewhere was never counted as new."""
        if not title:
            return

        state = self._state_of()
        counted = not state.is_external_chapter(title, (task_id or "").removeprefix(f"{title}:"))
        batch = self._new_chapter_batches.get(title)
        if batch:
            if not task_id or task_id not in batch["pending"]:
                return
            batch["pending"].remove(task_id)
            if failed:
                batch["failed"].add(task_id)
            elif counted:
                state.decrement_new_chapters(title)
            if batch["pending"]:
                return

            self._new_chapter_batches.pop(title, None)
            return

        if counted and not failed:
            state.decrement_new_chapters(title)

    def saved_entry(self, manga) -> Any:
        """A checked series as saved now: it can be edited while a check
        runs."""
        return next((entry for entry in self._config_of().get("manga", [])
                     if entry.get("title") == manga.get("title")), manga)

    def leave_out_read_elsewhere(self, check) -> None:
        """Take the chapters read already out of a library check's results:
        see :func:`memanga.read_elsewhere.not_read`. A download
        asked for by hand and the reader's own lookups keep them."""
        if check.get("queue_all") or check.get("request_id") is not None:
            return
        for result in check.get("results", []):
            result["chapters"] = not_read(
                self._state_of(), self.saved_entry(result["manga"]), result["chapters"])

    def read_on_backup(self, manga, chapters) -> list[Any]:
        """Of the ``chapters`` only a backup has, those read already or
        below the chapter the reader is on."""
        entry = self.saved_entry(manga)
        stated = stated_chapter(entry) or 0
        unread = {c.number for c in not_read(self._state_of(), entry, chapters)}
        return [c for c in chapters if c.number not in unread or chapter_sort_key(c.number) < stated]

    def count_found(self, manga, chapters, check) -> None:
        """Set the badge to the ``chapters`` a check found. A download asked
        for by hand finds what it will fetch: it never lowers the badge (each
        saved chapter does), and only raises it for chapters not read
        yet. "Retry failed" leaves it alone."""
        state, title = self._state_of(), manga.get("title", "")
        asked = bool(check.get("queue_all"))
        if asked:
            if check.get("retry_failed"):
                return
            chapters = not_read(state, self.saved_entry(manga), chapters)
        if chapters:
            state.set_new_chapters(title, len(chapters), [
                {"number": str(c.number), "group_ids": list(getattr(c, "group_ids", None) or [])}
                for c in chapters], add=asked)

    def resolve_external_threshold(self, manga, threshold_raw, all_chapters) -> bool:
        """Walk cached chapters and mark anything below the user's stated
        "I'm on chapter N" as external (read elsewhere). ``last_chapter``
        becomes the highest listed chapter below N, so later checks start
        there. The sentinel stays until the source lists chapter N itself:
        the ones it adds before that were read elsewhere too. How far the
        marks went is kept beside it, so one undone by hand stays undone; the
        number reached is kept for the edit form. 0 is a number taken away
        again: nothing is marked or kept. Returns True if config was mutated.
        """
        title = manga.get("title", "")
        try:
            threshold = float(str(threshold_raw))
        except (ValueError, TypeError):
            # Unparseable sentinel — drop it so we don't keep retrying.
            self.pop_external_threshold(title)
            return True

        state = self._state_of()
        marked_to = chapter_value(manga.get("external_threshold_marked"))
        seen = float("-inf") if marked_to is None else marked_to
        listed = [(value, c.number) for c in all_chapters
                  if (value := chapter_value(c.number)) is not None]
        reached = not threshold or any(value >= threshold for value, _ in listed)
        below = [(value, number) for value, number in listed if value < threshold]
        fresh = [(value, number) for value, number in below if value > seen]
        for _, number in fresh:
            state.mark_external_chapter(title, number)
        self._end_waits_below(title, threshold)

        # Format as int when whole-numbered ("47" not "47.0") to match how
        # chapter numbers come back from scrapers.
        last = format_chapter_value(max(below)[0]) if below else None
        if state.get_last_chapter(title) != last:
            state.set_last_chapter(title, last)
        if fresh:
            for entry in self._config_of().get("manga", []):
                if entry.get("title") == title:
                    entry["external_threshold_marked"] = format_chapter_value(max(fresh)[0])

        popped = reached and self.pop_external_threshold(title, reached=threshold or None)
        return popped or bool(fresh)

    def _end_waits_below(self, title: str, stated: float) -> None:
        """End the waits for a backup below ``stated``, also while it does
        not answer. Those chapters are read elsewhere, but one with a row can
        have been marked unread by hand."""
        state = self._state_of()
        listed = {entry["number"] for entry in state.get_available_chapters(title)}
        for number in state.get_all_pending_backups(title):
            if chapter_sort_key(number) < stated:
                state.clear_pending_backup(title, number)
                if number not in listed:
                    state.mark_external_chapter(title, number)

    def pop_external_threshold(self, title: str, reached: float | None = None) -> bool:
        manga_list = self._config_of().get("manga", [])
        mutated = False
        for entry in manga_list:
            if entry.get("title") == title and "external_threshold" in entry:
                for key in _THRESHOLD_KEYS:
                    entry.pop(key, None)
                if reached is not None:
                    entry["external_threshold_reached"] = reached
                mutated = True
        return mutated

    def manga_mode(self, title: str) -> str:
        """Look up a manga's mode from config. Defaults to 'auto' for legacy entries."""
        for m in self._config_of().get("manga", []):
            if m.get("title") == title:
                return m.get("mode", "auto")
        return "auto"
