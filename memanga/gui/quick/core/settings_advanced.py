"""The Advanced tab's settings as data (the widget's network, scheduled
checks, partial chapters and post-processing groups of
``_build_advanced``, their part of ``_save`` and the texts of
``_install_cron``, ``_remove_cron`` and ``_check_cron_status``): the
fields with their checks, the hints, and what a scheduler answer is
called. No Qt here."""

from __future__ import annotations

from typing import Any, Callable

from ....config import CONFIG_KEYS
from ....cron import ScheduleStatus, parse_schedule_time
from ...network_status import configured_endpoints, invalid_hosts
from . import settings_fields
from .daily_check import DEFAULT_TIME, stored_time
from .settings_fields import Field

TAB = "advanced"
THRESHOLD_LOW, THRESHOLD_HIGH, DEFAULT_THRESHOLD = 0, 100, 5

# The cover cache's size limit in MB (the bounds of the config reference;
# the default of ``memanga.gui.cache``).
CACHE_LOW = CONFIG_KEYS["gui.cover_cache_max_mb"]["min"]
CACHE_HIGH = CONFIG_KEYS["gui.cover_cache_max_mb"]["max"]
CACHE_DEFAULT = 200
MB = 1024 * 1024

BAD_TIME = "Enter a time as HH:MM, for example 18:00."
BAD_CACHE_LIMIT = f"Enter {CACHE_LOW} to {CACHE_HIGH}."
CACHE_EMPTY = "Empty"
CACHE_HINT = ("Covers are kept on disk so the library opens without downloading them again. "
              "Past the limit, the covers used longest ago are removed.")
BAD_THRESHOLD = "Enter 0 to 100."
NO_COMMAND = "Enter a command, or switch this off."

SCHEDULE_SYSTEM = "Checks your library every day at this time, also while MeManga is closed."
SCHEDULE_IN_APP = ("Checks your library every day at this time while MeManga is open. If it is "
                   "closed then, the check runs when you next open it.")
NETWORK_LEAD = "Shows an offline banner and pauses checks while offline. "
NETWORK_HOSTS = ("Every 30 seconds a connection is opened (no data sent) to the first reachable "
                 "of {}.")
NETWORK_NONE = ("No valid host is set in gui.network_check_hosts, so nothing is probed and "
                "offline detection is off.")
NETWORK_IGNORED = " Ignored entries that are not host:port: {}."
NETWORK_OWN = (" Your own hosts can be set with gui.network_check_hosts in config.yaml (used "
               "after a restart).")
COMMAND_HINT = ("Runs once per chapter, after the file is saved. Variables: {output_path} {title} "
                "{chapter} {source} {format} {is_dir}. The command runs directly; call a shell "
                "yourself if you need one.")
UNMANAGED_STATUS = "; an older MeManga line is still in your crontab, remove it with crontab -e"
UNMANAGED_INSTALL = ("Cron set; an older MeManga cron line is still there, remove it with "
                     "crontab -e")


def _flag(name: str, path: str, default: bool) -> Callable[[Any], bool]:
    """The config's property ``name`` where it has one, else the stored
    value when it is a real bool, else ``default``."""
    def load(config: Any) -> bool:
        value = getattr(config, name, None) if name else None
        if isinstance(value, bool):
            return value
        value = config.get(path)
        return value if isinstance(value, bool) else default
    return load


def _time(config: Any) -> str:
    return stored_time(config.get("cron.time", DEFAULT_TIME))


def _threshold(config: Any) -> int:
    value = getattr(config, "partial_threshold", None)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        try:
            value = float(config.get("partial_chapters.threshold_percent", DEFAULT_THRESHOLD))
        except (OverflowError, TypeError, ValueError):
            value = DEFAULT_THRESHOLD
    if value != value or not THRESHOLD_LOW <= value <= THRESHOLD_HIGH:  # NaN or out of range
        value = DEFAULT_THRESHOLD
    return int(round(value))


def _command(config: Any) -> str:
    value = config.get("delivery.post_processing.command", "")
    return "" if value is None else str(value)


def _cache_limit(config: Any) -> int:
    """The stored limit as the cache uses it: the default for a missing
    or invalid value, else held to the range."""
    value = config.get("gui.cover_cache_max_mb", CACHE_DEFAULT)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return CACHE_DEFAULT
    return int(max(CACHE_LOW, min(CACHE_HIGH, value)))


def _cache_limit_problem(value: Any, draft: dict) -> str:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return BAD_CACHE_LIMIT
    return "" if CACHE_LOW <= number <= CACHE_HIGH else BAD_CACHE_LIMIT


def _time_problem(value: Any, draft: dict) -> str:
    if draft.get("cron_enabled") is True and parse_schedule_time(value) is None:
        return BAD_TIME
    return ""


def _normalise_time(value: Any, draft: dict | None = None) -> tuple[str, str]:
    text = str(value if value is not None else "").strip()
    parsed = parse_schedule_time(text)
    return (f"{parsed[0]:02d}:{parsed[1]:02d}" if parsed else text), ""


def _threshold_problem(value: Any, draft: dict) -> str:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return BAD_THRESHOLD
    return "" if THRESHOLD_LOW <= number <= THRESHOLD_HIGH else BAD_THRESHOLD


def _stripped(value: Any, draft: dict | None = None) -> tuple[str, str]:
    return str(value if value is not None else "").strip(), ""


def _command_problem(value: Any, draft: dict) -> str:
    if draft.get("post_enabled") is True and not str(value if value is not None else "").strip():
        return NO_COMMAND
    return ""


FIELDS = (
    Field("cron_enabled", TAB, "cron.enabled", "bool", default=False,
          load=_flag("cron_enabled", "cron.enabled", False)),
    Field("cron_time", TAB, "cron.time", "str", default=DEFAULT_TIME, load=_time,
          problem=_time_problem, normalise=_normalise_time),
    Field("network_check", TAB, "gui.network_check", "bool", default=True,
          load=_flag("", "gui.network_check", True)),
    Field("cover_fallback", TAB, "gui.mangadex_cover_fallback", "bool", default=True,
          load=_flag("", "gui.mangadex_cover_fallback", True)),
    Field("search_counts", TAB, "gui.search_chapter_counts", "bool", default=True,
          load=_flag("", "gui.search_chapter_counts", True)),
    Field("partial_enabled", TAB, "partial_chapters.enabled", "bool", default=False,
          load=_flag("partial_enabled", "partial_chapters.enabled", False)),
    Field("partial_threshold", TAB, "partial_chapters.threshold_percent", "int",
          default=DEFAULT_THRESHOLD, low=THRESHOLD_LOW, high=THRESHOLD_HIGH, load=_threshold,
          problem=_threshold_problem),
    Field("post_enabled", TAB, "delivery.post_processing.enabled", "bool", default=False,
          load=_flag("", "delivery.post_processing.enabled", False)),
    Field("post_command", TAB, "delivery.post_processing.command", "str", load=_command,
          normalise=_stripped, problem=_command_problem),
    Field("post_fail", TAB, "delivery.post_processing.fail_on_error", "bool", default=False,
          load=_flag("", "delivery.post_processing.fail_on_error", False)),
    Field("cover_cache_max_mb", TAB, "gui.cover_cache_max_mb", "int", default=CACHE_DEFAULT,
          low=CACHE_LOW, high=CACHE_HIGH, load=_cache_limit, problem=_cache_limit_problem),
)
SCHEDULE_KEYS = ("cron_enabled", "cron_time")


def register() -> None:
    """Add the Advanced fields to the registry (once; a second call does
    nothing)."""
    if all(settings_fields.FIELDS.get(field.key) is field for field in FIELDS):
        return
    settings_fields.register(*FIELDS)


def cache_value(total: int, limit: int) -> str:
    """The cache row's value: ``total`` bytes against ``limit`` bytes."""
    if total <= 0:
        return CACHE_EMPTY
    of = f" of {limit // MB} MB"
    if total < MB:
        return f"{max(1, round(total / 1024))} KB{of}"
    megabytes = total / MB
    shown = f"{megabytes:.0f}" if megabytes >= 10 else f"{megabytes:.1f}"
    return f"{shown} MB{of}"


def schedule_hint(supported: bool) -> str:
    """What the daily switch does on this install."""
    return SCHEDULE_SYSTEM if supported else SCHEDULE_IN_APP


def network_hint(config: Any) -> str:
    """The connection check's hint, naming the hosts it probes."""
    endpoints = configured_endpoints(config)
    if endpoints:
        text = NETWORK_HOSTS.format(", ".join(f"{host}:{port}" for host, port in endpoints))
    else:
        text = NETWORK_NONE
    bad = invalid_hosts(config)
    if bad:
        text += NETWORK_IGNORED.format(", ".join(str(entry) for entry in bad))
    return NETWORK_LEAD + text + NETWORK_OWN


def _name(result: Any, windows: str, unix: str) -> str:
    return windows if getattr(result, "windows", False) else unix


def schedule_text(result: Any, action: str, time: str = "") -> tuple[str, str]:
    """(text, tone) of a scheduler answer; ``action`` "status",
    "install" or "remove"; ``time`` the installed HH:MM."""
    status = getattr(result, "status", None)
    unmanaged = bool(getattr(result, "unmanaged", ()))
    if action == "status":
        if status is ScheduleStatus.INSTALLED:
            text, tone = _name(result, "Task installed", "Cron installed"), "accent"
        elif status is ScheduleStatus.NOT_FOUND:
            text, tone = _name(result, "No task found", "No cron found"), "amber"
        else:
            return "The schedule could not be read", "red"
        return (text + UNMANAGED_STATUS, "amber") if unmanaged else (text, tone)
    if status is ScheduleStatus.UNREADABLE:
        return _name(result, "Could not read the scheduled tasks; nothing changed",
                     "Could not read the crontab; nothing changed"), "red"
    if action == "install":
        if status is ScheduleStatus.INSTALLED:
            if unmanaged:
                return UNMANAGED_INSTALL, "amber"
            return _name(result, "Task: daily at {}", "Cron: daily at {}").format(time), "accent"
        return _name(result, "Task setup failed", "Cron setup failed"), "red"
    if status is ScheduleStatus.REMOVED:
        return _name(result, "Task removed", "Cron removed"), "accent"
    if status is ScheduleStatus.NOT_FOUND:
        return _name(result, "No scheduled task found", "No managed cron found"), "ink3"
    return _name(result, "Task removal failed", "Cron removal failed"), "red"
