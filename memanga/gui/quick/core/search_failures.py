"""Why the sources of one search failed (the widget Search page's
``_keep_failure``, ``failure_details_text`` and ``_show_failures``; no Qt).

Each source's redacted error is kept whole up to SOURCE_ERROR_MAX_CHARS
and one search's errors up to SEARCH_ERRORS_MAX_CHARS in total; anything
beyond is cut where marked, the cuts are counted and the notice says so.
Every text shown or copied is redacted first.
"""

from __future__ import annotations

from ....output import redact_diagnostic
from .errors import summarize_error

SOURCE_ERROR_MAX_CHARS = 20_000
SEARCH_ERRORS_MAX_CHARS = 100_000
BROWSER_REASON = "Needs browser components"
UNKNOWN_ERROR = "Unknown error"


def needs_browser(error: str) -> bool:
    """The error says the browser components are missing."""
    text = str(error or "").lower()
    return ("playwright" in text and "install" in text) or "executable doesn't exist" in text


class Failures:
    """The failed sources of the search shown, in the order they failed."""

    def __init__(self) -> None:
        self._failures: list[tuple[str, str]] = []
        self._kept = 0
        self.cut = 0

    @property
    def count(self) -> int:
        return len(self._failures)

    def clear(self) -> None:
        self._failures = []
        self._kept = 0
        self.cut = 0

    def add(self, source, error) -> None:
        """Keep ``source``'s redacted ``error`` within the bounds."""
        source = str(source or "") or "?"
        safe = redact_diagnostic(str(error or "") or UNKNOWN_ERROR, limit=None)
        room = max(0, min(SOURCE_ERROR_MAX_CHARS, SEARCH_ERRORS_MAX_CHARS - self._kept))
        if len(safe) > room:
            more = len(safe) - room
            safe = f"{safe[:room].rstrip()}… [{more} more characters cut]"
            self.cut += 1
            self._kept += room
        else:
            self._kept += len(safe)
        self._failures.append((source, safe))

    def rows(self) -> list[dict]:
        """One ``{source, reason, install}`` per failure: the reason is one
        summarised line, or BROWSER_REASON with ``install``."""
        rows = []
        for source, error in self._failures:
            browser = needs_browser(error)
            reason = BROWSER_REASON if browser else (summarize_error(error) or UNKNOWN_ERROR)
            rows.append({"source": source, "reason": reason, "install": browser})
        return rows

    def text(self) -> str:
        """Every failure with its whole kept error."""
        return "\n\n".join(f"{source}: {error}" for source, error in self._failures)

    def notice(self) -> str:
        """"" without a cut, else which errors are shortened and why."""
        cut = self.cut
        if not cut:
            return ""
        return (f"{cut} of these errors {'is' if cut == 1 else 'are'} shortened where "
                f"marked: a search keeps up to {SOURCE_ERROR_MAX_CHARS:,} characters per "
                f"source and {SEARCH_ERRORS_MAX_CHARS:,} in total.")

    def copy_text(self) -> str:
        """The text, then the notice after a blank line when there is one."""
        notice = self.notice()
        return f"{self.text()}\n\n{notice}" if notice else self.text()
