"""What the first run asks or tells once the window is up, in order: the
state recovery notice, the settings validation notice, the download
folder of a new library and the browser components. No Qt.
"""

from __future__ import annotations

from typing import Any

from .browser_install import SKIP_KEY
from .download_location import needs_download_location

RECOVERY, VALIDATION, FOLDER, BROWSERS = "recovery", "validation", "folder", "browsers"
NOTICE_TITLE = "MeManga"

BROWSER_TITLE = "Browser components"
FAILED_TITLE = "Installation failed"
FOLDER_TITLE = "Where should downloads go?"
DOWNLOAD_NOW = "Download now"
TRY_AGAIN = "Try again"
SKIPPED_TOAST = "You can install them later in Settings → Advanced."
PICKER_TITLE = "Select Download Directory"
# The widget's question and failure text, word for word.
BROWSER_PROMPT_TEXT = (
    "Some sources need Firefox and Chromium browser components to load "
    "their pages.\n\n"
    "Download them now? (about 250 MB, needs internet)\n\n"
    "If you skip, MeManga opens right away. Sources that don't need a "
    "browser, such as MangaDex, work as usual; sources that do need one "
    "will fail until the components are installed. You can install them "
    "later in Settings → Advanced."
)
FAILED_TEXT = (
    "Browser installation failed.\n\n"
    "Check your internet connection and try again, or skip for now and "
    "install later in Settings → Advanced.\n\n"
    "You can also install manually with:\n"
    "    playwright install firefox chromium"
)
# How much of a failed install's error the question shows.
DETAIL_CHARS = 1200


def notice_text(config: Any, state: Any, step: str) -> str:
    """The text of the notice ``step`` ("" when there is none)."""
    if step == RECOVERY:
        return str(getattr(state, "recovery_notice", None) or "")
    if step == VALIDATION:
        return str(getattr(config, "validation_notice", None) or "")
    return ""


def plan(config: Any, state: Any) -> list[str]:
    """The steps that apply, in order. ``"browsers"`` is always last:
    whether it asks is decided when the probe answers."""
    steps = [step for step in (RECOVERY, VALIDATION) if notice_text(config, state, step)]
    if config is not None and needs_download_location(config):
        steps.append(FOLDER)
    steps.append(BROWSERS)
    return steps


def should_ask_browsers(config: Any, installed: Any) -> bool:
    """Ask about the components only when they are known to be missing
    and the question was not skipped before."""
    if installed is not False:
        return False
    return not (config is not None and config.get(SKIP_KEY))


def failure_detail(error: Any) -> str:
    """The error of a failed install as the question shows it."""
    return (str(error or "").strip() or "unknown error")[:DETAIL_CHARS]
