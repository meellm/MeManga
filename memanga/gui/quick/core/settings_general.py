"""The General tab's settings as data (the widget's ``_build_general``,
``_refresh_filename_preview`` and the General part of ``_save``): the
download directory with its check, the format, the MangaDex data saver,
the concurrent downloads and the file name template with its preview and
its correction; the notice when Kindle delivery meets a format Kindle
refuses; the choice of the system title bar (read at the next start). No
Qt here."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ....downloader.naming import _format_chapter_number
from ....emailer import kindle_format_error
from . import settings_fields
from .settings_fields import Field

TAB = "general"
FORMATS = ("pdf", "epub", "cbz", "zip", "jpg", "png", "webp")
IMAGE_FORMATS = ("jpg", "png", "webp")
DEFAULT_TEMPLATE = "{title} - Chapter {chapter}"
VARIABLES = ("{title}", "{chapter}", "{source}", "{date}")
CONCURRENT_LOW = 1
CONCURRENT_HIGH = 8
# The draft key of "Use the system title bar".
NATIVE_TITLE_BAR = "native_title_bar"

NO_DIRECTORY = "Choose a download directory."
NOT_A_FOLDER = "This is a file, not a folder. Choose a folder."
TEMPLATE_REPLACED = "The file name template needs {title} or {chapter}; the default is used."
KINDLE_NOTICE = "{} Chapters will be saved but not sent to Kindle; choose PDF or EPUB to send them."


def directory_problem(value: Any, draft: dict | None = None) -> str:
    """Why the directory cannot be saved, or ""."""
    text = str(value if value is not None else "").strip()
    if not text:
        return NO_DIRECTORY
    path = Path(os.path.expanduser(text))
    if path.exists() and not path.is_dir():
        return NOT_A_FOLDER
    return ""


def directory_access_problem(value: Any, draft: dict | None = None) -> str:
    """Why a newly chosen directory cannot be used, or "". As the first run
    asks (``memanga doctor``'s check): an existing folder must be writable,
    a new one creatable. Nothing is created; the folder appears with the
    first download."""
    path = Path(os.path.expanduser(str(value if value is not None else "").strip()))
    from .... import doctor

    try:
        # The check reads these two from a config.
        result = doctor.check_download_dir(SimpleNamespace(download_dir=path,
                                                           delivery_mode=""))
    except OSError as error:
        return error.strerror or str(error)
    return result.message if result.status == doctor.FAIL else ""


def normalise_directory(value: Any, draft: dict | None = None) -> tuple[str, str]:
    """The directory as it is saved: trimmed, "~" expanded."""
    return os.path.expanduser(str(value if value is not None else "").strip()), ""


def normalise_template(value: Any, draft: dict | None = None) -> tuple[str, str]:
    """The template as it is saved: trimmed; the default (and a note)
    when it holds neither {title} nor {chapter}."""
    text = str(value if value is not None else "").strip()
    if "{title}" not in text and "{chapter}" not in text:
        return DEFAULT_TEMPLATE, TEMPLATE_REPLACED
    return text, ""


def preview(template: str, output_format: str, today: date) -> str:
    """The file name a chapter would get (the widget's sample); the raw
    template when it cannot be formatted."""
    sample = {
        "title": "Chainsaw Man",
        "chapter": _format_chapter_number("1"),
        "source": "mangadex.org",
        "date": today.strftime("%Y-%m-%d"),
        "author": "Tatsuki Fujimoto",
        "volume": "1",
    }
    text = str(template or "").strip() or DEFAULT_TEMPLATE
    try:
        name = text.format(**sample)
    except (KeyError, IndexError, ValueError, AttributeError, TypeError):
        name = text
    return f"{name}.{output_format}"


def kindle_notice(delivery_mode: str, output_format: str) -> str:
    """"" unless chapters are sent to Kindle in a format it refuses."""
    if delivery_mode != "email":
        return ""
    reason = kindle_format_error(output_format)
    return KINDLE_NOTICE.format(reason) if reason else ""


def _load_format(config: Any) -> str:
    return str(config.output_format or "").strip().lower()


# "Use the system title bar". Read here as the key alone (on only when it
# is true); the General tab binds the value it shows and writes to the
# window chrome rule, where a missing key is the system's own default.
TITLE_BAR = Field(NATIVE_TITLE_BAR, TAB, "gui.native_title_bar", "bool", default=False)

FIELDS = (
    Field("download_dir", TAB, "delivery.download_dir", "str",
          load=lambda config: str(config.download_dir),
          problem=directory_problem, change_problem=directory_access_problem,
          normalise=normalise_directory),
    Field("output_format", TAB, "delivery.output_format", "choice", default="pdf",
          choices=FORMATS, load=_load_format),
    Field("data_saver", TAB, "mangadex.data_saver", "bool", default=False),
    Field("max_concurrent", TAB, "gui.max_concurrent_downloads", "int", default=2,
          low=CONCURRENT_LOW, high=CONCURRENT_HIGH),
    Field("naming_template", TAB, "delivery.naming_template", "str", default=DEFAULT_TEMPLATE,
          load=lambda config: config.delivery.naming_template,
          normalise=normalise_template),
    TITLE_BAR,
)


def register() -> None:
    """Add the General fields to the registry (once; a second call does
    nothing)."""
    if all(settings_fields.FIELDS.get(field.key) is field for field in FIELDS):
        return
    settings_fields.register(*FIELDS)
