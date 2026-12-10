"""Short error summaries for toasts, progress lines and notification rows.

Ported from the widget interface's error details module, unchanged in
behaviour: everything shown goes through
:func:`memanga.output.redact_diagnostic` first. The full error stays in the
notification record (a later part of the interface).
"""

from __future__ import annotations

from ....output import redact_diagnostic

# Fits one toast or notification line on the default window width.
SUMMARY_CHARS = 80
# The "Check failed: <title>" part of a notification line.
PREFIX_CHARS = 60


def summarize_error(error, limit: int = SUMMARY_CHARS) -> str:
    """One redacted line of at most ``limit`` characters.

    Cuts at a word boundary where one is close and marks the cut with
    "…", so a summary never ends mid-token without saying so.
    """
    text = " ".join(redact_diagnostic(error, limit=None).split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    if space >= limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "…"


def network_failure(error) -> bool:
    """Whether ``error`` is a lost connection or a timeout: requests'
    connection error or timeout, ``TimeoutError``, ``ConnectionError`` or
    a failed name lookup, itself or within its cause chain (at most five
    steps). Not every ``OSError``: a full disk is not a connection
    problem."""
    import socket

    kinds: tuple = (TimeoutError, ConnectionError, socket.gaierror)
    try:
        import requests
    except ImportError:
        pass
    else:
        kinds += (requests.exceptions.ConnectionError, requests.exceptions.Timeout)
    seen = error
    for _step in range(6):
        if seen is None:
            return False
        if isinstance(seen, kinds):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


def notification_message(prefix, error) -> str:
    """``"<prefix> - <summary>"``, both parts redacted and bounded."""
    head = summarize_error(prefix, PREFIX_CHARS) or "Error"
    summary = summarize_error(error) or "Unknown error"
    return redact_diagnostic(f"{head} - {summary}", limit=None)


def has_more_detail(message: str, details: str) -> bool:
    """True when ``details`` says more than the visible ``message``."""
    if not details:
        return False
    return " ".join(details.split()) not in " ".join((message or "").split())


def incomplete_notice(total_chars) -> str:
    """What to tell the user when only part of an error was kept."""
    if isinstance(total_chars, int) and total_chars > 0:
        return (f"Only the first part of this error is shown: it was "
                f"{total_chars:,} characters long and the rest was not kept.")
    return "Only the first part of this error is shown; the rest was not kept."
