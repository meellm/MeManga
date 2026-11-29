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
