"""What Settings → Trackers and its dialogs say.

Pure functions of an account block (state), a status or connect result's
data, and a clock. No PySide6, and nothing of ``memanga.trackers`` beyond
plain values: this module runs on the Qt thread, where the token store,
the provider clients and the engine are never loaded.

An account name appears only in the tab's status line and in the
dialogs; the account id appears nowhere.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

LABELS = {"anilist": "AniList", "mal": "MyAnimeList"}
PROVIDERS = ("anilist", "mal")
# An AniList sign-in this close to its expiry is reported.
EXPIRY_WARNING_DAYS = 14

AUTO_SYNC_LABEL = "Send finished chapters to connected trackers"
AUTO_SYNC_HINT = (
    "A chapter you finish in the reader is sent to each connected tracker "
    "and may appear in your public activity there. When this is off, "
    "updates wait."
)
ID_HINTS = {
    "anilist": "Digits only. MeManga never needs the client secret.",
    "mal": "MeManga never needs a client secret.",
}
# What the client ID fields accept as typed.
ID_PATTERNS = {"anilist": r"[0-9]{0,12}", "mal": r"[A-Za-z0-9._~-]{0,128}"}
INVALID_SAVED_ID = "The saved client ID is not valid and is not used. Enter it again."
CONNECTED_ID_NOTE = "A different client ID needs a new sign-in."
BAD_REDIRECT = (
    "The saved redirect address is not a loopback address. Fix "
    "trackers.mal.redirect_uri."
)
NEEDS_ID = "Enter a client ID and save."
NEEDS_SAVE = "Save settings first."
BUSY_TEXT = "Another sign-in is in progress."
SAVE_REFUSED = "Settings not saved. Check the client ID under Trackers."
HOW_TO = "How to get a client ID"
REDIRECT_LABEL = "Redirect address"

ANILIST_PASTE_HINT = (
    "Approve MeManga in the browser, then paste the token it shows. If the "
    "page shows an error instead, paste the whole address from the address bar."
)
MAL_PASTE_HINT = (
    "Approve MeManga, then copy the whole address the browser ends on (the "
    "page will not load) and paste it here."
)
SAVING_TEXT = "Saving the sign-in…"
REMOVING_TEXT = "Removing the sign-in…"
IMPORT_WAIT = "Waiting for a tracker update to finish…"
IMPORT_CANCELLED = "Import cancelled. Nothing was changed."

# Status row facts (as `accounts.status` reports them).
_NOT_FOUND = "sign-in not found"
_UNKNOWN = "unknown"
_REAUTH = "reauth_required"


def label(provider: Any) -> str:
    return LABELS.get(provider, "The tracker")


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def local_date(value: Any) -> str:
    try:
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d")
    except (OverflowError, OSError, TypeError, ValueError):
        return "unknown"


def local_time(value: Any) -> str:
    try:
        return datetime.fromtimestamp(value).strftime("%H:%M")
    except (OverflowError, OSError, TypeError, ValueError):
        return "unknown"


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _count(row: Optional[Dict[str, Any]], key: str) -> int:
    value = (row or {}).get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


# ── The tab's status lines ──────────────────────────────────────────────


def connection_line(block: Optional[Dict[str, Any]], row: Optional[Dict[str, Any]]) -> str:
    """``block`` is the account block in state; ``row`` the status job's
    facts for it (keyring), or None before they arrive."""
    if block is None:
        return "Not connected"
    if row is not None:
        if row.get("reason") == _NOT_FOUND:
            return "Sign-in not found. Reconnect."
        if row.get("auth_state") == _UNKNOWN:
            return "The keyring cannot be read right now."
        if row.get("auth_state") == _REAUTH:
            return "Needs a new sign-in. Reconnect."
    elif block.get("auth_state") == _REAUTH:
        return "Needs a new sign-in. Reconnect."
    name = (block.get("account") or {}).get("name")
    return f"Connected as {name}" if isinstance(name, str) and name else "Connected"


def expiry_line(provider: str, block: Optional[Dict[str, Any]], now: float) -> Optional[str]:
    if block is None:
        return None
    if provider == "mal":
        return "Renews automatically."
    expires = _number(block.get("expires_at"))
    if expires is None:
        return None
    date = local_date(expires)
    if expires <= now:
        return f"Expired on {date}. Reconnect."
    days = math.floor((expires - now) / 86400)
    if days < EXPIRY_WARNING_DAYS:
        return f"Expires in {plural(days, 'day')}. Reconnect before then."
    return f"Sign-in expires on {date} ({plural(days, 'day')})."


def store_line(row: Optional[Dict[str, Any]], token_file: Optional[str]) -> Optional[str]:
    where = (row or {}).get("token_store")
    if where == "keyring":
        return "Sign-in kept in the system keyring."
    if where == "file":
        return f"Sign-in kept in a private file ({token_file}), not in a keyring."
    return None


def counts_line(counts: Optional[Dict[str, Any]]) -> Optional[str]:
    """``counts`` is one provider's summary row (pending, needs_attention,
    failed, ahead). Zeros are left out."""
    parts = []
    queued = _count(counts, "pending")
    attention = _count(counts, "needs_attention") + _count(counts, "failed")
    ahead = _count(counts, "ahead")
    if queued:
        parts.append(f"{queued} queued")
    if attention:
        parts.append(f"{attention} need attention")
    if ahead:
        parts.append(f"{ahead} ahead here")
    return " · ".join(parts) or None


def backoff_line(provider: str, block: Optional[Dict[str, Any]], now: float) -> Optional[str]:
    until = _number((block or {}).get("backoff_until"))
    if until is None or until <= now:
        return None
    return f"{label(provider)} asked MeManga to wait until {local_time(until)}."


def sending_line(since: float) -> str:
    return f"Sending… (since {local_time(since)})"


def status_lines(
    provider: str,
    block: Optional[Dict[str, Any]],
    row: Optional[Dict[str, Any]],
    counts: Optional[Dict[str, Any]],
    token_file: Optional[str],
    now: float,
    sending_since: Optional[float] = None,
) -> List[str]:
    """Every status line of one provider, top to bottom."""
    lines = [connection_line(block, row)]
    if block is not None:
        for line in (
            expiry_line(provider, block, now),
            store_line(row, token_file),
            counts_line(counts),
            backoff_line(provider, block, now),
        ):
            if line:
                lines.append(line)
    if sending_since is not None:
        lines.append(sending_line(sending_since))
    return lines


# ── Dialogs ─────────────────────────────────────────────────────────────


def connect_intro(provider: str) -> str:
    name = label(provider)
    return (
        f"MeManga opens {name} in your browser and never sees your password. "
        f"After you connect, finished chapters are sent to {name} and may "
        "appear in your public activity there. The sign-in is kept in your "
        "system keyring, or in a private file in the MeManga folder when no "
        "keyring is available."
    )


def waiting_text(minutes: Any) -> str:
    count = minutes if isinstance(minutes, int) and minutes > 0 else 5
    return f"Waiting for the browser (up to {plural(count, 'minute')})…"


def checking_text(provider: str) -> str:
    return f"Checking with {label(provider)}…"


def switch_question(provider: str, data: Dict[str, Any]) -> str:
    old = data.get("old_name") or "another account"
    new = data.get("new_name") or "another account"
    text = (
        f"{label(provider)} is connected as {old}. Switch to {new}? Saved sync "
        f"details for {_count(data, 'snapshots')} series will be rebuilt."
    )
    pending = _count(data, "pending")
    if pending:
        text += f" {plural(pending, 'queued update')} will be dropped."
    return text


def activity_sentence(provider: str) -> str:
    return (
        f"Finished chapters will be sent to {label(provider)} and may appear "
        "in your public activity there."
    )


def connected_lines(provider: str, data: Dict[str, Any]) -> List[str]:
    verb = "Reconnected to" if data.get("plan") == "same" else "Connected to"
    lines = [
        f"{verb} {label(provider)} as {data.get('name')}.",
        activity_sentence(provider),
    ]
    expires = _number(data.get("expires_at"))
    if provider == "anilist" and expires is not None:
        lines.append(
            f"This sign-in expires on {local_date(expires)}; connect again before then."
        )
    if data.get("notice"):
        lines.append(str(data["notice"]))
    lines.extend(str(w) for w in data.get("warnings") or [])
    return lines


def disconnect_question(provider: str, name: Any) -> str:
    who = f" ({name})" if isinstance(name, str) and name else ""
    return (
        f"Disconnect {label(provider)}{who}? The sign-in is removed from this "
        "computer. The saved sync details are removed from MeManga's state "
        "file; its backup copy (state.json.bak) keeps them and the account "
        "name until the next save."
    )


def forget_links_label(links: int) -> str:
    return f"Also remove the links of {links} series"


def disconnected_lines(provider: str, data: Dict[str, Any]) -> List[str]:
    links = plural(_count(data, "links"), "link") + (
        " removed." if data.get("links_removed") else " kept."
    )
    lines = [
        f"Disconnected from {label(provider)}. Removed sync details for "
        f"{_count(data, 'snapshots')} series. {links}"
    ]
    pending = _count(data, "pending")
    if pending:
        lines.append(f"Dropped {plural(pending, 'queued update')}.")
    lines.append(
        f"To revoke access, remove MeManga in your {label(provider)} account settings."
    )
    return lines


def failure_text(code: Optional[str], provider: Any, data: Dict[str, Any]) -> Optional[str]:
    """The sentence for a failed request, or None for a cancel. Engine
    sentences are fixed text; other failures name a class only."""
    name = label(provider)
    error = data.get("error") or "error"
    if code == "cancelled":
        return None
    if code in ("timed_out", "not_accepted", "refused"):
        return str(data.get("text") or "The sign-in did not finish. Start again.")
    if code == "port_in_use":
        return (
            f"Port {data.get('port')} is in use by another program. Paste the "
            "address instead."
        )
    if code == "no_listener":
        return (
            f"MeManga could not listen on port {data.get('port')}. Paste the "
            "address instead."
        )
    if code == "try_later":
        return (
            f"{name} is not accepting requests from MeManga right now ({error}). "
            "Nothing was changed. Try again later."
        )
    if code == "unreachable":
        return (
            f"Could not reach {name}, or it had a problem ({error}). Nothing was "
            "changed. Try again later."
        )
    if code == "sign_in_refused":
        return (
            f"The {name} sign-in could not be completed ({error}). Nothing was "
            "changed. Start again. If it happens again, check the client ID in "
            "Settings."
        )
    if code == "request_failed":
        return f"The request to {name} did not succeed ({error}). Nothing was changed."
    if code == "conflict":
        return "The connection changed meanwhile. Nothing was changed. Start again."
    if code == "store_failed":
        if data.get("text"):
            return str(data["text"])
        return (
            f"The sign-in could not be saved ({error}). The previous sign-in is "
            "unchanged."
        )
    if code == "busy":
        return BUSY_TEXT
    if code == "unfinished":
        return unfinished_text(data)
    return f"Something went wrong ({error}). Nothing was changed."


def unfinished_text(data: Dict[str, Any]) -> str:
    """A save that may have stopped part way: no claim about what is
    kept or removed."""
    what = "disconnect" if data.get("kind") == "disconnect" else "sign-in"
    return (
        f"The {what} could not be finished ({data.get('error') or 'error'}). "
        "Check the sign-in status before trying again."
    )


def changed_toast(provider: Any, change: Any) -> str:
    """After a save the closed dialog could not show: no name."""
    verb = "connected" if change == "connected" else "disconnected"
    return f"{label(provider)} {verb}."


def failed_save_toast(data: Dict[str, Any]) -> str:
    """After a save that failed once its dialog was closed: fixed text and
    at most a class name."""
    name = label(data.get("provider"))
    error = data.get("error")
    if data.get("code") == "unfinished":
        return f"{name}: {unfinished_text(data)}"
    if data.get("kind") == "disconnect":
        detail = f" ({error})" if error else ""
        return (
            f"{name} was not disconnected{detail}: the saved sign-in could not "
            "be removed. Disconnect again to finish."
        )
    if data.get("code") == "conflict":
        return (
            f"{name} was not connected: the connection changed meanwhile. "
            "Nothing was changed."
        )
    return (
        f"{name} was not connected: the sign-in could not be saved "
        f"({error or 'error'}). The previous sign-in is unchanged."
    )


MAL_START_AGAIN = (
    'Press "Open sign-in page" to start a new sign-in, then paste the '
    "address it ends on."
)


def how_to_lines(steps: Any) -> str:
    return "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1))


# ── Sync now (Settings → Trackers) ──────────────────────────────────────

SYNC_NOW_LABEL = "Sync now…"
SYNC_NOW_NAME = "Sync now"
SYNC_NEEDS_CONNECTION = "Connect a tracker first."
SYNC_TITLE = "Sync now"
SYNC_BUSY = "Another tracker action is in progress."
APPLYING_TEXT = "Syncing with the trackers…"
STOPPING_TEXT = "Stopping after the current update…"
EMPTY_READ = "Nothing to send or raise."
NOTHING_READ = "No tracker could be read."
NOTHING_SELECTED = "Nothing is selected."
HELD_HEADING = "Held: each needs its own tick"
NEEDS_RAISE = "Needs the raise above."
NEEDS_SEND = "Needs the send above."
NOTES_HEADING = "Notes"
STOPPED_TEXT = (
    "Stopped. What was sent or raised before stays. The rest stays queued: "
    "ordinary updates and series to add again go out automatically later, "
    "when automatic sending is on. A held last chapter, a re-read update and "
    "a Reading status are sent only when you tick them again in a new sync."
)
SYNC_CLOSED_OUTDATED = (
    "Tracker sync did not run: the read was out of date. Nothing was changed."
)
_OUTDATED = {
    "expired": "This read is more than 15 minutes old.",
    "connection": "A tracker connection changed since the read.",
    "library": "The library changed since the read.",
    "progress": "Your progress here changed since the read.",
}
_TAGS = {
    "queued": "queued",
    "ahead": "ahead",
    "after_pull": "after the raise",
    "new": "new on your list",
}
_STATUS_WORDS = {
    "CURRENT": "Reading",
    "reading": "Reading",
    "PAUSED": "Paused",
    "on_hold": "Paused",
    "DROPPED": "Dropped",
    "dropped": "Dropped",
    "PLANNING": "Planning",
    "plan_to_read": "Planning",
    "COMPLETED": "Completed",
    "completed": "Completed",
    "REPEATING": "Re-reading",
}


def sync_reading_text(providers: Any) -> str:
    names = [label(p) for p in providers] or ["the trackers"]
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"Reading {joined}…"


def read_at_text(fetched_at: Any) -> str:
    return f"Read at {local_time(fetched_at)}."


def raise_heading(count: int) -> str:
    return f"Raise the progress here ({count} series)"


def send_heading(count: int) -> str:
    return f"Send to the trackers ({plural(count, 'update')})"


def status_words(status: Any) -> str:
    return _STATUS_WORDS.get(status, "new") if status else "new"


def pull_line(row: Dict[str, Any]) -> str:
    return (
        f"{row.get('title')}: here {row.get('local')} → {row.get('send')} "
        f"(from {label(row.get('provider'))})"
    )


def push_line(row: Dict[str, Any], *, applied: bool = True) -> str:
    remote = row.get("remote")
    text = (
        f"{row.get('title')}: {label(row.get('provider'))} "
        f"{'not listed' if remote is None else remote} → {row.get('send')}"
    )
    if row.get("status_to"):
        text += f", {status_words(row.get('status_from'))} → {status_words(row.get('status_to'))}"
    tag = _TAGS.get(row.get("tag"))
    if tag:
        text += f" ({tag})"
    if row.get("at_total") and not row.get("last_chapter"):
        text += " (last chapter; the status is left to you)"
    if not applied:
        text += " (not applied: needs the raise above)"
    return text


def held_statement(row: Dict[str, Any]) -> str:
    """Everything ticking the row agrees to, always shown whole."""
    title, n = row.get("title"), row.get("send")
    name = label(row.get("provider"))
    kind = row.get("kind")
    if kind == "last_chapter":
        if row.get("remote") is None:
            return (
                f"{title} is not on your AniList list, and chapter {n} is its last "
                "chapter. If it is added, AniList may mark it Completed and set the "
                "volumes read to the full count."
            )
        return (
            f"{title}: chapter {n} is the last chapter on AniList. If it is sent, "
            "AniList marks the series Completed and sets your volumes read there to "
            "the full count, replacing the number you have."
        )
    if kind == "add_again":
        if row.get("last_chapter"):
            return (
                f"{title} is no longer on your AniList list. Chapter {n} is its last "
                "chapter: AniList may mark it Completed and set the volumes read to "
                "the full count."
            )
        return f"{title} is no longer on your {name} list."
    if kind == "resume":
        return (
            f"{title} is dropped on {name} and Reading here. This goes with its "
            "update above."
        )
    return f"{title} is being re-read on {name} (chapter {row.get('remote')} there)."


def held_box_text(row: Dict[str, Any]) -> str:
    n, name = row.get("send"), label(row.get("provider"))
    kind = row.get("kind")
    if kind == "last_chapter":
        if row.get("remote") is None:
            return f"Add it to AniList at chapter {n}"
        return f"Send chapter {n} to AniList"
    if kind == "add_again":
        return f"Add it again to {name} at chapter {n}"
    if kind == "resume":
        return f"Mark it as Reading on {name}"
    return f"Send chapter {n} to {name}"


def held_box_name(row: Dict[str, Any]) -> str:
    """The checkbox's accessible name: what it acts on."""
    title, n = row.get("title"), row.get("send")
    name = label(row.get("provider"))
    kind = row.get("kind")
    if kind == "last_chapter":
        if row.get("remote") is None:
            return f"Add {title} to AniList at chapter {n}"
        return f"Send chapter {n} of {title} to AniList"
    if kind == "add_again":
        return f"Add {title} again to {name} at chapter {n}"
    if kind == "resume":
        return f"Mark {title} as Reading on {name}"
    return f"Send chapter {n} of {title} to {name}"


def note_line(
    note: Dict[str, Any], *, backoff_until: Any = None
) -> str:
    """A read note from its code: never the engine's text."""
    code = note.get("code")
    name = label(note.get("provider"))
    title = note.get("title")
    if code == "not_connected":
        return f"{name} is not connected."
    if code == "sign_in":
        return f"{name} needs a new sign-in. Reconnect it in Settings → Trackers."
    if code == "backoff":
        if _number(backoff_until) is not None:
            return f"{name} asked MeManga to wait until {local_time(backoff_until)}."
        return f"{name} asked MeManga to wait. Try again later."
    if code == "settings":
        return f"{name} cannot be used with the saved client ID."
    if code == "stopped":
        return f"{name} was not read."
    if code == "unconfirmed":
        return f"{title} on {name}: not confirmed, the list may be incomplete."
    if code == "needs_attention":
        return (
            f"{title} on {name}: an earlier update was not sent and automatic tries "
            "have stopped."
        )
    if code == "not_returned":
        return f"{title} on {name}: {name} did not return this series; it is not added."
    if code == "out_of_range":
        return f"{title} on {name}: its progress there is outside the supported range."
    if code == "reread_at_total":
        return (
            f"{title} on {name}: being re-read there and at its last chapter; not "
            f"sent. Finish the re-read on {name}."
        )
    return f"{name} could not be read. Try again later."


def sync_summary(raise_count: int, send_count: int, held_ticked: int,
                 held_total: int, *, has_raise: bool, has_send: bool) -> str:
    """What Apply will do; also Apply's accessible description."""
    if not (raise_count or send_count or held_ticked):
        return NOTHING_SELECTED
    parts = []
    if has_raise:
        parts.append(f"Raise {raise_count} here")
    if has_send:
        parts.append(f"send {send_count}")
    if held_total:
        parts.append(f"{held_ticked} of {plural(held_total, 'held update')}")
    text = " · ".join(parts)
    return text[:1].upper() + text[1:] + "."


def duration_text(seconds: Any) -> Optional[str]:
    value = _number(seconds)
    if value is None or value <= 60:
        return None
    return f"About {plural(math.ceil(value / 60), 'minute')} at the trackers' limits."


def outdated_text(code: Any) -> str:
    first = _OUTDATED.get(code, "The read is out of date.")
    return f"{first} Nothing was changed. Read the trackers again."


def sync_failure_text(code: Any, data: Dict[str, Any]) -> str:
    if code == "busy":
        return SYNC_BUSY
    error = data.get("error") or "error"
    if data.get("phase") == "read":
        return f"The read did not finish ({error}). Nothing was changed."
    return (
        f"The sync did not finish ({error}). Part of it may have been applied. Read "
        "the trackers again to see what is left."
    )


def raised_line(item: Dict[str, Any]) -> str:
    return f"{item.get('title')}: progress here raised to {item.get('send')}."


def _queued_why(pair: Dict[str, Any], summary: Dict[str, Any], now: float) -> Optional[str]:
    row = (summary or {}).get(pair.get("provider")) or {}
    if row.get("auth_state") == _REAUTH:
        return "it needs a new sign-in"
    until = _number(row.get("backoff_until"))
    if until is not None and until > now:
        return f"the tracker asked to wait until {local_time(until)}"
    if pair.get("outcome") == "queued":
        return "it could not be reached"
    return None


def result_line(pair: Dict[str, Any], summary: Dict[str, Any], now: float) -> str:
    """One series on one tracker after an apply (7c §5.3, no commands)."""
    name = label(pair.get("provider"))
    head = f"{name}: {pair.get('title')}"
    progress = pair.get("progress")
    outcome = pair.get("outcome")
    if outcome in ("sent", "added"):
        did = (
            f"chapter {progress} sent." if outcome == "sent"
            else f"added at chapter {progress} as Reading."
        )
        if pair.get("completed_there"):
            if pair.get("confirmed_last"):
                return (
                    f"{head} {did} {name} marked it Completed and sets the volumes "
                    "read with that, as shown before you confirmed."
                )
            return (
                f"{head} {did} {name} marked it Completed by itself and may have "
                "changed the volumes read there."
            )
        if pair.get("at_total"):
            if pair.get("confirmed_last"):
                return f"{head} {did} That is the last chapter there."
            return (
                f"{head} {did} That is the last chapter there. MeManga does not mark "
                f"it Completed on {name}, because {name} then also changes the volumes "
                "read; set it there yourself when you want."
            )
        if outcome == "sent" and pair.get("reading"):
            return f"{head} {did} Now Reading there."
        return f"{head} {did}"
    if outcome == "held_last_chapter":
        if pair.get("changed"):
            return (
                f"{head} not sent: the last chapter changed since the read. Read the "
                "trackers again."
            )
        return (
            f"{head} not sent: chapter {progress} is the last chapter there, and "
            "AniList would mark the series Completed and set the volumes read. Read "
            "the trackers again and tick it to send it."
        )
    if outcome == "rereading":
        if pair.get("at_total"):
            return (
                f"{head}: being re-read there and at its last chapter; not sent. "
                f"Finish the re-read on {name}."
            )
        return f"{head}: being re-read there; not sent."
    if outcome == "not_on_list":
        return f"{head}: no longer on your list there; not sent."
    if outcome == "failed":
        return f"{head}: {name} refused the update; it was not sent."
    if outcome == "out_of_range":
        return f"{head}: its progress there is outside the supported range; not sent."
    if outcome == "up_to_date":
        return f"{head}: already up to date."
    if outcome == "dropped":
        return f"{head}: nothing to send."
    if outcome == "needs_attention":
        return f"{head}: not sent; automatic tries have stopped."
    why = _queued_why(pair, summary, now)
    if why:
        return f"{head}: not sent: {why}; it stays queued."
    return f"{head}: not sent yet; it stays queued."


def not_ticked_line(count: int) -> Optional[str]:
    if not count:
        return None
    verb = "was" if count == 1 else "were"
    return f"{plural(count, 'held update')} {verb} not ticked and {verb} not sent."


def sync_result_summary(raised: int, sent: int, not_sent: int, queued: int) -> str:
    return (
        f"{raised} raised here, {sent} sent, {not_sent} not sent, {queued} still "
        "queued."
    )


def sync_closed_text(*, stopped: bool, raised: int, sent: int, not_sent: int,
                     queued: int) -> str:
    head = "Tracker sync stopped" if stopped else "Tracker sync finished"
    return f"{head}: {sync_result_summary(raised, sent, not_sent, queued)}"


SYNC_CLOSED_FAILED_TOAST = "Tracker sync did not finish (details in Notifications)"


def sync_closed_failed_text(error: Any) -> str:
    """A sync whose apply failed after its dialog closed: nothing is
    claimed about what was done."""
    return (
        f"Tracker sync did not finish ({error or 'error'}). Part of it may have "
        "been applied. Read the trackers again to see what is left."
    )


def sync_closed_toast(stopped: bool) -> str:
    what = "stopped" if stopped else "finished"
    return f"Tracker sync {what} (details in Notifications)"
