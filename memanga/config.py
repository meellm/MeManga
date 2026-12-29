"""
Configuration management for MeManga
"""

import logging
import math
import os
import re
import sys
import threading
import time
import uuid
import yaml
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, List, Mapping, Optional

from . import keyring_access
from .perf import timed
from .persist import atomic_write_text
from .process_lock import ConfigDirBusy, ConfigDirLock, ConfigDirLockError
from .schema import (SCHEMA_VERSION_KEY, SchemaVersionError, add_schema_version,
                     migrate as migrate_schema)
from .trackers.model import (anilist_client_id_problem, mal_client_id_problem,
                             redirect_uri_problem)

logger = logging.getLogger(__name__)

APP_DIR_NAME = "memanga"

# Issue #221: `--config-dir DIR` wins over $MEMANGA_CONFIG_DIR, which
# wins over the platform default (issue #249). The CLI and the desktop
# app select the directory the same way.
CONFIG_DIR_ENV = "MEMANGA_CONFIG_DIR"

# Files that mark a directory as holding a user's MeManga data. Logs,
# the lock file and the cover cache alone do not count.
DATA_FILES = ("config.yaml", "state.json", "config.yaml.bak", "state.json.bak")

# Left in the old directory after it was moved (issue #249).
MOVED_NOTE = "MOVED.txt"

# Issue #409: layout version of config.yaml (see memanga.schema). When
# it is bumped, register ``old_version: migrate_fn`` below.
CONFIG_SCHEMA_VERSION = 1
_CONFIG_MIGRATIONS = {
    0: add_schema_version,
}

# Config.save_later(): seconds from the first unsaved request to the
# write, which runs on a worker thread. Config.flush_pending(): longest
# wait, in seconds, for that write by default.
SAVE_LATER_DELAY = 0.3
FLUSH_TIMEOUT = 5.0


def platform_config_dir(platform=None, environ=None, home=None) -> Path:
    """The platform's per-user config root for MeManga (issue #249).

    - Windows: ``%APPDATA%\\memanga`` (the roaming application data
      folder; ``~\\AppData\\Roaming`` when APPDATA is unset).
    - macOS: ``~/Library/Application Support/memanga``.
    - Linux and other systems: ``$XDG_CONFIG_HOME/memanga``, or
      ``~/.config/memanga`` when the variable is unset, empty or not an
      absolute path (XDG Base Directory Specification).

    The arguments exist for tests; by default the running system is used.
    """
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    if platform == "win32":
        base = environ.get("APPDATA")
        root = Path(base) if base and os.path.isabs(base) else home / "AppData" / "Roaming"
    elif platform == "darwin":
        root = home / "Library" / "Application Support"
    else:
        base = environ.get("XDG_CONFIG_HOME")
        root = Path(base) if base and os.path.isabs(base) else home / ".config"
    return root / APP_DIR_NAME


def legacy_config_dir(home=None) -> Path:
    """Where every platform kept config and state before issue #249."""
    home = Path.home() if home is None else Path(home)
    return home / ".config" / APP_DIR_NAME


def explicit_config_dir(cli_value=None) -> Optional[Path]:
    """The directory chosen with ``--config-dir`` (``cli_value``) or
    ``$MEMANGA_CONFIG_DIR``, or None when neither is set."""
    value = cli_value or os.environ.get(CONFIG_DIR_ENV)
    if not value:
        return None
    return Path(value).expanduser().absolute()


def selected_config_dir(cli_value=None) -> Path:
    """The config root for this run: an explicit directory as is, else
    :func:`default_config_dir`. An explicit directory never moves the
    legacy folder."""
    return explicit_config_dir(cli_value) or default_config_dir()


def default_config_dir() -> Path:
    """Config root used when none is selected (issue #249).

    The platform directory (see :func:`platform_config_dir`) is used,
    unless only the legacy ``~/.config/memanga`` holds data: that
    directory is then moved there once by
    :func:`migrate_legacy_config_dir`, or kept in use if it cannot be
    moved safely. ``--config-dir`` and ``$MEMANGA_CONFIG_DIR`` bypass this.
    """
    native = platform_config_dir()
    legacy = legacy_config_dir()
    if _same_dir(native, legacy) or has_config_data(native) or not has_config_data(legacy):
        return native
    return migrate_legacy_config_dir(legacy, native)


def default_root_moved(root) -> bool:
    """True when ``root`` is the legacy folder that default_config_dir()
    returned, but another process has since moved it to the platform
    folder: it holds no data any more and the platform folder does. A
    root selected this way must not be loaded or saved (issue #249)."""
    native = platform_config_dir()
    legacy = legacy_config_dir()
    return (_same_dir(root, legacy) and not _same_dir(native, legacy)
            and not has_config_data(legacy) and has_config_data(native))


def has_config_data(directory) -> bool:
    """True when ``directory`` holds MeManga config or state files."""
    directory = Path(directory)
    return any((directory / name).is_file() for name in DATA_FILES)


def _same_dir(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _refers_to_itself(directory: Path) -> bool:
    """True when config.yaml or state.json names a path inside the legacy
    directory (for example a download folder there), which a move would
    break. Errs on the side of True."""
    for name in ("config.yaml", "state.json"):
        try:
            text = (directory / name).read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        except OSError:
            return True
        # Fold YAML/JSON backslash escapes and Windows separators.
        text = text.lower().replace("\\\\", "/").replace("\\", "/")
        if f".config/{APP_DIR_NAME}" in text:
            return True
    return False


def migrate_legacy_config_dir(legacy, native) -> Path:
    """Move ``legacy`` to ``native`` once; return the directory to use.

    The move is a single directory rename taken under the legacy
    directory's process lock (issue #244), so nothing is copied, merged
    or deleted and no other MeManga process can write during it. The
    legacy directory is kept in use, unchanged, when:

    - another process holds its lock (an older MeManga may be running);
    - ``native`` already exists and is not an empty directory;
    - its config or state names a path inside it;
    - the rename fails (another drive, permissions, open files).

    After a move, ``legacy`` is recreated with only a short note, so
    scheduled checks installed before the move still find their working
    and log directory.
    """
    legacy, native = Path(legacy), Path(native)
    lock = ConfigDirLock(legacy)
    try:
        lock.acquire()
    except (ConfigDirBusy, ConfigDirLockError):
        # Another process may be moving it right now.
        return native if has_config_data(native) else legacy
    try:
        # Re-check under the lock: another process may have moved it.
        if has_config_data(native) or not has_config_data(legacy):
            return native
        # This process already uses the legacy directory.
        if lock.joined:
            return legacy
        if _refers_to_itself(legacy):
            return legacy
        if native.exists():
            if not native.is_dir() or any(native.iterdir()):
                return legacy
            native.rmdir()
        native.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            # Windows cannot rename a folder with an open file in it; a
            # process that opens the lock now makes the rename fail.
            lock.release()
        os.rename(legacy, native)
    except OSError:
        return legacy
    finally:
        lock.release()
    _leave_moved_note(legacy, native)
    return native


def _leave_moved_note(legacy: Path, native: Path):
    try:
        legacy.mkdir(parents=True, exist_ok=True)
        (legacy / MOVED_NOTE).write_text(
            "MeManga now keeps its settings and library in:\n"
            f"{native}\n\n"
            "This folder is kept so scheduled checks installed earlier keep "
            "working. After reinstalling the daily check (Settings in the "
            "app, or `memanga cron install`), it can be deleted.\n",
            encoding="utf-8",
        )
    except OSError:
        pass


class ConfigError(Exception):
    """The config file exists but cannot be loaded."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PostProcessingSettings:
    """The checked ``delivery.post_processing`` settings (issue #293).

    A value of the wrong type counts as unset, so a quoted ``"false"``
    can never turn the command on.
    """

    enabled: bool = False
    # Often holds paths or tokens, so it is not part of the repr.
    command: str = field(default="", repr=False)
    fail_on_error: bool = False

    @classmethod
    def from_mapping(cls, raw: Any) -> "PostProcessingSettings":
        """The settings in ``raw``, a ``delivery.post_processing`` value."""
        if not isinstance(raw, Mapping):
            return cls()
        values = {}
        for item in fields(cls):
            value = raw.get(item.name)
            key = f"delivery.post_processing.{item.name}"
            if value is not None and config_value_problem(key, value) is None:
                values[item.name] = value
        return cls(**values)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliverySettings:
    """The checked ``delivery.*`` settings at one moment (issue #293).

    Read it from :attr:`Config.delivery` each time: it does not follow
    later changes. Keys it does not cover stay available through
    :meth:`Config.get`. ``download_dir`` is None when the configured
    path cannot be resolved (``~name`` for an unknown user).
    """

    mode: str
    download_dir: Optional[Path]
    delete_after_send: bool
    output_format: str
    naming_template: str
    post_processing: PostProcessingSettings


class Config:
    """Manages configuration file.

    Thread-safe: ``_lock`` serializes `_data` mutations from background
    threads (cover backfill, cover fetch on add) and the YAML snapshot
    of each save. ``_save_lock`` serializes the file writes, and a newer
    snapshot is never overwritten on disk by an older one (see
    ``save``). Lock order: ``_lock``, then ``_save_lock``, then
    ``_pending``; callers outside this class may hold ``_lock`` around a
    ``save()``, and ``writes_held`` holds the first two for a caller that
    puts config.yaml back itself. Writes are atomic via tempfile +
    os.replace so a crash mid-save can never truncate the user's config.

    ``save_later`` writes on a worker thread a moment after the first
    unsaved request; ``flush_pending`` writes what is still waiting and
    says whether everything requested is on disk.

    With ``tolerate_errors=True`` an unreadable or invalid config file
    does not raise: defaults are loaded, the problem is kept in
    ``load_error`` and ``save()`` refuses to write, so the broken file is
    never overwritten. The CLI uses this so `memanga doctor` can still
    report the problem.

    Issue #293: a known section that is not a mapping makes the file
    invalid, since merging defaults over it would lose it on the next
    save. A single bad value does not: it stays in the file, is listed
    by ``validation_problems``, and typed access (``delivery``) uses the
    default instead. Keys outside the schema are kept as they are and
    remain available through ``get`` and ``set``.
    """

    def __init__(self, config_dir=None, tolerate_errors=False):
        if config_dir:
            self.config_dir = Path(config_dir)
        else:
            self.config_dir = default_config_dir()

        self.config_path = self.config_dir / "config.yaml"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # Publication order of the saves: each snapshot gets a number
        # under _lock; a write takes _save_lock and is skipped when a
        # later snapshot (or a reload) is already the file's content.
        # Reentrant: a writes_held() block saves inside it.
        self._save_lock = threading.RLock()
        self._snapshot_seq = 0
        self._published_seq = 0
        # save_later() bookkeeping, under _pending (a leaf lock: nothing
        # else is taken while it is held). Each request takes the next
        # number in _requested; _saved is the highest request a
        # successful save's snapshot covered. Unsaved while
        # _requested > _saved. _due is when the worker writes, _writer
        # the worker thread, _failures counts its failed writes.
        self._pending = threading.Condition(threading.Lock())
        self._requested = 0
        self._saved = 0
        self._due: Optional[float] = None
        self._writer: Optional[threading.Thread] = None
        self._failures = 0
        # Saves between their snapshot and the end of their write:
        # snapshot number -> the request number it covers. The worker does
        # not write again while one of them covers every request.
        self._inflight = {}
        self._tolerate_errors = tolerate_errors
        self.load_error = None
        self._data = self._load()
    
    def _load(self):
        """Load config from file."""
        self.load_error = None
        if self.config_path.exists():
            try:
                # Explicit UTF-8: titles are arbitrary Unicode and the
                # platform default encoding may not represent them.
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                if not isinstance(data, dict):
                    raise ConfigError("config file does not contain a YAML mapping")
                # Issue #409: upgrade an older layout before the defaults
                # are merged in; refuse a config from a newer MeManga.
                try:
                    data = migrate_schema(data, CONFIG_SCHEMA_VERSION,
                                          _CONFIG_MIGRATIONS, "config")
                except SchemaVersionError as e:
                    raise ConfigError(str(e)) from None
                # Issue #293: checked before defaults are merged over them.
                # An empty section is what commenting out its keys leaves.
                broken = config_section_problems(data, allow_empty=True)
                if broken:
                    raise ConfigError("; ".join(broken))
            except (OSError, UnicodeDecodeError, yaml.YAMLError, ConfigError) as e:
                if not self._tolerate_errors:
                    raise
                self.load_error = str(e)
                return self._default_config()
            # Merge with defaults to ensure new fields exist
            _fill_defaults(data, self._default_config())
            return data
        return self._default_config()

    def _default_config(self):
        """Return default configuration."""
        return {
            SCHEMA_VERSION_KEY: CONFIG_SCHEMA_VERSION,
            "manga": [],
            "delivery": {
                "mode": "local",  # "local" or "email"
                "download_dir": str(Path.home() / "Downloads" / "MeManga"),
                "delete_after_send": False,  # Delete file after sending to Kindle
                "output_format": "pdf",  # "pdf", "epub", "cbz", "zip", "jpg", "png", or "webp"
                "naming_template": "{title} - Chapter {chapter}",  # File naming pattern
                "post_processing": {
                    # Optional command run after each chapter's output
                    # file/folder is created. Disabled by default. See docs
                    # for available placeholders/env vars.
                    "enabled": False,
                    "command": "",
                    "fail_on_error": False,  # True marks the chapter failed
                },
            },
            "email": {
                "kindle_email": "",
                "sender_email": "",
                "smtp_server": "smtp.gmail.com",
                "smtp_port": 587,
                # "auto": implicit TLS on port 465, STARTTLS otherwise
                "smtp_tls": "auto",
                "smtp_timeout": 60,  # seconds per SMTP operation
                "max_email_mb": 25,  # mail provider's email size limit
                "app_password": "",
            },
            "cron": {
                "enabled": False,
                "time": "06:00",
            },
            "gui": {
                "sort_by": "title",
                "auto_check": True,
                "auto_check_interval": 3600,
                # Reader prefetch (issue #107). Off by default: while
                # reading a manual-mode manga, the reader quietly queues
                # the immediate next available chapter in the background.
                "reader_prefetch_next": False,
                # Desktop network behaviour (issue #337). The connectivity
                # check opens a bare TCP connection (no data sent) to the
                # first reachable host so the app can tell when it is
                # offline; an empty host list means the built-in hosts in
                # gui/network_status.py.
                "network_check": True,
                "network_check_hosts": [],
                # Look up missing or broken covers on MangaDex. Also skipped
                # whenever mangadex.org is turned off in Sources.
                "mangadex_cover_fallback": True,
                # Chapter-count chips on Search (issue #405): one
                # chapter-list fetch per result, retried when it fails.
                "search_chapter_counts": True,
                # Size limit of the cover image cache on disk, in MB
                # (issue #404). Past it, the covers used longest ago are
                # removed; they are fetched again when needed.
                "cover_cache_max_mb": 200,
            },
            # Built-in reader behaviour (issue #104). Kept separate from
            # delivery.delete_after_send, which is tied to email delivery —
            # this is reader-driven local cleanup. Off by default: a chapter
            # stays on disk after it is read unless the user opts in.
            "reader": {
                "remove_after_read": False,
                # Reader view defaults; a manga's own choice (stored on
                # its library entry) wins over these.
                "direction": "rtl",
                "fit": "page",
                "cover_alone": True,
                "strip_width": "medium",
                "page_gap": "none",
                # Clicking the left or right third of a page turns it.
                "click_zones": True,
            },
            "mangadex": {
                "data_saver": False,
                "removed_group_ids": [],
            },
            # Partial-chapter tolerance (issue #86). Off by default: any
            # missing page still aborts the chapter and discards output.
            # When enabled, a chapter whose failure rate is within
            # threshold_percent is kept with only the pages that succeeded.
            "partial_chapters": {
                "enabled": False,
                "threshold_percent": 5,  # max % of pages allowed to fail
            },
            # List trackers. Series are linked to a tracker in their own
            # entry (``trackers`` in a manga entry); tokens are never here.
            # An empty client ID means the built-in one, when there is one.
            "trackers": {
                "auto_sync": True,
                "anilist": {"client_id": ""},
                "mal": {"client_id": "", "redirect_uri": ""},
            },
        }
    
    def reload(self):
        """Re-read config from disk, discarding any in-memory changes.

        Useful when another process (e.g. the CLI) has updated the file
        and this instance needs to pick up the changes.

        A write already in progress finishes first. A snapshot taken
        before the reload is never written after it, and requests from
        ``save_later`` are dropped with the changes they were for.
        """
        with self._lock:
            with self._save_lock:
                self._data = self._load()
                self._published_seq = self._snapshot_seq
            with self._pending:
                self._saved = self._requested
                self._due = None
                self._pending.notify_all()

    def get(self, key, default=None):
        """Get a config value."""
        keys = key.split(".")
        value = self._data
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default
            if value is None:
                return default
        return value
    
    def set(self, key, value):
        """Set a config value. Thread-safe (holds ``_lock``)."""
        keys = key.split(".")
        with self._lock:
            data = self._data
            for k in keys[:-1]:
                if k not in data or not isinstance(data[k], dict):
                    data[k] = {}
                data = data[k]
            data[keys[-1]] = value
    
    def _refuse_if_unloaded(self):
        if self.load_error:
            raise ConfigError(
                f"Refusing to overwrite {self.config_path}, which could not "
                f"be loaded: {self.load_error}"
            )

    @timed("config.save")
    def save(self):
        """Save config to file atomically. Thread-safe.

        Snapshots `_data` under ``_lock``, then writes to a temp file and
        atomically replaces the live file under ``_save_lock``. Saves on
        several threads publish in snapshot order: a write whose snapshot
        is older than the file's content is skipped, since the later
        snapshot already holds its changes. A successful save also covers
        every ``save_later`` request made before its snapshot; while it is
        writing, the save_later worker waits for it instead of writing the
        same requests again.
        """
        self._refuse_if_unloaded()
        with self._lock:
            self._refuse_if_unloaded()
            payload = yaml.dump(
                self._data, default_flow_style=False, allow_unicode=True,
            )
            self._snapshot_seq += 1
            seq = self._snapshot_seq
            with self._pending:
                covers = self._requested
                self._inflight[seq] = covers

        try:
            with self._save_lock:
                if seq > self._published_seq:
                    # Issue #243: keep the previous config as config.yaml.bak.
                    atomic_write_text(
                        self.config_path, payload,
                        backup_path=self.config_dir / "config.yaml.bak")
                    self._published_seq = seq
            with self._pending:
                if covers > self._saved:
                    self._saved = covers
        finally:
            # Every exit after the snapshot was registered: success, skip
            # or failure. A waiting worker then decides again.
            with self._pending:
                self._inflight.pop(seq, None)
                self._pending.notify_all()

    @contextmanager
    def writes_held(self):
        """Hold ``_lock``, then ``_save_lock``, for a caller that reads
        config.yaml's bytes and may write them back itself (the tracker
        importer's commit and rollback).

        Entering waits for a write in progress. Inside the block no write
        of this Config runs on another thread, so the bytes read are the
        last published save and nothing replaces the file under the
        caller. Saves on the holding thread still write (both locks are
        reentrant).

        Yields ``restored``, to be called inside the block after
        config.yaml was put back to bytes read inside it. The block's own
        published saves then no longer count: snapshots taken before the
        block may publish again, in their order, and the ``save_later``
        requests those saves covered are unsaved again, with a writer
        started for them.
        """
        with self._lock, self._save_lock:
            with self._pending:
                published, saved = self._published_seq, self._saved

            def restored():
                self._published_seq = published
                with self._pending:
                    if self._saved > saved:
                        self._saved = saved
                        if self._due is None:
                            self._due = time.monotonic() + SAVE_LATER_DELAY
                        if self._writer is None:
                            self._start_writer()
                    self._pending.notify_all()
            yield restored

    @property
    def save_pending(self) -> bool:
        """True while a ``save_later`` request is not on disk yet."""
        with self._pending:
            return self._requested > self._saved

    def save_later(self):
        """Save soon, on a worker thread, instead of now.

        The caller has already changed the config in memory. The write
        starts SAVE_LATER_DELAY seconds after the first request that is
        not saved yet, so later requests never postpone it, and covers
        every request made before its snapshot. Any ``save()`` in the
        meantime covers them as well. A failed write is logged without
        values and stays unsaved; the next request, ``save()`` or
        ``flush_pending()`` tries again. Raises ConfigError, writing
        nothing, while ``load_error`` is set.
        """
        self._refuse_if_unloaded()
        with self._pending:
            self._requested += 1
            if self._due is None:
                self._due = time.monotonic() + SAVE_LATER_DELAY
            if self._writer is None:
                self._start_writer()
            else:
                # A worker waiting on a covering save in flight: this
                # request is not covered by it, so it decides again.
                self._pending.notify_all()

    def flush_pending(self, timeout: float = FLUSH_TIMEOUT) -> bool:
        """Write what ``save_later`` still has waiting, now.

        Returns True once every request is on disk and no writer thread
        is left, at once (writing nothing) when nothing is waiting.
        Returns False when the write failed or did not finish within
        ``timeout`` seconds; the requests then stay unsaved, a write in
        progress goes on, and a later call tries again. A failure is
        not raised here; the worker has logged it.
        """
        deadline = time.monotonic() + timeout
        with self._pending:
            failures = self._failures
            if self._requested > self._saved:
                self._due = time.monotonic()
                if self._writer is None:
                    self._start_writer()
            self._pending.notify_all()
            while True:
                if self._requested <= self._saved and self._writer is None:
                    return True
                if self._failures != failures:
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._pending.wait(remaining)

    def _start_writer(self) -> bool:
        """Start the save_later worker. Caller holds ``_pending``.

        When the thread can't be started, no writer is left registered
        and the failure is counted (a waiting ``flush_pending`` returns
        False): the requests stay unsaved, and the next ``save_later``,
        ``save`` or ``flush_pending`` tries again. False then."""
        writer = threading.Thread(target=self._write_pending,
                                  name="memanga-config-save", daemon=True)
        self._writer = writer
        try:
            writer.start()
        except RuntimeError as error:
            self._writer = None
            self._failures += 1
            self._pending.notify_all()
            # The type only, as for a failed write: no values in the log.
            logger.error(
                "Could not start saving the settings (%s); they are kept "
                "and saved again on the next change or on exit",
                type(error).__name__)
            return False
        return True

    def _write_pending(self):
        """The save_later worker: wait until due, save, and go on while
        newer requests wait. Ends when nothing is unsaved, or after a
        failed write; a request that arrived during it gets a new worker
        (no retry loop: every further try needs a request, a save or a
        flush).
        When due while a save in flight already covers every request, it
        waits for that save (each one notifies when it ends) instead of
        writing the same requests again."""
        pending = self._pending
        while True:
            with pending:
                while True:
                    if self._requested <= self._saved:
                        self._writer = None
                        self._due = None
                        pending.notify_all()
                        return
                    now = time.monotonic()
                    if self._due is None:
                        self._due = now + SAVE_LATER_DELAY
                    if now >= self._due:
                        if any(covers >= self._requested
                               for covers in self._inflight.values()):
                            pending.wait()
                            continue
                        break
                    pending.wait(self._due - now)
                attempt = self._requested
                self._due = None
            saved = False
            try:
                self.save()
                saved = True
            except (ConfigError, OSError, UnicodeError, yaml.YAMLError) as error:
                # Values stay out of the log: the config holds secrets.
                logger.error(
                    "Could not save the settings (%s); they are kept and "
                    "saved again on the next change or on exit",
                    type(error).__name__)
            finally:
                # Also for an error nobody expected, which ends this thread:
                # a writer left registered would block every later save.
                if not saved:
                    self._writer_failed(attempt)
            if not saved:
                return

    def _writer_failed(self, attempt: int) -> None:
        with self._pending:
            self._failures += 1
            self._writer = None
            if self._requested > attempt and self._due is not None:
                self._start_writer()
            else:
                self._due = None
            self._pending.notify_all()

    def update_manga(self, title, mutator):
        """Atomically mutate the manga entry with the given title.

        ``mutator`` is called with the entry dict while the lock is held;
        any return value is ignored. Saves automatically when the mutator
        returns truthy (or returns ``None``, the common "I mutated in
        place" case). Returns True if an entry was found.
        """
        with self._lock:
            for entry in self._data.get("manga", []):
                if entry.get("title") == title:
                    result = mutator(entry)
                    # None == "I mutated in place"; False == "skip save"
                    needs_save = result is None or bool(result)
                    break
            else:
                return False
        if needs_save:
            self.save()
        return True
    
    def reset(self):
        """Reset to default config and save it. Thread-safe: the lock is
        held across both, so no other thread's change lands in between."""
        with self._lock:
            self._data = self._default_config()
            self.save()
    
    @property
    def validation_problems(self) -> List[str]:
        """Known settings with an invalid value, as ``key: reason``.

        Never contains the value, which may be a secret (issue #293).
        """
        with self._lock:
            return config_problems(self._data)

    @property
    def validation_notice(self) -> Optional[str]:
        """What to tell the user about invalid settings, or None."""
        problems = self.validation_problems
        if not problems:
            return None
        lines = "\n".join(f"  {problem}" for problem in problems)
        return (f"Some settings in {self.config_path} are not valid and may "
                f"be ignored:\n{lines}\nFix them in that file, or run "
                "`memanga config edit`.")

    def _known(self, key):
        """The stored value of schema key ``key``, or its default when it
        is unset or invalid."""
        value = self.get(key)
        if value is not None and config_value_problem(key, value) is None:
            return value
        node = self._default_config()
        for part in key.split("."):
            node = node[part]
        return node

    @property
    def delivery(self) -> DeliverySettings:
        """The checked ``delivery.*`` settings, read now (issue #293)."""
        with self._lock:
            try:
                download_dir = self.download_dir
            except (RuntimeError, ValueError):
                # Reading another setting must not fail over this one.
                download_dir = None
            return DeliverySettings(
                mode=self.delivery_mode,
                download_dir=download_dir,
                delete_after_send=self._known("delivery.delete_after_send"),
                output_format=self.output_format,
                naming_template=self._known("delivery.naming_template"),
                post_processing=PostProcessingSettings.from_mapping(
                    self.get("delivery.post_processing")),
            )

    # Convenience properties
    @property
    def delivery_mode(self):
        return self._known("delivery.mode")

    @property
    def download_dir(self):
        value = self.get("delivery.download_dir")
        # Issue #293: an empty path would mean the current directory.
        if value is None or config_value_problem("delivery.download_dir", value):
            value = str(self.config_dir / "downloads")
        return Path(value).expanduser()

    @property
    def email_enabled(self):
        # bool() matters: `and` would otherwise leak the kindle_email
        # string, which Qt setters like setChecked() reject (issue #55).
        return self.delivery_mode == "email" and bool(self.get("email.kindle_email"))

    @property
    def output_format(self):
        # An unknown format has always been saved as a PDF, the default.
        return self._known("delivery.output_format")

    @property
    def partial_enabled(self):
        """Whether partial-chapter tolerance is turned on (issue #86)."""
        return bool(self.get("partial_chapters.enabled", False))

    @property
    def partial_threshold(self):
        """Max share of pages allowed to fail before a partial is refused,
        as a percentage clamped to [0, 100]. Falls back to 5 for garbage or
        out-of-range values persisted by an older/hand-edited config."""
        try:
            value = float(self.get("partial_chapters.threshold_percent", 5))
        except (OverflowError, TypeError, ValueError):
            return 5.0
        # Clamping would turn NaN or infinity into 100: every page
        # allowed to fail.
        if not math.isfinite(value):
            return 5.0
        return max(0.0, min(100.0, value))

    @property
    def reader_prefetch_enabled(self):
        """Whether the reader prefetches the next manual-mode chapter
        while reading (issue #107)."""
        return bool(self.get("gui.reader_prefetch_next", False))

    @property
    def reader_remove_after_read(self) -> bool:
        """Whether a finished chapter is removed (issue #104). Only a
        real ``true`` turns it on: text like ``"no"`` is truthy (#293)."""
        return self._known("reader.remove_after_read")

    @property
    def reader_click_zones(self) -> bool:
        """Whether a click on the left or right third of a page turns it
        in the built-in reader. Only a real boolean counts; an invalid
        value reads as the default."""
        return self._known("reader.click_zones")

    @property
    def cron_enabled(self) -> bool:
        """``cron.enabled`` as a real boolean, for a checkbox (#293)."""
        return self._known("cron.enabled")


_KEYRING_SERVICE = "memanga"
_KEYRING_KEY = "app_password"

# Issue #247: headless and container installs inject the app password
# instead of storing it. Either variable wins over the keyring and
# config.yaml; setting both is an error (as with Docker's *_FILE
# convention). A password from them is never written anywhere.
SMTP_PASSWORD_ENV = "MEMANGA_SMTP_PASSWORD"
SMTP_PASSWORD_FILE_ENV = "MEMANGA_SMTP_PASSWORD_FILE"

# A password file larger than this is not a password file.
_PASSWORD_FILE_MAX_BYTES = 4096


class AppPasswordError(Exception):
    """$MEMANGA_SMTP_PASSWORD(_FILE) is set but cannot be used, or, for
    :class:`AppPasswordUnread`, the keyring did not give a saved one. The
    message never contains the password.

    Messages built from it must not put a colon right after the word
    "password" ("App password: ..."): log redaction (memanga.output)
    treats that as a secret and masks the next word.
    """


class AppPasswordUnread(AppPasswordError):
    """A saved app password may exist, but the keyring did not give it."""


APP_PASSWORD_UNREAD = (
    "The app password could not be read: the system keyring is locked or "
    "did not answer. Unlock it and send again.")
APP_PASSWORD_NOT_REMOVED = (
    "The app password was not removed: the system keyring is locked or "
    "cannot be reached, and may still hold it. Unlock or start the keyring "
    "and try again.")


def app_password_override(environ=None):
    """The app password injected through the environment (issue #247).

    Returns ``(variable_name, password)``, or None when neither
    variable is set (an empty value counts as unset). Raises
    AppPasswordError when both are set or the file cannot be used.
    """
    environ = os.environ if environ is None else environ
    value = environ.get(SMTP_PASSWORD_ENV) or None
    file_name = environ.get(SMTP_PASSWORD_FILE_ENV) or None
    if value and file_name:
        raise AppPasswordError(
            f"{SMTP_PASSWORD_ENV} and {SMTP_PASSWORD_FILE_ENV} are both set; "
            "set only one")
    if value:
        return SMTP_PASSWORD_ENV, value
    if not file_name:
        return None
    invalid_path = AppPasswordError(
        f"{SMTP_PASSWORD_FILE_ENV} path {file_name!r} is not a valid file path")
    try:
        path = Path(file_name).expanduser()
    except RuntimeError:
        # "~name" for an unknown user, or no home folder at all.
        raise AppPasswordError(
            f"cannot resolve the home folder in {SMTP_PASSWORD_FILE_ENV} "
            f"path {file_name!r}") from None
    except ValueError:
        # A NUL in "~name" fails the user lookup on POSIX.
        raise invalid_path from None
    try:
        with open(path, "rb") as f:
            raw = f.read(_PASSWORD_FILE_MAX_BYTES + 1)
    except OSError as e:
        raise AppPasswordError(
            f"cannot read {SMTP_PASSWORD_FILE_ENV} file {path} "
            f"({e.strerror or type(e).__name__})") from None
    except ValueError:
        # An embedded NUL character, for example.
        raise invalid_path from None
    if len(raw) > _PASSWORD_FILE_MAX_BYTES:
        raise AppPasswordError(
            f"{SMTP_PASSWORD_FILE_ENV} file {path} is too large to be a password")
    try:
        # Secret files usually end with a newline; the password does not.
        password = raw.decode("utf-8-sig").rstrip("\r\n")
    except UnicodeDecodeError:
        raise AppPasswordError(
            f"{SMTP_PASSWORD_FILE_ENV} file {path} is not UTF-8 text") from None
    if not password:
        raise AppPasswordError(f"{SMTP_PASSWORD_FILE_ENV} file {path} is empty")
    return SMTP_PASSWORD_FILE_ENV, password


def stored_app_password(cfg: Config, *, prompt: bool = True,
                        wait: Optional[float] = None) -> tuple[str, bool]:
    """``(password, unread)``: the app password as :func:`get_app_password`
    finds it, and whether a saved one may exist that could not be read.

    A password in the config file is newer than one in the keyring: a save
    the keyring keeps clears it there, and only a save the keyring refused
    writes it. The keyring may still hold the one from before.

    ``unread`` is True only when the keyring did not answer within
    ``wait`` seconds (see :mod:`memanga.keyring_access`), or refused
    because it is locked, and the config file holds no password. With
    ``prompt=False`` a keyring that would first ask the user to unlock it
    counts as not answering. Never raises.
    """
    try:
        override = app_password_override()
    except AppPasswordError as e:
        logger.warning("App password not available: %s", e)
        return "", False
    if override:
        return override[1], False
    stored = cfg.get("email.app_password", "")
    if str(stored or "").strip():
        return stored, False
    unread = False
    try:
        password = keyring_access.get_password(_KEYRING_SERVICE, _KEYRING_KEY,
                                               wait=wait, prompt=prompt)
        if password:
            return password, False
    except keyring_access.KeyringFailed as error:
        logger.debug("No password from the keyring (%s)", error)
        unread = error.locked
    return "", unread


def get_app_password(cfg: Config) -> str:
    """Get the app password: $MEMANGA_SMTP_PASSWORD or the file named by
    $MEMANGA_SMTP_PASSWORD_FILE, else the config file, else the keyring.

    Never raises. When an override is set but unusable, the problem is
    logged and "" is returned: a stored password is not used in its
    place, so delivery fails visibly instead of with a stale password.
    A keyring that does not answer in time counts as holding none.
    """
    return stored_app_password(cfg)[0]


def delivery_app_password(
    cfg: Config, *, prompt: bool = True, wait: Optional[float] = None
) -> str:
    """The app password to send with, read now. Raises AppPasswordUnread
    when a saved one may exist and the keyring did not give it; "" when
    there is none (the emailer then says it is not configured). An
    unusable override is logged and gives "", as in get_app_password.

    May wait for the keyring up to ``wait`` seconds (the default wait of
    memanga.keyring_access): call it on the thread that sends, never on
    the GUI thread. With ``prompt=False`` a keyring that would first ask
    the user counts as not answering.
    """
    password, unread = stored_app_password(cfg, prompt=prompt, wait=wait)
    if unread:
        raise AppPasswordUnread(APP_PASSWORD_UNREAD)
    return password


KEYRING_KEPT, KEYRING_LOCKED, KEYRING_FAILED, KEYRING_UNUSABLE = (
    "kept", "locked", "failed", "unusable")


def store_in_keyring(password: str, *, wait: Optional[float] = None) -> str:
    """Put the app password in the system keyring and say how that went:
    "kept"; "locked" when the keyring did not answer within ``wait``
    seconds or refused because it is locked; "failed" for any other error
    of a keyring that is there; "unusable" when there is none or it
    discards what it is given. Never raises and touches no config.

    May wait for the keyring (the default wait of memanga.keyring_access):
    not for the GUI thread. A write that lands after the wait is taken
    back there.
    """
    try:
        kept = keyring_access.set_password(_KEYRING_SERVICE, _KEYRING_KEY,
                                           password, wait=wait)
    except keyring_access.KeyringFailed as error:
        logger.debug("Keyring unavailable (%s); using the config file", error)
        if error.locked:
            return KEYRING_LOCKED
        return KEYRING_UNUSABLE if error.missing else KEYRING_FAILED
    # A backend that discards secrets does not raise; it is read back.
    if kept != password:
        logger.debug("The keyring did not keep the password; using the config file")
        return KEYRING_UNUSABLE
    return KEYRING_KEPT


def record_app_password(cfg: Config, password: str, kept: bool) -> str:
    """After :func:`store_in_keyring`: with ``kept`` a plain-text copy in
    the config file is cleared, without it the password is written
    there. Saves config when it changed; what the save raises is raised
    on. Returns where the password is: "keyring" or "config"."""
    if kept:
        if cfg.get("email.app_password"):
            cfg.set("email.app_password", "")
            cfg.save()
        return "keyring"
    cfg.set("email.app_password", password)
    cfg.save()
    return "config"


def set_app_password(cfg: Config, password: str) -> str:
    """Store the app password in the keyring, falling back to the config
    file. Saves config. Returns where it went: "keyring" or "config".
    A "config" result means the password is now in plain text in
    ``cfg.config_path``; callers tell the user (see
    :func:`plaintext_password_notice`). A keyring that does not answer in
    time counts as unusable.

    An empty password removes the stored one and returns "removed". Raises
    AppPasswordUnread, with nothing changed, when a keyring that is locked
    or fails may still hold one.
    """
    outcome = store_in_keyring(password)
    if not password and outcome in (KEYRING_LOCKED, KEYRING_FAILED):
        raise AppPasswordUnread(APP_PASSWORD_NOT_REMOVED)
    where = record_app_password(cfg, password, outcome == KEYRING_KEPT)
    return where if password else "removed"


def plaintext_password_notice(cfg: Config) -> str:
    """What to tell the user after set_app_password() returned "config"."""
    return (
        "No usable system keyring, so the app password was saved in plain "
        f"text in {cfg.config_path}. Keep that file private (on Linux and "
        "macOS it should be readable only by you, e.g. chmod 600). On "
        f"servers and in containers, set {SMTP_PASSWORD_FILE_ENV} or "
        f"{SMTP_PASSWORD_ENV} instead."
    )


# ============================================================================
# Keys the `config get/set` commands accept (issue #353)
# ============================================================================

OUTPUT_FORMATS = ("pdf", "epub", "cbz", "zip", "jpg", "png", "webp")

_TRUE_WORDS = {"true", "yes", "on", "1"}
_FALSE_WORDS = {"false", "no", "off", "0"}


class UnknownConfigKey(KeyError):
    """The dotted key is not one `config get/set` knows."""


# kind: bool | int | float | choice | str | time | list
# secret: never printed; read_only: owned by another command.
CONFIG_KEYS = {
    "delivery.mode": {"kind": "choice", "choices": ("local", "email")},
    "delivery.download_dir": {"kind": "str", "required": True},
    "delivery.delete_after_send": {"kind": "bool"},
    "delivery.output_format": {"kind": "choice", "choices": OUTPUT_FORMATS},
    "delivery.naming_template": {"kind": "str", "required": True},
    "delivery.post_processing.enabled": {"kind": "bool"},
    "delivery.post_processing.command": {"kind": "str"},
    "delivery.post_processing.fail_on_error": {"kind": "bool"},
    "email.kindle_email": {"kind": "str"},
    "email.sender_email": {"kind": "str"},
    "email.smtp_server": {"kind": "str", "required": True},
    "email.smtp_port": {"kind": "int", "min": 1, "max": 65535},
    # Choices match SMTP_TLS_MODES in emailer.py.
    "email.smtp_tls": {"kind": "choice",
                       "choices": ("auto", "starttls", "implicit")},
    "email.smtp_timeout": {"kind": "int", "min": 1, "max": 600},
    # Bounds match MIN/MAX_EMAIL_SIZE_MB in emailer.py.
    "email.max_email_mb": {"kind": "int", "min": 10, "max": 50},
    "email.app_password": {"kind": "str", "secret": True},
    # Issue #345: choices match KINDLE_SCOPES in email_settings.py. Not in
    # the defaults: unset keeps the pre-#345 "all" for existing configs.
    "email.kindle_scope": {"kind": "choice", "choices": ("all", "selected")},
    "cron.enabled": {"kind": "bool", "read_only": "memanga cron install/remove"},
    "cron.time": {"kind": "time", "read_only": "memanga cron install --time HH:MM"},
    "gui.sort_by": {"kind": "choice", "choices": (
        "title", "last_updated", "recently_added", "chapter_count", "status")},
    "gui.auto_check": {"kind": "bool"},
    "gui.auto_check_interval": {"kind": "int", "min": 60},
    "gui.reader_prefetch_next": {"kind": "bool"},
    "gui.network_check": {"kind": "bool"},
    "gui.network_check_hosts": {
        "kind": "list", "items": "host_port", "read_only": "memanga config edit"},
    "gui.mangadex_cover_fallback": {"kind": "bool"},
    "gui.search_chapter_counts": {"kind": "bool"},
    # Bounds match MIN/MAX_DISK_LIMIT_MB in gui/cache.py.
    "gui.cover_cache_max_mb": {"kind": "int", "min": 10, "max": 10000},
    # Not in the defaults on purpose: missing means the system's own
    # default, read once at start by the Qt Quick interface
    # (gui/quick/platform/chrome_select.py).
    "gui.native_title_bar": {"kind": "bool"},
    # Not in the defaults: missing means "grid" / the older two-page
    # setting. Choices match VIEW_MODES in gui/quick/viewmodels/library.py
    # and in gui/quick/reader/options.py.
    "gui.view_mode": {"kind": "choice", "choices": ("grid", "list")},
    "gui.reader_view_mode": {"kind": "choice",
                             "choices": ("continuous", "single", "double")},
    "reader.remove_after_read": {"kind": "bool"},
    # Choices match the reader's options (gui/quick/reader/layout.py).
    "reader.direction": {"kind": "choice", "choices": ("rtl", "ltr")},
    "reader.fit": {"kind": "choice",
                   "choices": ("page", "width", "height", "original")},
    "reader.cover_alone": {"kind": "bool"},
    "reader.strip_width": {"kind": "choice",
                           "choices": ("narrow", "medium", "wide", "window")},
    "reader.page_gap": {"kind": "choice", "choices": ("none", "small")},
    "reader.click_zones": {"kind": "bool"},
    # Not in the defaults: missing means on (gui/quick/seams/read_online.py).
    "reader.read_online": {"kind": "bool"},
    "mangadex.data_saver": {"kind": "bool"},
    "mangadex.removed_group_ids": {
        "kind": "list", "items": "group_id",
        "read_only": "memanga config --mangadex-remove-group"},
    "partial_chapters.enabled": {"kind": "bool"},
    "partial_chapters.threshold_percent": {"kind": "float", "min": 0, "max": 100},
    # "format" names a check in _FORMAT_CHECKS; an empty value always passes.
    "trackers.auto_sync": {"kind": "bool"},
    "trackers.anilist.client_id": {"kind": "str", "format": "anilist_client_id"},
    "trackers.mal.client_id": {"kind": "str", "format": "mal_client_id"},
    "trackers.mal.redirect_uri": {"kind": "str", "format": "loopback_url"},
}

# Checks of text keys with a fixed form; see memanga.trackers.model.
_FORMAT_CHECKS = {
    "anilist_client_id": anilist_client_id_problem,
    "mal_client_id": mal_client_id_problem,
    "loopback_url": redirect_uri_problem,
}


def config_key_spec(key):
    """Return the schema entry for ``key``; raise UnknownConfigKey."""
    try:
        return CONFIG_KEYS[key]
    except KeyError:
        raise UnknownConfigKey(key) from None


def _is_hhmm(value) -> bool:
    parts = str(value).split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return False
    return 0 <= int(parts[0]) <= 23 and 0 <= int(parts[1]) <= 59


def parse_host_port(text):
    """``"host:port"`` (or ``"[v6]:port"``) as ``(host, port)``, or None.

    Only a bare host and port: URLs, paths and whitespace are rejected.
    """
    if not isinstance(text, str):
        return None
    host, sep, port = text.strip().rpartition(":")
    if not sep or not port.isdigit() or not 1 <= int(port) <= 65535:
        return None
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not host or any(c.isspace() or c in "/@[]" for c in host):
        return None
    if ":" in host and not text.strip().startswith("["):
        return None  # IPv6 needs brackets so the port is unambiguous
    return host, int(port)


def _range_problem(spec, value):
    low, high = spec.get("min"), spec.get("max")
    if low is not None and value < low:
        return f"must be at least {low:g}"
    if high is not None and value > high:
        return f"must be at most {high:g}"
    return None


def parse_config_value(key, text):
    """Turn the command-line ``text`` for ``key`` into the stored value.

    Raises UnknownConfigKey for keys outside CONFIG_KEYS and ValueError
    with a short reason for values the key does not accept.
    """
    spec = config_key_spec(key)
    kind = spec["kind"]
    text = str(text)
    if kind == "bool":
        word = text.strip().lower()
        if word in _TRUE_WORDS:
            return True
        if word in _FALSE_WORDS:
            return False
        raise ValueError("expected true or false")
    if kind in ("int", "float"):
        try:
            value = int(text.strip()) if kind == "int" else float(text.strip())
        except ValueError:
            raise ValueError("expected a whole number" if kind == "int"
                             else "expected a number") from None
        if kind == "float" and value != value:  # NaN
            raise ValueError("expected a number")
        problem = _range_problem(spec, value)
        if problem:
            raise ValueError(problem)
        return value
    if kind == "choice":
        word = text.strip().lower()
        if word not in spec["choices"]:
            raise ValueError("expected one of: " + ", ".join(spec["choices"]))
        return word
    if kind == "time":
        if not _is_hhmm(text.strip()):
            raise ValueError("expected HH:MM")
        hour, minute = text.strip().split(":")
        return f"{int(hour):02d}:{int(minute):02d}"
    if kind == "str":
        if "format" in spec:
            # An ID or address: surrounding spaces are a copy artefact.
            text = text.strip()
            problem = _FORMAT_CHECKS[spec["format"]](text)
            if problem:
                raise ValueError(problem)
        if spec.get("required") and not text.strip():
            raise ValueError("must not be empty")
        return text
    raise ValueError("cannot be set from the command line")


def config_section_problems(data, *, allow_empty=False):
    """Sections on the way to a known key that are not mappings.

    ``data`` is the raw YAML mapping, before defaults are merged in, so
    a section that is not a mapping is still visible. With
    ``allow_empty``, a section with no value (YAML null) is accepted.
    """
    problems = []
    for key in CONFIG_KEYS:
        parts = key.split(".")
        node = data
        for depth, part in enumerate(parts[:-1], start=1):
            if part not in node:
                break
            node = node[part]
            if node is None and allow_empty:
                break
            if not isinstance(node, dict):
                problem = f"{'.'.join(parts[:depth])}: expected a section"
                if problem not in problems:
                    problems.append(problem)
                break
    return problems


def config_problems(data) -> List[str]:
    """Every problem with the known keys in ``data``, as ``key: reason``.

    Unset keys and keys outside CONFIG_KEYS are not problems. The text
    never contains a value, which may be a secret (issue #293); only wrong
    entries among the blocked groups are named.
    """
    problems = config_section_problems(data)
    for key in CONFIG_KEYS:
        node = data
        for part in key.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if node is None:
            continue
        problem = config_value_problem(key, node)
        if problem:
            problems.append(f"{key}: {problem}")
    return problems


def _fill_defaults(data, defaults) -> None:
    """Add what ``data`` lacks from ``defaults``, at every level. A value
    already there is kept; only an empty section takes its default."""
    for key, value in defaults.items():
        if key not in data:
            data[key] = value
        elif isinstance(value, dict):
            if isinstance(data[key], dict):
                _fill_defaults(data[key], value)
            else:
                data[key] = value


_GROUP_ID = re.compile(r"[0-9a-f]{8}(?:-?[0-9a-f]{4}){3}-?[0-9a-f]{12}", re.IGNORECASE)


def saved_group_ids(config) -> list:
    """The MangaDex groups the user blocked, each ID in MangaDex's own form.

    A wrong entry of a list stays as typed. Any other value counts as the
    IDs found anywhere in it.
    """
    saved = config.get("mangadex.removed_group_ids")
    if not isinstance(saved, list):
        saved = _GROUP_ID.findall(str(saved))
    return [_group_id(entry) or entry for entry in saved]


def _group_id(entry):
    try:
        return str(uuid.UUID(entry.strip())) if isinstance(entry, str) else None
    except ValueError:
        return None


def config_value_problem(key, value):
    """Why the stored ``value`` is not valid for ``key``, or None.

    Used after a hand edit, where values arrive already typed by YAML.
    """
    spec = config_key_spec(key)
    kind = spec["kind"]
    if kind == "bool":
        return None if isinstance(value, bool) else "expected true or false"
    if kind in ("int", "float"):
        types = (int,) if kind == "int" else (int, float)
        if isinstance(value, bool) or not isinstance(value, types):
            return "expected a whole number" if kind == "int" else "expected a number"
        if isinstance(value, float) and not math.isfinite(value):
            return "expected a number"
        return _range_problem(spec, value)
    if kind == "choice":
        if value not in spec["choices"]:
            return "expected one of: " + ", ".join(spec["choices"])
        return None
    if kind == "time":
        return None if isinstance(value, str) and _is_hhmm(value) else "expected HH:MM"
    if kind == "list":
        if not isinstance(value, list):
            return "expected a list"
        if spec.get("items") == "host_port":
            for item in value:
                if parse_host_port(item) is None:
                    return "expected host:port entries"
        if spec.get("items") == "group_id":
            wrong = [repr(str(item)[:40]) for item in value if not _group_id(item)]
            if wrong:
                return "expected group IDs, not " + ", ".join(wrong)
        return None
    if not isinstance(value, str):
        return "expected text"
    if spec.get("required") and not value.strip():
        return "must not be empty"
    if "format" in spec:
        return _FORMAT_CHECKS[spec["format"]](value)
    return None
