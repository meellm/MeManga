"""What the import from the trackers says: pure functions of a row view
(:class:`memanga.gui.tracker_import.RowView`), an edit's or a step's code
and its data.

No PySide6 and nothing of ``memanga.trackers``. No sentence holds a row
key, an engine code, a command, an account name or id, or provider text;
titles are shown as they are.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .tracker_texts import LABELS, label, status_words

HEADERS = ("Import", "Title", "On your lists", "Result", "Source", "Auto-download")
NO_SOURCE = "None"
KEPT = "Not changed"
MANUAL_ONLY = "Manual only"
NO_CONTROL = "—"

# Local statuses a new series gets, in words.
_LOCAL_STATUS = {
    "reading": "Reading",
    "plan": "Plan to read",
    "on-hold": "Paused",
    "completed": "Completed",
}

NEEDS_CHOICE_TEXT = "Needs your choice: link it, or add it under another title"
TITLE_IN_USE_TEXT = "Title already in use: rename it or link it"

AUTO_ISSUES = {
    "auto_not_selected": "Import this row first.",
    "auto_no_source": "Choose a source first.",
    "auto_no_progress": (
        "Needs progress of at least 1 on the tracker. Import it as manual "
        "and switch later."
    ),
    "auto_not_reading": "Only for a series you are reading.",
}
AUTO_OFF_TEXT = "Auto-download was turned off for this row."
CHOOSE_TEXT = "Choose a series to link to, or a title that is not in use."

_EDIT_REFUSALS = {
    "unresolved": CHOOSE_TEXT,
    "link_needed": CHOOSE_TEXT,
    "title_empty": "The title is empty.",
    "title_long": "The title is longer than 200 characters.",
    "title_control": "The title contains characters that cannot be used.",
    "title_taken": "That title is already in the library.",
    "title_twice": "Two new series would get the same title or download folder.",
    "source_address": "That is not a plain http(s) address.",
    "source_unsupported": "That address is not on a supported source.",
    "entry_linked": "That tracker entry is already linked to another series.",
    "entry_twice": "That tracker entry is in two rows.",
    **AUTO_ISSUES,
}
# Refusals of an edit that name a tracker when the row has one.
_LINK_REFUSALS = frozenset({"series_linked", "series_twice"})
# Codes a front end does not offer (a fixed row, a follow or link outside
# the row's own, a wrong value type): one plain sentence, as for a row the
# plan does not have and for any code not known here.
NOT_OFFERED = frozenset(
    {
        "follow",
        "fixed",
        "link_candidate",
        "title_type",
        "title_not_used",
        "source_type",
        "source_not_used",
        "field",
        "status_unknown",
    }
)
CANNOT_CHANGE = "That change cannot be made to this row."
BUSY_TEXT = "The import is running. Nothing can be changed now."
# An Import refused for a reason no edit can cure and with no sentence of
# its own (a code it does not know, or none).
IMPORT_REFUSED = "The import was refused. Nothing was changed. Read the lists again."

_REFUSED_IMPORT = {
    "expired": (
        "This read is more than 24 hours old. Nothing was changed. Read the "
        "lists again."
    ),
    "future": (
        "The clock is earlier than the read. Nothing was changed. Read the "
        "lists again."
    ),
    "connection": (
        "A tracker connection changed since the read. Nothing was changed. "
        "Read the lists again."
    ),
    "library": (
        "The library changed since the read. Nothing was changed. Read the "
        "lists again."
    ),
    "load_error": "The library files could not be read. Nothing was changed.",
    "files": "The library files could not be read. Nothing was changed.",
}
# Refusals only a new read can cure.
NEEDS_NEW_READ = frozenset(_REFUSED_IMPORT)

ROLLBACK_STATE_TEXT = (
    "The import failed and the tracker details could not be put back. The "
    "library was not changed. Run the import again."
)
ROLLBACK_CONFIG_TEXT = (
    "The import failed and the library file could not be put back as it "
    "was. Check the library before going on."
)
FETCH_BUSY_TEXT = "Another tracker action is in progress."


def local_status_words(status: Any) -> str:
    return _LOCAL_STATUS.get(status, "")


def _remote_words(status: Any, repeating: bool) -> str:
    return "Re-reading" if repeating else status_words(status)


def title_text(view: Any) -> str:
    return f"{view.title} (novel)" if view.novel else view.title


def lists_text(view: Any) -> str:
    """Column 2: ``AniList: Reading · 40 of 120`` per tracker."""
    parts = []
    for provider, status, repeating, progress, total, _updated in view.lists:
        amount = f"{progress} of {total}" if total else f"{progress}"
        parts.append(f"{label(provider)}: {_remote_words(status, repeating)} · {amount}")
    return "; ".join(parts)


def _conflict_suffix(view: Any) -> str:
    if not view.conflict:
        return ""
    reasons = {
        "later": "updated later",
        "undecided": "the dates could not decide",
    }
    reason = reasons.get(view.follow_basis, "your choice")
    return f" · Lists disagree; following {label(view.follow)} ({reason})"


def skip_text(view: Any) -> str:
    provider = label(view.lists[0][0]) if view.lists else ""
    if view.skip == "status_unknown":
        return f"Skipped: {provider} status is not known to this version"
    if view.skip == "progress_range":
        return f"Skipped: progress on {provider} is outside the supported range"
    return "Skipped: no usable title"


def result_text(view: Any) -> str:
    """Column 3: what Import does with the row when it is ticked."""
    if view.match == "skipped":
        return skip_text(view)
    if view.match == "linked":
        return f"Already in the library as ‘{view.title}’"
    if view.link_to is not None:
        text = f"Links to ‘{view.link_to}’"
        if view.here is not None and view.here != view.progress:
            source = next(
                (p for p, _s, _r, progress, _t, _u in view.lists if progress == view.progress),
                view.follow,
            )
            text += f" · {label(source)}: {view.progress} · here: {view.here}"
        return text + _conflict_suffix(view)
    if view.select_issue in ("unresolved", "link_needed") or view.match == "suggested":
        if view.match == "title_in_use":
            return TITLE_IN_USE_TEXT + _conflict_suffix(view)
        return NEEDS_CHOICE_TEXT + _conflict_suffix(view)
    if view.dropped:
        text = f"New series · Plan to read (dropped on {label(view.follow)})"
    else:
        text = f"New series · {local_status_words(view.status)}"
    return text + _conflict_suffix(view)


def keeps_series(view: Any) -> bool:
    """The row ends at a series the library already has: linked, or a new
    row linked to one. Import changes no source or download mode there."""
    return view.match == "linked" or view.link_to is not None


def source_text(view: Any) -> str:
    if keeps_series(view):
        return KEPT
    return view.source_host or NO_SOURCE


# Words beside a blocked auto-download box, so blocked and off differ by
# text and not by colour.
_BLOCKED_WORDS = {
    "auto_not_selected": "Not imported",
    "auto_no_source": "No source yet",
    "auto_no_progress": "No progress yet",
}
BLOCKED_OTHER = "Not available"


def auto_cell_text(view: Any) -> str:
    """Column 5's text; the check box itself is the model's."""
    if view.auto == "manual_only":
        return MANUAL_ONLY
    if view.auto == "absent":
        return KEPT if keeps_series(view) else NO_CONTROL
    if view.auto == "blocked":
        return _BLOCKED_WORDS.get(view.auto_issue, BLOCKED_OTHER)
    return ""


def dropped_text(view: Any) -> str:
    return (
        f"Dropped on {label(view.follow)}: imported as Plan to read, manual only."
    )


def auto_on_text(progress: int, host: Optional[str]) -> str:
    return (
        f"The next library check downloads chapters after {progress} from "
        f"{host or NO_SOURCE}. A first batch that looks too large is held back "
        "instead."
    )


def auto_reason(view: Any) -> str:
    """Why the auto-download control is as it is, as one sentence."""
    if view.auto == "manual_only":
        return dropped_text(view)
    if view.auto == "blocked":
        return AUTO_ISSUES.get(view.auto_issue, CANNOT_CHANGE)
    if view.auto == "on":
        return auto_on_text(view.progress, view.source_host)
    if view.auto == "absent":
        return "Only for a new series you are reading."
    return ""


def import_cell_sentence(view: Any) -> str:
    if view.match in ("linked", "skipped"):
        return f"Import {view.title or 'this row'}: not offered. {result_text(view)}."
    return f"Import {view.title}: {'on' if view.select else 'off'}"


def auto_cell_sentence(view: Any) -> str:
    title = view.title or "this row"
    if view.auto == "manual_only":
        return f"Auto-download for {title}: manual only. {dropped_text(view)}"
    if view.auto == "absent":
        if keeps_series(view):
            return f"Auto-download for {title}: not changed."
        return f"Auto-download for {title}: not offered."
    state = "on" if view.auto == "on" else "off"
    reason = auto_reason(view)
    return f"Auto-download for {title}: {state}." + (f" {reason}" if reason else "")


def cell_sentence(column: int, view: Any) -> str:
    """The full sentence of one cell, for assistive technology."""
    title = view.title or "this row"
    if column == 0:
        return import_cell_sentence(view)
    if column == 1:
        return f"Title: {title_text(view) or 'none'}"
    if column == 2:
        return f"On your lists for {title}: {lists_text(view)}"
    if column == 3:
        return f"Result for {title}: {result_text(view)}"
    if column == 4:
        return f"Source for {title}: {source_text(view)}"
    return auto_cell_sentence(view)


def _cured_by_an_edit(code: Optional[str]) -> bool:
    return code in _EDIT_REFUSALS or code in _LINK_REFUSALS


def edit_refusal_text(code: Optional[str], provider: Any = None) -> str:
    """The sentence of a refused edit. ``provider`` names the tracker in
    the two link sentences when it is a known one; the refusal itself
    carries none."""
    if code == "busy":
        return BUSY_TEXT
    known = provider in LABELS
    if code == "series_linked":
        if not known:
            return (
                "That series already has a link on one of this row's trackers; "
                "an import never replaces a link."
            )
        return (
            f"That series is already linked on {label(provider)}; an import "
            "never replaces a link."
        )
    if code == "series_twice":
        if not known:
            return "Two rows would link the same series on one tracker."
        return f"Two rows would link the same series on {label(provider)}."
    return _EDIT_REFUSALS.get(code or "", CANNOT_CHANGE)  # NOT_OFFERED, no_row, unknown


def refused_import_text(code: Optional[str], provider: Any = None) -> str:
    """The sentence of an Import the engine refused: its own sentence, an
    edit's sentence when an edit can cure it, else :data:`IMPORT_REFUSED`."""
    text = _REFUSED_IMPORT.get(code or "")
    if text is not None:
        return text
    if _cured_by_an_edit(code):
        return edit_refusal_text(code, provider)
    return IMPORT_REFUSED


def import_refusal_needs_read(code: Optional[str]) -> bool:
    """Whether only a new read can follow a refused Import: False only for
    the codes an edit can cure."""
    return not _cured_by_an_edit(code)


def failed_import_text(code: Optional[str], data: Dict[str, Any]) -> str:
    if code == "rollback_state":
        return ROLLBACK_STATE_TEXT
    if code == "rollback_config":
        return ROLLBACK_CONFIG_TEXT
    return (
        f"The import did not finish ({data.get('error') or 'error'}). "
        "Nothing was changed."
    )


def fetch_failed_text(code: Optional[str], data: Dict[str, Any]) -> str:
    """The sentence of a read of the lists that failed."""
    name = label(data.get("provider")) if data.get("provider") else "The tracker"
    error = data.get("error") or "error"
    if code == "not_connected":
        return f"{name} is not connected."
    if code == "sign_in":
        return f"{name} needs a new sign-in. Reconnect it in Settings → Trackers."
    if code == "another_account":
        return (
            f"The stored {name} sign-in belongs to another account. Reconnect "
            "it in Settings → Trackers. Nothing was changed."
        )
    if code == "settings":
        return f"{name} cannot be used with the saved client ID."
    if code == "try_later":
        return f"{name} asked MeManga to wait. Try again later."
    if code == "unreachable":
        return f"{name} could not be reached. Nothing was changed."
    if code == "request_failed":
        return f"{name} could not be read ({error}). Nothing was changed."
    if code == "connection_changed":
        return (
            f"The {name} connection changed while its list was read. Nothing "
            "was changed."
        )
    if code == "busy":
        return FETCH_BUSY_TEXT
    return f"The read did not finish ({error}). Nothing was changed."


def truncated_text(provider: Any, count: int) -> str:
    return (
        f"{label(provider)} returned {count} entries and may have left out the "
        "least recently updated ones."
    )


def totals_text(totals: Dict[str, int]) -> str:
    """The totals line. Its last part counts library series
    (``refresh_series``), not tracker entries (``refresh``): a series linked
    on both trackers is one series and two entries."""
    return (
        f"Add {totals.get('add', 0)} · link {totals.get('link', 0)} · "
        f"auto-download {totals.get('auto_download', 0)} · "
        f"{totals['refresh_series']} already in the library."
    )


# ── The import dialog and the source chooser ────────────────────────────

IMPORT_LABEL = "Import from trackers…"
IMPORT_NAME = "Import from trackers"
IMPORT_TITLE = "Import from trackers"
START_TEXT = (
    "This reads your lists. Nothing is added until you press Import, and an "
    "import never sends anything to a tracker."
)
READING_HINT = "A long list takes a while. Nothing is stored."
FILTER_PENDING = "The filter above is not applied yet."
BULK_UNDONE_TEXT = "Nothing was selected."
MOVED_TEXT = "The row it is about is selected now."
LINK_NOTE = (
    "A linked series keeps its own source, status and download mode. Only the "
    "link is added."
)
LINKED_NOTE = (
    "This series is already in the library. It keeps its own source, status "
    "and download mode. Import only refreshes its stored tracker details."
)
DISCARD_TEXT = "Discard your choices and read the lists again?"
AUTO_HELD_NOTE = (
    "A first batch that looks too large is held back and reported in "
    "Notifications instead; a held batch is accepted from the command line, "
    "not in the app."
)
AUTO_RISK_TEXT = (
    "Nothing is downloaded now. At the next library check MeManga downloads "
    "every chapter after that number that the source lists. A check runs when "
    "you start one, and by itself when MeManga starts or comes back online if "
    "automatic checks are on. If the source numbers its chapters differently "
    "from the tracker, more chapters than you expect count as new. "
    + AUTO_HELD_NOTE
)
AUTO_RESULT_NOTE = "The next library check downloads them. " + AUTO_HELD_NOTE
CONFIRM_NOTHING_SENT = "Nothing is sent to a tracker."
NO_SOURCE_DEFAULT = "Every new series is added without a source, as manual."
IMPORTING_TEXT = "Importing… This only writes to this computer and cannot be stopped."
NOT_STARTED_TEXT = "The import could not start. Nothing was changed."
EMPTY_TEXT = "The lists that were read are empty. There is nothing to import."
NO_SOURCE_NOTE = "Series without a source show ‘No source’. Choose one on the series' page."
RESULT_NOTHING_SENT = "Nothing was sent to a tracker and no check was started."
# A list on the Result step shows at most this many lines.
RESULT_LINES = 200

# Source chooser.
CHOOSER_TITLE = "Choose a source"
NO_SOURCES_TEXT = "No source is enabled for search. Enable some on the Sources page."
OFFLINE_TEXT = "You are offline. Nothing was searched."
NO_RESULTS_TEXT = "No result. The row keeps no source unless you paste an address."
STOPPED_TEXT = "The search was stopped."
# Results kept per source and in all; further ones are counted, not shown.
PER_SOURCE = 5
MAX_RESULTS = 200

# Sort choices of the Review step: (words, column or None, descending).
SORT_CHOICES = (
    ("List order", None, False),
    ("Title A–Z", 1, False),
    ("Title Z–A", 1, True),
    ("Result", 3, False),
    ("Source", 4, False),
    ("Import ticked first", 0, True),
    ("Auto-download on first", 5, True),
)
SHOW_WORDS = {
    "all": "All rows",
    "selected": "Selected",
    "not_selected": "Not selected",
    "needs_choice": "Needs a choice",
    "disagree": "Lists disagree",
    "in_library": "Already in the library",
    "skipped": "Skipped",
}
STATUS_WORDS = {
    "any": "Any status",
    "reading": "Reading",
    "plan": "Plan to read",
    "on-hold": "Paused",
    "completed": "Completed",
    "dropped": "Dropped on a tracker",
}


def reading_text(provider: Any, step: Any) -> str:
    if step == "list":
        return f"Reading {label(provider)}: reading the list…"
    return f"Reading {label(provider)}: checking the account…"


def showing_text(shown: int, total: int) -> str:
    return f"Showing {shown} of {total} {'row' if total == 1 else 'rows'}."


def hidden_text(counts: Dict[str, int]) -> str:
    return (
        f"Hidden by the filter: {counts.get('selected', 0)} to import, "
        f"{counts.get('auto_download', 0)} with auto-download, "
        f"{counts.get('needs_choice', 0)} needing a choice."
    )


def bulk_text(changed: int, refused: int, on: bool) -> str:
    text = f"Selected {changed}." if on else f"Unselected {changed}."
    if refused and on:
        if refused == 1:
            text += " 1 row could not be selected: it needs a choice first."
        else:
            text += f" {refused} rows could not be selected: they need a choice first."
    elif refused:
        text += f" {refused} could not be unselected."
    return text


def follow_choice(provider: Any, status: Any, later: bool = False) -> str:
    words = status_words(status)
    if later:
        return f"Follow {label(provider)} ({words}, updated later)"
    return f"Follow {label(provider)} ({words})"


def changes_text(changes: Dict[str, int], *, creates: bool = True) -> str:
    """The choices made away from the defaults, non-zero parts only. The
    no-source default is said only when the plan adds a series
    (``creates``)."""
    parts = []
    for key, words in (
        ("sources", "source chosen for {}"),
        ("auto_download", "auto-download on for {}"),
        ("renamed", "renamed {}"),
        ("linked", "linked by you {}"),
        ("follow", "followed by your choice {}"),
        ("selected", "selected by you {}"),
        ("unselected", "unselected by you {}"),
    ):
        if changes.get(key):
            parts.append(words.format(changes[key]))
    text = f"Your choices: {' · '.join(parts)}." if parts else ""
    if creates and not changes.get("sources") and not changes.get("auto_download"):
        text = f"{text} {NO_SOURCE_DEFAULT}" if text else NO_SOURCE_DEFAULT
    return text


def auto_heading(count: int) -> str:
    return f"Auto-download ({count}):"


def auto_line(title: Any, progress: int, host: Optional[str]) -> str:
    return f"{title}: chapters after {progress} from {host or NO_SOURCE}"


def refresh_only_text(series: int) -> str:
    """``series``: library series, not tracker entries."""
    verb = "is" if series == 1 else "are"
    return (
        "Nothing is added or linked. The stored tracker details of "
        f"{series} series {verb} refreshed."
    )


def result_summary(data: Dict[str, Any], series: int) -> str:
    """``series``: the library series refreshed (the engine's
    ``refreshed`` counts tracker entries and is not printed)."""
    return (
        f"Added {len(data.get('added') or [])} · linked {len(data.get('linked') or [])} "
        f"· auto-download on for {len(data.get('auto_download') or [])} · "
        f"{series} already in the library refreshed."
    )


def added_line(title: Any, status: Any, progress: Optional[int]) -> str:
    text = f"{title} · {local_status_words(status) or status}"
    if progress:
        text += f" · read to {progress}"
    return text


def auto_result_line(title: Any, after: Any) -> str:
    return f"{title}: auto-download on, chapters after {after}"


def ahead_text(count: int) -> str:
    return (
        f"{count} series are ahead here of a tracker. Nothing was sent; use Sync "
        "now to send them."
    )


def more_line(count: int) -> str:
    return f"and {count} more"


def capped(lines: Any, limit: int = RESULT_LINES) -> list:
    """At most ``limit`` lines, the last one saying how many more."""
    lines = list(lines)
    if len(lines) <= limit:
        return lines
    return lines[:limit] + [more_line(len(lines) - limit)]


def search_progress(done: int, total: int, results: int, failed: int,
                    dropped: int = 0) -> str:
    text = f"{done} of {total} sources · {results} results · {failed} failed"
    if dropped:
        text += f" · {dropped} more not shown"
    return text


def result_line(result: Dict[str, Any]) -> str:
    return f"{result.get('title')} — {result.get('source')} — {result.get('url')}"
