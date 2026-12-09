"""The first-run question "Where should downloads go?" (the widget's
``download_location_dialog``): whether to ask, and why a folder cannot
be the download folder.

A new library is asked once, with its current folder filled in; every
way out of the question records that it was asked
(``gui.download_dir_confirmed``), so it never comes back. No Qt.
"""

from __future__ import annotations

from typing import Any

CONFIRMED_KEY = "gui.download_dir_confirmed"
FOLDER_KEY = "delivery.download_dir"
NO_FOLDER = "Choose a folder for your downloads."


def needs_download_location(config: Any) -> bool:
    """Whether to ask: a library with no manga that was never asked. A
    library that already has manga has been downloading to its folder and
    is left alone."""
    if config is None or config.get(CONFIRMED_KEY):
        return False
    return not (config.get("manga") or [])


def download_dir_problem(config: Any, text: str) -> str | None:
    """Why ``text`` can't be the download folder, or None when it can.

    The check of ``memanga doctor``: an existing folder must be writable,
    a new one must be creatable. Nothing is created here; the folder
    appears with the first download.
    """
    text = str(text or "").strip()
    if not text:
        return NO_FOLDER
    from .... import doctor

    # The check reads the folder from the config, so the candidate is put
    # there for the length of the check and the old value restored.
    previous = config.get(FOLDER_KEY)
    config.set(FOLDER_KEY, text)
    try:
        result = doctor.check_download_dir(config)
    except Exception as error:
        return str(error) or type(error).__name__
    finally:
        config.set(FOLDER_KEY, previous)
    return result.message if result.status == doctor.FAIL else None
