#!/usr/bin/env python3
"""
MeManga command line: track manga, download new chapters and, optionally,
send them to a Kindle address.
"""

import argparse
import json
import logging
import math
import os
import re
import shutil
import signal
import sys
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Prompt, Confirm, IntPrompt
from rich.table import Table
from rich.text import Text
from rich import box

from .backup import (
    BackupVersionError,
    export_payload,
    merge_backup_state,
    validate_backup,
    validate_backup_contents,
)
from .config import (CONFIG_DIR_ENV, CONFIG_KEYS, AppPasswordError,
                     AppPasswordUnread, Config,
                     ConfigError, UnknownConfigKey, app_password_override,
                     config_key_spec, config_problems, default_config_dir,
                     default_root_moved, delivery_app_password,
                     explicit_config_dir, parse_config_value,
                     plaintext_password_notice, saved_group_ids, set_app_password,
                     stored_app_password)
from .cron import (CONTAINER_SCHEDULING_TEXT, ScheduleStatus, install_schedule,
                   parse_schedule_time, remove_schedule, running_in_container,
                   schedule_status, scheduled_checks_supported,
                   source_checkout_root)
from . import __version__, completion, doctor, watch
from .persist import SaveError
from .process_lock import (LOCK_FILENAME, ConfigDirBusy, ConfigDirLock,
                           ConfigDirLockError)
from .chapters import ChapterWithSource, chapter_order_key, chapter_sort_key, chapter_value
from .state import State, StateError
from .downloader import DEFAULT_FALLBACK_DELAY_DAYS, DEFAULT_PAGE_RETRIES, check_for_updates, download_chapter, get_supported_sources, DownloaderError, restart_browsers, _find_chapter_on_backup, _get_sources_from_manga, _configure_mangadex
from .downloader.errors import SourceUnavailableError
from .downloader.sources import manga_has_source
from .trackers.model import PROVIDERS, manga_bindings
from .scrapers import UnsupportedSourceError, get_scraper
from .scrapers.catalog import source_catalog, source_coverage
from .search import compute_search_sources, probe_chapter_counts, sweep
from .source_failure import SourceFailed, asking
from .email_settings import (EmailSettings, app_password_reader, kindle_scope,
                             manga_sends_to_kindle, proposed_kindle_scope)
from .emailer import (TEST_DELIVERY_NOTE, EmailError, email_size_limit,
                      kindle_file_error, kindle_format_error,
                      raw_attachment_limit, send_test_document, send_to_kindle,
                      smtp_timeout, smtp_tls_mode)
from .chapter_pipeline import (ChapterPipeline, ChapterReporter, ChapterStatus,
                               DeliveryStatus, PipelineOptions,
                               manga_auto_downloads, saved_file_problem)
from .output import (LOG_FILE_NAME, LOG_LEVEL_ENV, RICH_MARKUP,
                     configure_logging, ensure_utf8_streams,
                     invalid_log_level_env, is_plain_console,
                     logging_configured, make_console, resolve_log_level,
                     set_console_renderer, stream_is_plain)

logger = logging.getLogger(__name__)

console = Console(emoji=False)
# Issue #239: diagnostics (errors, refused or degraded work) go to stderr
# so stdout carries only command results.
err_console = Console(stderr=True, emoji=False)

# Issue #239: CLI exit codes.
EXIT_OK = 0
EXIT_ERROR = 1          # operational error: not found, invalid input, refused
EXIT_USAGE = 2          # usage error (raised by argparse itself)
EXIT_PARTIAL = 3        # check / failed retry ran but some chapters failed
EXIT_INTERRUPTED = 130  # Ctrl-C
EXIT_TERMINATED = 143   # SIGTERM (128 + 15): cron timeout, service stop

# Printed on stderr, with exit 1, when the input ends at a question
# (Ctrl+D, or Ctrl+Z then Enter on Windows). Shared with the menu.
INPUT_CLOSED_MESSAGE = "error: input closed; stopped."


def _esc(value) -> str:
    """Escape data (titles, statuses, paths, errors) for interpolation
    into Rich markup so brackets render literally (issue #375)."""
    return escape(str(value))


def _question(markup: str) -> Text:
    """A prompt question from Rich markup, for questions that contain data.

    Rich prompts render a plain string with emoji codes on, whatever the
    console says, so a title such as "a:x:b" would gain an emoji. The
    markup (data already escaped with :func:`_esc`) keeps its styles.
    """
    return Text.from_markup(markup, style="prompt", emoji=False)


def _panel(text: str, **kwargs):
    """A Panel, or just its text when stdout is plain (issue #226)."""
    if is_plain_console(console):
        return text
    return Panel(text, **kwargs)


def _table(*args, **kwargs) -> Table:
    """A Table, borderless when stdout is plain (issue #226)."""
    if is_plain_console(console):
        kwargs.update(box=None, show_lines=False)
    return Table(*args, **kwargs)


def _log_level(args) -> int:
    """Console log level for the parsed command line.

    Only the global ``memanga -q`` quiets logging. ``check --quiet``
    keeps its own meaning (never prompt), so the scheduled
    ``check --auto --quiet`` still records degraded sources.
    """
    default = logging.INFO if getattr(args, "gui", False) else logging.WARNING
    return resolve_log_level(getattr(args, "verbose", 0),
                             getattr(args, "log_quiet", False), default)


def _render_on_err_console(markup: str) -> None:
    err_console.print(markup)


def _configure_output(args) -> None:
    """Set up consoles and logging for this run (issue #226).

    Output to a pipe, file or cron, ``--plain`` or ``TERM=dumb`` is plain
    text: no colour, emoji, borders or hard wrapping. ``NO_COLOR`` only
    turns colour off. Log records go to stderr; ``-v``/``-vv``/``-q``,
    then ``MEMANGA_LOG_LEVEL``, choose the level (default WARNING, INFO
    with ``--gui``). On an interactive stderr, command warnings and
    errors (see :func:`_diagnostic`) keep their Rich rendering.
    """
    global console, err_console
    ensure_utf8_streams()
    plain = getattr(args, "plain", False)
    if stream_is_plain(sys.stdout, plain):
        console = make_console(plain=True)
    if stream_is_plain(sys.stderr, plain):
        err_console = make_console(stderr=True, plain=True)

    configure_logging(_log_level(args))
    if not is_plain_console(err_console):
        set_console_renderer(_render_on_err_console)
    bad = invalid_log_level_env()
    if bad is not None:
        logger.warning("Ignoring %s=%r: use DEBUG, INFO, WARNING, ERROR or "
                       "CRITICAL", LOG_LEVEL_ENV, bad)


def _enable_log_file(args, root: Path) -> None:
    """Also log to the rotating ``diagnostics.log`` in ``root`` when
    ``--log-file`` was given. A file that can't be opened only warns."""
    if not getattr(args, "log_file", False):
        return
    path = root / LOG_FILE_NAME
    try:
        configure_logging(_log_level(args), log_file=path)
    except OSError as e:
        sys.stderr.write(f"warning: cannot write log file {path}: "
                         f"{e.strerror or e}\n")


def _diagnostic(level: int, markup: str, message: str, *args) -> None:
    """Report a command's warning or error (issue #226).

    It is a log record on ``memanga.cli``: ``memanga -q`` and
    ``MEMANGA_LOG_LEVEL`` decide whether it shows, redirected stderr and
    ``--log-file`` get one plain line with a timestamp and level, and an
    interactive terminal still shows ``markup``. When main() did not set
    up logging (a command function called directly), ``markup`` is
    printed as before.
    """
    if not logging_configured():
        err_console.print(markup)
        return
    logger.log(level, message, *args, extra={RICH_MARKUP: markup})


def _stdin_is_tty() -> bool:
    """True only when someone can answer a prompt (issue #258).

    Cron, pipes and CI run with stdin closed or redirected; prompting
    there either blocks or dies with EOFError, so callers must bail.
    On Windows isatty() is also true for the NUL device (Task Scheduler,
    `< NUL`), so a stdin backed by a file descriptor must be a console
    there too. A stdin without one (an IDE's shell) cannot be the NUL
    device; its isatty() answer stands, as on other systems.
    """
    try:
        if sys.stdin is None or not sys.stdin.isatty():
            return False
        if sys.platform == "win32":
            try:
                fd = sys.stdin.fileno()
            except (AttributeError, ValueError, OSError):
                return True
            return _is_windows_console(fd)
        return True
    except (AttributeError, ValueError, OSError):
        return False


def _is_windows_console(fd: int) -> bool:
    """True when ``fd`` is a Windows console; only a console handle has
    a console mode."""
    import ctypes
    import msvcrt

    mode = ctypes.c_ulong()
    handle = msvcrt.get_osfhandle(fd)
    return bool(ctypes.windll.kernel32.GetConsoleMode(
        ctypes.c_void_p(handle), ctypes.byref(mode)))


def _non_interactive_error(message: str) -> int:
    """Report input a non-interactive run can't supply; return exit code 1."""
    sys.stderr.write(f"error: {message}\n")
    return EXIT_ERROR


def _error(message: str) -> int:
    """Print a Rich-markup diagnostic to stderr; return EXIT_ERROR."""
    err_console.print(message)
    return EXIT_ERROR


@dataclass
class CliContext:
    """Config and State for one CLI run, rooted in the same directory."""
    config: Config
    state: State
    # Explicitly selected root, or None for the default location.
    config_dir: Optional[Path] = None


# Context of the running command. Bound by use_context() once main()
# has parsed the arguments, never at import: building Config/State
# creates the config directory.
_context: Optional[CliContext] = None
config: Optional[Config] = None
state: Optional[State] = None


# Issue #221: `--config-dir DIR` wins over $MEMANGA_CONFIG_DIR, which
# wins over the platform default (issue #249). The selection lives in
# memanga.config so the GUI shares it.
def resolve_config_dir(cli_value=None) -> Optional[Path]:
    """Return the selected config root, or None for the default."""
    return explicit_config_dir(cli_value)


def build_context(config_dir=None, recover_state=True, root=None) -> CliContext:
    """Build Config and State under ``config_dir`` (None = default).

    ``root`` is the directory main() already resolved and locked for the
    default case, so Config and State never pick the default twice.
    Config is tolerant so a broken config.yaml still reaches `doctor`;
    main() refuses every other command (issue #250). ``recover_state``
    is False when the config directory is not locked (issue #244): a
    damaged state.json is then left as it is.
    """
    root = config_dir or root or default_config_dir()
    return CliContext(
        config=Config(root, tolerate_errors=True),
        state=State(root, recover=recover_state),
        config_dir=config_dir,
    )


# Issue #244: commands that only read config.yaml/state.json run while
# another process holds the config directory lock. Everything else,
# including any command added later, takes the lock.
READ_ONLY_COMMANDS = ("list", "ls", "status", "path", "open", "sources",
                      "export", "doctor")
READ_ONLY_CONFIG_ACTIONS = ("show", "get", "path")

# Held from before Config/State are loaded until main() has saved the
# last state; released by main().
_config_lock: Optional[ConfigDirLock] = None


def _needs_config_lock(args) -> bool:
    """True when the parsed command may change config or state."""
    if args.gui:
        return True
    if args.command in READ_ONLY_COMMANDS:
        return False
    if args.command == "config":
        action = getattr(args, "config_action", None)
        if action:
            return action not in READ_ONLY_CONFIG_ACTIONS
        return not args.show
    if args.command == "failed":
        return _failed_action(args) != "list"
    if args.command == "send":
        return not (args.list or args.dry_run)
    if args.command == "cron":
        return args.action != "status"
    if args.command == "tracker":
        # `tracker status` only reads, like `config show`.
        return getattr(args, "tracker_action", None) != "status"
    if args.command == "search":
        # Only --add or the interactive prompt add a manga.
        return not args.json or args.add is not None
    return True


def _acquire_config_lock(config_dir: Path, required: bool = True) -> bool:
    """Lock ``config_dir`` for this process or exit 1 (issue #244).

    Nothing has been loaded or written yet when this refuses. With
    ``required=False`` a lock that cannot be taken returns False instead.
    """
    global _config_lock
    lock = ConfigDirLock(config_dir)
    try:
        lock.acquire()
    except ConfigDirBusy:
        if not required:
            return False
        sys.stderr.write(
            f"error: another MeManga process is using {config_dir} "
            "(a running check, the desktop app or another command).\n"
            "Wait for it to finish, then retry. Read-only commands such as "
            "`memanga list` and `memanga status` still work.\n"
        )
        sys.exit(EXIT_ERROR)
    except ConfigDirLockError as e:
        if not required:
            return False
        sys.stderr.write(
            f"error: cannot lock {config_dir}: {e.error.strerror or e.error}\n"
            "MeManga needs a config directory on a file system that "
            "supports file locks.\n"
        )
        sys.exit(EXIT_ERROR)
    _config_lock = lock
    return True


def _revalidate_default_root(root: Path, locked: bool) -> Path:
    """Return the default root to load, after the lock (issue #249).

    Another process may move the legacy ~/.config/memanga to the
    platform folder between default_config_dir() and taking the lock;
    this process would then lock a recreated, empty legacy folder and
    save where no normal start looks. Switch to the platform folder
    (locked when ``locked``) instead, or exit 1 if that is not possible.
    Nothing has been loaded yet.
    """
    if not default_root_moved(root):
        return root
    if locked:
        _release_config_lock()
    new_root = default_config_dir()
    if default_root_moved(new_root):
        sys.stderr.write(
            f"error: MeManga's config folder was just moved from {root}; "
            "nothing was changed. Retry the command.\n"
        )
        sys.exit(EXIT_ERROR)
    if locked:
        _acquire_config_lock(new_root)
    return new_root


def _release_config_lock():
    global _config_lock
    if _config_lock is not None:
        _config_lock.release()
        _config_lock = None


def use_context(ctx: CliContext) -> CliContext:
    """Make ``ctx`` the Config/State the command handlers operate on."""
    global _context, config, state
    _context = ctx
    config, state = ctx.config, ctx.state
    return ctx


# ============================================================================
# CLI Commands
# ============================================================================

# "plan" is the desktop app's plan-to-read status; it ranks after
# "reading" there too. The other statuses keep their `list --sort` order.
VALID_STATUSES = ["reading", "plan", "on-hold", "dropped", "completed"]

_STATUS_COLORS = {
    "reading": "green",
    "plan": "blue",
    "on-hold": "yellow",
    "dropped": "red",
    "completed": "cyan",
}

# Issue #250: version of the `--json` payloads emitted by list, status,
# failed and doctor. Bump on incompatible changes (renamed/removed keys
# or changed types); adding keys is backwards compatible.
JSON_SCHEMA_VERSION = 1


def _print_json(payload):
    """Write a JSON payload to stdout with nothing else around it."""
    print(json.dumps(payload, indent=2))


def _non_negative_int_arg(value):
    """argparse type for whole numbers >= 0."""
    try:
        num = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"expected a non-negative integer, got {value!r}"
        )
    if num < 0:
        raise argparse.ArgumentTypeError(
            f"expected a non-negative integer, got {value!r}"
        )
    return num


def _mangadex_group_id_arg(value):
    """argparse type for --mangadex-remove-group: a MangaDex group UUID."""
    import uuid
    try:
        return str(uuid.UUID(value))
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"invalid group ID {value!r}: expected the UUID from the "
            "group's MangaDex page URL"
        )


def _partial_threshold_arg(value):
    """argparse type for --partial-threshold: a percentage in [0, 100].

    Rejects non-numeric or out-of-range input at parse time so both
    `config` and `check` give a clear error instead of silently clamping
    on the command line (issue #86).
    """
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"invalid threshold {value!r}: expected a number"
        )
    if not (0.0 <= num <= 100.0):
        raise argparse.ArgumentTypeError(
            f"threshold must be between 0 and 100, got {num:g}"
        )
    return num


def _chapter_bound_arg(value):
    """argparse type for check --from/--to: a chapter number, 0 or more.

    float() alone also accepts "nan" and "inf", which would silently
    select nothing or everything.
    """
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"invalid chapter number {value!r}: expected a number"
        )
    if not math.isfinite(num) or num < 0:
        raise argparse.ArgumentTypeError(
            f"chapter number must be 0 or more, got {value!r}"
        )
    return num


# Local statuses `tracker import --status` filters on.
IMPORT_STATUSES = ["reading", "plan", "on-hold", "completed"]


def _import_statuses_arg(value):
    """argparse type for `tracker import --status`: comma-separated
    statuses."""
    statuses = [part.strip() for part in value.split(",")]
    if not statuses or any(s not in IMPORT_STATUSES for s in statuses):
        raise argparse.ArgumentTypeError(
            "expected one or more of " + ", ".join(IMPORT_STATUSES)
            + ", separated by commas")
    return statuses


def _get_status_display(manga: Dict[str, Any]) -> str:
    """Get formatted status display."""
    status = manga.get("status", "reading")
    return f"[{_STATUS_COLORS.get(status, 'white')}]{_esc(status)}[/]"


def _get_sources_display(manga: Dict[str, Any]) -> str:
    """Get display string for manga sources."""
    from urllib.parse import urlparse
    
    if not manga_has_source(manga):
        return "No source"
    if "sources" in manga:
        sources = []
        for s in manga["sources"]:
            if isinstance(s, dict):
                url = s.get("url", "")
                source = s.get("source") or urlparse(url).netloc.replace("www.", "") or "?"
                sources.append(source)
            elif isinstance(s, str):
                sources.append(urlparse(s).netloc.replace("www.", ""))
        if len(sources) == 1:
            return sources[0]
        elif len(sources) > 1:
            return f"{sources[0]} (+{len(sources)-1})"
        return "?"
    return manga.get("source", "unknown")


# Issue #346: `list --sort` keys. "list" is the config order (the default).
LIST_SORT_KEYS = ["list", "title", "status", "last-chapter", "downloaded"]
DEFAULT_LIST_SORT = LIST_SORT_KEYS[0]

DEFAULT_EXPORT_FILE = "memanga_export.json"


def _list_sort_value(entry: Dict[str, Any], key: str):
    """Sort value for one `list` entry, or None to always sort it last."""
    if key == "title":
        return entry["title"].casefold()
    if key == "status":
        status = entry["status"]
        # Hand-edited unknown statuses have no rank, so they go last too.
        return VALID_STATUSES.index(status) if status in VALID_STATUSES else None
    if key == "last-chapter":
        if entry["last_chapter"] is None:
            return None
        return chapter_value(entry["last_chapter"])
    if key == "downloaded":
        return entry["downloaded_count"]
    return entry["n"]


def _list_entries(statuses=None, sort: str = DEFAULT_LIST_SORT, reverse: bool = False) -> List[Dict[str, Any]]:
    """Entries for `list` and `list --json`, filtered and sorted.

    `n` is always the position in the full list, so `#N` keeps working
    with edit/remove after filtering or sorting. Sorting is stable
    with ties kept in list order, and entries without a value (unknown
    status, no numeric last chapter) go last in either direction.
    """
    entries = []
    scope = kindle_scope(config)
    for i, manga in enumerate(config.get("manga", []), 1):
        title = manga["title"]
        sources = [s for s in _get_sources_from_manga(manga) if s.get("url")]
        primary = sources[0] if sources else {}
        entries.append({
            "n": i,
            "title": title,
            "status": manga.get("status", "reading"),
            "source": primary.get("source") or None,
            "source_display": _get_sources_display(manga),
            "url": primary.get("url") or None,
            "sources": sources,
            "last_chapter": state.get_last_chapter(title),
            "downloaded_count": len(state.get_downloaded_chapters(title)),
            # Read progress (finished, read elsewhere, or from a tracker);
            # not the download count and not the reading cursor.
            "progress": state.library.get_progress(title),
            "mode": manga.get("mode") or "auto",
            "send_to_kindle": manga_sends_to_kindle(manga, scope),
            "backup_count": max(len(sources) - 1, 0),
        })
    if statuses:
        entries = [e for e in entries if e["status"] in statuses]
    if sort != "list" or reverse:
        valued = [(_list_sort_value(e, sort), e) for e in entries]
        ranked = sorted(
            (pair for pair in valued if pair[0] is not None),
            key=lambda pair: pair[0], reverse=reverse,
        )
        entries = [e for _, e in ranked] + [e for v, e in valued if v is None]
    return entries


def _list_payload(statuses=None, sort: str = DEFAULT_LIST_SORT, reverse: bool = False) -> Dict[str, Any]:
    """`list --json` payload: one entry per listed manga, in output order."""
    entries = _list_entries(statuses, sort, reverse)
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "count": len(entries),
        "manga": entries,
    }


def cmd_list(args):
    """List all tracked manga."""
    statuses = getattr(args, "status", None)
    sort = getattr(args, "sort", None) or DEFAULT_LIST_SORT
    reverse = getattr(args, "reverse", False)
    if getattr(args, "json", False):
        _print_json(_list_payload(statuses, sort, reverse))
        return

    if not config.get("manga", []):
        console.print("[dim]No manga tracked yet. Use [cyan]memanga add[/cyan] to add one.[/dim]")
        return

    entries = _list_entries(statuses, sort, reverse)
    if not entries:
        console.print(f"[dim]No manga with status {_esc(', '.join(statuses))}.[/dim]")
        return
    
    table = _table(
        title="Tracked Manga",
        box=box.ROUNDED,
        show_lines=True,
    )
    table.add_column("#", style="dim", width=3, justify="right")
    table.add_column("Title", style="cyan bold")
    table.add_column("Status", justify="center")
    table.add_column("Source", style="green")
    table.add_column("Last Ch.", style="yellow", justify="center")
    table.add_column("Downloaded", style="magenta", justify="center")
    # Issue #346: mode and the Kindle toggle share one stacked column so
    # the table still fits 80 columns. Source's "(+N)" is the backup count.
    table.add_column("Mode\nKindle", justify="center", no_wrap=True)

    for entry in entries:
        last_ch = entry["last_chapter"]
        if last_ch:
            last_text = str(last_ch)
        elif entry["progress"] is not None:
            last_text = f"read to {entry['progress']}"
        else:
            last_text = "—"

        table.add_row(
            str(entry["n"]),
            _esc(entry["title"]),
            _get_status_display(entry),
            _esc(entry["source_display"]),
            last_text,
            str(entry["downloaded_count"]),
            _esc(entry["mode"]) + "\n" + ("on" if entry["send_to_kindle"] else "off"),
        )
    
    console.print(table)


def _ask_fallback_days() -> int:
    """Prompt until the fallback delay is a whole number of days >= 0."""
    while True:
        days = IntPrompt.ask("Fallback delay (days)", default=DEFAULT_FALLBACK_DELAY_DAYS)
        if days >= 0:
            return days
        console.print("[prompt.invalid]Please enter 0 or more days")


def _ask_address(question: str) -> str:
    """A series address, asked again until it can work; "" for none."""
    while (address := (Prompt.ask(question) or "").strip()) and not _is_http_url(address):
        console.print("[prompt.invalid]Please enter a full address that starts with https://")
    return address


def cmd_add(args):
    """Add a manga to track."""
    from urllib.parse import urlparse
    
    backup_url = None
    fallback_days = DEFAULT_FALLBACK_DELAY_DAYS
    
    # Issue #238: flag-driven `add` never prompts; --force (alias --yes)
    # accepts an unsupported source or a similar title deliberately.
    force = getattr(args, 'force', False) or getattr(args, 'yes', False)
    can_prompt = bool(args.interactive)

    if args.interactive:
        if not _stdin_is_tty():
            return _non_interactive_error(
                "add --interactive needs a terminal; pass --title and --url instead"
            )
        # Interactive mode
        console.print("\n[bold green]Add New Manga[/bold green]\n")
        
        # Issue #347: hundreds of domains are unreadable here; point at
        # `sources` instead of dumping them all.
        console.print(
            f"[dim]{len(get_supported_sources())} supported sources; "
            f"run `memanga sources` to see them.[/dim]\n"
        )
        
        title = Prompt.ask("Manga title")
        if not title:
            return
        
        url = _ask_address("Primary source URL")
        if not url:
            return
        
        # Ask for backup source
        if Confirm.ask("Add a backup source?", default=False):
            backup_url = _ask_address("Backup source URL (e.g., MangaDex)")
            if backup_url:
                fallback_days = _ask_fallback_days()
    else:
        title = args.title
        url = (args.url or "").strip()
        backup_url = (getattr(args, 'backup', None) or "").strip()
        fallback_days = getattr(args, 'fallback_days', None)
        
        if not title or not url:
            return _error("[red]Error:[/red] --title and --url required (or use --interactive)")
        for flag, address in (("--url", url), ("--backup", backup_url)):
            if address and not _is_http_url(address):
                return _error(f"[red]Error:[/red] {flag} needs an http(s) URL, got {_esc(repr(address))}")
        if fallback_days is not None and not backup_url:
            return _error(
                "[red]Error:[/red] --fallback-days needs a backup source "
                "(add one with --backup URL)"
            )
        if fallback_days is None:
            fallback_days = DEFAULT_FALLBACK_DELAY_DAYS

    # Extract source from URL
    parsed = urlparse(url)
    source = parsed.netloc.lower()
    if source.startswith("www."):
        source = source[4:]

    # Check if source is supported (exact or subdomain match)
    supported = get_supported_sources()
    source_ok = any(source == s or source.endswith("." + s) for s in supported)
    if not source_ok:
        err_console.print(f"[yellow]Warning:[/yellow] '{_esc(source)}' might not be supported.")
        err_console.print("[dim]Run `memanga sources` to see supported sources.[/dim]")
        if not force:
            if not can_prompt:
                return _non_interactive_error(
                    f"'{source}' might not be supported; pass --force to add it anyway"
                )
            if not Confirm.ask("Add anyway?"):
                return
    
    # Build manga entry
    if backup_url:
        # New multi-source format
        manga_entry = {
            "title": title,
            "fallback_delay_days": fallback_days,
            "sources": [
                {"url": url},
                {"url": backup_url},
            ],
        }
    else:
        # Simple single-source format
        manga_entry = {
            "title": title,
            "source": source,
            "url": url,
        }

    # Issue #347: policy fields are written only when given, so a plain
    # `add` keeps the legacy defaults (reading / auto) and, for Kindle,
    # follows email.kindle_scope (#345).
    status = getattr(args, 'status', None)
    mode = getattr(args, 'mode', None)
    kindle = getattr(args, 'send_to_kindle', None)
    if status is not None:
        manga_entry["status"] = status
    if mode is not None:
        manga_entry["mode"] = mode
    if kindle is not None:
        manga_entry["send_to_kindle"] = kindle
    
    # Try to fetch cover URL from the manga page
    if source_ok:
        try:
            with asking(source):
                cover_url = get_scraper(source).get_cover_url(url)
        except SourceFailed:
            cover_url = None
        if cover_url:
            manga_entry["cover_url"] = cover_url

    manga_list = config.get("manga", [])

    # Check for exact duplicate
    for m in manga_list:
        if m["title"].lower() == title.lower():
            err_console.print(f"[yellow]'{_esc(title)}' already exists.[/yellow]")
            return EXIT_ERROR

    # Issue #246: titles that differ only in characters a file name drops
    # ("A:B" and "AB") would share one download folder and overwrite each
    # other's chapter files, so --force does not override this.
    owner = _download_folder_owner(title, manga_list)
    if owner is not None:
        return _error(
            f"[red]Error:[/red] '{_esc(title)}' would use the same download "
            f"folder as '{_esc(owner['title'])}'; pick another title"
        )

    # Check for similar titles (substring match)
    new_lower = title.lower()
    for m in manga_list:
        existing_lower = m["title"].lower()
        if (new_lower in existing_lower or existing_lower in new_lower) and new_lower != existing_lower:
            err_console.print(f"[yellow]Similar manga already tracked: [cyan]{_esc(m['title'])}[/cyan][/yellow]")
            if not force:
                if not can_prompt:
                    return _non_interactive_error(
                        f"similar manga already tracked: '{m['title']}'; pass --force to add anyway"
                    )
                if not Confirm.ask("Add anyway?", default=False):
                    return
            break
    
    manga_list.append(manga_entry)
    config.set("manga", manga_list)
    config.save()
    
    if backup_url:
        backup_source = urlparse(backup_url).netloc.replace("www.", "")
        console.print(f"\n[green]Added:[/green] {_esc(title)}")
        console.print(f"   [dim]Primary:[/dim] {_esc(source)}")
        console.print(f"   [dim]Backup:[/dim] {_esc(backup_source)} (after {fallback_days} days)")
    else:
        console.print(f"\n[green]Added:[/green] {_esc(title)} ({_esc(source)})")
    if (
        not getattr(args, "log_quiet", False)
        and _stdin_is_tty()
        and not is_plain_console(console)
    ):
        console.print(
            f"[dim]Next:[/dim] memanga check -t {_esc(_quoted_title(title))} --dry-run"
        )


def _is_ascii_number(text: str) -> bool:
    """True for a non-empty run of 0-9 only (str.isdigit also accepts '²')."""
    return text.isascii() and text.isdigit()


def _find_manga(target: str, manga_list: list):
    """Resolve a target to one tracked manga (issue #237).

    `#N` picks the Nth entry in `memanga list`. Anything else is a title:
    an exact case-insensitive match wins, then a unique substring match.
    A bare number is a title too, so a manga called "86" stays reachable,
    but only as an exact match: "1" must never substring-hit "Mob Psycho 100".

    Returns (manga, index, candidates); manga is None when nothing or more
    than one entry matched, and candidates lists the ambiguous matches.
    """
    target = target.strip()
    if target.startswith("#") and _is_ascii_number(target[1:]):
        idx = int(target[1:]) - 1
        if 0 <= idx < len(manga_list):
            return manga_list[idx], idx, []
        return None, None, []

    needle = target.lower()
    exact = [i for i, m in enumerate(manga_list) if m["title"].lower() == needle]
    if len(exact) == 1:
        return manga_list[exact[0]], exact[0], []
    if exact or _is_ascii_number(target):
        matches = exact
    else:
        matches = [
            i for i, m in enumerate(manga_list) if needle and needle in m["title"].lower()
        ]
    if len(matches) == 1:
        return manga_list[matches[0]], matches[0], []
    return None, None, [manga_list[i] for i in matches]


def _target_error(target: str, candidates: list) -> int:
    """Report a target that matched no manga, or several (issue #237)."""
    if not candidates:
        err_console.print(f"[red]Not found:[/red] {_esc(target)}")
        if _is_ascii_number(target.strip()):
            err_console.print(
                f"[dim]A bare number must match a title exactly; "
                f"use '#{target.strip()}' for the list index.[/dim]"
            )
        err_console.print("[dim]Use 'memanga list' to see tracked manga.[/dim]")
        return EXIT_ERROR
    err_console.print(
        f"[red]Ambiguous:[/red] {_esc(target)} matches {len(candidates)} manga:"
    )
    for m in candidates:
        err_console.print(f"  [cyan]{_esc(m['title'])}[/cyan]")
    err_console.print("[dim]Use the full title, or '#N' from 'memanga list'.[/dim]")
    return EXIT_ERROR


def _shares_download_dir(title: str, others) -> bool:
    """True if another tracked manga writes to the same download folder."""
    return _download_folder_owner(title, others) is not None


def _download_folder_owner(title: str, others):
    """The tracked manga in ``others`` that writes to the same download
    folder as ``title``, or None.

    Sanitizing can map different titles to one folder ("A:B" and "AB"),
    and case-insensitive filesystems merge "x" and "X" too.
    """
    from .downloader import _download_folder_key
    key = _download_folder_key(title)
    return next((m for m in others
                 if _download_folder_key(m.get("title", "")) == key), None)


def cmd_remove(args):
    """Remove a manga from tracking.

    Issue #349: download history and downloaded files are kept unless
    explicitly requested. ``--yes`` only answers the removal confirmation;
    it never implies --purge-history or --delete-files.
    """
    from .downloader import (UnsafeDownloadPathError, delete_manga_downloads,
                             find_manga_downloads)

    # getattr: programmatic callers may pass a Namespace without these flags.
    purge_history = (getattr(args, "purge_history", False)
                     or getattr(args, "purge", False))
    keep_files = getattr(args, "keep_files", False)
    delete_files = getattr(args, "delete_files", False)
    if keep_files and delete_files:
        return _error("[red]--keep-files and --delete-files are mutually exclusive.[/red]")

    manga_list = config.get("manga", [])

    if not manga_list:
        return _error("[yellow]No manga to remove.[/yellow]")

    found, found_idx, candidates = _find_manga(args.target, manga_list)

    if not found:
        return _target_error(args.target, candidates)

    if not args.yes and not _stdin_is_tty():
        return _non_interactive_error(
            f"refusing to remove '{found['title']}' without confirmation; pass --yes"
        )

    title = found["title"]
    others = manga_list[:found_idx] + manga_list[found_idx + 1:]

    # Resolve the file target before anything is written, so an unsafe
    # --delete-files request leaves config, state and files untouched.
    files_dir = None
    if delete_files:
        if _shares_download_dir(title, others):
            return _error(
                f"[red]Refusing to delete files:[/red] another tracked manga "
                f"uses the same download folder as {_esc(title)}."
            )
        try:
            files_dir = find_manga_downloads(config.download_dir, title)
        except (UnsafeDownloadPathError, OSError) as e:
            return _error(f"[red]Refusing to delete files:[/red] {_esc(e)}")

    if not args.yes:
        prompt = f"Remove [cyan]{_esc(title)}[/cyan]"
        if files_dir is not None:
            prompt += f" and delete [yellow]{_esc(files_dir)}[/yellow]"
        if not Confirm.ask(_question(prompt + "?")):
            return None
        # Interactive runs may opt in to extra cleanup; both default to
        # no and are asked before anything is written (issues #237/#349).
        if not purge_history:
            purge_history = Confirm.ask("Also remove download history?", default=False)
        if not keep_files and not delete_files and not _shares_download_dir(title, others):
            try:
                candidate = find_manga_downloads(config.download_dir, title)
            except (UnsafeDownloadPathError, OSError):
                candidate = None
            if candidate is not None and Confirm.ask(
                    _question(f"Also delete downloaded files in "
                              f"[yellow]{_esc(candidate)}[/yellow]?"),
                    default=False):
                delete_files, files_dir = True, candidate

    manga_list.pop(found_idx)
    config.set("manga", manga_list)
    config.save()

    if purge_history:
        manga_state = state.get("manga", {})
        if title in manga_state:
            del manga_state[title]
            state.set("manga", manga_state)
        # Issue #392: the Downloads History rows are history too.
        state.remove_download_history(title)

    console.print(f"[red]Removed:[/red] {_esc(title)}")
    if purge_history:
        console.print("[dim]Download history removed.[/dim]")

    if delete_files:
        try:
            deleted = delete_manga_downloads(config.download_dir, title)
        except (UnsafeDownloadPathError, OSError) as e:
            return _error(
                f"[red]Removed from tracking, but could not delete its files:[/red] {_esc(e)}"
            )
        if deleted is None:
            console.print("[dim]No downloaded files to delete.[/dim]")
        else:
            console.print(f"[dim]Deleted downloaded files: {_esc(deleted)}[/dim]")


def cmd_set_status(args):
    """Set manga status (reading, plan, on-hold, dropped, completed).

    Deprecated by issue #348: `edit TARGET --status STATUS` replaces it.
    Still works, hidden from help and completion; stdout and
    exit codes are unchanged so existing scripts keep working.
    """
    import shlex

    sys.stderr.write(
        "warning: 'memanga set' is deprecated; use: memanga edit "
        f"{shlex.quote(args.target)} --status {shlex.quote(args.status)}\n"
    )
    manga_list = config.get("manga", [])
    
    if not manga_list:
        return _error("[yellow]No manga tracked.[/yellow]")
    
    new_status = args.status.lower()

    if new_status not in VALID_STATUSES:
        err_console.print(f"[red]Invalid status:[/red] {_esc(new_status)}")
        err_console.print(f"[dim]Valid: {', '.join(VALID_STATUSES)}[/dim]")
        return EXIT_ERROR

    found, found_idx, candidates = _find_manga(args.target, manga_list)

    if not found:
        return _target_error(args.target, candidates)

    old_status = found.get("status", "reading")
    manga_list[found_idx]["status"] = new_status
    config.set("manga", manga_list)
    config.save()
    
    old_color = _STATUS_COLORS.get(old_status, "white")
    new_color = _STATUS_COLORS.get(new_status, "white")
    
    console.print(
        f"[cyan]{_esc(found['title'])}[/cyan]: "
        f"[{old_color}]{_esc(old_status)}[/] → [{new_color}]{_esc(new_status)}[/]"
    )


_PLAIN_CHAPTER = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def _chapter_lookup(tokens, known):
    """Resolve CHAPTER arguments to the labels stored for a manga (#356).

    The GUI matches read chapters by their exact label, so each argument
    must name a stored label: an exact match wins, then a plain number
    ("5", "05", "5.0") matches the one plain-number label of equal value.
    Labels such as "Chapter 5" or "5 Part 1" only match exactly.

    Returns (resolved, unknown, ambiguous): resolved labels in argument
    order without duplicates, arguments matching nothing, and arguments
    matching several labels (mapped to those labels).
    """
    known = list(dict.fromkeys(str(k) for k in known))
    plain = [k for k in known if _PLAIN_CHAPTER.fullmatch(k)]
    resolved, unknown, ambiguous = [], [], {}
    for token in tokens:
        token = token.strip()
        if token in known:
            matches = [token]
        elif _PLAIN_CHAPTER.fullmatch(token):
            matches = [k for k in plain if float(k) == float(token)]
        else:
            matches = []
        if not matches:
            unknown.append(token)
        elif len(matches) > 1:
            ambiguous[token] = matches
        elif matches[0] not in resolved:
            resolved.append(matches[0])
    return resolved, unknown, ambiguous


def _chapter_list_text(chapters) -> str:
    return ", ".join(_esc(ch) for ch in chapters)


def cmd_read(args):
    """Mark chapters of a tracked manga read or unread (issue #356).

    Writes the same per-chapter read set the desktop reader and the
    Library/Detail pages use. Marking read also clears the chapter's
    saved in-chapter position, as finishing it in the reader does;
    unread only drops it from the read set and from the chapters read
    elsewhere. Files, download history and the "continue reading"
    chapter are never changed.

    Every CHAPTER is checked before anything is written, so one bad
    argument leaves the state untouched.
    """
    mark_read = args.mark_read
    manga_list = config.get("manga", [])

    if not manga_list:
        return _error("[yellow]No manga tracked.[/yellow]")

    found, _, candidates = _find_manga(args.target, manga_list)

    if not found:
        return _target_error(args.target, candidates)

    title = found["title"]
    read_set = state.get_read_chapters(title)
    if not mark_read:
        read_set += state.get_external_chapters(title)
    downloaded = state.get_downloaded_chapters(title)

    if args.all:
        if mark_read:
            chapters = sorted(dict.fromkeys(str(ch) for ch in downloaded),
                              key=chapter_sort_key)
            if not chapters:
                console.print(f"[dim]No downloaded chapters of {_esc(title)} to mark read.[/dim]")
                return None
        else:
            chapters = sorted(dict.fromkeys(read_set), key=chapter_sort_key)
            if not chapters:
                console.print(f"[dim]No chapters of {_esc(title)} are marked read.[/dim]")
                return None
    else:
        # The chapters the desktop app lists for this manga (its Detail
        # page), plus, for unread, anything already in the read set.
        known = [entry.get("number", "") for entry in state.get_available_chapters(title)]
        known += downloaded + state.get_external_chapters(title)
        if not mark_read:
            known += read_set
        known = [str(k) for k in known if str(k)]
        chapters, unknown, ambiguous = _chapter_lookup(args.chapters, known)
        if unknown or ambiguous:
            for token in unknown:
                err_console.print(
                    f"[red]Unknown chapter:[/red] {_esc(token)} is not in the "
                    f"chapter list of {_esc(title)}"
                )
            for token, matches in ambiguous.items():
                err_console.print(
                    f"[red]Ambiguous chapter:[/red] {_esc(token)} matches "
                    f"{_chapter_list_text(matches)}; give the exact label"
                )
            err_console.print("[dim]Nothing was changed.[/dim]")
            return EXIT_ERROR

    tracked = False
    marked = []
    if mark_read:
        changed = [ch for ch in chapters if ch not in read_set]
        # Only chapters becoming read: an already-read chapter may have
        # been reopened, and its new saved page must survive.
        for ch in changed:
            state.mark_chapter_read(title, ch)
            # A finished chapter reopens at its start, as in the reader.
            state.clear_reader_position(title, ch)
        # The trackers these chapters may move are marked
        # here, so the read set and the marks reach disk in one save,
        # before any request.
        tracked = bool(changed) and bool(manga_bindings(found))
        if tracked:
            from . import cli_trackers
            marked = cli_trackers.mark_after_read(title, changed)
    else:
        changed = [ch for ch in chapters if ch in read_set]
        for ch in changed:
            state.unmark_chapter_read(title, ch)
    state.flush()

    verb = "read" if mark_read else "unread"
    unchanged = [ch for ch in chapters if ch not in changed]
    if changed:
        noun = "chapter" if len(changed) == 1 else "chapters"
        console.print(
            f"[green]Marked {len(changed)} {noun} of {_esc(title)} {verb}:[/green] "
            f"{_chapter_list_text(changed)}"
        )
    if unchanged:
        console.print(f"[dim]Already {verb}: {_chapter_list_text(unchanged)}[/dim]")
    if tracked:
        from . import cli_trackers
        cli_trackers.send_after_read(title, marked)


# Issue #357: how long `open` waits for the opener to report an error.
# An opener still running after that has launched the file manager.
_OPENER_WAIT_SECONDS = 5


def _has_downloaded_files(folder: Path) -> bool:
    """True if ``folder`` holds a file at any depth (issue #357).

    Image formats save each chapter as a sub-folder of pages, so files
    are searched recursively. Hidden files such as .DS_Store don't
    count. Read-only: symlinked sub-folders are not followed.
    """
    for _, _, files in os.walk(folder):
        if any(not name.startswith(".") for name in files):
            return True
    return False


def _manga_download_folder(target):
    """Resolve TARGET to its download folder for `path` and `open` (#357).

    The folder is ``<download dir>/<sanitized title>``, where downloads
    are written. Returns (folder, None) when it exists, else (None, exit
    code) after reporting the problem on stderr. Nothing is created.
    """
    from .downloader import _sanitize_filename

    manga_list = config.get("manga", [])
    if not manga_list:
        return None, _error("[yellow]No manga tracked.[/yellow]")

    found, _, candidates = _find_manga(target, manga_list)
    if not found:
        return None, _target_error(target, candidates)

    title = found["title"]
    # absolute(), not resolve(): keep a symlinked folder at the path the
    # user configured. The leading separator also keeps a title such as
    # "-x" from being read as an option by the opener.
    folder = (Path(config.download_dir) / _sanitize_filename(title)).absolute()
    if folder.is_dir():
        if _has_downloaded_files(folder):
            return folder, None
    elif os.path.lexists(folder):
        err_console.print(
            f"[red]Not a folder:[/red] {_esc(folder)} (downloads of {_esc(title)})",
            soft_wrap=True,
        )
        return None, EXIT_ERROR
    if sys.platform == "win32":
        quoted = subprocess.list2cmdline([title])
    else:
        import shlex
        quoted = shlex.quote(title)
    err_console.print(f"[yellow]No downloads for {_esc(title)} yet.[/yellow]")
    err_console.print(f"[dim]Expected folder: {_esc(folder)}[/dim]", soft_wrap=True)
    err_console.print(
        f"[dim]Download chapters with: memanga check {_esc(quoted)} --download[/dim]",
        soft_wrap=True,
    )
    return None, EXIT_ERROR


def _open_folder(folder: Path) -> Optional[str]:
    """Open ``folder`` in the OS file manager; return an error or None.

    Same platform split as the GUI's folder buttons, but the folder must
    already exist and failures are reported instead of swallowed.
    """
    if sys.platform == "win32":
        try:
            os.startfile(str(folder))  # type: ignore[attr-defined]
        except OSError as e:
            return str(e)
        return None

    if sys.platform == "darwin":
        opener = "open"
    else:
        opener = shutil.which("xdg-open")
        if not opener:
            return "xdg-open was not found (is a desktop environment installed?)"
    try:
        # An argv list, never a shell. stdout stays clean for the caller;
        # the opener's own stderr explains failures such as no display.
        proc = subprocess.Popen(
            [opener, str(folder)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as e:
        return f"could not run {os.path.basename(opener)}: {e}"
    try:
        code = proc.wait(timeout=_OPENER_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        # Still running: it launched the file manager in the foreground.
        # Leave it open.
        return None
    if code != 0:
        return f"{os.path.basename(opener)} exited with status {code}"
    return None


def cmd_path(args):
    """Print the download folder of a tracked manga (issue #357).

    stdout carries only the absolute path, for scripts; a manga with no
    downloaded files yet is an error, reported on stderr.
    """
    folder, code = _manga_download_folder(args.target)
    if folder is None:
        return code
    sys.stdout.write(f"{folder}\n")
    return None


def cmd_open(args):
    """Open the download folder of a tracked manga (issue #357)."""
    folder, code = _manga_download_folder(args.target)
    if folder is None:
        return code
    problem = _open_folder(folder)
    if problem:
        err_console.print(f"[red]Could not open the folder:[/red] {_esc(problem)}")
        err_console.print(f"[dim]Folder: {_esc(folder)}[/dim]", soft_wrap=True)
        return EXIT_ERROR
    console.print(f"[green]Opened:[/green] {_esc(folder)}", soft_wrap=True)
    return None


_HOST_LABEL = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$")


def _is_http_url(value: str) -> bool:
    """True for an http(s) URL with a valid hostname (and port, if any).

    Malformed input such as ``http://[`` makes urlparse raise ValueError;
    that is reported as "not a URL" rather than a traceback.
    """
    import ipaddress
    from urllib.parse import urlparse
    try:
        parsed = urlparse(value)
        host = parsed.hostname
        parsed.port  # raises ValueError for a non-numeric/out-of-range port
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not host:
        return False
    if parsed.netloc.rpartition("@")[2].startswith("["):
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            return False
        return True
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return False
    labels = ascii_host[:-1].split(".") if ascii_host.endswith(".") else ascii_host.split(".")
    return len(ascii_host) <= 253 and all(_HOST_LABEL.match(label) for label in labels)


def _source_from_url(url: str) -> str:
    """Scraper source key for a validated URL: its canonical hostname.

    Unlike netloc this drops userinfo and port (so credentials never end up
    in the stored source), strips a trailing dot and a leading ``www.``, and
    IDNA-encodes the host so get_scraper() can match it.
    """
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def _save_edited(manga_list, index, edited):
    """Save the library with the ``edited`` entry; for a new title, then move
    the series' state and files. When the state cannot be moved, the library
    gets its old entry back before the error goes on."""
    old_title, title = manga_list[index]["title"], edited["title"]
    config.set("manga", [*manga_list[:index], edited, *manga_list[index + 1:]])
    config.save()
    if title == old_title:
        return
    moved = False
    try:
        state.rename_manga(old_title, title)
        moved = True
    finally:
        if not moved:
            config.set("manga", manga_list)
            config.save()
    _rename_files(old_title, title)


def _rename_files(old_title, title):
    """Move the downloaded files to the new title and say what stayed."""
    from .downloader import _sanitize_filename, rename_manga_downloads
    left, wanted = (config.download_dir / _sanitize_filename(name) for name in (old_title, title))
    try:
        stayed = rename_manga_downloads(config.download_dir, old_title, title)
        if stayed:
            names = sorted(entry.name for entry in stayed)
            _diagnostic(
                logging.WARNING,
                f"[yellow]Not moved, because the new name is taken in {_esc(wanted)}:[/yellow]\n"
                + "".join(f"  {_esc(name)}\n" for name in names)
                + f"[dim]They are still in {_esc(left)}. The reader opens the ones in the new folder.[/dim]",
                "Not moved from %s, because the new name is taken in %s: %s", left, wanted, ", ".join(names))
    except OSError as e:
        _diagnostic(
            logging.WARNING,
            f"[yellow]Could not move all downloaded files to the new name: {_esc(e)}[/yellow]\n"
            f"[dim]Files not moved are still in {_esc(left)}; the reader looks in {_esc(wanted)}.\n"
            "To try again, rename the series back and then to the new name.[/dim]",
            "Could not move all downloaded files from %s to %s: %s. "
            "To try again, rename the series back and then to the new name.", left, wanted, e)


def cmd_update(args):
    """Edit a tracked manga's sources, title and per-manga settings (issue #350)."""
    import copy

    manga_list = config.get("manga", [])

    if not manga_list:
        return _error("[yellow]No manga tracked.[/yellow]")

    found, found_idx, candidates = _find_manga(args.target, manga_list)

    if not found:
        return _target_error(args.target, candidates)

    old_title = found["title"]
    url = args.url
    backup = args.backup
    no_backup = getattr(args, "no_backup", False)
    title = args.title
    fallback_days = getattr(args, "fallback_days", None)
    status = getattr(args, "status", None)
    mode = getattr(args, "mode", None)
    kindle = getattr(args, "send_to_kindle", None)

    requested = (url, backup, title, fallback_days, status, mode, kindle)
    if all(value is None for value in requested) and not no_backup:
        return _error(
            "[yellow]No changes specified. Use --url, --backup, --no-backup, "
            "--fallback-days, --title, --status, --mode or --kindle/--no-kindle.[/yellow]"
        )

    # Issue #350: validate every requested value before touching config, so
    # a bad combination never leaves a half-applied edit behind.
    if url is not None:
        url = url.strip()
        if not _is_http_url(url):
            return _error(f"[red]Error:[/red] --url needs an http(s) URL, got {_esc(repr(url))}")
    if backup is not None:
        backup = backup.strip()
        if not backup:
            return _error("[red]Error:[/red] --backup needs a URL; use --no-backup to remove the backup")
        if not _is_http_url(backup):
            return _error(f"[red]Error:[/red] --backup needs an http(s) URL, got {_esc(repr(backup))}")
    if title is not None:
        title = title.strip()
        if not title:
            return _error("[red]Error:[/red] --title cannot be empty")
        others = [m for i, m in enumerate(manga_list) if i != found_idx]
        for m in others:
            if m["title"].lower() == title.lower():
                return _error(f"[red]Error:[/red] '{_esc(m['title'])}' already exists; pick another title")
        # Same folder as another manga: see cmd_add (issue #246).
        owner = _download_folder_owner(title, others)
        if owner is not None:
            return _error(
                f"[red]Error:[/red] '{_esc(title)}' would use the same download "
                f"folder as '{_esc(owner['title'])}'; pick another title"
            )
        # Issue #392: history saved under that title (an earlier manga's)
        # can't be told apart from this manga's once they share it.
        if title != old_title and state.has_manga_history(title):
            return _error(
                f"[red]Error:[/red] '{_esc(title)}' still has history from an "
                f"earlier manga; pick another title"
            )

    # Legacy entries keep `source`/`url`; multi-source entries keep a
    # `sources` list whose items are dicts or bare URL strings.
    sources = found.get("sources") if "sources" in found else None
    entry_urls = [s.get("url", "") if isinstance(s, dict) else (s or "") for s in sources or []]
    current_url = entry_urls[0] if sources is not None and entry_urls else found.get("url", "")
    backup_count = max(len(entry_urls) - 1, 0)
    current_backup = entry_urls[1] if backup_count else ""

    if no_backup and fallback_days is not None:
        return _error(
            "[red]Error:[/red] --fallback-days cannot be combined with --no-backup "
            "(removing the backup also removes its fallback delay)"
        )
    if fallback_days is not None and backup is None and not backup_count:
        return _error(
            f"[red]Error:[/red] '{_esc(old_title)}' has no backup source; "
            "--fallback-days needs one (add it with --backup URL)"
        )
    if backup is not None and url is None and not current_url:
        return _error(
            f"[red]Error:[/red] '{_esc(old_title)}' has no primary source; "
            "set one with --url before adding a backup"
        )

    edited = copy.deepcopy(found)
    changes = []

    # Update URL
    if url is not None and url != current_url:
        new_source = _source_from_url(url)
        if "sources" in edited and edited["sources"]:
            edited["sources"][0] = {"url": url, "source": new_source}
        elif "sources" in edited:
            edited["sources"] = [{"url": url, "source": new_source}]
        else:
            edited["source"] = new_source
            edited["url"] = url
        changes.append(f"URL → {new_source}")

    # Update backup (replaces the first backup; further backups are kept)
    if backup is not None and backup != current_backup:
        backup_source = _source_from_url(backup)
        if "sources" in edited:
            if len(edited["sources"]) > 1:
                edited["sources"][1] = {"url": backup, "source": backup_source}
            else:
                edited["sources"].append({"url": backup, "source": backup_source})
        else:
            # Convert to multi-source format
            primary_url = edited.pop("url", "")
            primary_source = edited.pop("source", "")
            edited["sources"] = [
                {"url": primary_url, "source": primary_source},
                {"url": backup, "source": backup_source},
            ]
            edited.setdefault("fallback_delay_days", 2)
        changes.append(f"Backup → {backup_source}")

    # Remove every backup, and the fallback delay that only applies to
    # them (same as clearing the backup in the desktop app).
    if no_backup and backup_count:
        edited["sources"] = edited["sources"][:1]
        edited.pop("fallback_delay_days", None)
        changes.append("Backup removed" if backup_count == 1 else f"Backups removed ({backup_count})")
    elif no_backup and "fallback_delay_days" in edited:
        # Primary-only (legacy/imported) entry with a leftover delay: there
        # is no backup to remove, but the stale delay goes too.
        edited.pop("fallback_delay_days")
        changes.append("Stale fallback delay removed")

    if fallback_days is not None and fallback_days != edited.get(
            "fallback_delay_days", DEFAULT_FALLBACK_DELAY_DAYS):
        edited["fallback_delay_days"] = fallback_days
        changes.append(f"Fallback delay → {fallback_days} day{'' if fallback_days == 1 else 's'}")

    if status is not None and status != found.get("status", "reading"):
        edited["status"] = status
        changes.append(f"Status → {status}")
    if mode is not None and mode != (found.get("mode") or "auto"):
        edited["mode"] = mode
        changes.append(f"Mode → {mode}")
    # Issue #345: an explicit choice is stored even when it matches what
    # the scope gives now, so it still holds after the scope changes.
    if kindle is not None and found.get("send_to_kindle") is not kindle:
        edited["send_to_kindle"] = kindle
        changes.append(f"Kindle → {'on' if kindle else 'off'}")

    # Rename title
    if title is not None and title != old_title:
        edited["title"] = title
        changes.append(f"Title → {title}")

    if not changes:
        console.print(f"[dim]No changes: [cyan]{_esc(old_title)}[/cyan] already has those settings.[/dim]")
        return

    _save_edited(manga_list, found_idx, edited)

    console.print(f"[green]Updated [cyan]{_esc(old_title)}[/cyan]:[/green]")
    for c in changes:
        console.print(f"  {_esc(c)}")


def _chapter_label(ch) -> str:
    """`Chapter N` or `Chapter N: title`, escaped for Rich markup
    (chapter titles are scraped data)."""
    label = f"Chapter {ch.number}"
    if ch.title:
        label += f": {ch.title}"
    return _esc(label)


class _ConsoleChapterReporter(ChapterReporter):
    """Prints chapter-pipeline progress the way `check` always has:
    progress and saves on stdout; warnings and failures are log records
    on stderr (see :func:`_diagnostic`)."""

    def downloading(self, chapter):
        source_info = ""
        if isinstance(chapter, ChapterWithSource) and chapter.is_backup:
            source_info = f" [yellow](from backup: {_esc(chapter.source)})[/yellow]"
        console.print(f"     [dim]Downloading {_chapter_label(chapter)}...{source_info}[/dim]")

    def trying_backup(self, error, backup_chapter):
        _diagnostic(
            logging.WARNING,
            f"     [yellow]Primary failed ({_esc(error)}), trying backup ({_esc(backup_chapter.source)})...[/yellow]",
            "Chapter %s: primary failed (%s), trying backup (%s)",
            backup_chapter.number, error, backup_chapter.source,
        )

    def backup_failed(self, error):
        _diagnostic(logging.ERROR,
                    f"     [red]Backup also failed: {_esc(error)}[/red]",
                    "Backup also failed: %s", error)

    def saved(self, outcome):
        path = outcome.path
        name = f"{path.parent.name}/{path.name}/" if os.path.isdir(path) else path.name
        label = _esc(name)
        src = " from backup" if outcome.from_backup else ""
        if outcome.status is ChapterStatus.PARTIAL:
            miss = outcome.missing_pages
            _diagnostic(
                logging.WARNING,
                f"     [yellow]Saved partial{src}: {label} — "
                f"{len(miss)}/{outcome.total_pages} page(s) missing (pages {_esc(miss)})[/yellow]",
                "Saved partial%s: %s — %d/%d page(s) missing (pages %s)",
                src, name, len(miss), outcome.total_pages, miss,
            )
        else:
            console.print(f"     [green]Saved{src}: {label}[/green]")

    def email_skipped_format(self, path, reason):
        console.print(f"     [dim]Not sent to Kindle: {_esc(reason)}[/dim]")

    def email_sending(self, path):
        console.print("     [dim]Sending to Kindle...[/dim]")

    def email_part_sent(self, path, part, total):
        # Issue #364: the mail server took this part; it may still be on
        # its way to the Kindle.
        console.print(f"     [dim]Part {part}/{total} accepted by the mail server[/dim]")

    def email_sent(self, path):
        console.print("     [green]Sent to Kindle.[/green]")

    def deleted_after_send(self, path):
        console.print("     [dim]Deleted local copy[/dim]")

    def delete_failed(self, path, error):
        _diagnostic(
            logging.WARNING,
            f"     [yellow]Could not delete local copy: {_esc(error)}[/yellow]",
            "Could not delete local copy %s: %s", path, error,
        )

    def email_failed(self, error):
        _diagnostic(logging.ERROR,
                    f"     [red]Email failed: {_esc(error)}[/red]",
                    "Email failed: %s", error)

    def failed(self, outcome):
        _diagnostic(logging.ERROR,
                    f"     [red]Failed: {_esc(outcome.message)}[/red]",
                    "Chapter %s: Failed: %s", outcome.chapter, outcome.message)


def _chapter_pipeline(output_format=None, max_retries=DEFAULT_PAGE_RETRIES,
                      allow_partial=None, partial_threshold=None) -> ChapterPipeline:
    """The chapter pipeline shared by `check` and `failed retry` (#352,
    #222), configured from config and printing to the console.

    Partial-chapter tolerance (issue #86) comes from config unless the
    caller overrides it for a single run.
    """
    assert config is not None
    if allow_partial is None:
        allow_partial = config.partial_enabled
    if partial_threshold is None:
        partial_threshold = config.partial_threshold
    options = PipelineOptions(
        download_dir=config.download_dir,
        output_format=output_format or config.output_format,
        max_retries=max_retries,
        post_processing=config.get("delivery.post_processing"),
        allow_partial=allow_partial,
        partial_threshold=partial_threshold,
        delivery_mode=config.delivery_mode,
        # The password is looked up only when a chapter is sent.
        email=EmailSettings.from_config(config, resolve_password=False),
        delete_after_send=config.delivery.delete_after_send,
    )
    # Bind the collaborators imported here rather than the pipeline's
    # defaults, so this module stays the one place to replace them.
    return ChapterPipeline(
        options=options,
        state=state,
        reporter=_ConsoleChapterReporter(),
        download=download_chapter,
        find_backup=_find_chapter_on_backup,
        send=send_to_kindle,
        app_password=app_password_reader(config),
    )


class StateCheckpointError(Exception):
    """state.json could not be written after a chapter (issue #230)."""


def _checkpoint_state():
    """Write state now; raise StateCheckpointError on failure.

    save(), not flush(): some mutators save() without marking state
    dirty, so after one of them failed flush() would see nothing to
    write. The write is atomic; a failure leaves the previous file.
    """
    try:
        state.save()
    except Exception as e:
        raise StateCheckpointError(str(e)) from e


def _process_chapter(pipeline: ChapterPipeline, manga, chapter):
    """Run one chapter through ``pipeline`` and persist the result before
    the caller moves on (issue #230).

    The pipeline only marks state dirty (the GUI batches its writes), so
    without this a CLI process killed later in a long run lost chapters
    it had already saved and sent, and the next run sent them again.
    The checkpoint also runs when the chapter raised, so whatever was
    recorded before the error is kept. If it fails, StateCheckpointError
    propagates past the per-manga error handling and ends the command:
    continuing would download and deliver chapters that cannot be
    recorded.
    """
    try:
        outcome = pipeline.process(manga, chapter)
    except Exception:
        _checkpoint_state()
        raise
    _checkpoint_state()
    return outcome


def _check_summary_line(dry_run, checked, new, downloaded, failed,
                        errored, unconfirmed, undelivered=0, manual=0,
                        deferred=0, waiting=0) -> str:
    """The single plain-text summary of a `check` run (issue #226).

    When something is left to do it ends with ``; next: <action>``
    (issue #372), so a cron run that hides warnings still says what to
    run. Unconfirmed chapters and failed chapters never occur in the same
    run: the first only happens when nothing is downloaded. ``manual``
    counts new chapters of manual-mode manga that were only listed
    (#341); they are not part of ``new``. ``deferred`` counts chapters
    left for a later run because their source asked us to wait; they are
    neither downloaded nor failed, and appear only when there are some.
    ``waiting`` counts chapters only a backup has, before its delay ends.
    """
    if dry_run:
        line = f"Dry run: {new} chapter(s) available for download"
    elif new == 0:
        line = ("Summary: no chapters to download" if manual
                else "Summary: no new chapters found")
    else:
        line = (f"Summary: {downloaded}/{new} chapters downloaded, "
                f"{failed} failed")
        if deferred:
            line += f", {deferred} deferred (source asked to wait)"
        if undelivered:
            line += f", {undelivered} not sent to Kindle"
    line += f"; checked {checked} manga, {errored} could not be checked"
    if manual:
        line += f", {manual} chapter(s) of manual-mode manga not downloaded"
    if waiting:
        line += f", {waiting} chapter(s) on a backup source are not used yet"
    if unconfirmed:
        line += (f", {unconfirmed} chapter(s) need confirmation"
                 "; next: rerun with --download")
    elif failed:
        line += "; next: run 'memanga failed' for details"
    elif undelivered:
        line += "; next: run 'memanga send --pending'"
    elif deferred:
        line += "; next: run the same command again later"
    return line


def _waiting_lines(waiting, main_source: str) -> List[str]:
    """Which chapters only a backup has, and from when `check` takes them."""
    def found(chapters):
        return f"{len(chapters)} new chapter(s) only on {', '.join(sorted({source for source, _ in chapters}))}; "

    lines = []
    if started := [one for one in waiting["chapters"] if one[1]]:
        first, last = min(ready for _, ready in started), max(ready for _, ready in started)
        when = f"from {first:%Y-%m-%d %H:%M}" if first > datetime.now() else "at the next check"
        if last - first > timedelta(minutes=1):
            when += f", the last from {last:%Y-%m-%d %H:%M},"
        lines.append(f"{found(started)}used {when} unless {main_source} gets them first")
    if unstarted := [one for one in waiting["chapters"] if not one[1]]:
        lines.append(f"{found(unstarted)}a check without --dry-run starts their wait of {waiting['days']} day(s)")
    return lines


def _warn_deferred(count: int, hosts) -> None:
    """Chapters left for a later run because a source asked us to wait."""
    if count:
        names = ", ".join(sorted(hosts)) or "a source"
        _diagnostic(
            logging.WARNING,
            f"[yellow]{count} chapter(s) deferred: {_esc(names)} asked to "
            "wait. Run the same command again later.[/yellow]",
            "%d chapter(s) deferred: %s asked to wait. Run the same command "
            "again later.", count, names,
        )


def _warn_undelivered(count: int) -> None:
    """Saved chapters whose Kindle delivery failed in this run (#360)."""
    if count:
        _diagnostic(
            logging.WARNING,
            f"[yellow]{count} chapter(s) saved but not sent to Kindle — "
            "run 'memanga send --pending' to send them again.[/yellow]",
            "%d chapter(s) saved but not sent to Kindle — run "
            "'memanga send --pending' to send them again.", count,
        )


def _warn_kindle_format(reason: str, hint: str) -> None:
    """Kindle delivery is on but the output format can't be sent (#362):
    chapters are saved and kept, never emailed."""
    message = (f"{reason} Chapters are saved but not sent to Kindle; "
               f"{hint}.")
    _diagnostic(logging.WARNING, f"[yellow]{_esc(message)}[/yellow]",
                "%s", message)


def _warn_config_kindle_format(cfg=None) -> None:
    """Warn when the saved delivery mode and output format conflict
    (#362). The values are kept: the format is still valid locally."""
    cfg = config if cfg is None else cfg
    if cfg.delivery_mode != "email":
        return
    reason = kindle_format_error(cfg.output_format)
    if reason:
        _warn_kindle_format(
            reason, "set delivery.output_format to pdf or epub to send them")


def _quoted_title(title: str) -> str:
    """``title`` quoted for a command line on this platform."""
    if sys.platform == "win32":
        return subprocess.list2cmdline([title])
    import shlex
    return shlex.quote(title)


def cmd_check(args):
    """Check for new chapters and download them.

    Modes (#351):
      - ``--dry-run``: check only. Lists what a download run would fetch;
        never downloads, delivers or changes state. Wins over every
        download flag.
      - ``--download`` (aliases ``--auto``/``--yes``): download without
        prompting.
      - otherwise: ask per chapter on a terminal. Without a terminal, or
        with ``--quiet``, nothing is downloaded and the run exits 1.

    Without a TARGET, manual-mode manga (#341) are checked and their new
    chapters listed, but never downloaded unless the user is asked per
    chapter, like the desktop app's background check. Naming the manga
    downloads it as usual.
    """
    manga_list = config.get("manga", [])
    
    if not manga_list and not args.title:
        console.print("[yellow]No manga tracked. Add one with 'memanga add'.[/yellow]")
        return
    
    # Filter to specific manga if provided
    if args.title:
        found, _, candidates = _find_manga(args.title, manga_list)
        if not found:
            return _target_error(args.title, candidates)
        if not manga_has_source(found):
            return _error(
                f"[yellow]'{_esc(found['title'])}' has no source to check.[/yellow]\n"
                f"[dim]Set one with: memanga edit "
                f"{_esc(_quoted_title(found['title']))} --url URL[/dim]"
            )
        manga_list = [found]
    
    from_chapter = getattr(args, 'from_chapter', None)
    if getattr(args, 'all', False):
        from_chapter = 0
    # Inclusive upper bound; without --from/--all it caps a normal check.
    to_chapter = getattr(args, 'to_chapter', None)
    dry_run = getattr(args, 'dry_run', False)
    # `--auto`/`--yes` are aliases of `--download`; programmatic callers
    # may still pass the old attribute names.
    download = (
        getattr(args, 'download', False)
        or getattr(args, 'auto', False)
        or getattr(args, 'yes', False)
    )
    # --quiet never prompts; it is not permission to download.
    can_prompt = _stdin_is_tty() and not getattr(args, 'quiet', False)

    console.print(f"[dim]=== {datetime.now().strftime('%Y-%m-%d %H:%M')} ===[/dim]")

    if dry_run:
        console.print(_panel("[bold]Dry Run — Check Only (nothing is downloaded or recorded)[/bold]", border_style="yellow"))
    elif to_chapter is not None and from_chapter is not None:
        console.print(_panel(f"[bold]Downloading Chapters {from_chapter:g} to {to_chapter:g}[/bold]", border_style="green"))
    elif to_chapter is not None:
        console.print(_panel(f"[bold]Checking for New Chapters up to {to_chapter:g}[/bold]", border_style="blue"))
    elif from_chapter is not None and from_chapter == 0:
        console.print(_panel("[bold]Downloading All Chapters[/bold]", border_style="green"))
    elif from_chapter is not None:
        console.print(_panel(f"[bold]Downloading from Chapter {from_chapter}[/bold]", border_style="green"))
    else:
        console.print(_panel("[bold]Checking for New Chapters[/bold]", border_style="blue"))
    console.print()
    
    total_new = 0
    total_downloaded = 0
    total_failed = 0
    # Chapters left for a later run because their source asked us to wait,
    # and the hosts that asked.
    total_deferred = 0
    total_waiting = 0
    deferred_hosts = set()
    # Manga checked, and those whose check itself errored (#239).
    total_checked = 0
    total_errored = 0
    # Chapters left undownloaded because no one could confirm them (#258).
    total_unconfirmed = 0
    # Saved chapters whose Kindle delivery failed (#360).
    total_undelivered = 0
    # New chapters of manual-mode manga, listed but not downloaded (#341).
    total_manual = 0

    # Partial-chapter tolerance (issue #86). Config is the source of truth;
    # `check` flags can override it for a single run.
    allow_partial = None
    if getattr(args, 'allow_partial', False):
        allow_partial = True
    if getattr(args, 'no_partial', False):
        allow_partial = False
    pipeline = _chapter_pipeline(
        output_format=getattr(args, 'format', None),
        max_retries=getattr(args, 'retries', DEFAULT_PAGE_RETRIES),
        allow_partial=allow_partial,
        partial_threshold=getattr(args, 'partial_threshold', None),
    )
    delivery_mode = pipeline.options.delivery_mode
    download_dir = pipeline.options.download_dir
    # A dry run downloads and sends nothing, so it has nothing to warn of.
    kindle_reason = None if dry_run else pipeline.kindle_format_error()
    if kindle_reason:
        # Said once, before anything is downloaded (#362).
        _warn_kindle_format(
            kindle_reason,
            "use --format pdf or epub, or 'memanga config set "
            "delivery.output_format pdf'")

    for manga in manga_list:
        title = manga["title"]
        status = manga.get("status", "reading")
        
        # Skip non-reading manga unless explicitly specified by title
        if status != "reading" and not args.title:
            console.print(f"[dim]Skipping:[/dim] [cyan]{_esc(title)}[/cyan] {_esc(f'[{status}]')}")
            continue
        
        # An entry saved without a source has nothing to check; a
        # library-wide run passes over it (a named one stopped above).
        if not manga_has_source(manga):
            console.print(f"[dim]Skipping:[/dim] [cyan]{_esc(title)}[/cyan] {_esc('[no source]')}")
            continue

        console.print(f"[dim]Checking:[/dim] [cyan]{_esc(title)}[/cyan]...")
        total_checked += 1
        asking = False
        
        try:
            force_suspicious = getattr(args, 'force_suspicious', False)
            check_kwargs: dict[str, Any] = dict(
                from_chapter=from_chapter,
                force_suspicious=force_suspicious,
            )
            if to_chapter is not None:
                check_kwargs.update(to_chapter=to_chapter)
            report = {}
            check_kwargs.update(report=report)
            if dry_run:
                check_kwargs.update(dry_run=True)
            new_chapters = check_for_updates(manga, state, **check_kwargs)

            # A batch that doesn't fit this manga's history was withheld
            # because it couldn't be confirmed by a backup source. A dry run
            # records nothing, so report what this preview decided rather
            # than a persisted record it would have cleared or replaced.
            if dry_run:
                suspicious = report.get("withheld")
            else:
                suspicious = state.get_suspicious_batch(title) if from_chapter is None else None
            if suspicious:
                reasons = list(suspicious.get("reasons", []))
                reasons.append(suspicious.get("backup_status"))
                if dry_run:
                    advice = ("A download run would skip these chapters. Run "
                              "'memanga check --download --force-suspicious' "
                              "to accept anyway.")
                else:
                    advice = ("Skipped auto-delivery. Run "
                              "'memanga check --force-suspicious' to accept anyway.")
                markup = "\n".join(
                    [f"  [yellow]└─ Warning: Suspicious chapter batch detected: "
                     f"{_esc(suspicious.get('count'))} chapter(s) up to "
                     f"{_esc(suspicious.get('highest'))} "
                     f"(last tracked: {_esc(suspicious.get('last_chapter'))})[/yellow]"]
                    + [f"     [dim]- {_esc(reason)}[/dim]" for reason in reasons]
                    + [f"     [yellow]{_esc(advice)}[/yellow]"]
                )
                _diagnostic(
                    logging.WARNING, markup,
                    "%s: Suspicious chapter batch detected: %s chapter(s) up to "
                    "%s (last tracked: %s); %s; %s",
                    title, suspicious.get("count"), suspicious.get("highest"),
                    suspicious.get("last_chapter"),
                    "; ".join(str(r) for r in reasons), advice,
                )
            elif dry_run and report.get("forced"):
                _diagnostic(
                    logging.WARNING,
                    f"  [yellow]└─ --force-suspicious: includes {_esc(report['forced'])} "
                    "chapter(s) from a suspicious batch; a download run with "
                    "this flag would accept it.[/yellow]",
                    "%s: --force-suspicious: includes %s chapter(s) from a "
                    "suspicious batch; a download run with this flag would "
                    "accept it.", title, report["forced"],
                )

            if waiting := report.get("waiting"):
                total_waiting += len(waiting["chapters"])
                main_source = _get_sources_from_manga(manga)[0]["source"]
                for line in _waiting_lines(waiting, main_source):
                    console.print(f"  [yellow]└─ {_esc(line)}[/yellow]")

            if not new_chapters:
                if not suspicious and not waiting:
                    console.print("  [dim]└─ No new chapters[/dim]")
                continue

            # Manual mode (#341): a library-wide run that would not ask
            # per chapter only lists them. A dry run previews that run.
            if (not args.title and not manga_auto_downloads(manga)
                    and (dry_run or download or not can_prompt)):
                console.print(
                    f"  [cyan]└─ {len(new_chapters)} new chapter(s) — manual mode, "
                    f"not downloaded. Download with: memanga check "
                    f"{_esc(_quoted_title(title))} --download[/cyan]",
                    soft_wrap=True,
                )
                total_manual += len(new_chapters)
                continue

            console.print(f"  [green]└─ {len(new_chapters)} new chapter(s)[/green]")
            total_new += len(new_chapters)
            
            for position, ch in enumerate(new_chapters):
                ch_label = _chapter_label(ch)

                # Dry run: just list chapters
                if dry_run:
                    source_info = ""
                    if isinstance(ch, ChapterWithSource) and ch.is_backup:
                        source_info = f" [yellow](backup: {_esc(ch.source)})[/yellow]"
                    console.print(f"     [dim][DRY RUN][/dim] {ch_label}{source_info}")
                    continue

                # Download automatically or prompt
                should_download = download
                if not should_download and not can_prompt:
                    # No one can confirm: no terminal, or --quiet. Never
                    # download implicitly and never hide it (#258, #351).
                    total_unconfirmed += 1
                    continue
                if not should_download:
                    asking = True
                    should_download = Confirm.ask(
                        _question(f"     Download {ch_label}?"), default=True)
                    asking = False

                if not should_download:
                    continue

                try:
                    outcome = _process_chapter(pipeline, manga, ch)
                except SourceUnavailableError as e:
                    # The source asked us to wait: nothing was recorded.
                    # This chapter and the rest of this manga's are left
                    # for a later run; other manga go on.
                    left = len(new_chapters) - position
                    total_deferred += left
                    deferred_hosts.add(e.host or title)
                    _diagnostic(
                        logging.WARNING,
                        f"  [yellow]└─ {_esc(e)}; {left} chapter(s) left "
                        "for a later run[/yellow]",
                        "%s: %s; %d chapter(s) left for a later run",
                        title, e, left,
                    )
                    break
                if outcome.delivery is DeliveryStatus.FAILED:
                    total_undelivered += 1
                if outcome.saved:
                    total_downloaded += 1
                    # Safe mode: restart browser every 3 chapters to free memory
                    if getattr(args, 'safe', False) and total_downloaded % 3 == 0:
                        restart_browsers()
                else:
                    total_failed += 1

        except StateCheckpointError:
            # Ends the run (#230): no further chapter may be downloaded or
            # delivered once results can't be recorded.
            raise
        except DownloaderError as e:
            _diagnostic(logging.ERROR, f"  [red]└─ Error: {_esc(e)}[/red]",
                        "%s: Error: %s", title, e)
            total_errored += 1
        except Exception as e:
            if asking and isinstance(e, EOFError):
                # The input ended at the download question: that ends the
                # run (see _run_main); it is not an error of this series.
                raise
            _diagnostic(logging.ERROR,
                        f"  [red]└─ Unexpected error: {_esc(e)}[/red]",
                        "%s: Unexpected error: %s", title, e)
            total_errored += 1
    
    # Record check history with actual counts. A dry run is a preview:
    # it must not count as a check (the GUI auto-check throttles on it).
    if not dry_run:
        state.update_last_check(new_chapters=total_new, downloaded=total_downloaded)

    # Summary
    if is_plain_console(console):
        # Issue #226: one greppable line for cron and pipes.
        console.print(_check_summary_line(
            dry_run, total_checked, total_new, total_downloaded,
            total_failed, total_errored, total_unconfirmed,
            total_undelivered, total_manual, total_deferred, total_waiting,
        ), markup=False)
    else:
        console.print()
        if total_new == 0:
            if not total_manual and not total_waiting:
                console.print("[dim]No new chapters found.[/dim]")
        elif dry_run:
            console.print(f"[yellow]Dry run: {total_new} chapter(s) available for download[/yellow]")
        else:
            console.print(f"[green]Summary: {total_downloaded}/{total_new} chapters downloaded[/green]")
            if delivery_mode == "local":
                console.print(f"[dim]Downloads: {_esc(download_dir)}[/dim]")
        if total_manual:
            console.print(f"[cyan]{total_manual} chapter(s) of manual-mode manga "
                          "not downloaded[/cyan]")
    if total_failed > 0:
        _diagnostic(
            logging.WARNING,
            f"[yellow]{total_failed} chapter(s) failed — run 'memanga failed' for details.[/yellow]",
            "%d chapter(s) failed — run 'memanga failed' for details.",
            total_failed,
        )
    _warn_undelivered(total_undelivered)
    _warn_deferred(total_deferred, deferred_hosts)
    if total_errored:
        _diagnostic(
            logging.WARNING,
            f"[yellow]{total_errored}/{total_checked} manga could not be checked.[/yellow]",
            "%d/%d manga could not be checked.", total_errored, total_checked,
        )
    # Queued tracker updates go after the summary. They never change the
    # summary line or the exit code.
    if not dry_run and any(state.trackers.get_account(p) for p in PROVIDERS):
        from . import cli_trackers
        cli_trackers.send_after_check()
    if total_unconfirmed:
        return _non_interactive_error(
            f"skipped {total_unconfirmed} chapter(s) that need confirmation; "
            "pass --download (or its aliases --auto/--yes) to download without "
            "prompting, or --dry-run to only list them"
        )
    # Issue #239: nothing could be checked is an error; some chapters or
    # manga failing while the rest ran is a partial failure. So is a
    # chapter that was saved but never reached the Kindle (#360).
    if total_checked and total_errored == total_checked:
        return EXIT_ERROR
    if total_failed or total_errored or total_undelivered or total_deferred:
        return EXIT_PARTIAL


def _status_payload() -> Dict[str, Any]:
    """`status --json` payload. Never includes the SMTP password."""
    email = EmailSettings.from_config(config, resolve_password=False)
    delivery = config.delivery
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "paths": {
            "config_dir": str(config.config_dir),
            "config": str(config.config_path),
            "state": str(state.state_path),
        },
        "manga_count": len(config.get("manga", [])),
        "output_format": config.output_format,
        "delivery": {
            "mode": config.delivery_mode,
            "download_dir": str(config.download_dir),
            "delete_after_send": delivery.delete_after_send,
        },
        "email": {
            "kindle_email": email.kindle_email or None,
            "sender_email": email.sender_email or None,
            "smtp_server": email.smtp_server,
            "smtp_port": email.smtp_port,
            "smtp_tls": email.smtp_tls,
        },
        "post_processing": {
            "enabled": delivery.post_processing.enabled,
            "fail_on_error": delivery.post_processing.fail_on_error,
        },
        "partial_chapters": {
            "enabled": config.partial_enabled,
            "threshold_percent": config.partial_threshold,
        },
        "cron": {
            "enabled": bool(config.get("cron.enabled")),
            "time": config.get("cron.time", "06:00"),
        },
        "last_check": state.get("last_check"),
    }


def cmd_status(args):
    """Show current status and configuration."""
    if getattr(args, "json", False):
        _print_json(_status_payload())
        return

    console.print(_panel("[bold]MeManga Status[/bold]", border_style="blue"))
    console.print()
    
    # Configuration
    table = _table(title="Configuration", box=box.SIMPLE, show_header=False)
    table.add_column(style="dim", width=18)
    table.add_column(style="white")
    
    manga_list = config.get("manga", [])
    delivery_mode = config.delivery_mode
    
    table.add_row("Manga tracked", f"[cyan]{len(manga_list)}[/cyan]")
    table.add_row("Output format", f"[cyan]{_esc(config.output_format)}[/cyan]")
    table.add_row("Delivery mode", f"[yellow]{_esc(delivery_mode)}[/yellow]")
    
    if delivery_mode == "local":
        table.add_row("Download dir", _esc(config.download_dir))
    else:
        email = EmailSettings.from_config(config, resolve_password=False)
        kindle_email = email.kindle_email
        sender_email = email.sender_email
        table.add_row("Kindle email", _esc(kindle_email) if kindle_email else "[red]not set[/red]")
        table.add_row("Sender email", _esc(sender_email) if sender_email else "[red]not set[/red]")

    pp_enabled = config.delivery.post_processing.enabled
    pp_status = "enabled" if pp_enabled else "disabled"
    table.add_row(
        "Post-processing",
        f"[{'green' if pp_enabled else 'dim'}]{pp_status}[/]",
    )

    cron_status = "enabled" if config.get("cron.enabled") else "disabled"
    cron_time = config.get("cron.time", "06:00")
    table.add_row("Cron", f"[{'green' if cron_status == 'enabled' else 'dim'}]{cron_status}[/] ({_esc(cron_time)})")
    
    console.print(table)
    
    # Paths
    console.print()
    console.print(f"[dim]Config:[/dim] {_esc(config.config_path)}")
    console.print(f"[dim]State:[/dim]  {_esc(state.state_path)}")
    
    # Last check
    last_check = state.get("last_check")
    if last_check:
        console.print(f"[dim]Last check:[/dim] {_esc(last_check)}")


# Issue #247: `config show` output is often pasted into issue reports.
_MASKED_EMAIL_KEYS = ("kindle_email", "sender_email")


def _mask_email(value):
    """``***@domain`` for an address: the domain helps diagnose, the
    mailbox name is personal."""
    if not isinstance(value, str) or not value:
        return value
    _, at, domain = value.rpartition("@")
    return f"***@{domain}" if at else "***"


def _masked_config_data():
    """A copy of the loaded config with the app password and email
    addresses masked."""
    import copy
    display = copy.deepcopy(config._data)
    email = display.get("email", {})
    if email.get("app_password", ""):
        email["app_password"] = "****"
    for key in _MASKED_EMAIL_KEYS:
        if key in email:
            email[key] = _mask_email(email[key])
    return display


def _config_error(message: str) -> int:
    """Plain-text diagnostic on stderr for the scriptable config actions."""
    sys.stderr.write(f"error: {message}\n")
    return EXIT_ERROR


def _config_value_text(value) -> str:
    """Render a config value for `config get`: one script-friendly line."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    return str(value)


def _config_show(args):
    if getattr(args, "json", False):
        _print_json(_masked_config_data())
        return
    import yaml
    console.print(_panel("[bold]Current Configuration[/bold]", border_style="cyan"))
    console.print(_esc(yaml.dump(_masked_config_data(), default_flow_style=False)))
    console.print("[dim]The app password and email addresses are hidden; "
                  "`memanga config get KEY` prints one value. Check for "
                  "personal details before sharing this output.[/dim]")


def _config_get(args):
    try:
        spec = config_key_spec(args.key)
    except UnknownConfigKey:
        return _config_error(f"unknown config key '{args.key}'; "
                             "see `memanga config get --help` for the keys")
    if spec.get("secret"):
        assert config is not None
        password, unread = stored_app_password(config)
        if unread:
            return _config_error("the app password could not be read: the system keyring is "
                                 "locked or did not answer. Unlock it and try again")
        print("****" if password else "")
        return
    print(_config_value_text(config.get(args.key)))


def _read_secret(args):
    """The secret for `config set`, or None after reporting why not.

    The value never comes from argv, where shell history and the
    process list would keep it.
    """
    if args.value == "-":
        return sys.stdin.readline().rstrip("\r\n")
    if args.value is not None:
        _config_error(f"{args.key} is not read from the command line; pass '-' "
                      "and send the value on stdin")
        return None
    if not _stdin_is_tty():
        _config_error(f"{args.key} needs a value; pass '-' and send it on stdin")
        return None
    return Prompt.ask("App password", password=True)


def _report_app_password_storage(stored: str):
    """Warn on stderr when a just-saved app password is in plain text or
    will not be used (issue #247)."""
    messages = []
    if stored == "config":
        messages.append(plaintext_password_notice(config))
    try:
        override = app_password_override()
    except AppPasswordError as e:
        messages.append(f"App password from the environment is unusable: {e}")
    else:
        if override:
            messages.append(f"{override[0]} is set and is used instead of "
                            "the saved app password.")
    for message in messages:
        _diagnostic(logging.WARNING, f"[yellow]{_esc(message)}[/yellow]",
                    "%s", message)


def _config_set(args):
    try:
        spec = config_key_spec(args.key)
    except UnknownConfigKey:
        return _config_error(f"unknown config key '{args.key}'; "
                             "see `memanga config set --help` for the keys")
    if spec.get("read_only"):
        return _config_error(f"{args.key} is managed by `{spec['read_only']}`")

    if spec.get("secret"):
        secret = _read_secret(args)
        if secret is None:
            return EXIT_ERROR
        try:
            stored = set_app_password(config, secret)
        except AppPasswordUnread as e:
            return _config_error(str(e))
        console.print(f"[green]{_esc(args.key)} updated[/green]")
        _report_app_password_storage(stored)
        return

    if args.value is None:
        return _config_error(f"config set {args.key} needs a VALUE")
    try:
        value = parse_config_value(args.key, args.value)
    except ValueError as e:
        return _config_error(f"invalid value for {args.key}: {e}")
    turns_email_on = (args.key == "delivery.mode" and value == "email"
                      and config.delivery_mode != "email")
    config.set(args.key, value)
    if turns_email_on and config.get("email.kindle_scope") is None:
        # Issue #345: there is no one to ask, so take the safe choice
        # and say so, rather than sending the whole library.
        config.set("email.kindle_scope", "selected")
    config.save()
    console.print(f"[green]{_esc(args.key)} = {_esc(_config_value_text(value))}[/green]")
    if turns_email_on:
        _print_kindle_scope_note()
    if args.key in ("delivery.mode", "delivery.output_format"):
        _warn_config_kindle_format()


_KINDLE_SCOPE_TEXT = {
    "selected": "only manga with Kindle turned on",
    "all": "every manga unless its Kindle toggle is off",
}


def _print_kindle_scope_note(cfg=None) -> None:
    """Which manga email delivery now applies to and how to change it
    (issue #345)."""
    if kindle_scope(cfg or config) == "selected":
        console.print(
            "[dim]Kindle delivery applies to "
            f"{_KINDLE_SCOPE_TEXT['selected']}: turn it on with "
            "`memanga update TITLE --kindle`, or send every manga with "
            "`memanga config set email.kindle_scope all`.[/dim]")
    else:
        console.print(
            "[dim]Kindle delivery applies to "
            f"{_KINDLE_SCOPE_TEXT['all']}; send only chosen manga with "
            "`memanga config set email.kindle_scope selected`.[/dim]")


def _config_edit(args):
    import shlex
    import yaml
    if not _stdin_is_tty():
        return _non_interactive_error(
            "config edit needs a terminal; use `config set KEY VALUE` instead"
        )
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor:
        return _config_error("set $VISUAL or $EDITOR to choose an editor")
    path = config.config_path
    if not path.exists():
        config.save()  # start from the defaults
    # Issue #345: known only when the file loaded; a broken file's mode
    # is unknown, so it is never treated as turning email on.
    was_email = config.load_error is not None or config.delivery_mode == "email"
    try:
        command = shlex.split(editor, posix=os.name != "nt")
        result = subprocess.run(command + [str(path)])
    except (OSError, ValueError) as e:
        return _config_error(f"could not start editor '{editor}': {e}")
    if result.returncode != 0:
        return _config_error(
            f"editor exited with status {result.returncode}; {path} was not checked"
        )

    try:
        edited = Config(config.config_dir)
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ConfigError) as e:
        return _config_error(
            f"{path} is not valid: {e}\nRun `memanga config edit` again to fix it."
        )
    # The file's own content: an empty section is reported here, though
    # it loads, so an edit that blanks one by accident is caught.
    problems = config_problems(raw)
    if problems:
        for problem in problems:
            sys.stderr.write(f"error: {problem}\n")
        sys.stderr.write("Run `memanga config edit` again to fix it.\n")
        return EXIT_ERROR
    console.print(f"[green]{_esc(path)} is valid[/green]")
    if not was_email and edited.delivery_mode == "email":
        if edited.get("email.kindle_scope") is None:
            # Issue #345: turning email on by hand is still turning it
            # on, so take the safe choice, as `config set` does.
            edited.set("email.kindle_scope", "selected")
            edited.save()
        _print_kindle_scope_note(edited)
    _warn_config_kindle_format(edited)


def _config_email(args):
    assert config is not None
    settings = EmailSettings.from_config(config, resolve_password=False)
    password, unread = stored_app_password(config, prompt=False)
    password_row = ("[yellow]could not be read (keyring locked or not answering)[/yellow]"
                    if unread else "set" if password else "[red]not set[/red]")
    table = _table(title="Email delivery", box=box.SIMPLE, show_header=False)
    table.add_column(style="dim", width=18)
    table.add_column(style="white")
    table.add_row("Delivery mode", _esc(config.delivery_mode))
    table.add_row("Send to Kindle", _KINDLE_SCOPE_TEXT[settings.kindle_scope])
    for label, value in (("Kindle email", settings.kindle_email),
                         ("Sender email", settings.sender_email)):
        table.add_row(label, _esc(value) if value else "[red]not set[/red]")
    table.add_row("SMTP server", _esc(settings.smtp_server))
    table.add_row("SMTP port", _esc(settings.smtp_port))
    table.add_row("SMTP security", _smtp_tls_label(settings))
    table.add_row("SMTP timeout",
                  f"{smtp_timeout(settings.smtp_timeout):g} seconds")
    email_limit = email_size_limit(settings.max_email_mb)
    table.add_row("Email size limit",
                  f"{email_limit / 2**20:g} MB (files up to "
                  f"{raw_attachment_limit(email_limit) / 2**20:.1f} MB)")
    table.add_row("App password", password_row)
    console.print(table)
    if getattr(args, "send_test", False):
        return _send_test_document()
    if not args.test:
        console.print("[dim]Pass --test for a quick SMTP login check (sends "
                      "nothing), or --send-test to email a small test PDF to "
                      "your Kindle.[/dim]")
        return

    with console.status("[dim]Logging in to the SMTP server...[/dim]"):
        result = doctor.check_smtp(config, state, live=True)
    if result.status == doctor.OK:
        console.print(f"[green]{_esc(result.message)}[/green]")
        return
    return _error(f"[red]{_esc(result.message)}[/red]")


_SMTP_TLS_NAMES = {"starttls": "STARTTLS", "implicit": "implicit TLS"}


def _smtp_tls_label(settings) -> str:
    """The email.smtp_tls row of `config email`: the setting and, for
    auto, what it picks for the configured port (issue #366)."""
    try:
        mode = smtp_tls_mode(settings.smtp_tls, settings.smtp_port)
    except EmailError:
        return (f"[red]{_esc(settings.smtp_tls)} (invalid; use auto, "
                f"starttls or implicit)[/red]")
    value = settings.smtp_tls
    if value is None or str(value).strip().lower() == "auto":
        return f"auto ({_SMTP_TLS_NAMES[mode]} on port {_esc(settings.smtp_port)})"
    return _SMTP_TLS_NAMES[mode]


def _send_test_document():
    """`config email --send-test` (issue #365): email a tiny PDF to the
    configured Kindle address with the password delivery uses."""
    try:
        app_password_override()
    except AppPasswordError as e:
        return _error(f"[red]App password from the environment is "
                      f"unusable: {_esc(e)}[/red]")
    settings = EmailSettings.from_config(config, resolve_password=False)
    try:
        with console.status("[dim]Sending a test PDF to your Kindle...[/dim]"):
            subject = send_test_document(
                settings.kindle_email,
                settings.sender_email,
                settings.smtp_server,
                settings.smtp_port,
                delivery_app_password(config),
                timeout=settings.smtp_timeout,
                smtp_tls=settings.smtp_tls,
            )
    except (EmailError, AppPasswordError) as e:
        return _error(f"[red]Test PDF not sent: {_esc(e)}[/red]")
    except (TypeError, ValueError) as e:
        return _error(f"[red]Test PDF not sent: invalid SMTP setting "
                      f"({_esc(e)})[/red]")
    console.print(f"[green]Sent \"{_esc(subject)}\"[/green]")
    console.print(f"[dim]{_esc(TEST_DELIVERY_NOTE)}[/dim]")


_CONFIG_ACTIONS = {
    "show": _config_show,
    "get": _config_get,
    "set": _config_set,
    "path": lambda args: print(config.config_path),
    "edit": _config_edit,
    "email": _config_email,
}

# Actions that must work on a config.yaml that cannot be loaded, so the
# user can find and fix it.
CONFIG_ACTIONS_ON_BROKEN_CONFIG = ("path", "edit")


def cmd_config(args):
    """Configure MeManga settings."""
    action = getattr(args, "config_action", None)
    if action:
        return _CONFIG_ACTIONS[action](args)

    if args.show:
        _config_show(args)
        return

    # Non-interactive config for partial-chapter tolerance (issue #86).
    # When any of these flags are given, persist them and return without
    # dropping into the interactive prompt flow.
    partial = getattr(args, "partial", None)
    threshold = getattr(args, "partial_threshold", None)
    mangadex_quality = getattr(args, "mangadex_quality", None)
    remove_group = getattr(args, "mangadex_remove_group", None)
    if (partial is not None or threshold is not None or
            mangadex_quality is not None or remove_group is not None):
        if partial is not None:
            config.set("partial_chapters.enabled", partial == "on")
        if threshold is not None:
            # Already validated to [0, 100] by the argparse type.
            config.set("partial_chapters.threshold_percent", float(threshold))
        if mangadex_quality is not None:
            config.set("mangadex.data_saver", mangadex_quality == "data-saver")
        if remove_group is not None:
            groups = saved_group_ids(config)
            if remove_group not in groups:
                groups.append(remove_group)
            config.set("mangadex.removed_group_ids", groups)
        config.save()

        if partial is not None or threshold is not None:
            state_str = "enabled" if config.partial_enabled else "disabled"
            console.print(
                f"[green]Partial-chapter tolerance {state_str}[/green] "
                f"[dim](threshold: {config.partial_threshold:g}%)[/dim]"
            )
        if mangadex_quality is not None:
            console.print(f"[green]MangaDex image quality: {mangadex_quality}[/green]")
        if remove_group is not None:
            console.print(
                f"[green]MangaDex group {remove_group} removed[/green] "
                "[dim](delete its downloaded chapters too)[/dim]"
            )
        return

    if not _stdin_is_tty():
        return _non_interactive_error(
            "interactive config needs a terminal; use `config show` (or --show), "
            "`config set KEY VALUE` or a config flag"
        )

    console.print(_panel("[bold]Configure MeManga[/bold]", border_style="yellow"))
    console.print()
    
    # Delivery mode
    current_mode = config.delivery_mode
    # Issue #345: read before the mode below changes what it proposes.
    current_scope = proposed_kindle_scope(config)
    console.print(f"[bold]Delivery Mode[/bold] (current: [cyan]{_esc(current_mode)}[/cyan])")
    console.print("  [1] local  - Save chapters to a folder")
    console.print("  [2] email  - Save chapters and email them to a Kindle address")
    mode_choice = Prompt.ask("Select mode", choices=["1", "2", ""], default="")
    
    if mode_choice == "1":
        config.set("delivery.mode", "local")
        download_dir = Prompt.ask(
            "Download directory",
            default=str(config.download_dir)
        )
        config.set("delivery.download_dir", download_dir)

    elif mode_choice == "2":
        config.set("delivery.mode", "email")

        console.print("\n[bold]Email Configuration[/bold]")
        console.print("[dim]You need a Gmail account with an App Password.[/dim]")
        console.print("[dim]Kindle email must be whitelisted in Amazon settings.[/dim]\n")

        kindle_email = Prompt.ask(
            "Kindle email (@kindle.com)",
            default=config.get("email.kindle_email", "")
        )
        sender_email = Prompt.ask(
            "Sender email",
            default=config.get("email.sender_email", "")
        )

        config.set("email.kindle_email", kindle_email)
        config.set("email.sender_email", sender_email)

        if Confirm.ask("Update app password?"):
            app_password = Prompt.ask("App password", password=True)
            try:
                _report_app_password_storage(set_app_password(config, app_password))
            except AppPasswordUnread as e:
                console.print(f"[red]{_esc(str(e))}[/red]")

        library_size = len(config.get("manga", []) or [])
        console.print("\n[bold]Send to Kindle[/bold]")
        console.print(f"[dim]Your library has {library_size} manga. A manga "
                      "you already turned Kindle on or off for keeps that "
                      "choice.[/dim]")
        console.print("  [1] selected - only manga you turn on "
                      "(`memanga update TITLE --kindle`)")
        console.print("  [2] all      - every manga in the library")
        scope_choice = Prompt.ask(
            "Send which manga", choices=["1", "2"],
            default="2" if current_scope == "all" else "1",
        )
        config.set("email.kindle_scope",
                   "all" if scope_choice == "2" else "selected")

        delete_after = Confirm.ask(
            "Delete files after sending to Kindle?",
            default=config.delivery.delete_after_send
        )
        config.set("delivery.delete_after_send", delete_after)

    # Output format
    current_format = config.output_format
    console.print(f"\n[bold]Output Format[/bold] (current: [cyan]{_esc(current_format)}[/cyan])")
    console.print("[dim]Only pdf and epub can be sent to Kindle.[/dim]")
    console.print("  [1] pdf   - Portable Document Format")
    console.print("  [2] epub  - E-reader format (Kindle optimized)")
    console.print("  [3] cbz   - Comic Book ZIP archive (not for Kindle)")
    console.print("  [4] zip   - ZIP archive of images (not for Kindle)")
    console.print("  [5] jpg   - JPEG images (folder per chapter, not for Kindle)")
    console.print("  [6] png   - PNG images (folder per chapter, not for Kindle)")
    console.print("  [7] webp  - WebP images (folder per chapter, not for Kindle)")
    fmt_choice = Prompt.ask("Select format", choices=["1", "2", "3", "4", "5", "6", "7", ""], default="")

    if fmt_choice == "1":
        config.set("delivery.output_format", "pdf")
    elif fmt_choice == "2":
        config.set("delivery.output_format", "epub")
    elif fmt_choice == "3":
        config.set("delivery.output_format", "cbz")
    elif fmt_choice == "4":
        config.set("delivery.output_format", "zip")
    elif fmt_choice == "5":
        config.set("delivery.output_format", "jpg")
    elif fmt_choice == "6":
        config.set("delivery.output_format", "png")
    elif fmt_choice == "7":
        config.set("delivery.output_format", "webp")
    _warn_config_kindle_format()

    current_quality = "data-saver" if config.get("mangadex.data_saver", False) else "original"
    quality = Prompt.ask(
        "MangaDex image quality", choices=["original", "data-saver"],
        default=current_quality,
    )
    config.set("mangadex.data_saver", quality == "data-saver")

    # Post-processing hook (optional, disabled by default)
    post_processing = config.delivery.post_processing
    pp_enabled = post_processing.enabled
    console.print(
        f"\n[bold]Post-processing[/bold] (current: "
        f"[cyan]{'enabled' if pp_enabled else 'disabled'}[/cyan])"
    )
    console.print(
        "[dim]Run a command after each chapter is saved. "
        "Only enable commands you trust.[/dim]"
    )
    if Confirm.ask("Enable post-processing command?", default=pp_enabled):
        console.print(
            "[dim]Placeholders: {output_path} {title} {chapter} {source} "
            "{format} {is_dir} (also as MEMANGA_* env vars).[/dim]"
        )
        console.print(
            "[dim]Commands run directly, without a shell. Invoke a shell "
            "explicitly for pipes, redirects, or globbing. Scripts should "
            "prefer MEMANGA_* env vars.[/dim]"
        )
        pp_command = Prompt.ask(
            "Command",
            default=post_processing.command
        )
        pp_fail = Confirm.ask(
            "Mark chapter as failed if the command fails?",
            default=post_processing.fail_on_error
        )
        config.set("delivery.post_processing.enabled", True)
        config.set("delivery.post_processing.command", pp_command)
        config.set("delivery.post_processing.fail_on_error", pp_fail)
    else:
        config.set("delivery.post_processing.enabled", False)

    # Partial-chapter tolerance (issue #86)
    current_partial = config.partial_enabled
    state_str = "enabled" if current_partial else "disabled"
    console.print(
        f"\n[bold]Partial-Chapter Tolerance[/bold] (current: [cyan]{state_str}[/cyan])"
    )
    console.print(
        "[dim]Keep a chapter that is missing a few pages instead of discarding it.[/dim]"
    )
    if Confirm.ask("Enable partial-chapter tolerance?", default=current_partial):
        config.set("partial_chapters.enabled", True)
        threshold = Prompt.ask(
            "Max % of pages allowed to fail",
            default=str(config.partial_threshold),
        )
        try:
            value = float(threshold)
        except (TypeError, ValueError):
            console.print("[yellow]Invalid number, keeping previous threshold.[/yellow]")
        else:
            clamped = max(0.0, min(100.0, value))
            if clamped != value:
                console.print(
                    f"[yellow]Threshold must be 0-100; clamped to {clamped:g}%.[/yellow]"
                )
            config.set("partial_chapters.threshold_percent", clamped)
    else:
        config.set("partial_chapters.enabled", False)

    config.save()
    console.print("\n[green]Configuration saved.[/green]")


def cmd_cron(args):
    """Manage the scheduled daily check (cron, or Task Scheduler on Windows).

    The scheduler work is shared with the GUI Settings page (issue #297);
    this only words the result.
    """
    if args.action == "status":
        return _cron_status()
    if args.action == "install":
        return _cron_install(args)
    return _cron_remove()


def _print_unmanaged_cron_lines(lines):
    """Point out MeManga lines that cron install/remove leave alone."""
    if not lines:
        return
    console.print("[yellow]These crontab lines mention MeManga but are not "
                  "managed by 'memanga cron'; edit them with 'crontab -e':[/yellow]")
    for line in lines:
        console.print(f"[dim]{_esc(line)}[/dim]")


def _scheduler_error(message, detail):
    """Report a failed scheduler action with its error text, if any."""
    if detail:
        message = f"{message}: {_esc(detail)}"
    return _error(f"[red]{message}[/red]")


def _unreadable_error(result):
    # Never overwrite a crontab we could not read (issue #231).
    what = "scheduled tasks" if result.windows else "current crontab"
    return _scheduler_error(f"Could not read the {what}; nothing was changed",
                            result.detail)


def _cron_status():
    result = schedule_status()
    if result.status is ScheduleStatus.UNREADABLE:
        if result.windows:
            return _scheduler_error("Could not query the scheduled task",
                                    result.detail)
        return _scheduler_error("Could not read the current crontab",
                                result.detail)
    if result.status is ScheduleStatus.INSTALLED:
        installed = ("Scheduled task is installed" if result.windows
                     else "Cron job is installed")
        console.print(f"[green]{installed}[/green]")
        for line in result.entries:
            console.print(f"[dim]{_esc(line)}[/dim]")
    else:
        missing = "No scheduled task found" if result.windows else "No cron job found"
        console.print(f"[yellow]{missing}[/yellow]")
        console.print("[dim]Use 'memanga cron install' to set up automatic checking.[/dim]")
    _print_unmanaged_cron_lines(result.unmanaged)


def _container_cron_error():
    # Issue #335: no cron daemon runs in a container; point to `watch`.
    return _error(f"[red]{_esc(CONTAINER_SCHEDULING_TEXT)}[/red]")


def _cron_install(args):
    # Before asking for a time: no answer would make it work here.
    if running_in_container():
        return _container_cron_error()
    time_str = args.time or config.get("cron.time", "06:00")

    if not args.time:
        if not _stdin_is_tty():
            return _non_interactive_error(
                "cron install needs a terminal to ask for the time; pass --time HH:MM"
            )
        time_str = Prompt.ask("Check time (HH:MM)", default=time_str)

    parsed = parse_schedule_time(time_str)
    if parsed is None:
        return _error("[red]Invalid time format. Use HH:MM[/red]")
    hour, minute = parsed

    # Issue #232: run the current interpreter and log to the config
    # root, never into the package install directory.
    result = install_schedule(
        hour, minute, runtime_dir=config.config_dir,
        config_dir=_context.config_dir,
        source_root=source_checkout_root(Path(__file__).resolve().parent))

    if result.status is ScheduleStatus.UNSUPPORTED:
        return _container_cron_error()
    if result.status is ScheduleStatus.UNREADABLE:
        return _unreadable_error(result)
    if not result.ok:
        failed = ("Failed to create scheduled task" if result.windows
                  else "Failed to install cron job")
        return _scheduler_error(failed, result.detail)

    config.set("cron.enabled", True)
    config.set("cron.time", time_str)
    config.save()
    if result.windows:
        console.print(f"[green]Scheduled task installed. Checks run daily at {time_str}.[/green]")
        return
    console.print(f"[green]Cron job installed. Checks run daily at {time_str}.[/green]")
    for line in result.entries:
        console.print(f"[dim]{_esc(line)}[/dim]")
    _print_unmanaged_cron_lines(result.unmanaged)


def _cron_remove():
    result = remove_schedule()
    job = "scheduled task" if result.windows else "cron job"
    if result.status is ScheduleStatus.UNREADABLE:
        return _unreadable_error(result)
    if result.status is ScheduleStatus.FAILED:
        return _scheduler_error(f"Failed to remove {job}", result.detail)
    if result.status is ScheduleStatus.NOT_FOUND:
        console.print(f"[yellow]No MeManga {job} found[/yellow]")
        _print_unmanaged_cron_lines(result.unmanaged)
        return

    config.set("cron.enabled", False)
    config.save()
    removed = "Scheduled task removed" if result.windows else "Cron job removed"
    console.print(f"[green]{removed}[/green]")


def _watch_interval_arg(value):
    try:
        seconds = watch.parse_duration(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))
    if seconds < watch.MIN_INTERVAL:
        raise argparse.ArgumentTypeError(
            f"must be at least {watch.format_duration(watch.MIN_INTERVAL)}")
    return seconds


def _watch_jitter_arg(value):
    try:
        return watch.parse_duration(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def _clock_text(delay=0) -> str:
    """Local wall-clock time ``delay`` seconds from now."""
    return (datetime.fromtimestamp(datetime.now().timestamp() + delay)
            .strftime("%Y-%m-%d %H:%M"))


def _watch_report(event, code=None, elapsed=None, delay=None):
    if event == "start":
        console.print(f"[dim]{_clock_text()} Checking for new chapters[/dim]")
    elif event == "finished":
        took = watch.format_duration(elapsed)
        if code == EXIT_OK:
            console.print(f"[dim]{_clock_text()} Check finished in {took}[/dim]")
        else:
            _diagnostic(
                logging.WARNING,
                f"[yellow]Check exited {code} after {took}; "
                "the schedule continues[/yellow]",
                "Check exited %s after %s; the schedule continues", code, took)
    elif event == "waiting":
        console.print(f"[dim]Next check at {_clock_text(delay)} "
                      f"(in {watch.format_duration(delay)})[/dim]")


def cmd_watch(args):
    """Run `check --auto --quiet` now and then on a fixed interval
    (issue #327), for containers and other hosts without cron.

    Runs before the config directory is locked or loaded: each check is
    its own process and takes the lock only while it works.
    """
    if not scheduled_checks_supported():
        return _error(
            "[red]watch needs the command-line version of MeManga; the "
            "desktop app has no command line.[/red]")
    # Absolute, so it still holds when the check runs from the source
    # checkout (issue #232); also passes $MEMANGA_CONFIG_DIR on.
    argv = watch.build_check_argv(
        sys.executable, resolve_config_dir(args.config_dir),
        verbose=args.verbose,
        log_quiet=args.log_quiet, plain=args.plain, log_file=args.log_file)
    jitter = (f" plus up to {watch.format_duration(args.jitter)}"
              if args.jitter else "")
    console.print(
        f"[bold]Checking every {watch.format_duration(args.every)}{jitter}. "
        "Stop with Ctrl-C or docker stop.[/bold]")
    watch.run_watch(
        argv, args.every, args.jitter, report=_watch_report,
        cwd=source_checkout_root(Path(__file__).resolve().parent))


SOURCE_HEALTH_STATUSES = ["ok", "warning", "error", "unknown"]
SOURCE_SEARCH_FILTERS = ["included", "not-searched"]
_HEALTH_STYLES = {"ok": "green", "warning": "yellow", "error": "red",
                  "unknown": "dim"}


def _source_health(source, all_health):
    """Saved health for one catalog row, or None if never checked.

    Library checks record health under the domain a manga was saved
    with, which can be an alias, so every domain of the scraper counts.
    When several have entries, the most recently checked one wins.
    """
    best_domain, best = None, None
    for domain in (source.domain,) + source.aliases:
        for key in (domain, "www." + domain):
            info = all_health.get(key)
            if not info:
                continue
            checked = max(str(info.get("last_success") or ""),
                          str(info.get("last_error") or ""))
            if best is None or checked > best[0]:
                best_domain, best = key, (checked, info)
    if best is None:
        return None
    info = best[1]
    status = info.get("status")
    return {
        "status": status if status in ("ok", "warning", "error") else "unknown",
        "domain": best_domain,
        "last_success": info.get("last_success"),
        "last_error": info.get("last_error"),
        "last_error_msg": info.get("last_error_msg"),
        "error_count": info.get("error_count", 0),
        "latency_ms": info.get("latency_ms"),
    }


def _source_matches(source, health, query, search, statuses) -> bool:
    """True when a catalog row passes every `sources` filter given."""
    if query:
        needle = query.lower()
        if not any(needle in d for d in (source.domain,) + source.aliases):
            return False
    if search == "included" and not source.searchable:
        return False
    if search == "not-searched" and source.searchable:
        return False
    if statuses and (health["status"] if health else "unknown") not in statuses:
        return False
    return True


def cmd_sources(args):
    """List supported manga sources with their saved health.

    Read-only and offline: health is whatever earlier library checks and
    the desktop app's source checks saved in state.
    """
    catalog = source_catalog()
    all_health = state.get_all_source_health()
    query = getattr(args, "query", None)
    search = getattr(args, "search", None)
    statuses = getattr(args, "health", None)
    rows = []
    for source in catalog:
        health = _source_health(source, all_health)
        if _source_matches(source, health, query, search, statuses):
            rows.append((source, health))

    if args.json:
        # Issue #266: parser_tests and live_probe are added keys; the
        # existing ones keep their names and types.
        _print_json({"schema_version": JSON_SCHEMA_VERSION,
                     "sources": [dict(s.to_dict(), health=h,
                                      **source_coverage(s.domain))
                                 for s, h in rows]})
        return

    console.print(_panel("[bold]Supported Sources[/bold]", border_style="cyan"))
    console.print()

    if not rows:
        console.print("[dim]No sources match these filters.[/dim]")
        return

    coverage = getattr(args, "coverage", False)
    tally = dict.fromkeys(SOURCE_HEALTH_STATUSES, 0)
    if coverage:
        # Issue #266: one short block per source instead of a wide table,
        # so it reads in an 80-column terminal and in plain output.
        for source, health in rows:
            status = health["status"] if health else "unknown"
            tally[status] += 1
            for line in _source_coverage_block(source, health,
                                               source_coverage(source.domain)):
                console.print(line, soft_wrap=True)
            console.print()
    else:
        table = _table(box=box.SIMPLE)
        table.add_column("Source", style="cyan")
        table.add_column("Engine", style="dim")
        table.add_column("Language")
        table.add_column("Search")
        table.add_column("Health")
        table.add_column("Notes")
        for source, health in rows:
            search_text = source.search_status
            notes = _source_notes(source)
            status = health["status"] if health else "unknown"
            tally[status] += 1
            health_text = f"[{_HEALTH_STYLES[status]}]{status}[/]"
            checked = _health_checked(health)
            if checked:
                health_text += f"\n[dim]{_esc(checked)}[/dim]"
            table.add_row(source.domain, source.engine,
                          source.language or "—", search_text, health_text,
                          _esc(notes))
        console.print(table)
    console.print()
    if len(rows) == len(catalog):
        console.print(f"[dim]Total: {len(catalog)} scrapers, "
                      f"{len(get_supported_sources())} domains[/dim]")
    else:
        console.print(f"[dim]Showing {len(rows)} of {len(catalog)} scrapers[/dim]")
    console.print("[dim]Health: " + ", ".join(
        f"{tally[s]} {s}" for s in SOURCE_HEALTH_STATUSES) + "[/dim]")
    console.print("[dim]Health is the last saved check result, not a live test.[/dim]")
    console.print("[dim]Unknown means the source was never checked.[/dim]")
    if coverage:
        for line in (
                "Parser tests: parts that offline tests run on saved site",
                "responses, for this scraper (own) or for code it shares",
                "with other sites (shared).",
                "Live probe: steps the weekly health check runs after the",
                "home page; being in it is not a result."):
            console.print(f"[dim]{line}[/dim]")
    else:
        console.print("[dim]Add --coverage to show parser tests and live probe "
                      "steps.[/dim]")


def _source_notes(source) -> str:
    notes = source.note
    if source.nsfw:
        notes = "NSFW · " + notes
    if source.default_enabled:
        notes = "default · " + notes
    return notes


def _health_checked(health) -> str:
    """Local time of the newest saved check, or an empty string."""
    if not health:
        return ""
    checked = max(str(health["last_success"] or ""),
                  str(health["last_error"] or ""))
    return _local_time_text(checked) if checked else ""


def _parser_tests_text(parts) -> str:
    text = "; ".join(f"{kind} {', '.join(parts[kind])}"
                     for kind in ("own", "shared") if parts[kind])
    return text or "none"


def _live_probe_text(steps) -> str:
    if steps is None:
        return "not in the probe"
    return ", ".join(steps) or "home page only"


def _source_coverage_block(source, health, facts):
    """Lines of one source in `memanga sources --coverage`.

    Short labelled lines rather than table cells, so each fact stays on
    one line in an 80-column terminal and in plain output. A long note
    continues under itself.
    """
    status = health["status"] if health else "unknown"
    checked = _health_checked(health)
    health_text = f"[{_HEALTH_STYLES[status]}]{status}[/]"
    if checked:
        health_text += f", checked {_esc(checked)}"
    lines = [
        f"[cyan]{_esc(source.domain)}[/cyan]",
        f"  Search:       {_esc(source.search_status)}",
        f"  Health:       {health_text}",
        f"  Parser tests: {_parser_tests_text(facts['parser_tests'])}",
        f"  Live probe:   {_live_probe_text(facts['live_probe'])}",
    ]
    notes = _source_notes(source)
    if notes:
        label = "  Notes:        "
        # Wrapped before escaping, so a break cannot split an escape.
        wrapped = Text(notes).wrap(console, 80 - len(label), overflow="fold")
        for number, part in enumerate(wrapped):
            prefix = " " * len(label) if number else label
            lines.append(f"{prefix}{_esc(part.plain.rstrip())}")
    return lines


def _add_search_result(result, status=None):
    """Add one search result to the tracked manga list.

    Returns (ok, message). Printing is left to the caller so the JSON
    output path can stay machine-readable.
    """
    manga_list = config.get("manga", [])
    for m in manga_list:
        if m["title"].lower() == result.title.lower():
            return False, f"'{result.title}' already exists"
    # Same folder as another manga: see cmd_add (issue #246).
    owner = _download_folder_owner(result.title, manga_list)
    if owner is not None:
        return False, (f"'{result.title}' would use the same download folder "
                       f"as '{owner['title']}'")

    entry = {
        "title": result.title,
        "source": result.source,
        "url": result.url,
    }
    if result.cover_url:
        entry["cover_url"] = result.cover_url
    if status:
        entry["status"] = status

    manga_list.append(entry)
    config.set("manga", manga_list)
    config.save()
    return True, f"Added: {result.title} ({result.source})"


def cmd_search(args):
    """Search enabled sources for a manga by title."""
    query = args.query.strip()
    if not query:
        return _error("[red]Error:[/red] empty search query")
    if args.limit is not None and args.limit < 1:
        return _error("[red]Error:[/red] --limit must be at least 1")

    # Resolve the source list: one source with --source, otherwise the
    # same enabled-aggregators + library sweep the GUI Search page runs.
    if args.source:
        source = args.source.lower()
        if source.startswith("www."):
            source = source[4:]
        try:
            get_scraper(source)
        except UnsupportedSourceError:
            err_console.print(f"[red]Unknown source:[/red] {_esc(source)}")
            err_console.print("[dim]Use 'memanga sources' to see supported sources.[/dim]")
            return EXIT_ERROR
        sources = [source]
    else:
        sources = compute_search_sources(config)

    if not sources:
        return _error("[yellow]No searchable sources enabled.[/yellow]")

    quiet = args.json  # keep stdout machine-readable for --json

    if not quiet:
        console.print(f'Searching {len(sources)} sources for [cyan]"{_esc(query)}"[/cyan]...')

    if quiet:
        results, failures = sweep(query, sources, limit=args.limit)
        if results and not args.no_chips:
            probe_chapter_counts(results)
    else:
        progress = {"done": 0, "found": 0}

        with console.status(f"[dim]0/{len(sources)} sources[/dim]") as status:
            def _tick(extra_found=0):
                progress["done"] += 1
                progress["found"] += extra_found
                status.update(
                    f"[dim]{progress['done']}/{len(sources)} sources · "
                    f"{progress['found']} results[/dim]"
                )

            results, failures = sweep(
                query, sources, limit=args.limit,
                on_source_done=lambda src, count: _tick(count),
                on_source_failed=lambda src, err: _tick(),
            )
            if results and not args.no_chips:
                status.update(f"[dim]Fetching chapter counts for {len(results)} results...[/dim]")
                probe_chapter_counts(results)

    # ── Output ──
    if args.json:
        add_ok = None
        payload = {
            "query": query,
            "sources_searched": len(sources),
            "results": [
                {
                    "n": i,
                    "title": r.title,
                    "source": r.source,
                    "url": r.url,
                    "cover_url": r.cover_url,
                    "chapters": r.chapter_count,
                }
                for i, r in enumerate(results, 1)
            ],
            "failed": [{"source": f.source, "error": f.error} for f in failures],
        }
        if args.add is not None:
            if 1 <= args.add <= len(results):
                add_ok, message = _add_search_result(
                    results[args.add - 1], args.status
                )
            else:
                add_ok, message = False, f"invalid result number: {args.add}"
            payload["added"] = {"ok": add_ok, "message": message}
        print(json.dumps(payload, indent=2))
        if args.add is not None:
            return 0 if add_ok else 1
        return 0 if results else 1

    summary = f"{len(sources) - len(failures)} / {len(sources)} sources done"
    if failures:
        first = failures[0]
        summary += f" · {len(failures)} failed ({first.source}: {first.error})"

    if not results:
        err_console.print(f"[yellow]No results for \"{_esc(query)}\".[/yellow]")
        err_console.print(f"[dim]{_esc(summary)}[/dim]")
        return EXIT_ERROR

    table = _table(box=box.SIMPLE)
    table.add_column("#", style="dim", justify="right")
    table.add_column("Source", style="green")
    table.add_column("Title", style="cyan bold")
    table.add_column("Chapters", style="yellow", justify="right")
    for i, r in enumerate(results, 1):
        table.add_row(
            str(i),
            _esc(r.source),
            _esc(r.title),
            str(r.chapter_count) if r.chapter_count is not None else "—",
        )
    console.print(table)
    console.print(f"[dim]{_esc(summary)}[/dim]")

    # ── Selection ──
    if args.add is not None:
        if not (1 <= args.add <= len(results)):
            return _error(f"[red]Invalid result number:[/red] {args.add} (valid: 1-{len(results)})")
        ok, message = _add_search_result(results[args.add - 1], args.status)
        if ok:
            console.print(f"[green]{_esc(message)}[/green]")
            return 0
        return _error(f"[yellow]{_esc(message)}[/yellow]")

    # Interactive prompt — only when someone is actually at the
    # terminal. Piped/cron invocations just get the table.
    if not _stdin_is_tty():
        return 0

    console.print()
    choice = Prompt.ask("Add which? ([cyan]number[/cyan] to add, [cyan]q[/cyan] to skip)", default="q")
    choice = choice.strip().lower()
    if choice in ("q", ""):
        return 0
    # Accept both "3" and "a 3".
    if choice.startswith("a ") or choice.startswith("a\t"):
        choice = choice[1:].strip()
    try:
        n = int(choice)
    except ValueError:
        return _error(f"[red]Not a result number:[/red] {_esc(choice)}")
    if not (1 <= n <= len(results)):
        return _error(f"[red]Invalid result number:[/red] {n} (valid: 1-{len(results)})")
    ok, message = _add_search_result(results[n - 1], args.status)
    if ok:
        console.print(f"[green]{_esc(message)}[/green]")
        return 0
    return _error(f"[yellow]{_esc(message)}[/yellow]")


# Issue #244: export runs without the config directory lock, so it must
# never write over the files MeManga itself keeps there (also their
# backups and recovery copies).
_OWN_FILES = ("config.yaml", "state.json", LOCK_FILENAME)


def _is_own_file_name(name: str) -> bool:
    """config.yaml, state.json, memanga.lock, or one of their backups,
    recovery copies or temps (``<own name>.<anything>``)."""
    name = name.casefold()
    return name in _OWN_FILES or name.startswith(
        tuple(f"{own}." for own in _OWN_FILES))


class _UnverifiedTarget(Exception):
    """An existing export destination could not be told apart from
    MeManga's own files."""


def _own_file_target(path: Path) -> bool:
    """True when writing ``path`` would write one of MeManga's own files,
    also through a symlink, a hard link or another spelling of the
    config directory.

    Raises _UnverifiedTarget when ``path`` exists but its identity, or
    that of the files in the config directory, cannot be established:
    a hard link has a name of its own, so only the identity tells.
    """
    root = config.config_dir
    target = Path(os.path.realpath(path))
    try:
        in_root = os.path.samefile(target.parent, root)
    except OSError:
        in_root = False
    if in_root and _is_own_file_name(target.name):
        return True
    try:
        target_stat = os.stat(target)
    except FileNotFoundError:
        return False  # a new file is no alias
    except OSError as e:
        raise _UnverifiedTarget(e.strerror or e) from e
    # Identity is st_dev + st_ino (os.path.samestat); a zero st_ino means
    # the file system gives no file ID to compare.
    if not target_stat.st_ino:
        raise _UnverifiedTarget("the file system reports no file ID")
    # Compare with every own file in the config directory, backups and
    # recovery copies included. os.stat(), not DirEntry.stat(): on
    # Windows the latter leaves st_ino at zero.
    try:
        with os.scandir(root) as entries:
            own = [entry.path for entry in entries
                   if _is_own_file_name(entry.name)]
    except OSError as e:
        raise _UnverifiedTarget(e.strerror or e) from e
    for own_path in own:
        try:
            own_stat = os.stat(own_path)
        except FileNotFoundError:
            continue  # replaced or removed since the listing
        except OSError as e:
            raise _UnverifiedTarget(e.strerror or e) from e
        if not own_stat.st_ino:
            raise _UnverifiedTarget("the file system reports no file ID")
        if os.path.samestat(target_stat, own_stat):
            return True
    return False


def cmd_export(args):
    """Export manga list and download state to JSON.

    Issue #354: ``-`` writes the JSON to stdout (and nothing else, so it
    can be piped); the summary goes to stderr.
    """
    manga_list = config.get("manga", [])
    manga_state = state.get("manga", {})

    export_data = export_payload(manga_list, manga_state)

    output_file = args.file or DEFAULT_EXPORT_FILE

    if output_file == "-":
        json.dump(export_data, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
        sys.stdout.flush()
        err_console.print(f"[green]Exported {len(manga_list)} manga to stdout[/green]")
        return None

    output_path = Path(output_file)
    try:
        own_target = _own_file_target(output_path)
    except _UnverifiedTarget as e:
        return _error(
            f"[red]Cannot export to {_esc(output_path)}:[/red] MeManga "
            "could not make sure it is not one of its own files in "
            f"{_esc(config.config_dir)} ({_esc(e)}). "
            "Nothing was written. Export to a new file name instead."
        )
    if own_target:
        return _error(
            f"[red]Cannot export to {_esc(output_path)}:[/red] it is one of "
            f"MeManga's own files in {_esc(config.config_dir)}. Choose "
            "another file name."
        )
    try:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(export_data, f, indent=2, default=str)
    except OSError as exc:
        return _error(f"[red]Cannot export:[/red] {_esc(exc)}")

    console.print(f"[green]Exported {len(manga_list)} manga to [cyan]{_esc(output_path)}[/cyan][/green]")


def _plan_import_merge(existing_manga, imported_manga):
    """Work out a merge import without touching config or state.

    Returns (merged_list, added_titles, skipped_titles, state_title_aliases).
    ``merged_list`` is a new list; ``existing_manga`` is left as-is so a
    dry run can't leak into the live config (Config.get returns its own
    object). It holds the existing entries first, in their order, followed
    by the added ones, so ``merged_list[len(merged_list) - len(added_titles):]``
    are exactly the added entries; cmd_import's download-folder check
    (_import_folder_clash) relies on this order.
    """
    merged = list(existing_manga)
    existing_titles = {
        m["title"].lower(): m["title"]
        for m in merged
    }
    state_title_aliases = {}
    added = []
    skipped = []
    for m in imported_manga:
        title = m["title"]
        title_key = title.lower()
        existing_title = existing_titles.get(title_key)
        if existing_title is not None:
            if title != existing_title:
                state_title_aliases[title] = existing_title
            skipped.append(title)
            continue
        merged.append(m)
        existing_titles[title_key] = title
        added.append(title)
    return merged, added, skipped, state_title_aliases


def _import_folder_clash(manga_list, first_new=0):
    """Error text when an entry the import adds would share a download
    folder with another entry of the resulting ``manga_list``, else None
    (issue #246).

    Entries from index ``first_new`` on are the imported ones; clashes
    only among the entries before it were already tracked and are left
    alone. Titles like "A:B" and "AB", or "x" and "X" in a replaced list,
    would write their chapter files into one folder and overwrite each
    other.
    """
    from .downloader import _download_folder_key
    seen = {}
    for index, entry in enumerate(manga_list):
        title = entry.get("title", "")
        key = _download_folder_key(title)
        if key in seen and index >= first_new:
            return (
                f"[red]Cannot import:[/red] '{_esc(seen[key])}' and "
                f"'{_esc(title)}' would use the same download folder; rename "
                "one first. Nothing was changed."
            )
        seen.setdefault(key, title)
    return None


def cmd_import(args):
    """Import manga list and download state from JSON.

    Issue #354: ``-`` reads the JSON from stdin, ``--dry-run`` reports
    what would change without writing, and ``--replace`` needs ``--yes``
    or an interactive confirmation. The whole payload is validated
    before config or state is touched.
    """
    # getattr: programmatic callers may pass a Namespace without these flags.
    dry_run = getattr(args, "dry_run", False)
    yes = getattr(args, "yes", False)
    from_stdin = args.file == "-"

    if from_stdin:
        source_label = "stdin"
        try:
            # Decode the bytes as UTF-8 like a file import, not with the
            # console's code page (Windows).
            buffer = getattr(sys.stdin, "buffer", None)
            raw = (buffer.read().decode("utf-8-sig") if buffer is not None
                   else sys.stdin.read())
        except (OSError, UnicodeDecodeError) as exc:
            return _error(f"[red]Cannot import:[/red] {_esc(exc)}")
    else:
        import_path = Path(args.file)
        source_label = str(import_path)
        if not import_path.exists():
            return _error(f"[red]File not found:[/red] {_esc(import_path)}")
        try:
            # utf-8-sig: also accept a backup re-saved with a BOM by an
            # editor such as Windows Notepad.
            with open(import_path, "r", encoding="utf-8-sig") as f:
                raw = f.read()
        except (OSError, UnicodeDecodeError) as exc:
            return _error(f"[red]Cannot import:[/red] {_esc(exc)}")

    try:
        import_data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return _error(f"[red]Cannot import:[/red] invalid JSON in {_esc(source_label)} ({_esc(exc)})")

    try:
        import_data = validate_backup(import_data)
        imported_manga, imported_state = validate_backup_contents(import_data)
    except BackupVersionError as exc:
        return _error(f"[red]Cannot import:[/red] {_esc(exc)}")

    if args.replace:
        current_count = len(config.get("manga", []))
        clash = _import_folder_clash(imported_manga)
        if clash:
            return _error(clash)
        if dry_run:
            console.print(
                f"[cyan]Dry run:[/cyan] would replace {current_count} manga with "
                f"{len(imported_manga)} from {_esc(source_label)} "
                f"(state for {len(imported_state)} titles); nothing was changed"
            )
            return None
        if not yes:
            # stdin already carried the backup, so it can't answer a prompt.
            if from_stdin or not _stdin_is_tty():
                return _non_interactive_error(
                    f"refusing to replace {current_count} manga and all download "
                    "state without confirmation; pass --yes (or --dry-run to preview)"
                )
            if not Confirm.ask(
                    _question(f"Replace all {current_count} manga and download state with "
                              f"{len(imported_manga)} manga from [cyan]{_esc(source_label)}[/cyan]?"),
                    default=False):
                console.print("[yellow]Import cancelled; nothing was changed.[/yellow]")
                return None
        # Full replace
        config.set("manga", imported_manga)
        config.save()
        state.set("manga", imported_state)
        console.print(f"[green]Replaced with {len(imported_manga)} manga from import[/green]")
        return None

    # Merge mode: skip duplicates, merge chapter lists
    merged_manga, added, skipped, state_title_aliases = _plan_import_merge(
        config.get("manga", []), imported_manga,
    )
    # _plan_import_merge appends the added entries after the existing ones.
    clash = _import_folder_clash(merged_manga,
                                 first_new=len(merged_manga) - len(added))
    if clash:
        return _error(clash)

    # Rehearse the state merge before anything is saved (and before a dry
    # run reports success), so a backup that still can't merge with local
    # state fails with nothing written instead of leaving config imported
    # and state not (issue #354).
    try:
        merge_backup_state(
            state.get("manga", {}),
            imported_state,
            title_aliases=state_title_aliases,
        )
    except (TypeError, ValueError, AttributeError) as exc:
        return _error(f"[red]Cannot import:[/red] backup state does not merge with local state ({_esc(exc)})")

    if dry_run:
        console.print(
            f"[cyan]Dry run:[/cyan] {len(added)} added, {len(skipped)} skipped "
            f"(duplicate) from {_esc(source_label)}; nothing was changed"
        )
        for title in added:
            console.print(f"  [green]+[/green] {_esc(title)}")
        for title in skipped:
            console.print(f"  [dim]= {_esc(title)} (already tracked; state merged)[/dim]")
        return None

    config.set("manga", merged_manga)
    config.save()
    state.merge_missing_manga_state(
        imported_state,
        merge_existing_downloaded=True,
        title_aliases=state_title_aliases,
    )

    console.print(f"[green]Imported: {len(added)} added, {len(skipped)} skipped (duplicate)[/green]")


def _chapter_order(item):
    """Sort key for (chapter_number, info) pairs; non-numeric labels first,
    labelled chapters such as "10 Part 1" by their chapter number."""
    return chapter_order_key(item[0])


def _resolve_failed_target(target, recorded=None):
    """Resolve a `failed` TARGET with the same rules as `check -t` (#352).

    `#N` picks the Nth entry in `memanga list`. A title also matches manga
    that are no longer tracked but still have failure or partial records
    (or the titles in ``recorded``, when given), so those records stay
    reachable.

    Returns (title, None), or (None, exit code) after reporting the error.
    """
    manga_list = config.get("manga", [])
    stripped = target.strip()
    if stripped.startswith("#") and _is_ascii_number(stripped[1:]):
        candidates = manga_list
    else:
        tracked = {m["title"].casefold() for m in manga_list}
        if recorded is None:
            recorded = (set(state.get_all_failed_chapters())
                        | set(state.get_all_partial_chapters()))
        recorded = sorted(recorded)
        candidates = list(manga_list) + [
            {"title": t} for t in recorded if t.casefold() not in tracked
        ]
    found, _, matches = _find_manga(target, candidates)
    if not found:
        return None, _target_error(target, matches)
    return found["title"], None


def _collect_retryable(title=None):
    """Failed and accepted-partial records, optionally only those of one
    manga (a title resolved by `_resolve_failed_target`, compared
    case-insensitively).

    Returns (all_failed, all_partials, retryable) where `retryable`
    merges both per manga; a failure record wins over a partial one for
    the same chapter.
    """
    all_failed = state.get_all_failed_chapters()
    all_partials = state.get_all_partial_chapters()

    if title:
        key = title.casefold()
        all_failed = {
            t: chapters for t, chapters in all_failed.items()
            if t.casefold() == key
        }
        all_partials = {
            t: chapters for t, chapters in all_partials.items()
            if t.casefold() == key
        }

    retryable = {}
    for manga_title, chapters in all_failed.items():
        retryable.setdefault(manga_title, {}).update(chapters)
    for manga_title, chapters in all_partials.items():
        bucket = retryable.setdefault(manga_title, {})
        for chapter_num, info in chapters.items():
            if chapter_num in bucket:
                continue
            bucket[chapter_num] = {
                **info,
                "partial": True,
                "error": "Accepted partial download",
            }
    return all_failed, all_partials, retryable


def _failed_payload(retryable, title_filter=None) -> Dict[str, Any]:
    """`failed --json` payload: one flat entry per retryable chapter,
    sorted by manga title then chapter number."""
    chapters = []
    for manga_title, records in sorted(retryable.items()):
        for chapter_num, info in sorted(records.items(), key=_chapter_order):
            is_partial = bool(info.get("partial")) or "accepted_at" in info
            chapters.append({
                "title": manga_title,
                "chapter": chapter_num,
                "status": "partial" if is_partial else "failed",
                "recorded_at": (info.get("accepted_at") if is_partial else info.get("failed_at")) or None,
                "source": info.get("source") or None,
                "failed_pages": list(info.get("failed_pages") or []),
                "total_pages": (info.get("total_pages") or None) if is_partial else None,
                "attempts": None if is_partial else info.get("attempts", 1),
                "error": None if is_partial else (info.get("error") or None),
            })
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "title_filter": title_filter or None,
        "count": len(chapters),
        "chapters": chapters,
    }


def _primary_chapters(src, with_refusal=False):
    """Chapters listed on a manga's primary source ``src``, by number.
    Empty when the listing fails, so `failed retry` falls back to the
    backup sources.

    With ``with_refusal``, returns ``(chapters, refusal)``: ``refusal`` is
    ``(host, seconds)`` when the listing failed because the source asked
    us to wait, else None."""
    from .scrapers.base import request_scope

    chapters = {}
    with request_scope() as scope:
        try:
            with asking(src["source"]):
                scraper = get_scraper(src["source"])
            _configure_mangadex(scraper, state)
            with asking(src["source"]):
                # Reading the entries stays inside the guard: a listing whose
                # entries are not Chapter objects (some scrapers return dicts)
                # counts as failed, so retry still reaches the backup sources.
                for ch in scraper.get_chapters(src["url"]):
                    # The first listing of a number wins, as before.
                    chapters.setdefault(ch.number, ch)
        except SourceFailed:
            chapters = {}
            refusal = scope.refusals[-1] if scope.refusals else None
        else:
            refusal = None
    if with_refusal:
        return chapters, refusal
    return chapters


def _failed_action(args) -> str:
    """`list`, `retry` or `clear`: the subcommand, else the legacy
    `--clear`/`--retry` alias (`--clear` wins, as it always did)."""
    action = getattr(args, "failed_action", None)
    if action:
        return action
    if getattr(args, "clear", False):
        return "clear"
    if getattr(args, "retry", False):
        return "retry"
    return "list"


def cmd_failed(args):
    """List, retry or clear chapters that failed or were accepted as partial.

    Actions (#352): `failed [list]`, `failed retry` and `failed clear`, each
    with an optional TARGET resolved like `check -t`. `--retry` and
    `--clear` remain aliases of the subcommands.
    """
    action = _failed_action(args)
    target = getattr(args, "target", None) or getattr(args, "title", None)
    title = None
    if target:
        title, error = _resolve_failed_target(target)
        if error:
            return error
    all_failed, all_partials, retryable = _collect_retryable(title)

    if getattr(args, "json", False):
        # retry/clear are rejected with --json at parse time.
        _print_json(_failed_payload(retryable, target))
        return

    if not retryable:
        console.print("[dim]No failed or partial chapters recorded.[/dim]")
        return

    table = _table(
        title="Retryable Chapter Downloads",
        box=box.ROUNDED,
        show_lines=True,
    )
    table.add_column("Manga", style="cyan bold")
    table.add_column("Chapter", style="yellow", justify="center")
    table.add_column("Status", justify="center")
    table.add_column("Recorded At", style="dim")
    table.add_column("Source", style="green")
    table.add_column("Pages Missing", justify="center")
    table.add_column("Attempts", justify="center")
    table.add_column("Reason", style="red", no_wrap=False, max_width=40)

    for manga_title, chapters in sorted(retryable.items()):
        for chapter_num, info in sorted(chapters.items(), key=_chapter_order):
            is_partial = bool(info.get("partial")) or "accepted_at" in info
            recorded_at = (
                info.get("accepted_at") if is_partial else info.get("failed_at", "")
            )[:16].replace("T", " ")
            pages = info.get("failed_pages", [])
            pages_str = str(pages) if pages else "—"
            table.add_row(
                _esc(manga_title),
                _esc(chapter_num),
                "partial" if is_partial else "failed",
                _esc(recorded_at),
                _esc(info.get("source", "?")),
                _esc(pages_str),
                "—" if is_partial else _esc(info.get("attempts", 1)),
                _esc(info.get("error", "")),
            )

    console.print(table)
    console.print()

    if action == "clear":
        for manga_title, chapters in all_failed.items():
            for chapter_num in list(chapters):
                state.clear_failed_chapter(manga_title, chapter_num)
        for manga_title, chapters in all_partials.items():
            for chapter_num in list(chapters):
                state.clear_partial_chapter(manga_title, chapter_num)
        if title:
            console.print(f"[green]Cleared failure and partial records for {_esc(title)}.[/green]")
        else:
            console.print("[green]Cleared all failure and partial records.[/green]")
        return

    if action == "retry":
        manga_list = config.get("manga", [])
        manga_by_title = {m["title"]: m for m in manga_list}
        # Retries go through the same chapter pipeline as `check` (#352, #222).
        pipeline = _chapter_pipeline()
        retried = 0
        succeeded = 0
        undelivered = 0
        # Records left untried because their source asked us to wait;
        # they keep their failed/partial records for the next retry.
        deferred = 0
        deferred_hosts = set()

        for manga_title, chapters in retryable.items():
            manga = manga_by_title.get(manga_title)
            if not manga:
                _diagnostic(
                    logging.WARNING,
                    f"  [yellow]Manga not found in config: {_esc(manga_title)}[/yellow]",
                    "Manga not found in config: %s", manga_title,
                )
                # Unretryable records still count as unrecovered (#239).
                retried += len(chapters)
                continue

            sources = _get_sources_from_manga(manga)
            # One primary listing per manga, not per failed chapter (#222).
            src = sources[0] if sources else None
            primary, refusal = (_primary_chapters(src, with_refusal=True)
                                if src and chapters else ({}, None))
            if refusal is not None:
                # The primary asked us to wait: no backup hunt, nothing
                # more sent to it for this manga.
                deferred += len(chapters)
                deferred_hosts.add(refusal[0])
                _diagnostic(
                    logging.WARNING,
                    f"  [yellow]{_esc(refusal[0])} asked to wait; "
                    f"{len(chapters)} chapter(s) of {_esc(manga_title)} "
                    "left for a later retry[/yellow]",
                    "%s asked to wait; %d chapter(s) of %s left for a later retry",
                    refusal[0], len(chapters), manga_title,
                )
                continue

            ordered = sorted(chapters.items(), key=_chapter_order)
            for position, (chapter_num, info) in enumerate(ordered):
                if not sources:
                    _diagnostic(
                        logging.WARNING,
                        f"  [yellow]No source to retry Chapter {_esc(chapter_num)} of {_esc(manga_title)}[/yellow]",
                        "No source to retry Chapter %s of %s",
                        chapter_num, manga_title,
                    )
                    retried += 1
                    continue

                ch_obj = primary.get(chapter_num)
                if not ch_obj:
                    _diagnostic(
                        logging.WARNING,
                        f"  [yellow]Could not find Chapter {_esc(chapter_num)} of {_esc(manga_title)} on primary source[/yellow]",
                        "Could not find Chapter %s of %s on primary source",
                        chapter_num, manga_title,
                    )
                    # Try backup directly
                    ch_obj = _find_chapter_on_backup(manga, chapter_num, state)
                    if not ch_obj:
                        _diagnostic(
                            logging.ERROR,
                            f"  [red]Chapter {_esc(chapter_num)} not found on any source[/red]",
                            "Chapter %s of %s not found on any source",
                            chapter_num, manga_title,
                        )
                        retried += 1
                        continue
                else:
                    ch_obj = ChapterWithSource(ch_obj, src["source"], src["url"], is_backup=False)

                console.print(f"  [dim]Retrying {_esc(manga_title)} Chapter {_esc(chapter_num)}...[/dim]")
                try:
                    outcome = _process_chapter(pipeline, manga, ch_obj)
                except SourceUnavailableError as e:
                    # Nothing recorded: the failed/partial records stay.
                    left = len(ordered) - position
                    deferred += left
                    deferred_hosts.add(e.host or manga_title)
                    _diagnostic(
                        logging.WARNING,
                        f"  [yellow]└─ {_esc(e)}; {left} chapter(s) of "
                        f"{_esc(manga_title)} left for a later retry[/yellow]",
                        "%s: %s; %d chapter(s) left for a later retry",
                        manga_title, e, left,
                    )
                    break
                retried += 1
                # Saved again as a partial is not a recovery: the record stays.
                if outcome.status is ChapterStatus.COMPLETE:
                    succeeded += 1
                if outcome.delivery is DeliveryStatus.FAILED:
                    undelivered += 1

        console.print()
        summary = f"Retry summary: {succeeded}/{retried} chapters recovered"
        if deferred:
            summary += f", {deferred} deferred (source asked to wait)"
        console.print(f"[green]{summary}[/green]")
        _warn_undelivered(undelivered)
        _warn_deferred(deferred, deferred_hosts)
        if succeeded < retried or undelivered or deferred:
            return EXIT_PARTIAL


def _local_time_text(value) -> str:
    """``YYYY-MM-DD HH:MM`` in local time; delivery records store UTC
    (legacy records a naive local time, shown as written)."""
    text = str(value or "")
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return text[:16].replace("T", " ")
    if when.tzinfo is not None:
        when = when.astimezone()
    return when.strftime("%Y-%m-%d %H:%M")


_KINDLE_NOT_SET_UP = (
    "[red]Kindle delivery is not set up: the delivery mode must be "
    "'email' with a Kindle address. See 'memanga config email'.[/red]"
)


@dataclass(frozen=True)
class _SendItem:
    """One chapter of `send TARGET CHAPTER...` (issue #355)."""

    chapter: str
    path: Optional[Path]
    # Why it can't be sent, or None.
    problem: Optional[str]
    # The title its undelivered record is kept under (#360), or None.
    record_title: Optional[str] = None


def _undelivered_records(title: str) -> Dict[str, Any]:
    """Undelivered records of ``title`` by chapter, as (record title,
    record). Records match the tracked title in any case, like
    `send --pending TARGET`; one under the exact title wins."""
    key = title.casefold()
    pending = state.failures.get_all_undelivered()
    records = {}
    for record_title in sorted(pending, key=lambda t: t != title):
        if record_title.casefold() != key:
            continue
        for chapter, info in pending[record_title].items():
            records.setdefault(str(chapter), (record_title, info))
    return records


def _send_item(manga, chapter: str, record, known) -> _SendItem:
    """The file to send for ``chapter`` of ``manga`` (issue #355).

    A chapter on the undelivered list uses its record's file, as
    `send --pending` does. Any other is looked up only in the manga's
    download folder (see find_chapter_downloads), never under a name
    that could belong to another of the ``known`` chapters; a copy in a
    format Kindle accepts wins over one it doesn't. Raises
    UnsafeDownloadPathError when that folder can't be used safely.
    """
    from .downloader.folders import find_chapter_downloads

    if record is not None:
        record_title, info = record
        recorded = str(info.get("path") or "")
        path = Path(recorded) if recorded else None
        problem = saved_file_problem(recorded)
        if path is not None and problem is None:
            problem = kindle_file_error(path)
        return _SendItem(chapter, path, problem, record_title)

    title = manga["title"]
    key = title.casefold()
    recorded, claimed = [], []
    for entry in state.get_download_history(limit=state.activity.MAX_DOWNLOADS):
        if str(entry.get("title", "")).casefold() != key or not entry.get("path"):
            continue
        if str(entry.get("chapter")) == chapter:
            recorded.append(str(entry["path"]))
        else:
            claimed.append(str(entry["path"]))
    sources = [src.get("source") for src in _get_sources_from_manga(manga)]
    sources.append(manga.get("source"))
    lookup = dict(
        templates=[config.delivery.naming_template],
        sources=[s for s in sources if isinstance(s, str) and s],
        recorded=recorded,
    )
    candidates = find_chapter_downloads(
        config.download_dir, title, chapter,
        others=known, claimed=claimed, **lookup)
    if not candidates:
        shared = find_chapter_downloads(config.download_dir, title, chapter,
                                        **lookup)
        if shared:
            return _SendItem(
                chapter, shared[0],
                "The saved file's name could also belong to another chapter, "
                "so it is not sent")
        return _SendItem(chapter, None,
                         "No saved file was found in the download folder")
    for path in candidates:
        if kindle_file_error(path) is None:
            return _SendItem(chapter, path, None)
    return _SendItem(chapter, candidates[0], kindle_file_error(candidates[0]))


def _send_chapters(args):
    """`send TARGET CHAPTER...`: send saved chapters to Kindle (#355).

    Every CHAPTER must name a downloaded chapter (or one on the
    undelivered list) of the tracked TARGET, and Kindle delivery must be
    on for it, before anything is sent. A chapter whose file is missing
    or in a format Kindle doesn't accept is reported while the others
    are still sent. Sending several chapters asks first, unless --yes;
    --dry-run only shows what would be sent and writes nothing. Chapters
    are sent again even when an earlier send worked, and nothing is
    downloaded.
    """
    from .downloader import UnsafeDownloadPathError

    manga_list = config.get("manga", [])
    if not manga_list:
        return _error("[yellow]No manga tracked.[/yellow]")
    manga, _, candidates = _find_manga(args.target, manga_list)
    if not manga:
        return _target_error(args.target, candidates)
    title = manga["title"]

    records = _undelivered_records(title)
    known = [str(ch) for ch in state.get_downloaded_chapters(title)] + list(records)
    chapters, unknown, ambiguous = _chapter_lookup(args.chapters, known)
    if unknown or ambiguous:
        for token in unknown:
            err_console.print(
                f"[red]Not downloaded:[/red] {_esc(token)} is not a downloaded "
                f"chapter of {_esc(title)}"
            )
        for token, matches in ambiguous.items():
            err_console.print(
                f"[red]Ambiguous chapter:[/red] {_esc(token)} matches "
                f"{_chapter_list_text(matches)}; give the exact label"
            )
        err_console.print("[dim]Nothing was sent.[/dim]")
        return EXIT_ERROR

    pipeline = _chapter_pipeline()
    if not pipeline.delivers_to_kindle():
        return _error(_KINDLE_NOT_SET_UP)
    if not pipeline.delivers_to_kindle(manga):
        quoted = _esc(_quoted_title(title))
        return _error(
            f"[red]Kindle delivery is off for {_esc(title)}.[/red] Turn it on "
            f"with 'memanga update {quoted} --kindle'."
        )

    try:
        items = [_send_item(manga, ch, records.get(ch), known) for ch in chapters]
    except (UnsafeDownloadPathError, OSError) as e:
        return _error(
            f"[red]Refusing to send from the download folder of "
            f"{_esc(title)}:[/red] {_esc(e)}"
        )
    # A chapter on the undelivered list is always tried, so its record
    # counts the attempt as `send --pending` would.
    to_send = [item for item in items if item.record_title or not item.problem]
    ask = len(to_send) > 1 and not args.yes and not args.dry_run
    if ask and not _stdin_is_tty():
        return _non_interactive_error(
            f"refusing to send {len(to_send)} chapters of '{title}' without "
            "confirmation; pass --yes (or --dry-run to preview)"
        )

    table = _table(
        title=f"Send to Kindle: {_esc(title)}",
        box=box.ROUNDED,
        show_lines=True,
    )
    table.add_column("Chapter", style="yellow", justify="center")
    table.add_column("File", style="green", no_wrap=False, max_width=50)
    table.add_column("Status", no_wrap=False, max_width=50)
    for item in items:
        if item.problem:
            status = f"[red]{_esc(item.problem)}[/red]"
        elif item.record_title:
            status = "ready (not sent to Kindle yet)"
        else:
            status = "ready"
        table.add_row(_esc(item.chapter),
                      _esc(item.path.name if item.path else "—"), status)
    console.print(table)
    console.print()

    problems = sum(1 for item in items if item.problem)
    if args.dry_run:
        console.print(
            f"Dry run: {len(items) - problems}/{len(items)} chapter(s) would be "
            "sent to Kindle; nothing was sent"
        )
        return EXIT_PARTIAL if problems else None

    if ask and not Confirm.ask(_question(
            f"Send {len(to_send)} chapters of [cyan]{_esc(title)}[/cyan] to Kindle?")):
        return None

    sent = 0
    for item in items:
        console.print(f"  [dim]{_esc(title)} Chapter {_esc(item.chapter)}[/dim]")
        if item.problem and not item.record_title:
            _diagnostic(
                logging.ERROR,
                f"     [red]Not sent: {_esc(item.problem)}[/red]",
                "Chapter %s of %s not sent: %s", item.chapter, title, item.problem,
            )
            continue
        try:
            if item.record_title:
                status = pipeline.redeliver(item.record_title, item.chapter, manga)
            else:
                status = pipeline.send_saved(title, item.chapter, item.path, manga)
        finally:
            # Like `check` (#230): a send that went out must stay recorded.
            _checkpoint_state()
        if status is DeliveryStatus.SENT:
            sent += 1

    console.print()
    console.print(f"[green]Send summary: {sent}/{len(items)} chapters sent to Kindle[/green]")
    if sent < len(items):
        return EXIT_PARTIAL


def cmd_send(args):
    """Send saved chapters to Kindle again (issues #360, #355).

    `send TARGET CHAPTER...` sends chapters of a tracked manga that are
    already saved; see `_send_chapters`. `send --pending [TARGET]` resends
    every chapter whose Kindle delivery failed, through the same delivery
    step as `check`, so delete-after-send still only removes a file once
    it was sent. `--list` only lists them and `--clear` forgets the
    records; the files stay on disk.
    """
    if not args.pending:
        return _send_chapters(args)
    pending = state.failures.get_all_undelivered()
    title = None
    if args.target:
        title, error = _resolve_failed_target(args.target, recorded=set(pending))
        if error:
            return error
        key = title.casefold()
        pending = {t: chapters for t, chapters in pending.items()
                   if t.casefold() == key}

    if not pending:
        console.print("[dim]No chapters are waiting to be sent to Kindle.[/dim]")
        return

    table = _table(
        title="Not Sent to Kindle",
        box=box.ROUNDED,
        show_lines=True,
    )
    table.add_column("Manga", style="cyan bold")
    table.add_column("Chapter", style="yellow", justify="center")
    table.add_column("Failed At", style="dim")
    table.add_column("Attempts", justify="center")
    table.add_column("File", style="green", no_wrap=False, max_width=40)
    table.add_column("Reason", style="red", no_wrap=False, max_width=40)
    for manga_title, chapters in sorted(pending.items()):
        for chapter_num, info in sorted(chapters.items(), key=_chapter_order):
            table.add_row(
                _esc(manga_title),
                _esc(chapter_num),
                _esc(_local_time_text(info.get("failed_at"))),
                _esc(info.get("attempts", 1)),
                _esc(Path(str(info.get("path") or "")).name or "—"),
                _esc(info.get("error", "")),
            )
    console.print(table)
    console.print()

    if args.list:
        return

    if args.clear:
        for manga_title, chapters in pending.items():
            for chapter_num in list(chapters):
                state.failures.clear_undelivered(manga_title, chapter_num)
        target_text = f" for {_esc(title)}" if title else ""
        console.print(f"[green]Cleared the Kindle delivery records{target_text}; "
                      "the files stay on disk.[/green]")
        return

    pipeline = _chapter_pipeline()
    if not pipeline.delivers_to_kindle():
        return _error(_KINDLE_NOT_SET_UP)

    # Records are keyed by the title they were saved under, which may
    # differ in case from the tracked entry (targets match that way too).
    tracked = config.get("manga", [])
    manga_by_title = {m["title"]: m for m in tracked}
    manga_by_key = {}
    for m in tracked:
        manga_by_key.setdefault(m["title"].casefold(), m)
    sent = 0
    attempted = 0
    opted_out = 0
    for manga_title, chapters in sorted(pending.items()):
        manga = (manga_by_title.get(manga_title)
                 or manga_by_key.get(manga_title.casefold()))
        if manga is not None and not pipeline.delivers_to_kindle(manga):
            # The manga opted out of Kindle delivery (#341): nothing is
            # sent and its records stay until the user decides.
            quoted = _esc(_quoted_title(manga_title))
            console.print(
                f"  [dim]Skipped {_esc(manga_title)}: Kindle delivery is off for "
                f"this manga ({len(chapters)} chapter(s) kept). Turn it on with "
                f"'memanga update {quoted} --kindle' or forget them with "
                f"'memanga send --pending --clear {quoted}'.[/dim]",
                soft_wrap=True,
            )
            opted_out += len(chapters)
            continue
        if manga is None and not pipeline.delivers_to_kindle({}):
            # Issue #345: no longer tracked, so never turned on, and only
            # manga turned on are sent.
            quoted = _esc(_quoted_title(manga_title))
            console.print(
                f"  [dim]Skipped {_esc(manga_title)}: not in the library and "
                f"Kindle delivery applies only to manga turned on "
                f"({len(chapters)} chapter(s) kept). Send them with "
                f"'memanga config set email.kindle_scope all' or forget them "
                f"with 'memanga send --pending --clear {quoted}'.[/dim]",
                soft_wrap=True,
            )
            opted_out += len(chapters)
            continue
        for chapter_num in sorted(chapters, key=chapter_order_key):
            console.print(f"  [dim]{_esc(manga_title)} Chapter {_esc(chapter_num)}[/dim]")
            attempted += 1
            try:
                status = pipeline.redeliver(manga_title, chapter_num, manga)
            finally:
                # Like `check` (#230): a send that went out must stay recorded.
                _checkpoint_state()
            if status is DeliveryStatus.SENT:
                sent += 1

    console.print()
    console.print(f"[green]Send summary: {sent}/{attempted} chapters sent to Kindle[/green]")
    if opted_out:
        console.print(f"[dim]{opted_out} chapter(s) skipped: Kindle delivery is "
                      "not on for their manga[/dim]")
    if sent < attempted:
        return EXIT_PARTIAL


# Doctor and setup status: a word, so it never depends on colour alone;
# the same in plain output (issue #226).
_DOCTOR_LABELS = {
    doctor.OK: "[green]OK[/green]",
    doctor.WARNING: "[yellow]WARN[/yellow]",
    doctor.FAIL: "[red]FAIL[/red]",
    doctor.SKIP: "[dim]SKIP[/dim]",
}


def cmd_doctor(args):
    """Diagnose common setup and runtime problems (issue #250).

    Exit code: 0 when no selected check failed, 1 when one did (or,
    with --strict, when one warned). Usage errors exit 2 via argparse.
    """
    only = set(args.check) if args.check else None

    def run():
        return doctor.run_checks(
            config, state, only=only,
            smtp=args.smtp, launch_browsers=args.launch_browsers,
        )

    if args.json:
        results = run()
        _print_json(doctor.build_report(results))
        return doctor.exit_code(results, strict=args.strict)

    with console.status("[dim]Running checks...[/dim]"):
        results = run()

    table = _table(title="MeManga Doctor", box=box.SIMPLE, show_header=False)
    table.add_column()
    table.add_column(style="cyan")
    table.add_column(no_wrap=False)
    for r in results:
        message = _esc(r.message)
        if r.status == doctor.SKIP:
            message = f"[dim]{message}[/dim]"
        table.add_row(_DOCTOR_LABELS[r.status], _esc(r.name), message)
    console.print(table)

    report = doctor.build_report(results)
    counts = report["summary"]
    summary = (f"{counts['ok']} ok · {counts['warning']} warning · "
               f"{counts['fail']} failed · {counts['skip']} skipped")
    if report["status"] == doctor.FAIL:
        console.print(f"[red]Problems found[/red] [dim]({summary})[/dim]")
    elif report["status"] == doctor.WARNING:
        console.print(f"[yellow]Healthy with warnings[/yellow] [dim]({summary})[/dim]")
    else:
        console.print(f"[green]All checks passed[/green] [dim]({summary})[/dim]")
    return doctor.exit_code(results, strict=args.strict)


def cmd_setup(args):
    """Prepare a first run (issue #217); safe to repeat.

    Exit code: 0 when every step is done, 1 when one still needs the
    user (the message says what to run).
    """
    from . import first_run

    def report(result):
        console.print(f"{_DOCTOR_LABELS[result.status]} [cyan]{_esc(result.name)}[/cyan]: "
                      f"{_esc(result.message)}")

    def confirm(question):
        try:
            return Confirm.ask(_question(_esc(question)), default=True)
        except EOFError:
            # The input ended (Ctrl+D, or Ctrl+Z then Enter on Windows): no.
            console.print()
            return False

    def notify(text):
        console.print(f"[dim]{_esc(text)}[/dim]")

    console.print("[bold]MeManga setup[/bold]")
    results = first_run.run_setup(
        config, report=report,
        install=args.install_browsers, can_prompt=_stdin_is_tty(),
        confirm=confirm, notify=notify,
    )
    if doctor.overall_status(results) == doctor.FAIL:
        console.print("[red]Setup is not complete.[/red] Fix the items above, "
                      "then run 'memanga setup' again.")
        return EXIT_ERROR
    console.print("[green]Setup complete.[/green] Next: 'memanga add -i' to track "
                  "a manga, 'memanga check' for new chapters, 'memanga --help' for "
                  "every command.")
    return EXIT_OK


def cmd_tui(args):
    """The interactive menu (`memanga` or `memanga tui` on a terminal);
    see cli_tui."""
    if not _stdin_is_tty():
        return _non_interactive_error(
            "the interactive menu needs a terminal; run a subcommand instead (see `memanga --help`)"
        )
    from . import cli_tui
    return cli_tui.run()


def cmd_tracker(args):
    """`memanga tracker status|connect|disconnect|import|link|unlink|sync`;
    see cli_trackers."""
    from . import cli_trackers
    return cli_trackers.cmd_tracker(args)


def cmd_completion(args):
    """Print a shell completion script built from the parser (#248).

    Written with sys.stdout, not Rich, so the script is never wrapped
    or styled.
    """
    sys.stdout.write(completion.script(args.shell, build_parser()))
    return EXIT_OK


# ============================================================================
# Main Entry Point
# ============================================================================

def main():
    # Issue #244: the config directory lock outlives _main() so the
    # interrupt handlers below still save state while holding it.
    try:
        _run_main()
    finally:
        _release_config_lock()


def _run_main():
    # Issue #239: handled here, not under __main__, so `python -m memanga`
    # and the installed `memanga` script also exit 130 without a traceback.
    try:
        _main()
    except KeyboardInterrupt:
        _flush_state_on_interrupt()
        err_console.print("\n[dim]Interrupted.[/dim]")
        sys.exit(EXIT_INTERRUPTED)
    except EOFError:
        # A question was waiting and the input ended (Ctrl+D, or Ctrl+Z then
        # Enter on Windows). Ends the command as Ctrl+C does, with exit 1.
        logger.debug("Input ended at a question", exc_info=True)
        _flush_state_on_interrupt()
        console.print()
        sys.stdout.flush()
        sys.stderr.write(INPUT_CLOSED_MESSAGE + "\n")
        sys.exit(EXIT_ERROR)
    except TerminationRequested:
        _flush_state_on_interrupt()
        err_console.print("\n[dim]Terminated.[/dim]")
        sys.exit(EXIT_TERMINATED)
    except StateCheckpointError as e:
        stopped = ("Stopped: nothing more is downloaded or sent while "
                   "results can't be recorded.")
        _diagnostic(
            logging.ERROR,
            f"[red]Could not save state: {_esc(e)}[/red]\n[red]{stopped}[/red]",
            "Could not save state: %s. %s", e, stopped,
        )
        sys.exit(EXIT_ERROR)
    except SaveError as e:
        # Issue #243: a failed config/state save (full disk, permissions)
        # ends the command with a message instead of a traceback.
        reason = e.error.strerror or e.error
        advice = ("and its backup were not changed by this save. Free up "
                  "disk space or check the folder's permissions, then retry.")
        _diagnostic(
            logging.ERROR,
            f"[red]Could not save {_esc(e.path.name)}: {_esc(reason)}[/red]\n"
            f"[red]{_esc(e.path)} {advice}[/red]",
            "Could not save %s: %s. %s %s", e.path.name, reason, e.path, advice,
        )
        sys.exit(EXIT_ERROR)


class TerminationRequested(BaseException):
    """Raised by the CLI's SIGTERM handler (issue #230).

    A BaseException, like KeyboardInterrupt, so the commands' ``except
    Exception`` handlers let it through to main(), which saves state.
    """


def _raise_termination(signum, frame):
    raise TerminationRequested(signum)


@contextmanager
def _sigterm_as_shutdown():
    """Turn SIGTERM into TerminationRequested while a CLI command runs.

    Python's default SIGTERM action exits without cleanup, so a cron
    `timeout` or a service stop lost state not yet written (issue #230).
    Only the main thread may install handlers, and the GUI never runs
    under this, so Qt keeps its own shutdown. The previous handler is
    restored afterwards.
    """
    if (not hasattr(signal, "SIGTERM")
            or threading.current_thread() is not threading.main_thread()):
        yield
        return
    previous = signal.signal(signal.SIGTERM, _raise_termination)
    try:
        yield
    finally:
        # None: the handler wasn't installed from Python.
        signal.signal(signal.SIGTERM,
                      signal.SIG_DFL if previous is None else previous)


def _flush_state_on_interrupt():
    """Persist state marked dirty before Ctrl-C (issue #234) or SIGTERM
    (issue #230).

    Each finished chapter is already checkpointed; this keeps whatever
    else was marked dirty before the signal (e.g. notifications). Best effort:
    a failed write must not replace the interrupt with a traceback.
    """
    if state is None:
        return
    try:
        state.flush()
    except (OSError, StateError) as e:
        _diagnostic(logging.WARNING,
                    f"[yellow]Could not save state: {_esc(e)}[/yellow]",
                    "Could not save state: %s", e)


def _subparser(parser, name):
    """Return the subcommand parser registered under ``name``."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices[name]
    raise KeyError(name)


def build_parser() -> argparse.ArgumentParser:
    """Build the `memanga` argument parser (also used for completion)."""
    _cli_only = bool(os.environ.get("MEMANGA_CLI_ONLY"))

    _epilog = """
Examples:
  memanga list                          # Show tracked manga
  memanga add -i                        # Add manga interactively
  memanga add -t "Solo Leveling" -u URL # Add manga directly
  memanga search "Blue Lock"            # Find a manga across sources
  memanga check                         # Check for new chapters
  memanga check "Solo Leveling"         # Check one manga (same as -t)
  memanga check --download              # Download new chapters, no prompts
  memanga check --dry-run               # Only list new chapters
  memanga send "Solo Leveling" 12       # Send a downloaded chapter to Kindle
  memanga send --pending                # Resend chapters Kindle never got
  memanga edit "#1" --status on-hold    # Change a manga's status
  memanga read "Solo Leveling" 1 2      # Mark chapters read (unread undoes)
  memanga path "Solo Leveling"          # Print its download folder
  memanga open "Solo Leveling"          # Open its download folder
  memanga setup                         # Prepare a first run (browsers too)
  memanga doctor                        # Diagnose setup problems
  memanga tracker connect anilist       # Connect your AniList account
  memanga cron install                  # Set up daily checks
  memanga watch --every 6h              # Check every 6 hours (Docker)
  memanga config                        # Configure settings
  memanga config set KEY VALUE          # Change one setting
  memanga --config-dir DIR status       # Use another config directory
  memanga completion bash               # Print a shell completion script
"""
    if not _cli_only:
        _epilog += "  memanga --gui                         # Launch graphical interface\n"

    # A fixed prog keeps usage and error lines stable under both the
    # `memanga` script and `python -m memanga` (issue #248).
    parser = argparse.ArgumentParser(
        prog="memanga",
        description="MeManga: track manga and download new chapters.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_epilog,
    )
    parser.add_argument(
        "-V", "--version", action="version", version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--config-dir", metavar="DIR",
        help=f"Use DIR for config.yaml and state.json"
             f"{'' if _cli_only else ', also with --gui'} "
             f"(default: ${CONFIG_DIR_ENV} or the platform config folder). "
             "Goes before the command.",
    )
    # In CLI-only Docker images (MEMANGA_CLI_ONLY=1) Qt is not installed;
    # suppress the flag from help and reject it at runtime with a clear message.
    parser.add_argument(
        "--gui",
        action="store_true",
        help=(argparse.SUPPRESS if _cli_only else
              "Launch the graphical user interface (needs the gui extra)"),
    )
    # Issue #226: output and logging. Like --config-dir these go before
    # the command; `check -q` keeps its own meaning (never prompt).
    verbosity = parser.add_mutually_exclusive_group()
    verbosity.add_argument(
        "-v", "--verbose", action="count", default=0,
        help="Show more diagnostics on stderr (-v progress, -vv debug). "
             f"Overrides ${LOG_LEVEL_ENV}. Goes before the command.",
    )
    verbosity.add_argument(
        "-q", "--quiet", dest="log_quiet", action="store_true",
        help="Hide warning, progress and debug diagnostics; errors still "
             f"show. Overrides ${LOG_LEVEL_ENV}. Goes before the command.",
    )
    parser.add_argument(
        "--plain", action="store_true",
        help="Plain text output: no colour, emoji, borders or line wrapping "
             "(automatic when output is not a terminal). Goes before the "
             "command.",
    )
    parser.add_argument(
        "--log-file", action="store_true",
        help=f"Also write diagnostics to {LOG_FILE_NAME} in the config "
             "directory (rotated, with timestamps). Goes before the command.",
    )
    
    subparsers = parser.add_subparsers(dest="command", title="commands")
    
    # list
    p_list = subparsers.add_parser("list", aliases=["ls"], help="List tracked manga")
    p_list.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    p_list.add_argument("--status", action="append", choices=VALID_STATUSES,
                        help="Only show manga with this status (repeat for several)")
    p_list.add_argument("--sort", choices=LIST_SORT_KEYS, default=DEFAULT_LIST_SORT,
                        help=f"Sort order (default: {DEFAULT_LIST_SORT}, the order manga were added). "
                             "Ties keep list order; # stays the list number for #N")
    p_list.add_argument("--reverse", action="store_true",
                        help="Reverse the sort; manga with no numeric last chapter "
                             "or an unknown status stay last")
    p_list.set_defaults(func=cmd_list)
    
    # add
    p_add = subparsers.add_parser("add", help="Add a manga to track")
    p_add.add_argument("-t", "--title", help="Manga title")
    p_add.add_argument("-u", "--url", help="Primary source URL")
    p_add.add_argument("-b", "--backup", help="Backup source URL")
    p_add.add_argument("--fallback-days", type=_non_negative_int_arg,
                       help="Days to wait before using the backup (0 or more; "
                            f"default: {DEFAULT_FALLBACK_DELAY_DAYS}); needs --backup")
    p_add.add_argument("--status", choices=VALID_STATUSES,
                       help="Initial status (default: reading)")
    p_add.add_argument("--mode", choices=["auto", "manual"],
                       help="Desktop-app download mode (default: auto)")
    p_add_kindle = p_add.add_mutually_exclusive_group()
    p_add_kindle.add_argument("--kindle", dest="send_to_kindle", action="store_const", const=True,
                              help="Turn the desktop app's per-manga Kindle toggle on "
                                   "(without either flag, email.kindle_scope decides)")
    p_add_kindle.add_argument("--no-kindle", dest="send_to_kindle", action="store_const", const=False,
                              help="Turn the desktop app's per-manga Kindle toggle off")
    p_add.add_argument("-i", "--interactive", action="store_true",
                       help="Interactive mode (--status, --mode and --kindle/--no-kindle still apply)")
    p_add.add_argument("-f", "--force", "-y", "--yes", dest="force", action="store_true",
                       help="Add even if the source might be unsupported or a similar title is tracked")
    p_add.set_defaults(func=cmd_add)
    
    # remove
    p_remove = subparsers.add_parser("remove", aliases=["rm"], help="Remove a manga")
    p_remove.add_argument("target", help="Manga title, or #N for its number in 'memanga list'")
    p_remove.add_argument("-y", "--yes", action="store_true",
                          help="Skip the removal confirmation only (never purges history or deletes files)")
    # --purge is the pre-#349 spelling, kept as an alias.
    p_remove.add_argument("--purge-history", "--purge", dest="purge_history", action="store_true",
                          help="Also remove its download history")
    files_group = p_remove.add_mutually_exclusive_group()
    files_group.add_argument("--keep-files", action="store_true",
                             help="Keep its downloaded files (default; skips the interactive prompt)")
    files_group.add_argument("--delete-files", action="store_true",
                             help="Also delete its download folder (<download dir>/<title>)")
    p_remove.set_defaults(func=cmd_remove)

    # edit
    # Issue #350: only the fields given are changed. Issue #348: `edit` is
    # the command name, `update` stays an alias.
    p_update = subparsers.add_parser(
        "edit", aliases=["update"],
        help="Edit a manga's sources, title, status, mode, Kindle toggle or fallback delay",
        description="Change only the fields given; everything else is kept. Output format "
                    "is global (memanga config, or check --format); there is no per-manga format.",
    )
    p_update.add_argument("target", help="Manga title, or #N for its number in 'memanga list'")
    p_update.add_argument("-u", "--url", help="New primary source URL")
    p_update_backup = p_update.add_mutually_exclusive_group()
    p_update_backup.add_argument("-b", "--backup",
                                 help="Add a backup source URL, or replace the first backup")
    p_update_backup.add_argument("--no-backup", action="store_true",
                                 help="Remove every backup source and its fallback delay")
    p_update.add_argument("--fallback-days", type=_non_negative_int_arg,
                          help="Days to wait before using the backup (0 or more); "
                               "needs a backup source")
    p_update.add_argument("-t", "--title", help="Rename manga title (moves its history and downloads)")
    p_update.add_argument("--status", choices=VALID_STATUSES, help="New status")
    p_update.add_argument("--mode", choices=["auto", "manual"], help="Desktop-app download mode")
    p_update_kindle = p_update.add_mutually_exclusive_group()
    p_update_kindle.add_argument("--kindle", dest="send_to_kindle", action="store_const", const=True,
                                 help="Turn the desktop app's per-manga Kindle toggle on")
    p_update_kindle.add_argument("--no-kindle", dest="send_to_kindle", action="store_const", const=False,
                                 help="Turn the desktop app's per-manga Kindle toggle off")
    p_update.set_defaults(func=cmd_update)

    # set: deprecated by issue #348 in favour of `edit TARGET --status`.
    # Registered without help= so it stays out of the command list and the
    # completion script; it still runs.
    p_set = subparsers.add_parser(
        "set",
        description="Deprecated: use 'memanga edit TARGET --status STATUS' instead.",
    )
    p_set.add_argument("target", help="Manga title, or #N for its number in 'memanga list'")
    p_set.add_argument("status", choices=VALID_STATUSES, help="New status")
    p_set.set_defaults(func=cmd_set_status)

    # read / unread (issue #356): the read state the desktop reader keeps.
    for name, mark_read, help_text, all_help, tracker_text in (
        ("read", True, "Mark chapters of a manga as read",
         "Mark every downloaded chapter read",
         "Chapters newly marked read are sent to the manga's linked trackers\n"
         "(trackers.auto_sync); a tracker failure does not change the exit code.\n\n"),
        ("unread", False, "Mark chapters of a manga as unread",
         "Mark every read chapter unread",
         "Nothing is sent to the trackers.\n\n"),
    ):
        p_mark = subparsers.add_parser(
            name, help=help_text,
            description=(
                f"{help_text}, as the desktop app's reader and chapter list show it.\n\n"
                "CHAPTER is a chapter number or label from the manga's chapter list\n"
                "(downloaded, found by 'check', or marked read elsewhere); give one\n"
                "or more, or --all. Every CHAPTER is checked before anything changes.\n"
                "Marking read also resets the chapter's saved page, as finishing it\n"
                "in the reader does. Files and download history are never touched.\n\n"
                f"{tracker_text}"
                "Exit codes: 0 success (also when nothing needed changing); 1 the\n"
                "manga or a chapter was not found or is ambiguous; 2 usage error."
            ),
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        p_mark.add_argument("target", metavar="TARGET",
                            help="Manga title, or #N for its number in 'memanga list'")
        p_mark.add_argument("chapters", nargs="*", metavar="CHAPTER",
                            help="Chapter number or label, e.g. 12 or 10.5")
        p_mark.add_argument("--all", action="store_true", help=all_help)
        p_mark.set_defaults(func=cmd_read, mark_read=mark_read)

    # path / open (issue #357): the manga's download folder.
    for name, func, help_text, detail, no_folder in (
        ("path", cmd_path, "Print the download folder of a manga",
         "Only the absolute path is printed to stdout, so scripts can use\n"
         "it: cd \"$(memanga path TARGET)\".",
         "or it has no download folder yet;"),
        ("open", cmd_open, "Open the download folder of a manga in the file manager",
         "Uses the system file manager (xdg-open on Linux).",
         "it has no download folder yet, or the folder could not be opened;"),
    ):
        p_folder = subparsers.add_parser(
            name, help=help_text,
            description=(
                f"{help_text}: <download dir>/<title>, where its chapters are saved.\n"
                f"{detail}\n"
                "Nothing is created; a manga with nothing downloaded yet is an error.\n\n"
                "Exit codes: 0 success; 1 the manga was not found or is ambiguous,\n"
                f"{no_folder}\n"
                "2 usage error."
            ),
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        p_folder.add_argument("target", metavar="TARGET",
                              help="Manga title, or #N for its number in 'memanga list'")
        p_folder.set_defaults(func=func)

    # check
    p_check = subparsers.add_parser(
        "check",
        help="Check for new chapters",
        description=(
            "Check tracked manga for new chapters.\n\n"
            "Modes:\n"
            "  check --dry-run    check only: list what a download run would fetch;\n"
            "                     never downloads, delivers or changes state\n"
            "  check --download   download without prompting (--auto and --yes are\n"
            "                     aliases; scheduled runs use 'check --auto --quiet')\n"
            "  check              ask per chapter on a terminal; without a terminal,\n"
            "                     or with --quiet, download nothing and exit 1\n\n"
            "--dry-run wins over --download. --all and --from choose where to start,\n"
            "--to where to stop (inclusive; alone it caps the new chapters); they\n"
            "don't download by themselves. Example: check TITLE --from 10 --to 20\n\n"
            "After the check, queued tracker updates are sent (trackers.auto_sync;\n"
            "not with --dry-run). They never change the exit code.\n\n"
            "Exit codes: 0 no new chapters, chapters listed or all downloaded, or a\n"
            "suspicious batch withheld (warning on stderr); 1 every checked manga\n"
            "failed, the target was not found, chapters needed confirmation, or\n"
            "state.json could not be written; 2 usage error; 3 some chapters or\n"
            "manga failed; 130 interrupted; 143 terminated (SIGTERM)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # Issue #248: positional TARGET like edit/remove; -t stays.
    p_check.add_argument("target", nargs="?", metavar="TARGET",
                         help="Check one manga only (title, or #N from 'memanga list')")
    p_check.add_argument("-t", "--title", help="Same as TARGET")
    p_check.add_argument("-f", "--from", dest="from_chapter", type=_chapter_bound_arg, help="Start from chapter N (for fresh downloads)")
    p_check.add_argument("--to", dest="to_chapter", type=_chapter_bound_arg,
                         help="Stop at chapter N (inclusive); with --from or --all, download that range")
    p_check.add_argument("--all", action="store_true", help="Start from the first chapter (backfill; skips the suspicious-batch check)")
    p_check.add_argument("--download", "-a", "--auto", "-y", "--yes", dest="download", action="store_true",
                         help="Download new chapters without prompting (--auto and --yes are aliases)")
    p_check.add_argument("-q", "--quiet", action="store_true",
                         help="Never prompt; without --download, new chapters are skipped and the run exits 1 "
                              "(to hide warnings, use `memanga -q check`)")
    p_check.add_argument("-s", "--safe", action="store_true", help="Safe mode: restart browser every 3 chapters (for bulk downloads)")
    p_check.add_argument("-n", "--dry-run", action="store_true",
                         help="Check only: list what would be downloaded; no downloads or state changes (wins over --download)")
    p_check.add_argument("--force-suspicious", action="store_true", help="Accept a chapter batch even if it was flagged as suspicious")
    p_check.add_argument("--format", choices=["pdf", "epub", "cbz", "zip", "jpg", "png", "webp"], help="Output format (overrides config)")
    p_check.add_argument("--retries", type=int, default=DEFAULT_PAGE_RETRIES, metavar="N",
                         help=f"Retry failed page downloads N times (default: {DEFAULT_PAGE_RETRIES}, 0 to disable)")
    # Partial-chapter tolerance (issue #86) — config is the source of truth;
    # these override it for a single run.
    partial_grp = p_check.add_mutually_exclusive_group()
    partial_grp.add_argument("--allow-partial", action="store_true", help="Keep a chapter with a few missing pages instead of discarding it")
    partial_grp.add_argument("--no-partial", action="store_true", help="Force-discard any chapter with missing pages, even if partial tolerance is enabled in config")
    p_check.add_argument("--partial-threshold", type=_partial_threshold_arg, metavar="PCT", help="Max %% of pages allowed to fail before a partial is refused, 0-100 (default: config value)")
    p_check.set_defaults(func=cmd_check)
    
    # status
    p_status = subparsers.add_parser("status", help="Show status and configuration")
    p_status.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    p_status.set_defaults(func=cmd_status)
    
    # config
    p_config = subparsers.add_parser("config", help="Configure settings")
    p_config.add_argument("--show", action="store_true", help="Show current config")
    p_config.add_argument(
        "--mangadex-quality", choices=["original", "data-saver"],
        help="Select MangaDex chapter image quality",
    )
    p_config.add_argument(
        "--mangadex-remove-group", type=_mangadex_group_id_arg, metavar="GROUP_ID",
        help="Block a scanlation group's MangaDex chapters by group ID",
    )
    # Non-interactive partial-chapter tolerance controls (issue #86). When
    # omitted, `config` stays interactive.
    p_config.add_argument(
        "--partial", choices=["on", "off"],
        help="Enable/disable partial-chapter tolerance without prompting",
    )
    p_config.add_argument(
        "--partial-threshold", type=_partial_threshold_arg, metavar="PCT",
        help="Persist the max %% of pages allowed to fail (0-100)",
    )
    p_config.set_defaults(func=cmd_config)
    # Scriptable actions (issue #353). Without one, `config` keeps the
    # flags above and the interactive wizard.
    config_keys_help = "KEY is one of: " + ", ".join(CONFIG_KEYS)
    config_actions = p_config.add_subparsers(dest="config_action", title="actions", metavar="ACTION")
    p_cfg_show = config_actions.add_parser(
        "show", help="Show the current config (app password and email addresses masked)")
    p_cfg_show.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    p_cfg_get = config_actions.add_parser(
        "get", help="Print one setting's value", description=config_keys_help)
    p_cfg_get.add_argument("key", metavar="KEY")
    p_cfg_set = config_actions.add_parser(
        "set", help="Change one setting",
        description=config_keys_help + ". For email.app_password pass '-' "
                    "and send the value on stdin, or omit VALUE on a terminal "
                    "to be prompted.")
    p_cfg_set.add_argument("key", metavar="KEY")
    p_cfg_set.add_argument("value", nargs="?", metavar="VALUE")
    config_actions.add_parser("path", help="Print the config file path")
    config_actions.add_parser(
        "edit", help="Open config.yaml in $VISUAL or $EDITOR, then check it")
    p_cfg_email = config_actions.add_parser(
        "email", help="Show email delivery settings (app password masked)")
    email_test = p_cfg_email.add_mutually_exclusive_group()
    email_test.add_argument("--test", action="store_true",
                            help="Connection check only: log in to the "
                                 "configured SMTP server; sends nothing (network)")
    email_test.add_argument("--send-test", action="store_true",
                            help="Email a small test PDF to the configured "
                                 "Kindle address (network). Mail server "
                                 "acceptance does not prove Kindle delivery")
    
    # cron
    p_cron = subparsers.add_parser("cron", help="Manage cron job")
    p_cron.add_argument("action", choices=["status", "install", "remove"], help="Action")
    p_cron.add_argument("--time", help="Check time (HH:MM) for install")
    p_cron.set_defaults(func=cmd_cron)

    p_watch = subparsers.add_parser(
        "watch",
        help="Keep running and check on an interval (containers)",
        description=(
            "Stay in the foreground and run 'check --auto --quiet' now and then\n"
            "every --every interval, start to start, for Docker and other hosts\n"
            "without cron. Checks never overlap; a failed check is reported and\n"
            "the schedule continues. Each check locks the config directory only\n"
            "while it runs, so other commands work in between. SIGTERM or Ctrl-C\n"
            "lets a running check save its state, then exits 143 or 130.\n\n"
            "Durations: a number with d, h, m or s, e.g. 6h, 90m or 1h30m."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_watch.add_argument(
        "--every", type=_watch_interval_arg, default=6 * 3600, metavar="DURATION",
        help="Time between check starts (default: 6h, at least 15m)")
    p_watch.add_argument(
        "--jitter", type=_watch_jitter_arg, default=0, metavar="DURATION",
        help="Add a random delay of up to DURATION to each wait (default: 0s)")
    p_watch.set_defaults(func=cmd_watch)
    
    # sources
    p_sources = subparsers.add_parser("sources", help="List supported sources")
    p_sources.add_argument("query", nargs="?",
                           help="Only show sources whose domain or alias contains this text")
    p_sources.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    p_sources.add_argument("--search", choices=SOURCE_SEARCH_FILTERS,
                           help="Only show sources the search sweep includes or skips")
    p_sources.add_argument("--health", action="append", choices=SOURCE_HEALTH_STATUSES,
                           help="Only show sources with this saved health (repeat for several); "
                                "unknown means never checked")
    p_sources.add_argument("--coverage", action="store_true",
                           help="List each source with its offline parser tests, "
                                "live probe steps and saved health")
    p_sources.set_defaults(func=cmd_sources)

    # search
    p_search = subparsers.add_parser("search", help="Search sources for a manga by title")
    p_search.add_argument("query", help="Manga title to search for")
    p_search.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    # Completion offers every supported source (`memanga sources`); the
    # value stays free-form, e.g. www. or a subdomain (issue #260).
    completion.suggest(
        p_search.add_argument("--source", help="Search a single source only (e.g. mangadex.org)"),
        get_supported_sources,
    )
    p_search.add_argument("--limit", type=int, metavar="N", help="Cap results per source")
    p_search.add_argument("--add", type=int, metavar="N", help="Add result #N without prompting")
    p_search.add_argument("--status", choices=VALID_STATUSES, help="Status for the added manga (with --add or the prompt)")
    p_search.add_argument("--no-chips", action="store_true",
                          help="Skip chapter counts: no chapter-list fetch per result, which can take several requests each (faster, less traffic)")
    p_search.set_defaults(func=cmd_search)

    # export
    p_export = subparsers.add_parser("export", help="Export manga list and state to JSON")
    p_export.add_argument("file", nargs="?", default=DEFAULT_EXPORT_FILE,
                          help=f"Output file, or - for stdout (default: {DEFAULT_EXPORT_FILE})")
    p_export.set_defaults(func=cmd_export)

    # import
    p_import = subparsers.add_parser("import", help="Import manga list and state from JSON")
    p_import.add_argument("file", help="JSON file to import, or - for stdin")
    p_import.add_argument("--replace", action="store_true", help="Replace all data instead of merging (asks first; see --yes)")
    p_import.add_argument("--dry-run", action="store_true", help="Validate the backup and show what would change, without writing")
    p_import.add_argument("-y", "--yes", action="store_true", help="Confirm --replace without prompting (required when not interactive or reading stdin)")
    p_import.set_defaults(func=cmd_import)

    # failed
    p_failed = subparsers.add_parser(
        "failed",
        help="List, retry or clear failed and partial chapter downloads",
        description=(
            "List, retry or clear chapters that failed or were saved as partial.\n\n"
            "Actions:\n"
            "  failed [list [TARGET]]   list the records (the default)\n"
            "  failed retry [TARGET]    download the chapters again the way 'check'\n"
            "                           does: backup source, partial rules, delivery\n"
            "  failed clear [TARGET]    forget the records without downloading\n\n"
            "TARGET is a title or '#N' from 'memanga list', matched like 'check -t';\n"
            "without it every manga is included. '--retry' and '--clear' are kept as\n"
            "aliases of 'failed retry' and 'failed clear'. '--json' only lists.\n\n"
            "Exit codes: 0 success; 1 the target was not found or is ambiguous;\n"
            "2 usage error; 3 retry left some chapters failed or partial."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_failed.add_argument("-t", "--title", help="Only this manga (title, or #N from 'memanga list'); same as TARGET")
    p_failed.add_argument("--retry", action="store_true", help="Alias of 'failed retry'")
    p_failed.add_argument("--clear", action="store_true", help="Alias of 'failed clear'")
    p_failed.add_argument("--json", action="store_true", help="Machine-readable JSON output (listing only)")
    p_failed.set_defaults(func=cmd_failed)
    failed_actions = p_failed.add_subparsers(dest="failed_action", title="actions", metavar="ACTION")
    for name, help_text in (
        ("list", "List failed and partial chapters (default)"),
        ("retry", "Download the listed chapters again"),
        ("clear", "Forget the listed records without downloading"),
    ):
        p_action = failed_actions.add_parser(name, help=help_text, description=help_text + ".")
        # SUPPRESS keeps these from overwriting the same options given
        # before the action (`failed -t X retry`).
        p_action.add_argument("target", nargs="?", default=argparse.SUPPRESS, metavar="TARGET",
                              help="Title or #N from 'memanga list' (default: every manga)")
        p_action.add_argument("-t", "--title", default=argparse.SUPPRESS,
                              help="Same as TARGET")
        if name == "list":
            p_action.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                                  help="Machine-readable JSON output")

    # send (issues #360, #355)
    p_send = subparsers.add_parser(
        "send",
        help="Send downloaded chapters to Kindle",
        description=(
            "Send saved chapters to Kindle.\n\n"
            "  send TARGET CHAPTER...           send these downloaded chapters\n"
            "  send TARGET CHAPTER... --dry-run only show what would be sent\n"
            "  send --pending [TARGET]          send every chapter whose Kindle\n"
            "                                   delivery failed\n"
            "  send --pending --list [TARGET]   only list them\n"
            "  send --pending --clear [TARGET]  forget the records; the files stay\n\n"
            "CHAPTER is a downloaded chapter's number or label, e.g. 12 or 10.5.\n"
            "Every CHAPTER is checked before anything is sent; its saved file is\n"
            "taken from the manga's download folder, and nothing is downloaded.\n"
            "A chapter is sent again even if an earlier send worked. Sending more\n"
            "than one chapter asks first; --yes skips that, and is required when\n"
            "no one can answer.\n\n"
            "A chapter that was saved but could not be emailed stays on the\n"
            "--pending list until it is sent. 'delivery.delete_after_send' removes\n"
            "a file only after it was sent. TARGET is a title or '#N' from\n"
            "'memanga list', matched like 'check -t'; with --pending and no\n"
            "TARGET every manga is included.\n\n"
            "Exit codes: 0 success, nothing to send, or sending was declined at\n"
            "the question; 1 the target or a chapter was not found or is\n"
            "ambiguous, Kindle delivery is not set up, or several chapters were\n"
            "given without --yes and no one can answer; 2 usage error; 3 some\n"
            "chapters could not be sent (with --dry-run: would not be sent)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_send.add_argument("target", nargs="?", metavar="TARGET",
                        help="Title or #N from 'memanga list' (with --pending, "
                             "default: every manga)")
    p_send.add_argument("chapters", nargs="*", metavar="CHAPTER",
                        help="Downloaded chapter number or label, e.g. 12 or 10.5")
    p_send.add_argument("--pending", action="store_true",
                        help="Chapters whose Kindle delivery failed")
    send_mode = p_send.add_mutually_exclusive_group()
    send_mode.add_argument("--list", action="store_true",
                           help="With --pending: only list them; send nothing")
    send_mode.add_argument("--clear", action="store_true",
                           help="With --pending: forget the records without "
                                "sending; the files stay")
    send_mode.add_argument("--dry-run", action="store_true",
                           help="Only show what would be sent; send nothing")
    p_send.add_argument("-y", "--yes", action="store_true",
                        help="Send several chapters without asking")
    p_send.set_defaults(func=cmd_send)

    # tracker
    p_tracker = subparsers.add_parser(
        "tracker",
        help="Connect AniList or MyAnimeList, import your lists, link and sync series",
        description=(
            "Connect this config folder to your AniList or MyAnimeList account.\n\n"
            "  tracker status [--json]        show the connections (reads only)\n"
            "  tracker connect PROVIDER       sign in, in the browser\n"
            "  tracker disconnect PROVIDER    remove the sign-in from this computer\n"
            "  tracker import                 add your tracker lists to the library\n"
            "  tracker link TARGET PROVIDER ID_OR_URL\n"
            "                                 link a series to a tracker entry\n"
            "  tracker unlink TARGET PROVIDER remove a series' link\n"
            "  tracker sync [TARGET]          send progress to the trackers, after a\n"
            "                                 preview\n\n"
            "PROVIDER is anilist or mal. Each needs a client ID of your own:\n"
            "connect says where to register one when none is set. The sign-in is\n"
            "kept in the system keyring, or in tracker_tokens.json in the config\n"
            "folder when there is no usable keyring; never in config.yaml or\n"
            "state.json.\n\n"
            "Exit codes: 0 success, nothing to do, or a question was declined;\n"
            "1 the sign-in did not finish, or could not be stored or removed;\n"
            "2 usage error; 130 interrupted."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_tracker.set_defaults(func=cmd_tracker)
    tracker_actions = p_tracker.add_subparsers(
        dest="tracker_action", title="actions", metavar="ACTION")
    p_tracker_status = tracker_actions.add_parser(
        "status", help="Show the tracker connections",
        description="Show each tracker's connection in this config folder. "
                    "Reads only: nothing is sent to the trackers and nothing "
                    "is changed.")
    p_tracker_status.add_argument("--json", action="store_true",
                                  help="Machine-readable JSON output")
    p_tracker_connect = tracker_actions.add_parser(
        "connect", help="Sign in to a tracker",
        description=(
            "Sign in to PROVIDER in the browser and keep the sign-in.\n\n"
            "AniList: approve MeManga, then paste the token the page shows (or\n"
            "the whole address from the address bar). --token-file reads it from\n"
            "a file instead, or from stdin with '-'.\n\n"
            "MyAnimeList: approve MeManga; the browser comes back to MeManga on\n"
            "this computer. On a machine without a browser use --paste: open the\n"
            "address anywhere, approve, then paste the address the browser ends\n"
            "on (it will not load).\n\n"
            "Connecting another account asks first; --yes answers for you."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_tracker_connect.add_argument("provider", choices=PROVIDERS, metavar="PROVIDER",
                                   help="anilist or mal")
    p_tracker_connect.add_argument("--no-browser", action="store_true",
                                   help="Only print the sign-in address; do not open a browser")
    p_tracker_connect.add_argument(
        "--paste", action="store_true",
        help="MyAnimeList: paste the address the browser ends on instead of "
             "waiting for it (for a machine without a browser)")
    p_tracker_connect.add_argument(
        "--token-file", metavar="FILE",
        help="AniList: read the token or the address from FILE, or - for stdin")
    p_tracker_connect.add_argument("-y", "--yes", action="store_true",
                                   help="Switch to another account without asking")
    p_tracker_disconnect = tracker_actions.add_parser(
        "disconnect", help="Remove a tracker's sign-in from this computer",
        description=(
            "Remove PROVIDER's sign-in and saved sync details from this config\n"
            "folder. Series links stay unless --forget-links. Nothing is sent to\n"
            "the tracker: to revoke access, remove MeManga in your account\n"
            "settings there. Asks first; --yes answers for you."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_tracker_disconnect.add_argument("provider", choices=PROVIDERS, metavar="PROVIDER",
                                      help="anilist or mal")
    p_tracker_disconnect.add_argument("--forget-links", action="store_true",
                                      help="Also unlink every series from this tracker")
    p_tracker_disconnect.add_argument("-y", "--yes", action="store_true",
                                      help="Disconnect without asking")
    p_tracker_import = tracker_actions.add_parser(
        "import", help="Add your tracker lists to the library",
        description=(
            "Read your whole list on each connected tracker and add it to the\n"
            "library: a preview first, then what you choose. Series already in\n"
            "the library are linked, never changed. New series get no source\n"
            "and no auto-download unless you choose them; a series dropped on\n"
            "the tracker becomes plan-to-read. Nothing is sent to the trackers.\n\n"
            "  --dry-run [--json]        preview only; nothing is written\n"
            "  --plan-out FILE           write the plan to edit; nothing is imported\n"
            "  --apply FILE [--yes]      apply an edited plan (made in the last 24 hours)\n\n"
            "Without a terminal nothing is applied unless --yes is given; --yes\n"
            "without --apply applies the preview as it is (no sources, no\n"
            "auto-download).\n\n"
            "Exit codes: 0 success, or a question was declined; 1 a list could\n"
            "not be read, or the plan was refused; 2 usage error; 130 interrupted."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_tracker_import.add_argument("--provider", choices=PROVIDERS, metavar="PROVIDER",
                                  help="Read only this tracker (anilist or mal); "
                                       "default: every connected one")
    p_tracker_import.add_argument("--status", type=_import_statuses_arg,
                                  metavar="STATUS[,STATUS...]",
                                  help="Only series that would get one of these local "
                                       "statuses: " + ", ".join(IMPORT_STATUSES))
    p_tracker_import.add_argument("--prefer", choices=PROVIDERS, metavar="PROVIDER",
                                  help="Follow this tracker's status where both "
                                       "list a series")
    p_tracker_import.add_argument("--dry-run", action="store_true",
                                  help="Show the preview; write nothing")
    p_tracker_import.add_argument("--json", action="store_true",
                                  help="With --dry-run: the plan as JSON")
    p_tracker_import.add_argument("--plan-out", metavar="FILE",
                                  help="Write the plan to a new FILE (readable by you "
                                       "only) and import nothing")
    p_tracker_import.add_argument("--apply", metavar="FILE",
                                  help="Apply the plan in FILE")
    p_tracker_import.add_argument("-y", "--yes", action="store_true",
                                  help="Apply without asking")
    p_tracker_link = tracker_actions.add_parser(
        "link", help="Link a series to a tracker entry",
        description=(
            "Link the series TARGET (a title or #N from `memanga list`) to a\n"
            "series on PROVIDER, by its id or the address of its manga page\n"
            "(https://anilist.co/manga/ID or https://myanimelist.net/manga/ID).\n"
            "Nothing is sent and the tracker need not be connected, so the id\n"
            "is not checked there. Status, mode and sources are not changed.\n"
            "Another id on the same tracker is only replaced with --replace."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_tracker_link.add_argument("target", metavar="TARGET",
                                help="Title or #N from `memanga list`")
    p_tracker_link.add_argument("provider", choices=PROVIDERS, metavar="PROVIDER",
                                help="anilist or mal")
    p_tracker_link.add_argument("ref", metavar="ID_OR_URL",
                                help="The tracker's id of the series, or its page address")
    p_tracker_link.add_argument("--replace", action="store_true",
                                help="Replace another id the series is linked to "
                                     "on this tracker")
    p_tracker_unlink = tracker_actions.add_parser(
        "unlink", help="Remove a series' link to a tracker",
        description=(
            "Remove the link of the series TARGET to PROVIDER and its saved\n"
            "sync details. Nothing is sent: the entry stays on your list there."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_tracker_unlink.add_argument("target", metavar="TARGET",
                                  help="Title or #N from `memanga list`")
    p_tracker_unlink.add_argument("provider", choices=PROVIDERS, metavar="PROVIDER",
                                  help="anilist or mal")
    p_tracker_sync = tracker_actions.add_parser(
        "sync", help="Send reading progress to the trackers",
        description=(
            "Read the linked series on each connected tracker, then show what\n"
            "would change: progress raised here where a tracker is further, and\n"
            "progress sent where this computer is further. Nothing changes until\n"
            "you confirm. Progress only goes up. A status is sent only to mark a\n"
            "planned or paused series you are reading here as reading there, or\n"
            "to add a series as reading. MeManga never sends Completed. On\n"
            "AniList the last chapter of a series is held, because AniList then\n"
            "marks the series Completed and sets the volumes read; it is sent\n"
            "only when you confirm it.\n\n"
            "Some updates are held for their own question: adding a series back\n"
            "to a list it was removed from, marking a dropped series as reading,\n"
            "sending progress for a series being re-read there, and that last\n"
            "chapter. --yes answers the other questions and skips these, unless\n"
            "--include-held (the first three) or --complete-and-set-volumes (the\n"
            "last chapter) is given.\n\n"
            "  --dry-run [--json]        preview only; nothing is sent or changed\n\n"
            "Without a terminal nothing is done unless --yes is given.\n\n"
            "Exit codes: 0 done, nothing to do, or a question was declined; 1 the\n"
            "trackers could not be read, or confirmation was needed; 2 usage\n"
            "error; 3 a confirmed update was not sent; 130 interrupted."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_tracker_sync.add_argument("target", metavar="TARGET", nargs="?",
                                help="Only this series (a title or #N from "
                                     "`memanga list`); default: every linked series")
    p_tracker_sync.add_argument("--provider", choices=PROVIDERS, metavar="PROVIDER",
                                help="Only this tracker (anilist or mal); default: "
                                     "every connected one")
    p_tracker_sync.add_argument("--dry-run", action="store_true",
                                help="Show the preview; send and change nothing")
    p_tracker_sync.add_argument("--json", action="store_true",
                                help="With --dry-run: the preview as JSON")
    p_tracker_sync.add_argument("-y", "--yes", action="store_true",
                                help="Raise and send without asking; held updates "
                                     "are skipped")
    p_tracker_sync.add_argument("--include-held", action="store_true",
                                help="With --yes: also add series back, mark dropped "
                                     "series as reading, and send progress for "
                                     "re-read series. Never a held last chapter.")
    p_tracker_sync.add_argument("--complete-and-set-volumes", action="store_true",
                                help="With --yes: also send a held last chapter. "
                                     "AniList then marks the series Completed and "
                                     "sets its volumes read to the series' volume "
                                     "count, replacing the number you have there.")

    # doctor (issue #250)
    p_doctor = subparsers.add_parser(
        "doctor",
        help="Diagnose setup problems (runtime/install, paths, browsers, email, scheduler)",
        description="Run local health checks. Exits 0 when no check fails, "
                    "1 when any selected check fails.",
    )
    p_doctor.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    p_doctor.add_argument(
        "--check", action="append", choices=doctor.CHECK_NAMES, metavar="NAME",
        help="Run only this check; repeatable. One of: " + ", ".join(doctor.CHECK_NAMES),
    )
    p_doctor.add_argument("--smtp", action="store_true",
                          help="Log in to the configured SMTP server (network; skipped by default)")
    p_doctor.add_argument("--launch-browsers", action="store_true",
                          help="Launch Firefox and Chromium headless instead of only checking they are installed")
    p_doctor.add_argument("--strict", action="store_true", help="Also exit non-zero on warnings")
    p_doctor.set_defaults(func=cmd_doctor)

    # setup (issue #217)
    p_setup = subparsers.add_parser(
        "setup",
        help="Prepare a first run: config, download folder and browsers",
        description=(
            "Create the config file and download folder when missing, and\n"
            "check that the Firefox and Chromium builds the scrapers use are\n"
            "installed and start. Missing browsers are downloaded only with\n"
            "--install-browsers or after you agree on a terminal; without a\n"
            "terminal nothing is downloaded. Missing system libraries are\n"
            "reported with the command that installs them; setup never runs\n"
            "sudo or a package manager. Safe to run again at any time.\n\n"
            "Exits 0 when everything is ready, 1 when something still needs\n"
            "you."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_setup.add_argument(
        "--install-browsers", action=argparse.BooleanOptionalAction, default=None,
        help="Download missing browsers without asking (--install-browsers) or "
             "never download them (--no-install-browsers). Default: ask on a "
             "terminal, don't download otherwise",
    )
    p_setup.set_defaults(func=cmd_setup)

    # tui (default if no command)
    p_tui = subparsers.add_parser("tui", help="Interactive terminal UI")
    p_tui.set_defaults(func=cmd_tui)

    # completion (issue #248)
    p_completion = subparsers.add_parser(
        "completion",
        help="Print a shell completion script (bash)",
        description=(
            "Print a completion script for SHELL to stdout. Only bash is\n"
            "supported for now.\n\n"
            "Load it for the current session, or add the line to ~/.bashrc:\n"
            '  eval "$(memanga completion bash)"'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_completion.add_argument("shell", choices=completion.SHELLS, help="Target shell")
    p_completion.set_defaults(func=cmd_completion)

    # Keep the deprecated `set` out of the usage line too; argparse would
    # otherwise list every registered name there.
    subparsers.metavar = "{" + ",".join(
        name for name, sub in subparsers.choices.items() if sub is not p_set
    ) + "}"

    return parser


def _check_tracker_args(parser, args):
    """Refuse a wrong `tracker` combination (exit 2) before anything is
    locked, loaded, opened or asked."""
    p_tracker = _subparser(parser, "tracker")
    action = getattr(args, "tracker_action", None)
    if action is None:
        p_tracker.error("choose an action: status, connect, disconnect, "
                        "import, link, unlink or sync")
    if action == "import":
        p_import = _subparser(p_tracker, "import")
        if args.apply is not None:
            for flag, value in (("--provider", args.provider),
                                ("--status", args.status),
                                ("--prefer", args.prefer),
                                ("--plan-out", args.plan_out)):
                if value is not None:
                    p_import.error(f"--apply cannot be combined with {flag}: "
                                   "the plan file already says what to import")
        if args.json and not args.dry_run:
            p_import.error("--json needs --dry-run")
        if args.plan_out is not None and (args.dry_run or args.yes):
            p_import.error("--plan-out writes the plan and imports nothing; it "
                           "cannot be combined with --dry-run or --yes")
        if args.dry_run and args.yes:
            p_import.error("--dry-run cannot be combined with --yes")
        return
    if action == "sync":
        p_sync = _subparser(p_tracker, "sync")
        if args.json and not args.dry_run:
            p_sync.error("--json needs --dry-run")
        if args.dry_run and (args.yes or args.include_held
                             or args.complete_and_set_volumes):
            p_sync.error("--dry-run sends nothing; it cannot be combined with "
                         "--yes, --include-held or --complete-and-set-volumes")
        if args.include_held and not args.yes:
            p_sync.error("--include-held needs --yes")
        if args.complete_and_set_volumes and not args.yes:
            p_sync.error("--complete-and-set-volumes needs --yes")
        return
    if action != "connect":
        return
    p_connect = _subparser(p_tracker, "connect")
    if args.provider == "mal" and args.token_file is not None:
        p_connect.error("MyAnimeList sign-in needs the browser step. On a "
                        "machine without a browser, use --paste.")
    if args.provider == "anilist" and args.paste:
        p_connect.error("--paste is for MyAnimeList. For AniList paste the "
                        "token when asked, or use --token-file.")


def _main():
    _cli_only = bool(os.environ.get("MEMANGA_CLI_ONLY"))
    parser = build_parser()
    p_check = _subparser(parser, "check")
    p_config = _subparser(parser, "config")
    p_failed = _subparser(parser, "failed")

    args = parser.parse_args()
    _configure_output(args)

    if args.command == "check":
        if args.target and args.title and args.target != args.title:
            p_check.error("give the target once: TARGET or -t/--title")
        args.title = args.title or args.target
        if (args.from_chapter is not None and args.to_chapter is not None
                and args.to_chapter < args.from_chapter):
            p_check.error(
                f"--to {args.to_chapter:g} is below --from {args.from_chapter:g}; "
                "the range must run from low to high")

    if args.command == "failed":
        action = getattr(args, "failed_action", None)
        if action and (args.retry or args.clear):
            p_failed.error(f"--retry/--clear cannot be combined with the '{action}' action")
        # Keep `failed --json` a pure listing contract instead of mixing
        # retry/clear progress output into machine-readable stdout.
        if args.json and _failed_action(args) != "list":
            p_failed.error("--json cannot be combined with retry or clear (--retry/--clear)")
        target = getattr(args, "target", None)
        if target and args.title and target != args.title:
            p_failed.error("give the target once: TARGET or -t/--title")

    if args.command in ("read", "unread"):
        if args.all and args.chapters:
            _subparser(parser, args.command).error("give CHAPTER arguments or --all, not both")
        if not args.all and not args.chapters:
            _subparser(parser, args.command).error("give at least one CHAPTER, or --all")

    if args.command == "send":
        p_send = _subparser(parser, "send")
        if args.pending:
            if args.chapters:
                p_send.error("CHAPTER cannot be combined with --pending")
            if args.dry_run:
                p_send.error("--dry-run cannot be combined with --pending; use --list")
            if args.yes:
                p_send.error("--yes cannot be combined with --pending")
        else:
            if args.list or args.clear:
                p_send.error("--list and --clear need --pending")
            if not args.target or not args.chapters:
                p_send.error("give TARGET and at least one CHAPTER, or --pending")

    if args.command == "tracker":
        _check_tracker_args(parser, args)

    if args.command == "config" and args.config_action:
        legacy = [flag for flag, value in (
            ("--show", args.show),
            ("--mangadex-quality", args.mangadex_quality),
            ("--mangadex-remove-group", args.mangadex_remove_group),
            ("--partial", args.partial),
            ("--partial-threshold", args.partial_threshold),
        ) if value is not None and value is not False]
        if legacy:
            p_config.error(f"{legacy[0]} cannot be combined with the "
                           f"'{args.config_action}' action")

    # Needs no config or state, so it works before setup and never
    # writes to the config directory.
    if args.command == "completion" and not args.gui:
        sys.exit(args.func(args))
    # Issue #327: the watcher loads and locks nothing; each check it
    # starts is its own process that does.
    if args.command == "watch" and not args.gui:
        with _sigterm_as_shutdown():
            sys.exit(args.func(args))
    # The GUI selects the same way (issue #249): main() loads Config/State
    # in the selected root and hands them, and an explicit choice, to
    # launch_gui().
    config_dir = resolve_config_dir(args.config_dir)
    # Issue #244: lock before loading, so no other process can write
    # between this load and our last save.
    lock_dir = config_dir or default_config_dir()
    locked = _needs_config_lock(args)
    if locked:
        _acquire_config_lock(lock_dir)
    if config_dir is None:
        lock_dir = _revalidate_default_root(lock_dir, locked)
    ctx = build_context(config_dir, recover_state=locked, root=lock_dir)
    # A read-only command found a damaged state.json: repair it only
    # while holding the lock (kept until main() ends), else leave it
    # untouched and report it through state.load_error.
    if ctx.state.needs_recovery and _acquire_config_lock(lock_dir, required=False):
        ctx = build_context(config_dir, root=lock_dir)
    use_context(ctx)
    _enable_log_file(args, lock_dir)

    # Only doctor and `config path/edit` may run on fallback defaults;
    # anything else could act on an empty manga list or overwrite the
    # user's broken config.
    broken_config_ok = args.command == "doctor" or (
        args.command == "config"
        and getattr(args, "config_action", None) in CONFIG_ACTIONS_ON_BROKEN_CONFIG
    )
    if config.load_error and not broken_config_ok:
        sys.stderr.write(
            f"error: cannot load config file {config.config_path}: {config.load_error}\n"
            "Fix or move the file, then retry. Run `memanga doctor` for details.\n"
        )
        sys.exit(1)
    # Issue #243: same rule for a state file that could not be loaded,
    # copied aside or restored; a damaged file that was copied aside and
    # replaced only warns.
    if state.load_error and not broken_config_ok:
        sys.stderr.write(
            f"error: cannot load state file: {state.load_error}\n"
            "Fix or move the file, then retry. Run `memanga doctor` for details.\n"
        )
        sys.exit(1)
    if state.recovery_notice:
        sys.stderr.write(f"warning: {state.recovery_notice}\n")
    # Issue #293: a bad value does not stop the command, but is not silent.
    # `doctor` and `config edit` report it themselves; the desktop app
    # shows it in a dialog.
    if not broken_config_ok and not args.gui:
        settings_notice = config.validation_notice
        if settings_notice:
            sys.stderr.write(f"warning: {settings_notice}\n")

    if args.gui:
        if _cli_only:
            sys.stderr.write(
                "error: --gui is not available in this image (CLI-only Docker build)\n"
            )
            sys.exit(1)
        from .gui import launch_gui
        # Hand over the loaded state so the GUI can show its recovery
        # notice; a second State() would find the repaired file.
        launch_gui(config=config, state=state, explicit_config_dir=config_dir)
        return

    with _sigterm_as_shutdown():
        if args.command is None:
            # Default to TUI, but never drop automation into the menu (#258).
            if not _stdin_is_tty():
                parser.print_help(sys.stderr)
                sys.exit(cmd_tui(args))
            result = cmd_tui(args)
            if result:
                sys.exit(result)
        elif hasattr(args, 'func'):
            result = args.func(args)
            if result:
                sys.exit(result)
        else:
            parser.print_help()


if __name__ == "__main__":
    main()
