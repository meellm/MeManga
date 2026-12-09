"""Marking many chapters read at once ("Mark all read" on the series page)
and taking that back (its Undo).

A bookkeeping action: only the read set changes. The reading position,
saved places and files stay (remove-after-read applies to reading, not
to this); the trackers hear about the newly read chapters only when the
undo offer has ended (the caller's commit). One ``chapter_read`` event per
action. No Qt.
"""

from __future__ import annotations

from typing import Any, Callable


def mark_all(controller: Any, title: str, numbers: list[str]) -> list[str]:
    """Mark ``numbers`` read; the ones that were not read before."""
    state = controller.state
    newly = [str(n) for n in numbers if state.mark_chapter_read(title, str(n))]
    if newly:
        controller.events.publish("chapter_read", {"title": title, "chapter": newly[-1],
                                                   "chapters": newly})
    return newly


def unmark(controller: Any, title: str, numbers: list[str]) -> None:
    """``numbers`` are unread again."""
    state = controller.state
    for number in numbers:
        state.unmark_chapter_read(title, str(number))
    controller.events.publish("chapter_read", {"title": title, "chapter": "", "chapters": []})


def marked_text(newly: list[str]) -> str:
    """The toast of a "Mark all read" that marked ``newly``."""
    if len(newly) == 1:
        return f"Chapter {newly[0]} marked read"
    return "All chapters marked read"


def unmarked_text(count: int) -> str:
    """The toast after its Undo."""
    return "1 chapter is unread again." if count == 1 else f"{count} chapters are unread again."


def offer_mark_all(controller: Any, title: str, numbers: list[str],
                   after: Callable[[], None] | None = None) -> list[str]:
    """Mark ``numbers`` read and offer Undo (``controller.undo``); the
    trackers hear about the newly read ones when the offer ends without
    Undo. ``after`` runs after marking and after Undo (the list reads the
    read set again). Returns the newly marked chapters."""
    newly = mark_all(controller, title, numbers)
    if not newly:
        return []
    if after is not None:
        after()

    def restore() -> str:
        unmark(controller, title, newly)
        if after is not None:
            after()
        return unmarked_text(len(newly))

    def commit() -> None:
        trackers = getattr(controller, "trackers", None)
        if trackers is not None:
            trackers.chapter_finished(title, list(newly))

    undo = getattr(controller, "undo", None)
    if undo is None:
        commit()
    else:
        undo.offer(marked_text(newly), "success", restore=restore, commit=commit)
    return newly
