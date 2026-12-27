"""The settings the Settings page edits, as data (the widget page's
``_save``, ``_reset_to_defaults`` and ``_load_config_into_widgets``): one
``Field`` per value, registered by the tab that shows it. Loading types
each value by its kind, saving writes every field and then the config
once, and a reset puts the preference sections back to their defaults.
No Qt here."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from ....config import saved_group_ids
from .download_location import CONFIRMED_KEY, FOLDER_KEY

KINDS = ("bool", "str", "int", "choice")
# The preference sections a reset puts back (the widget's list); the
# library, the accounts and the blocked groups are kept.
RESET_SECTIONS = ("delivery", "email", "cron", "gui", "partial_chapters", "reader", "mangadex")
BLOCKED_GROUPS = "mangadex.removed_group_ids"
PROBE_HOSTS = "gui.network_check_hosts"
# Kept by a reset when set: the download folder is a place, not a
# preference (resetting it would hide every downloaded chapter), and the
# first-run question about it is not asked again.
RESET_KEEPS = (FOLDER_KEY, CONFIRMED_KEY, "email.app_password")


@dataclass(frozen=True)
class Field:
    """One setting: its draft key, its tab, its config path and how it is
    read, checked, corrected and written."""

    key: str
    tab: str
    path: str
    kind: str
    default: Any = None
    choices: tuple = ()
    low: int = 0
    high: int = 0
    # (config) -> value; default: config.get(path, default).
    load: Callable[[Any], Any] | None = None
    # (value, draft) -> (value, note); note "" or a sentence for the toast.
    normalise: Callable[[Any, dict], tuple[Any, str]] | None = None
    # (value, draft) -> "" or the reason the save is refused.
    problem: Callable[[Any, dict], str] | None = None
    # The same, asked only of a value that differs from the saved one (it
    # may ask the system: a saved value that stopped passing, such as a
    # folder on a drive taken away, never blocks other settings).
    change_problem: Callable[[Any, dict], str] | None = None
    # (config, value) -> None; default: config.set(path, value).
    write: Callable[[Any, Any], None] | None = None
    # (draft) -> bool; False: not written (a row that is hidden).
    applies: Callable[[dict], bool] | None = None

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown kind {self.kind!r} of {self.key!r}")


FIELDS: dict[str, Field] = {}


def register(*fields: Field) -> None:
    """Add fields to the registry; a key registered twice (already, or
    twice in this call) raises and nothing is added."""
    seen: set[str] = set()
    for field in fields:
        if field.key in FIELDS or field.key in seen:
            raise ValueError(f"setting {field.key!r} is registered twice")
        seen.add(field.key)
    for field in fields:
        FIELDS[field.key] = field


def tabs_with_fields(fields: Iterable[Field] | None = None) -> set[str]:
    """The tabs that have at least one field."""
    return {field.tab for field in (FIELDS.values() if fields is None else fields)}


def _fields(fields: dict[str, Field] | None) -> dict[str, Field]:
    return FIELDS if fields is None else fields


def typed(field: Field, value: Any) -> Any:
    """``value`` as the field's kind shows it (the widget's ``str()`` for
    text: a hand-edited value of another type can be corrected)."""
    if field.kind == "bool":
        return bool(value)
    if field.kind == "int":
        try:
            number = int(value)
        except (TypeError, ValueError):
            return field.default
        if field.low != field.high:
            number = max(field.low, min(field.high, number))
        return number
    if field.kind == "choice":
        return value if value in field.choices else field.default
    return "" if value is None else str(value)


def load(config: Any, fields: dict[str, Field] | None = None) -> dict:
    """Every field's value from ``config``, typed by its kind."""
    values = {}
    for key, field in _fields(fields).items():
        raw = field.load(config) if field.load is not None else config.get(field.path,
                                                                            field.default)
        values[key] = typed(field, raw)
    return values


NOT_A_NUMBER = "Enter a whole number."


def _whole(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    try:
        int(str(value).strip())
    except ValueError:
        return False
    return True


def check(draft: dict, fields: dict[str, Field] | None = None,
          saved: dict | None = None) -> dict:
    """The fields a save refuses (key -> reason), in registry order: a
    number field whose text is not a whole number, and every field whose
    ``problem`` names a reason, or whose ``change_problem`` does for a
    value that differs from ``saved`` (every value without it)."""
    refused = {}
    for key, field in _fields(fields).items():
        if key not in draft or not _applies(field, draft):
            continue
        if field.kind == "int" and not _whole(draft[key]):
            refused[key] = NOT_A_NUMBER
            continue
        value = draft[key]
        reason = field.problem(value, draft) if field.problem is not None else ""
        if not reason and field.change_problem is not None and (
                saved is None or key not in saved or saved[key] != value):
            reason = field.change_problem(value, draft)
        if reason:
            refused[key] = str(reason)
    return refused


def prepare(draft: dict, fields: dict[str, Field] | None = None) -> tuple[dict, list[str]]:
    """The values to write (corrected where a field corrects them; a
    number's text read and kept in its range) and the notes that say what
    was corrected."""
    values, notes = {}, []
    for key, field in _fields(fields).items():
        if key not in draft:
            continue
        value = draft[key]
        if field.kind == "int":
            value = typed(field, str(value).strip() if isinstance(value, str) else value)
        if field.normalise is not None:
            value, note = field.normalise(value, draft)
            if note:
                notes.append(str(note))
        values[key] = value
    return values, notes


def _applies(field: Field, draft: dict) -> bool:
    return field.applies is None or field.applies(draft) is not False


def write(config: Any, values: dict, fields: dict[str, Field] | None = None) -> None:
    """Set every field that applies, then save the config once. When the
    save fails, every changed path gets its old value back and the error
    is raised on. A field without a path (one its own ``write`` stores
    elsewhere) has nothing to put back."""
    fields = _fields(fields)
    old: dict[str, Any] = {}
    for key, value in values.items():
        field = fields.get(key)
        if field is None or not field.path or not _applies(field, values):
            continue
        old.setdefault(field.path, copy.deepcopy(config.get(field.path)))
    try:
        for key, value in values.items():
            field = fields.get(key)
            if field is None or not _applies(field, values):
                continue
            if field.write is not None:
                field.write(config, value)
            else:
                config.set(field.path, value)
        config.save()
    except Exception:
        for path, value in old.items():
            config.set(path, value)
        raise


def reset(config: Any) -> bool:
    """Put the preference sections back to their defaults, keep the
    blocked groups, the download folder, its first-run answer and an app
    password in the config file, save.
    On a failed save every section is put back and the error is raised
    on. True when the user's own connection-check hosts were cleared."""
    defaults = config._default_config()
    blocked = saved_group_ids(config)
    kept = {key: config.get(key) for key in RESET_KEEPS}
    had_hosts = bool(config.get(PROBE_HOSTS, []))
    old = {section: copy.deepcopy(config.get(section)) for section in RESET_SECTIONS}
    try:
        for section in RESET_SECTIONS:
            config.set(section, copy.deepcopy(defaults[section]))
        config.set(BLOCKED_GROUPS, blocked)
        for key, value in kept.items():
            if value is not None:
                config.set(key, value)
        config.save()
    except Exception:
        for section, value in old.items():
            config.set(section, value)
        raise
    return had_hosts
