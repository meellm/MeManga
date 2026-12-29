"""Marking chapters read ("Mark all read" and the chapter menu on the
series page) or unread again, each with its Undo.

A bookkeeping action: only what counts as read changes. The reading
position, saved places and files stay (remove-after-read applies to
reading, not to this); the trackers hear about the newly read chapters only when the
undo offer has ended (the caller's commit), and never about unread ones.
One ``chapter_read`` event per action. No Qt.
"""

from __future__ import annotations

from typing import Any, Callable


def _tell(controller: Any, title: str, numbers: list[str]) -> None:
    """The one event of an action that marked ``numbers`` read (none:
    unread)."""
    controller.events.publish("chapter_read", {
        "title": title, "chapter": numbers[-1] if numbers else "", "chapters": numbers})


def mark_all(controller: Any, title: str, numbers: list[str]) -> list[str]:
    """Mark ``numbers`` read; the ones that were not read before."""
    state = controller.state
    newly = [str(n) for n in numbers if state.mark_chapter_read(title, str(n))]
    if newly:
        _tell(controller, title, newly)
    return newly


def unmark(controller: Any, title: str, numbers: list[str]) -> None:
    """``numbers`` are unread again, also those read elsewhere."""
    state = controller.state
    for number in numbers:
        state.unmark_chapter_read(title, str(number))
    _tell(controller, title, [])


def marked_text(newly: list[str], whole_list: bool = False) -> str:
    """The toast of an action that marked ``newly``; ``whole_list``: it was
    "Mark all read"."""
    if len(newly) == 1:
        return f"Chapter {newly[0]} marked read"
    return "All chapters marked read" if whole_list else f"{len(newly)} chapters marked read"


def marked_unread_text(numbers: list[str]) -> str:
    """The toast of an action that marked ``numbers`` unread."""
    if len(numbers) == 1:
        return f"Chapter {numbers[0]} marked unread"
    return f"{len(numbers)} chapters marked unread"


def unmarked_text(count: int) -> str:
    """The toast after the Undo of marking read."""
    return "1 chapter is unread again." if count == 1 else f"{count} chapters are unread again."


def remarked_text(count: int) -> str:
    """The toast after the Undo of marking unread."""
    return "1 chapter is read again." if count == 1 else f"{count} chapters are read again."


def offer_mark_all(controller: Any, title: str, numbers: list[str],
                   after: Callable[[], None] | None = None,
                   whole_list: bool = False) -> list[str]:
    """Mark ``numbers`` read and offer Undo (``controller.undo``); the
    trackers hear about the newly read ones when the offer ends without
    Undo, less those marked unread meanwhile. ``after`` runs after marking
    and after Undo (the list reads the read set again). ``whole_list``:
    ``numbers`` are all the series has. Returns the newly marked chapters."""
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
        read = [n for n in newly if controller.state.is_chapter_read(title, n)]
        if trackers is not None and read:
            trackers.chapter_finished(title, read)

    undo = getattr(controller, "undo", None)
    if undo is None:
        commit()
    else:
        undo.offer(marked_text(newly, whole_list), "success", restore=restore, commit=commit)
    return newly


def offer_unmark(controller: Any, title: str, numbers: list[str],
                 after: Callable[[], None] | None = None) -> list[str]:
    """Mark ``numbers`` unread and offer Undo, which marks them read again,
    here or elsewhere as they were, and forgets that they were marked
    unread; the trackers hear of neither.
    ``after`` as in :func:`offer_mark_all`. Returns the chapters that were
    read."""
    state = controller.state
    here = [str(n) for n in numbers if state.is_chapter_read(title, str(n))]
    elsewhere = [str(n) for n in numbers if state.is_external_chapter(title, str(n))]
    were_read = [str(n) for n in numbers if str(n) in here or str(n) in elsewhere]
    if not were_read:
        return []
    before = state.library.get_marked_unread(title)
    unmark(controller, title, were_read)
    if after is not None:
        after()

    def restore() -> str:
        for number in here:
            state.mark_chapter_read(title, number)
        for number in elsewhere:
            state.mark_external_chapter(title, number)
        state.reading.drop_unread_marks(title, [n for n in were_read if n not in before])
        _tell(controller, title, were_read)
        if after is not None:
            after()
        return remarked_text(len(were_read))

    undo = getattr(controller, "undo", None)
    if undo is not None:
        undo.offer(marked_unread_text(were_read), "success", restore=restore)
    return were_read
