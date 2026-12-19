"""The browser components installer's plain parts: what a line of the
installer's output says (a percentage, a step), whether the components
are installed after a probe, and the texts. The install itself is the
stream function both interfaces call. No Qt.
"""

from __future__ import annotations

import re
from typing import Any, Callable

# The installer prints lines like "91 MiB [=====] 100% 0.0s": any "<n>%"
# token is the progress, alone or inside a bar.
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")

SKIP_KEY = "gui.browser_install_skipped"
LOG_LINES = 500
LINE_EVENT = "browser_install_line"

UNKNOWN_TEXT = ("Some sources need the Firefox and Chromium components (about 250 MB). "
                "Install them here if those sources fail to start a browser.")
INSTALLED_TEXT = ("The Firefox and Chromium components are installed. Installing again "
                  "only downloads what is missing.")
MISSING_TEXT = ("Not installed. Sources that need a real browser can't check or download "
                "until they are (about 250 MB); every other source works without them.")
# What the settings row says, by whether the components are installed
# (None: not known yet).
STATUS_TEXT = {None: UNKNOWN_TEXT, True: INSTALLED_TEXT, False: MISSING_TEXT}

OFFLINE = "You're offline. Connect to install the browser components."
INSTALLED_TOAST = "Browser components installed"
FAILED_NOTICE = "Browser components could not be installed"
STARTING = "Starting…"
DONE = "Installation complete."
FAILED = "Installation failed."
CANCELLED = "Cancelled. Nothing more is downloaded."
NO_DETAIL = "The installer gave no detail."


def percent_of(line: str) -> int | None:
    """The percentage a line shows, 0 to 100; None when it shows none."""
    match = _PERCENT.search(str(line or ""))
    if match is None:
        return None
    try:
        value = int(float(match.group(1)))
    except ValueError:
        return None
    return max(0, min(100, value))


def status_of(line: str) -> str:
    """The step a line names; "" when it names none."""
    low = str(line or "").lower()
    if "downloading" in low:
        return "Downloading Chromium…" if "chrom" in low else "Downloading Firefox…"
    if "extracting" in low:
        return "Extracting…"
    if "downloaded to" in low or "installed" in low:
        return "Finalizing…"
    return ""


def installed_from(result: Any) -> bool | None:
    """Whether the components are installed, from ``about_checks()``: None
    when the probe could not tell."""
    browsers = result.get("browsers") if isinstance(result, dict) else None
    if not isinstance(browsers, dict):
        return None
    status = browsers.get("status")
    if status == "playwright_missing":
        return False
    if status != "ok":
        return None
    installed = browsers.get("installed") or {}
    return bool(installed) and all(bool(value) for value in installed.values())


def first_line(error: Any) -> str:
    """The first line of an error with text; ``NO_DETAIL`` without."""
    for line in str(error or "").splitlines():
        if line.strip():
            return line.strip()
    return NO_DETAIL


def stream_install(on_line: Callable[[str], Any], cancelled: Callable[[], bool]) -> Any:
    """Run the installer: ``on_line`` gets each line of its output,
    ``cancelled`` is asked between lines. Returns ``(ok, error)``."""
    from ... import _install_playwright_browsers_stream

    return _install_playwright_browsers_stream(on_line=on_line, cancelled=cancelled)


def probe() -> Any:
    """Whether the components are installed (slow: starts the browser
    driver; never on the GUI thread)."""
    from ....doctor import about_checks

    return about_checks()
