"""The reader's layout and reading options of a series (no Qt): which
layout and options apply, and how a choice is stored. The widget reader's
``_resolve_view_mode``, ``_resolve_option``, ``_store_manga_value``,
``_use_as_default`` and the storing part of ``_reset_series``, under the
same configuration keys, so both interfaces read each other's choices.

Each option resolves series value → global key → built-in; a value that
is not valid at one level falls through to the next. A choice is set in
memory at once and written a moment later, off the interface thread;
"Use as default" saves at once.
"""

from __future__ import annotations

from typing import Any

from ...pages.reader_layout import DEFAULT_FIT, FITS
from .strip import STRIP_GAPS, STRIP_WIDTHS

VIEW_MODES = ("continuous", "single", "double")
PAGED_MODES = ("single", "double")
MODE_KEY = "reader_mode"
GLOBAL_MODE_KEY = "gui.reader_view_mode"
# The older two-page setting, read when no layout is stored.
DUAL_PAGE_KEY = "gui.reader_dual_page"

# option: (series key, global key, built-in, choices)
READER_OPTIONS = {
    "direction": ("reader_direction", "reader.direction", "rtl", ("rtl", "ltr")),
    "fit": ("reader_fit", "reader.fit", DEFAULT_FIT, FITS),
    "cover_alone": ("reader_cover_alone", "reader.cover_alone", True, ()),
    "strip_width": ("reader_strip_width", "reader.strip_width", "medium",
                    tuple(STRIP_WIDTHS)),
    "page_gap": ("reader_page_gap", "reader.page_gap", "none", tuple(STRIP_GAPS)),
}
# Everything "Reset this series" removes: the layout and the options.
SERIES_KEYS = (MODE_KEY,) + tuple(series for series, *_rest in READER_OPTIONS.values())
# The notice shown for each reading direction.
DIRECTION_NAMES = {"rtl": "Right to left", "ltr": "Left to right"}
# The notice of a fit key (B, W, H, O), in the View menu's words.
FIT_NAMES = {"page": "Fit: Page", "width": "Fit: Width", "height": "Fit: Height",
             "original": "Fit: Original"}
# What applies with nothing stored anywhere.
BUILT_INS = {"mode": "continuous",
             **{option: spec[2] for option, spec in READER_OPTIONS.items()}}


def _entry(config: Any, title: str) -> dict | None:
    for entry in config.get("manga", []) or []:
        if isinstance(entry, dict) and entry.get("title") == title:
            return entry
    return None


def entry_value(config: Any, title: str, key: str) -> tuple[bool, object]:
    """(found, value) of ``key`` in the series' entry; found is False when
    the series is not in the configuration."""
    entry = _entry(config, title) if title else None
    if entry is None:
        return False, None
    return True, entry.get(key)


def valid(option: str, value: object) -> bool:
    """Whether ``value`` is a choice of ``option`` (a bool option takes
    only a bool)."""
    if option not in READER_OPTIONS:
        return False
    _series, _global, default, choices = READER_OPTIONS[option]
    if isinstance(default, bool):
        return isinstance(value, bool)
    return isinstance(value, str) and value in choices


def resolve_mode(config: Any, title: str) -> str:
    """The series' layout, else the global one, else "double" for the
    older two-page setting, else continuous."""
    found, mode = entry_value(config, title, MODE_KEY)
    if found and isinstance(mode, str) and mode in VIEW_MODES:
        return mode
    mode = config.get(GLOBAL_MODE_KEY)
    if isinstance(mode, str) and mode in VIEW_MODES:
        return mode
    if config.get(DUAL_PAGE_KEY, False):
        return "double"
    return "continuous"


def resolve_option(config: Any, title: str, option: str):
    """The series' value of ``option``, else the global one, else the
    built-in."""
    series_key, global_key, default, _choices = READER_OPTIONS[option]
    found, value = entry_value(config, title, series_key)
    if found and valid(option, value):
        return value
    value = config.get(global_key)
    if valid(option, value):
        return value
    return default


def resolve(config: Any, title: str) -> dict:
    """The layout ("mode") and every option for the series ``title``."""
    values = {"mode": resolve_mode(config, title)}
    for option in READER_OPTIONS:
        values[option] = resolve_option(config, title, option)
    return values


def store_value(config: Any, title: str, key: str, value: object) -> bool:
    """Set ``key`` in the series' entry now and write it a moment later
    (off the interface thread). False when the series is not in the
    configuration."""
    def store(entry: dict) -> bool:
        entry[key] = value
        return False  # no save here: saved later below

    if not (title and config.update_manga(title, store)):
        return False
    config.save_later()
    return True


def store_mode(config: Any, title: str, mode: str) -> None:
    """Remember ``mode`` for the series; for a series not in the
    configuration, as the global layout."""
    if not store_value(config, title, MODE_KEY, mode):
        config.set(GLOBAL_MODE_KEY, mode)
        config.save_later()


def store_option(config: Any, title: str, option: str, value: object) -> None:
    """Remember ``option`` for the series only (nothing for a series not
    in the configuration)."""
    if option in READER_OPTIONS:
        store_value(config, title, READER_OPTIONS[option][0], value)


def series_has_options(config: Any, title: str) -> bool:
    """Whether the series has its own layout or reading option."""
    entry = _entry(config, title) if title else None
    return entry is not None and any(key in entry for key in SERIES_KEYS)


def use_as_default(config: Any, values: dict) -> None:
    """Make ``values`` (``resolve``'s keys) the global layout and options
    in one save; other series' own values stay. Raises what the save
    raises."""
    config.set(GLOBAL_MODE_KEY, values["mode"])
    for option, (_series, global_key, _default, _choices) in READER_OPTIONS.items():
        config.set(global_key, values[option])
    config.save()


def reset_series(config: Any, title: str) -> None:
    """Remove exactly the series' own layout and options (written
    later)."""
    def drop(entry: dict) -> bool:
        for key in SERIES_KEYS:
            entry.pop(key, None)
        return False  # saved later below

    if title and config.update_manga(title, drop):
        config.save_later()
