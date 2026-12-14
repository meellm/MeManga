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


# ── Detail: the Trackers block, Link, Unlink, Choose source ─────────────
# ``view`` is a ``tracker_detail.PairView`` and ``facts`` a
# ``tracker_detail.ProgressFacts``; only their attributes are read. No
# sentence holds an account name or id, a connection id or a command.

BLOCK_HEADING = "Trackers"
SYNC_HINT = "To send or raise progress, use Sync now in Settings → Trackers."
LINK_LABEL = "Link…"
OPEN_LABEL = "Open page"
UNLINK_LABEL = "Unlink…"
LINKING = "Linking…"
UNLINKING = "Unlinking…"
LINK_WAITING = "Waiting for a tracker update to finish…"
REPLACE_LABEL = "Replace link"
CHOOSE_SOURCE = "Choose source…"
CHOOSE_SOURCE_NAME = "Choose a source"
NO_SOURCE_CHAPTERS = "No source yet, so there is no chapter list. Choose a source above."
MANUAL_HINT = "Manual: download chapters individually below"
MANUAL_TOAST = "Mode: Manual — chapters won't auto-download"
_UNKNOWN_STATUS = "status not known to this version"
_MARK_REASONS = {
    "unreachable": "the tracker could not be reached",
    "refused": "the tracker refused the update",
    "out_of_range": "the chapter number is outside what the tracker accepts",
    "not_on_list": "the series is not on your list there",
}


def _iso_date(value: Any) -> Optional[str]:
    """The local date of an ISO time with a zone, or None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        return None
    try:
        return when.astimezone().strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def _tracker_status(view: Any) -> str:
    """The tracker's own status in words, never the local one."""
    words = _STATUS_WORDS.get(view.status) if view.status else None
    if words is None:
        return _UNKNOWN_STATUS
    if view.repeating and words != "Re-reading":
        return f"{words} · re-reading"
    return words


def pair_line(view: Any) -> str:
    name = label(view.provider)
    if not view.linked:
        return f"{name}: not linked"
    if not view.connected:
        return f"{name}: linked (id {view.media_id}). {name} is not connected."
    if view.record == "damaged":
        return f"{name}: linked (id {view.media_id}). The stored details cannot be read."
    if view.record != "snapshot":
        return f"{name}: linked (id {view.media_id}). Not read from {name} yet."
    chapter = f"chapter {view.progress}"
    if view.total:
        chapter += f" of {view.total}"
    parts = [_tracker_status(view), chapter]
    date = _iso_date(view.fetched_at)
    if date is not None:
        parts.append(f"read from {name} on {date}")
    return f"{name}: {' · '.join(parts)} (id {view.media_id})"


def pair_state(view: Any) -> str:
    """The stored sync state of a linked pair, and what a new sign-in
    needs; empty when there is nothing to say."""
    sync = view.sync
    here = view.here or 0
    words = ""
    if sync == "up_to_date":
        words = "Up to date."
    elif sync == "ahead":
        words = (f"{here} here. Not sent." if view.progress is None
                 else f"{here} here, {view.progress} there. Not sent.")
    elif sync == "behind":
        words = f"{view.progress} there, {here} here."
    elif sync == "queued":
        words = "Queued to send."
    elif sync == "retrying":
        words = f"Trying again at {local_time(view.retry_at)}."
    elif sync in ("needs_attention", "failed"):
        head = "Needs attention" if sync == "needs_attention" else "Not sent"
        reason = _MARK_REASONS.get(view.error)
        words = f"{head}: {reason}." if reason else f"{head}."
    if view.linked and view.sign_in:
        name = label(view.provider)
        again = f"{name} needs a new sign-in. Reconnect it in Settings → Trackers."
        words = f"{words} {again}" if words else again
    return words


def link_name(provider: Any) -> str:
    return f"Link to {label(provider)}"


def open_name(provider: Any) -> str:
    return f"Open the {label(provider)} page"


def unlink_name(provider: Any) -> str:
    return f"Unlink from {label(provider)}"


def link_description(title: Any, provider: Any) -> str:
    return f"Link {title} to its {label(provider)} entry (asks for the id or page)"


def open_description(title: Any, provider: Any, url: Any) -> str:
    return f"{title} on {label(provider)}: {url}"


def unlink_description(title: Any, provider: Any) -> str:
    return f"Unlink {title} from {label(provider)} (asks first)"


def link_title(provider: Any) -> str:
    return link_name(provider)


def unlink_title(provider: Any) -> str:
    return unlink_name(provider)


def link_field_name(provider: Any) -> str:
    return f"{label(provider)} id or page address"


def link_intro(provider: Any) -> str:
    name = label(provider)
    return (
        f"Enter the {name} id of the series, or the address of its {name} manga "
        f"page. Nothing is sent to {name}, and it need not be connected."
    )


def replace_question(title: Any, provider: Any, old: Any, new: Any) -> str:
    name = label(provider)
    return (
        f"{title} is linked to {name} id {old}. Replace it with id {new}? The stored "
        f"{name} details of the old link, and an update waiting to be sent for it, "
        "are dropped. Nothing is sent."
    )


def unlink_question(title: Any, provider: Any, waiting: bool) -> str:
    name = label(provider)
    text = (
        f"Unlink {title} from {name}? Nothing is sent; the entry on your {name} list "
        f"stays. The stored {name} details of this series are removed."
    )
    if waiting:
        text += " An update waiting to be sent is dropped."
    return text


def link_toast(provider: Any, data: Dict[str, Any]) -> str:
    if data.get("replaced") is not None:
        return "Link replaced. Nothing was sent."
    if not data.get("changed"):
        return f"Already linked to that {label(provider)} entry."
    return f"Linked to {label(provider)}. Nothing was sent."


def unlink_toast(provider: Any, removed: Any) -> str:
    if not removed:
        return "Nothing to unlink."
    return f"Unlinked from {label(provider)}. Nothing was sent."


def link_failure_text(code: Optional[str], provider: Any, data: Dict[str, Any]) -> str:
    """The sentence for a failed link or unlink. The engine's sentence for
    a refused id or address is fixed text and never repeats the input."""
    name = label(provider)
    if code == "ref":
        return str(data.get("text") or f"Expected the {name} id or the address of its page.")
    if code == "owner":
        return (
            f"That {name} entry is already linked to ‘{data.get('owner')}’. Unlink it "
            "there first."
        )
    if code == "changed":
        return "The link changed meanwhile. Nothing was changed."
    if code == "gone":
        return "That series is no longer in the library."
    if code in ("load_error", "files"):
        return "The library files could not be read. Nothing was changed."
    if code == "rollback_state":
        return (
            "The change failed and the tracker details could not be put back. The "
            "library was not changed. Try again."
        )
    if code == "rollback_config":
        return (
            "The change failed and the library file could not be put back as it was. "
            "Check the library before going on."
        )
    if code == "busy":
        return SYNC_BUSY
    return f"Something went wrong ({data.get('error') or 'error'}). Nothing was changed."


def search_failure_text(code: Optional[str], provider: Any, data: Dict[str, Any]) -> str:
    """Why a search for a series' entry gave nothing: fixed sentences and a
    class name only."""
    name = label(provider)
    if code == "not_connected":
        return f"{name} is not connected."
    if code == "sign_in":
        return f"{name} needs a new sign-in. Reconnect it in Settings → Trackers."
    if code == "settings":
        return f"{name} cannot be used with the saved client ID."
    if code == "try_later":
        return f"{name} asked MeManga to wait. Try again later."
    if code == "unreachable":
        return f"{name} could not be reached."
    if code == "busy":
        return SYNC_BUSY
    return f"{name} could not be searched ({data.get('error') or 'error'})."


def mode_hint(facts: Any) -> str:
    """What the series' mode does next. "Auto" sentences say what the next
    check downloads, and that a first batch that looks too large is held."""
    if not facts.auto:
        return MANUAL_HINT
    if facts.held:
        return (
            f"Auto: a first batch of {plural(facts.held, 'chapter')} is held back. It is "
            "accepted from the command line, not in the app."
        )
    if not facts.has_source:
        start = facts.last_chapter or facts.baseline
        if start:
            return f"Auto: once a source is chosen, the next check downloads chapters after {start}"
        return "Auto: once a source is chosen, the next check downloads every chapter it finds"
    if not facts.downloaded:
        if facts.last_chapter:
            return (
                f"Auto: the next check downloads chapters after {facts.last_chapter}. "
                "A first batch that looks too large is held back instead."
            )
        return "Auto: the next check downloads every chapter the source lists"
    return "Auto: new chapters download after each check"


def mode_toast(facts: Any) -> str:
    return MANUAL_TOAST if not facts.auto else f"Mode: {mode_hint(facts)}"


def mode_not_changed(error: Any) -> str:
    return f"The mode was not changed ({error or 'error'})."


def source_not_set(error: Any) -> str:
    return f"The source was not set ({error or 'error'}). Nothing was changed."


def baseline_not_saved(error: Any) -> str:
    return (
        "Nothing was saved: where automatic downloads start could not be recorded "
        f"({error or 'error'})."
    )


def _without_auto(hint: str) -> str:
    rest = hint[len("Auto: "):] if hint.startswith("Auto: ") else hint
    return rest[:1].upper() + rest[1:]


def source_set_text(facts: Any) -> str:
    if not facts.auto:
        return "Source set. Nothing downloads by itself: this series is on Manual."
    return f"Source set. {_without_auto(mode_hint(facts))}"


def choose_source_description(title: Any, facts: Any) -> str:
    """What choosing a source leads to, said before it is pressed."""
    if not facts.auto:
        return (
            f"Choose a source for {title}. It is on Manual: nothing downloads by "
            "itself."
        )
    return f"Choose a source for {title}. {mode_hint(facts)}"


def row_source_text(progress: Any) -> str:
    """The Library list row of a source-free series with read progress."""
    return f"No source · read to {progress}"


def source_refused(reason: Any) -> str:
    """A chosen address that the source rule refuses (its fixed reason)."""
    return f"The source was not set: {reason or 'the address is not supported'}."
