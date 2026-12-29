"""
Runtime diagnostics behind `memanga doctor` (issue #250).

Each check is a small function that inspects one area and returns a
`CheckResult`. Checks never raise: anything unexpected becomes a
``fail`` result, so a broken environment still gets a full report.

Default checks only touch the local machine. Checks that hit the
network or start real browsers are opt-in:

- ``smtp`` logs in to the configured SMTP server only with ``--smtp``.
- ``browsers`` confirms the Playwright builds are installed; launching
  them headless (a stronger smoke test, e.g. for Docker images) needs
  ``--launch-browsers``.

The JSON report shape is a stable contract for scripts; bump
`SCHEMA_VERSION` on incompatible changes.
"""

import json
import os
import platform
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from . import __version__
from .config import (AppPasswordError, app_password_override,
                     stored_app_password)
from .cron import WINDOWS_TASK_NAME, console_output_kwargs, is_managed_line
from .email_settings import EmailSettings
from .emailer import EmailAuthError, kindle_format_error, smtp_login
from .first_run import missing_host_dependencies
from .persist import create_temp_file

SCHEMA_VERSION = 1

OK = "ok"
WARNING = "warning"
FAIL = "fail"
SKIP = "skip"

# Stable check names, in report order. `--check` accepts these.
CHECK_NAMES = (
    "runtime",
    "config",
    "state",
    "download_dir",
    "email",
    "keyring",
    "trackers",
    "smtp",
    "scheduler",
    "sources",
    "browsers",
)

# Browsers the Playwright scrapers launch. Mirrors
# memanga.gui._REQUIRED_BROWSERS; kept here so doctor does not import the
# gui package.
REQUIRED_BROWSERS = ("firefox", "chromium")


@dataclass
class CheckResult:
    name: str
    status: str
    message: str
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "message": self.message,
            "details": self.details,
        }


# ============================================================================
# Helpers
# ============================================================================

def _probe_writable(directory: Path) -> Optional[str]:
    """Return None if a file can be created in ``directory``, else the error.

    Creates and removes a temp file instead of trusting os.access(),
    which is wrong for root, ACLs and read-only mounts.
    """
    try:
        fd, tmp = create_temp_file(directory, prefix=".memanga-doctor-", suffix="")
    except OSError as e:
        return e.strerror or str(e)
    os.close(fd)
    try:
        os.unlink(tmp)
    except OSError:
        pass
    return None


def _nearest_existing(path: Path) -> Path:
    """Closest existing ancestor of ``path`` (or the path itself)."""
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _tracked_domains(config) -> List[str]:
    from .downloader import _get_sources_from_manga

    domains = set()
    for manga in config.get("manga", []) or []:
        if not isinstance(manga, dict):
            continue
        for src in _get_sources_from_manga(manga):
            if src.get("source"):
                domains.add(src["source"])
    return sorted(domains)


def _parse_hhmm(value) -> bool:
    try:
        hour, minute = str(value).split(":")
        return 0 <= int(hour) <= 23 and 0 <= int(minute) <= 59
    except (TypeError, ValueError):
        return False


# ============================================================================
# Checks
# ============================================================================

def _same_path(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _distribution_info(package_dir: Path) -> Dict[str, Any]:
    """Installed ``memanga`` distribution metadata, if any.

    ``editable`` comes from the PEP 610 ``direct_url.json`` that pip
    writes for ``pip install -e``; it is None when that is unknown.
    ``matches`` says whether the metadata describes the imported package
    in ``package_dir``: a source checkout can shadow an unrelated
    site-packages install, and that metadata says nothing about the code
    actually running.
    """
    from importlib import metadata
    from urllib.parse import urlparse
    from urllib.request import url2pathname

    try:
        dist = metadata.distribution("memanga")
    except metadata.PackageNotFoundError:
        return {"version": None, "editable": None, "matches": False,
                "location": None, "metadata_path": None}
    editable = None
    source_dir = None
    try:
        raw = dist.read_text("direct_url.json")
        if raw:
            direct_url = json.loads(raw)
            editable = bool(direct_url.get("dir_info", {}).get("editable"))
            url = urlparse(direct_url.get("url") or "")
            if url.scheme == "file":
                source_dir = url2pathname(url.path)
    except (OSError, ValueError, AttributeError):
        pass
    try:
        location = str(dist.locate_file(""))
        located = dist.locate_file("memanga")
    except (OSError, TypeError, ValueError):
        location = located = None
    # A regular install keeps the package next to its metadata; an
    # editable one points direct_url.json at the checkout holding it.
    matches = (located is not None and _same_path(located, package_dir)) or bool(
        editable and source_dir and _same_path(source_dir, package_dir.parent))
    metadata_path = getattr(dist, "_path", None)
    return {
        "version": dist.version,
        "editable": editable,
        "matches": matches,
        "location": location,
        "metadata_path": str(metadata_path) if metadata_path else None,
    }


def _install_mode(package_dir: Path, dist: Dict[str, Any]) -> str:
    """Best-effort guess: frozen, editable, source, installed or unknown.

    Only metadata that matches the imported package counts; unrelated
    metadata (e.g. an older site-packages install shadowed by a source
    checkout) is ignored. In a source checkout only editable metadata
    counts: non-editable metadata there is a stale local
    egg-info/dist-info left over from a build, not an install.
    """
    if getattr(sys, "frozen", False):
        return "frozen"
    if dist.get("matches") and dist.get("editable"):
        return "editable"
    if (package_dir.parent / "pyproject.toml").is_file():
        return "source"
    if dist.get("matches"):
        return "installed"
    return "unknown"


def check_runtime(config=None, state=None) -> CheckResult:
    package_dir = Path(__file__).resolve().parent
    dist = _distribution_info(package_dir)
    mode = _install_mode(package_dir, dist)
    details = {
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "version": __version__,
        "dist_version": dist["version"],
        "dist_matches": dist["matches"],
        "dist_location": dist["location"],
        "dist_metadata_path": dist["metadata_path"],
        "package_path": str(package_dir),
        "install_mode": mode,
    }
    python = f"Python {details['python_version']}"
    # Stale local metadata in a source checkout ("source") is not an install.
    if (dist["matches"] and mode != "source" and dist["version"]
            and dist["version"] != __version__):
        return CheckResult("runtime", WARNING,
                           f"Installed package metadata is {dist['version']} but the imported "
                           f"code is {__version__}; reinstall MeManga", details)
    return CheckResult("runtime", OK, f"MeManga {__version__} ({mode}) on {python}", details)


def check_config(config, state=None) -> CheckResult:
    path = Path(config.config_path)
    config_dir = Path(config.config_dir)
    details = {"path": str(path), "dir": str(config_dir), "exists": path.exists()}

    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except (OSError, UnicodeDecodeError) as e:
            return CheckResult("config", FAIL, f"Config file is not readable: {e}", details)
        except yaml.YAMLError as e:
            return CheckResult("config", FAIL, f"Config file is not valid YAML: {e}", details)
        if data is not None and not isinstance(data, dict):
            return CheckResult("config", FAIL, "Config file does not contain a YAML mapping", details)
        # Issue #409: e.g. a config from a newer MeManga, which Config
        # refuses to load and to overwrite.
        load_error = getattr(config, "load_error", None)
        if load_error:
            return CheckResult("config", FAIL,
                               f"Config file could not be loaded: {load_error}", details)

    error = _probe_writable(config_dir) if config_dir.is_dir() else "directory is missing"
    if error:
        return CheckResult("config", FAIL, f"Config directory is not writable: {error}", details)
    if not path.exists():
        return CheckResult("config", OK, "No config file yet; defaults are in use", details)
    # Issue #293: key and reason only, never the value.
    problems = getattr(config, "validation_problems", None)
    if problems:
        details["invalid_settings"] = list(problems)
        return CheckResult("config", WARNING,
                           "Config file has invalid settings, which may be ignored: "
                           + "; ".join(problems), details)
    return CheckResult("config", OK, "Config file is readable and its directory is writable", details)


def check_state(config, state) -> CheckResult:
    path = Path(state.state_path)
    details = {"path": str(path), "exists": path.exists()}

    # Issue #243: State() could not copy aside or restore a damaged
    # state.json; its message says what happened and what was kept,
    # which re-reading the still-damaged file here would hide.
    if state.load_error:
        return CheckResult("state", FAIL,
                           f"State file could not be loaded: {state.load_error}", details)

    if path.exists():
        try:
            with open(path, "r") as f:
                data = json.load(f)
        except OSError as e:
            return CheckResult("state", FAIL, f"State file is not readable: {e}", details)
        except ValueError as e:
            # Damaged after State() loaded it; must be fixed by hand.
            return CheckResult("state", FAIL, f"State file is not valid JSON: {e}", details)
        if not isinstance(data, dict):
            return CheckResult("state", FAIL, "State file does not contain a JSON object", details)

    error = _probe_writable(path.parent) if path.parent.is_dir() else "directory is missing"
    if error:
        return CheckResult("state", FAIL, f"State directory is not writable: {error}", details)
    # Issue #243: State() recovered a damaged state.json on this run.
    if state.recovery_notice:
        details["preserved_copy"] = str(state.preserved_path)
        return CheckResult("state", WARNING, state.recovery_notice, details)
    if not path.exists():
        return CheckResult("state", OK, "No state file yet; it will be created on first save", details)
    return CheckResult("state", OK, "State file is readable and writable", details)


def check_download_dir(config, state=None) -> CheckResult:
    """Chapters are written here in both delivery modes (email mode
    sends them from this directory), so it is always checked."""
    directory = Path(config.download_dir)
    details = {
        "path": str(directory),
        "exists": directory.exists(),
        "delivery_mode": config.delivery_mode,
    }
    if directory.exists():
        if not directory.is_dir():
            return CheckResult("download_dir", FAIL, f"Download path is not a directory: {directory}", details)
        error = _probe_writable(directory)
        if error:
            return CheckResult("download_dir", FAIL, f"Download directory is not writable: {error}", details)
        return CheckResult("download_dir", OK, "Download directory is writable", details)

    parent = _nearest_existing(directory)
    details["nearest_existing"] = str(parent)
    if parent.is_dir() and _probe_writable(parent) is None:
        return CheckResult("download_dir", OK, "Download directory will be created on first download", details)
    return CheckResult(
        "download_dir", FAIL,
        f"Download directory does not exist and cannot be created under {parent}", details,
    )


PASSWORD_UNREAD = ("The app password could not be read: the system keyring is locked or "
                   "did not answer. Unlock it and run this check again.")


def check_email(config, state=None) -> CheckResult:
    mode = config.delivery_mode
    if mode != "email":
        return CheckResult("email", SKIP, f"Delivery mode is {mode}; email is not used",
                           {"delivery_mode": mode})

    try:
        app_password_override()
    except AppPasswordError as e:
        # Issue #247: say why, rather than "app password missing".
        return CheckResult("email", FAIL,
                           f"App password from the environment is unusable: {e}",
                           {"delivery_mode": mode})

    email = EmailSettings.from_config(config, resolve_password=False)
    password, unread = stored_app_password(config, prompt=False)
    details = {
        "delivery_mode": mode,
        "kindle_email_set": bool(email.kindle_email),
        "sender_email_set": bool(email.sender_email),
        "smtp_server": email.smtp_server,
        "smtp_port": email.smtp_port,
        "app_password_set": None if unread else bool(password),
        "output_format": config.output_format,
    }
    missing = [
        label for label, key in (
            ("Kindle email", "kindle_email_set"),
            ("sender email", "sender_email_set"),
            ("app password", "app_password_set"),
        ) if details[key] is False
    ]
    if missing:
        problem = "Email delivery is missing: " + ", ".join(missing)
        if unread:
            problem += ". " + PASSWORD_UNREAD
        return CheckResult("email", FAIL, problem, details)
    # Issue #362: chapters in this format are saved but never sent.
    unsupported = kindle_format_error(config.output_format)
    if unread:
        problem = PASSWORD_UNREAD
        if unsupported:
            problem += (f" Chapters won't be sent: {unsupported} Set "
                        "delivery.output_format to pdf or epub.")
        return CheckResult("email", WARNING, problem, details)
    if unsupported:
        return CheckResult("email", WARNING,
                           "Email delivery is configured, but chapters won't be "
                           f"sent: {unsupported} Set delivery.output_format to "
                           "pdf or epub.",
                           details)
    return CheckResult("email", OK, "Email delivery is configured", details)


def _keyring_backend() -> Dict[str, Any]:
    """Describe the active keyring backend without reading any secret."""
    try:
        import keyring
        backend = keyring.get_keyring()
    except Exception as e:
        return {"available": False, "backend": None, "plaintext": False, "error": str(e)}

    cls = type(backend)
    unusable = cls.__module__.startswith(("keyring.backends.fail", "keyring.backends.null"))
    if getattr(backend, "backends", None) == []:
        # A chainer with nothing to chain behaves like the fail backend.
        unusable = True
    return {
        "available": not unusable,
        "backend": f"{cls.__module__}.{cls.__qualname__}",
        "plaintext": cls.__name__ == "PlaintextKeyring",
    }


def check_keyring(config, state=None) -> CheckResult:
    info = _keyring_backend()
    details = dict(info)
    details["password_in_config"] = bool(config.get("email.app_password"))
    backend = info["backend"] or "none"

    if details["password_in_config"]:
        return CheckResult("keyring", WARNING,
                           "App password is stored in plaintext in config.yaml", details)
    if config.delivery_mode != "email":
        return CheckResult("keyring", SKIP,
                           f"Not needed for local delivery (backend: {backend})", details)
    try:
        override = app_password_override()
    except AppPasswordError:
        override = None  # reported by the email check
    if override:
        # Issue #247: an injected password does not need the keyring.
        details["password_source"] = override[0]
        return CheckResult("keyring", OK,
                           f"App password comes from {override[0]}; keyring not used",
                           details)
    if not info["available"]:
        return CheckResult("keyring", WARNING,
                           "No usable keyring backend; the app password would be saved "
                           "in plaintext in config.yaml", details)
    if info["plaintext"]:
        return CheckResult("keyring", WARNING,
                           f"Keyring backend stores secrets unencrypted ({backend})", details)
    return CheckResult("keyring", OK, f"Using keyring backend {backend}", details)


def check_trackers(config, state, token_store=None) -> CheckResult:
    """Tracker connections, from what this config folder holds.

    Local only: no request, no refresh, nothing written (a MyAnimeList
    probe could need a refresh, which writes). No account name or id is
    shown, since doctor output goes into bug reports. Queued updates,
    series ahead locally and a tracker's back-off are reported, not
    warned about; updates that need attention or failed are.
    """
    from .trackers import accounts, sync

    try:
        rows = accounts.status(config, state, token_store)
        counts = sync.overview(config, state)
    except Exception as e:
        # The type only: nothing from a token store reaches the report.
        return CheckResult("trackers", FAIL,
                           f"Could not read the tracker connections ({type(e).__name__})")
    details = {}
    problems = []
    for row in rows:
        details[row.provider] = {
            "connected": row.connected,
            "auth_state": row.auth_state,
            "reason": row.reason,
            "token_store": row.token_store,
            "days_left": row.days_left,
            "bound": row.bound,
            "pending": counts[row.provider].pending,
            "needs_attention": counts[row.provider].needs_attention,
            "failed": counts[row.provider].failed,
            "ahead": counts[row.provider].ahead,
            "backoff_until": accounts.iso_time(counts[row.provider].backoff_until),
        }
        stuck = counts[row.provider].needs_attention + counts[row.provider].failed
        if row.connected and stuck:
            noun = "update needs" if stuck == 1 else "updates need"
            problems.append(f"{row.label}: {stuck} {noun} attention; run "
                            "'memanga tracker sync'")
        if not row.needs_attention:
            continue
        if row.auth_state != accounts.OK:
            why = row.reason or "the sign-in is no longer accepted"
        elif row.days_left is not None and row.days_left < 0:
            why = "the sign-in has expired"
        else:
            days = row.days_left
            why = "the sign-in expires in " + ("1 day" if days == 1 else f"{days} days")
        what = (accounts.CHECK_STORE
                if row.auth_state == accounts.UNKNOWN
                else f"run 'memanga tracker connect {row.provider}'")
        problems.append(f"{row.label}: {why}; {what}")
    connected = [row.label for row in rows if row.connected]
    if not connected:
        return CheckResult("trackers", SKIP, "No tracker connected", details)
    if problems:
        return CheckResult("trackers", WARNING, "; ".join(problems), details)
    return CheckResult("trackers", OK, "Connected: " + ", ".join(connected), details)


def _smtp_login(server: str, port: int, user: str, password: str,
                timeout=None, smtp_tls=None) -> None:
    """Log in the way delivery does (implicit TLS or STARTTLS, per
    email.smtp_tls). Raises on failure."""
    smtp_login(user, server, port, password, timeout=timeout,
               smtp_tls=smtp_tls)


def check_smtp(config, state=None, live: bool = False) -> CheckResult:
    email = EmailSettings.from_config(config, resolve_password=False)
    server = email.smtp_server
    port = email.smtp_port
    smtp_tls = email.smtp_tls
    details = {"smtp_server": server, "smtp_port": port,
               "smtp_tls": smtp_tls, "live": live}

    if not live:
        return CheckResult("smtp", SKIP, "Login test not run; pass --smtp to try it", details)
    sender = email.sender_email
    password, unread = stored_app_password(config)
    if sender and unread:
        return CheckResult("smtp", FAIL, PASSWORD_UNREAD, details)
    if not sender or not password:
        return CheckResult("smtp", FAIL,
                           "Sender email and app password are required for the login test", details)

    try:
        _smtp_login(server, int(port), sender, password,
                    timeout=email.smtp_timeout,
                    smtp_tls=smtp_tls)
    except EmailAuthError:
        return CheckResult("smtp", FAIL,
                           "SMTP authentication failed; check the sender email and app password",
                           details)
    except Exception as e:
        message = (str(e) or type(e).__name__).replace(password, "****")
        return CheckResult("smtp", FAIL, f"SMTP login failed: {message}", details)
    return CheckResult("smtp", OK, f"Logged in to {server}:{port}", details)


def _read_crontab(runner) -> Optional[str]:
    """Current user's crontab, "" when there is none, None when crontab is unavailable."""
    try:
        result = runner(["crontab", "-l"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        # `crontab -l` exits non-zero when the user has no crontab.
        return ""
    return result.stdout or ""


def _find_interpreter(tokens: List[str]) -> Optional[str]:
    """Interpreter token before ``-m memanga``, looking inside wrapper
    strings such as ``bash -lc '... python3 -m memanga check'``."""
    for i, token in enumerate(tokens):
        if token == "-m" and i > 0 and tokens[i + 1:i + 2] == ["memanga"]:
            return tokens[i - 1]
        if " -m memanga" in token:
            try:
                found = _find_interpreter(shlex.split(token))
            except ValueError:
                found = None
            if found:
                return found
    return None


def _runs_check(tokens: List[str]) -> bool:
    """True when the tokens run ``-m memanga [--config-dir DIR] check``,
    looking inside wrapper strings like :func:`_find_interpreter`."""
    for i, token in enumerate(tokens):
        if token == "-m" and tokens[i + 1:i + 2] == ["memanga"]:
            j = i + 2
            # `cron install` pins a non-default config root (issue #221).
            while j < len(tokens):
                if tokens[j] == "--config-dir":
                    j += 2
                elif tokens[j].startswith("--config-dir="):
                    j += 1
                else:
                    break
            if tokens[j:j + 1] == ["check"]:
                return True
        elif " -m memanga" in token:
            try:
                if _runs_check(shlex.split(token)):
                    return True
            except ValueError:
                pass
    return False


def _cron_entry_sane(line: str) -> bool:
    """Loose sanity check for a MeManga crontab line: five schedule fields,
    a `memanga check` command (optionally after `--config-dir DIR`) and,
    when the interpreter can be located, an interpreter path that still
    exists. Hand-written wrappers (flock, bash -lc) are accepted."""
    fields = line.split(None, 5)
    if len(fields) < 6:
        return False
    try:
        tokens = shlex.split(fields[5])
    except ValueError:
        return False
    if "memanga check" not in fields[5] and not _runs_check(tokens):
        return False
    interpreter = _find_interpreter(tokens)
    # Crontab lines hold POSIX paths, whatever os.sep is here.
    if interpreter and "/" in interpreter:
        return Path(interpreter).exists()
    return True


def check_scheduler(config, state=None, runner: Callable = subprocess.run,
                    system: Optional[str] = None) -> CheckResult:
    system = system or platform.system()
    enabled = bool(config.get("cron.enabled"))
    cron_time = config.get("cron.time", "06:00")
    details: Dict[str, Any] = {"enabled": enabled, "time": cron_time, "platform": system}

    if enabled and not _parse_hhmm(cron_time):
        return CheckResult("scheduler", FAIL,
                           f"Invalid scheduled time {cron_time!r}; expected HH:MM", details)

    entries_ok = True
    if system == "Windows":
        details["task_name"] = WINDOWS_TASK_NAME
        try:
            result = runner(["schtasks", "/query", "/tn", WINDOWS_TASK_NAME],
                            capture_output=True, text=True, timeout=10,
                            **console_output_kwargs())
            installed = result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            installed = None
    else:
        text = _read_crontab(runner)
        if text is None:
            installed = None
        else:
            entries = [line for line in text.splitlines()
                       if "memanga" in line.lower() and not line.lstrip().startswith("#")]
            details["entries"] = entries
            # Issue #231: hand-written entries still schedule checks, so
            # they count as installed; only marked ones belong to
            # `cron install`, which leaves the others alone.
            details["managed_entries"] = [e for e in entries if is_managed_line(e)]
            installed = bool(entries)
            entries_ok = len(entries) <= 1 and all(_cron_entry_sane(e) for e in entries)
    details["installed"] = installed

    if installed is None:
        if enabled:
            return CheckResult("scheduler", WARNING,
                               "Scheduled checks are enabled but the system scheduler "
                               "could not be queried", details)
        return CheckResult("scheduler", SKIP,
                           "System scheduler is not available; scheduled checks are off", details)
    if enabled and not installed:
        return CheckResult("scheduler", WARNING,
                           "Scheduled checks are enabled in config but no entry is installed; "
                           "run 'memanga cron install'", details)
    if installed and not enabled:
        return CheckResult("scheduler", WARNING,
                           "A MeManga scheduler entry is installed but disabled in config", details)
    if installed and not entries_ok:
        return CheckResult("scheduler", WARNING,
                           "MeManga crontab entries look wrong (duplicate, unexpected command, "
                           "or missing interpreter); reinstall with 'memanga cron install' "
                           "and edit hand-written entries with 'crontab -e'", details)
    if installed:
        return CheckResult("scheduler", OK, f"Daily check scheduled at {cron_time}", details)
    return CheckResult("scheduler", OK, "No scheduled checks configured", details)


def check_sources(config, state) -> CheckResult:
    """Summarise cached source health. No network: this only reads what
    earlier checks and GUI probes recorded in state."""
    health = state.get_all_source_health()
    counts = {"ok": 0, "warning": 0, "error": 0}
    for info in health.values():
        status = info.get("status")
        if status in counts:
            counts[status] += 1

    from .downloader.sources import manga_has_source

    tracked = _tracked_domains(config)
    tracked_errors = [d for d in tracked if health.get(d, {}).get("status") == "error"]
    details = {
        "cached": len(health),
        **counts,
        "tracked": tracked,
        "tracked_errors": tracked_errors,
        "tracked_unknown": [d for d in tracked if d not in health],
        # Manga saved without a source; checks pass over them.
        "no_source": sum(1 for m in config.get("manga", []) or []
                         if isinstance(m, dict) and not manga_has_source(m)),
    }

    if not health:
        return CheckResult("sources", SKIP, "No cached source health yet", details)
    summary = (f"{counts['ok']} ok, {counts['warning']} warning, "
               f"{counts['error']} error (cached)")
    if tracked_errors:
        return CheckResult("sources", WARNING,
                           "Tracked source(s) failing: " + ", ".join(tracked_errors), details)
    return CheckResult("sources", OK, summary, details)


def _first_line(exc: Exception) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def _probe_browsers(launch: bool) -> Dict[str, Dict[str, Any]]:
    """Per-browser install (and optionally launch) status via Playwright.

    Launching only loads a ``data:`` URL, so it never touches the network.
    Raises ImportError when Playwright itself is missing.
    """
    from playwright.sync_api import sync_playwright

    results: Dict[str, Dict[str, Any]] = {}
    with sync_playwright() as pw:
        for name in REQUIRED_BROWSERS:
            info: Dict[str, Any] = {
                "installed": False, "executable": None, "launched": None, "error": None,
            }
            results[name] = info
            browser_type = getattr(pw, name)
            try:
                executable = browser_type.executable_path
            except Exception as e:
                info["error"] = _first_line(e)
                continue
            info["executable"] = executable
            info["installed"] = bool(executable) and Path(executable).exists()
            if not info["installed"] or not launch:
                continue
            try:
                browser = browser_type.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto("data:text/html,<title>memanga-doctor</title>",
                              wait_until="domcontentloaded")
                    info["launched"] = page.title() == "memanga-doctor"
                    if not info["launched"]:
                        info["error"] = "unexpected page title"
                finally:
                    browser.close()
            except Exception as e:
                info["launched"] = False
                info["error"] = _first_line(e)
                # Playwright puts this reason below a bare first line.
                info["missing_dependencies"] = missing_host_dependencies(e)
    return results


def check_browsers(config=None, state=None, launch: bool = False) -> CheckResult:
    details: Dict[str, Any] = {
        "launch": launch,
        "required": list(REQUIRED_BROWSERS),
        "browsers_path": os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
    }
    try:
        browsers = _probe_browsers(launch)
    except ImportError:
        return CheckResult("browsers", FAIL, "Playwright is not installed", details)
    except Exception as e:
        return CheckResult("browsers", FAIL, f"Playwright could not start: {_first_line(e)}", details)

    details["browsers"] = browsers
    missing = [n for n in REQUIRED_BROWSERS if not browsers.get(n, {}).get("installed")]
    if missing:
        install = "python -m playwright install " + " ".join(REQUIRED_BROWSERS)
        return CheckResult("browsers", FAIL,
                           "Missing Playwright browser(s): " + ", ".join(missing)
                           + f"; run 'memanga setup' or '{install}'", details)
    names = ", ".join(REQUIRED_BROWSERS)
    if launch:
        broken = [n for n in REQUIRED_BROWSERS if not browsers[n].get("launched")]
        if broken:
            message = "Browser launch failed: " + ", ".join(broken)
            if any(browsers[n].get("missing_dependencies") for n in broken):
                message += ("; system libraries are missing, run 'memanga setup' "
                            "for the command that installs them")
            return CheckResult("browsers", FAIL, message, details)
        return CheckResult("browsers", OK, f"Launched {names}", details)
    return CheckResult("browsers", OK, f"Installed: {names}", details)


# ============================================================================
# About summary (issue #343)
# ============================================================================
#
# What the desktop app's Settings → About shows and copies for a bug
# report. Unlike the check details above, it is an allowlist: versions,
# platform and yes/no status only, never a path, a user or host name, an
# address, a secret or error text.

CHECKING = "Checking…"

_INSTALL_LABELS = {
    "frozen": "packaged app",
    "editable": "editable install",
    "source": "source checkout",
    "installed": "installed package",
    "unknown": "unknown",
}


def _version_text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value else None


def _package_version(name: str) -> Optional[str]:
    """The installed version of ``name``, or None when it is not there.

    A packaged build carries some packages without their metadata; then
    the version the package records in itself is used
    (``<name>._repo_version.version``, then ``<name>.__version__``)."""
    import importlib
    from importlib import metadata
    try:
        return metadata.version(name)
    except Exception:
        pass
    try:
        found = _version_text(importlib.import_module(f"{name}._repo_version").version)
    except Exception:
        found = None
    if found:
        return found
    try:
        return _version_text(importlib.import_module(name).__version__)
    except Exception:
        return None


def _qt_version() -> Optional[str]:
    """Qt runtime and PySide6 versions; None without the GUI extra."""
    try:
        import PySide6
        from PySide6.QtCore import qVersion
        return f"{qVersion()} (PySide6 {PySide6.__version__})"
    except Exception:
        return None


BUILD_INFO_FILE = "build_info.json"
_BUILD_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_BUILD_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def build_info() -> Dict[str, str]:
    """The packaged build's identity (``build_info.json``, written by the
    build into the bundle root): ``commit`` and ``built`` when they are
    well-formed. A run from source, a missing or broken file gives {}."""
    if not getattr(sys, "frozen", False):
        return {}
    try:
        path = Path(getattr(sys, "_MEIPASS")) / BUILD_INFO_FILE
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    info = {}
    commit, built = data.get("commit"), data.get("built")
    if isinstance(commit, str) and _BUILD_COMMIT.fullmatch(commit):
        info["commit"] = commit
    if isinstance(built, str) and _BUILD_DATE.fullmatch(built):
        info["built"] = built
    return info


def _build_text(info: Dict[str, str]) -> Optional[str]:
    """"<commit> · <date>", either alone, or None."""
    parts = [info[key] for key in ("commit", "built") if info.get(key)]
    return " · ".join(parts) or None


def about_basics() -> Dict[str, Any]:
    """Fast About fields: versions, build, install mode and platform."""
    package_dir = Path(__file__).resolve().parent
    try:
        mode = _install_mode(package_dir, _distribution_info(package_dir))
    except Exception:
        mode = "unknown"
    return {
        "version": __version__,
        "build": _build_text(build_info()),
        "install_mode": mode,
        "frozen": bool(getattr(sys, "frozen", False)),
        "python": f"{platform.python_version()} ({platform.python_implementation()})",
        "os": platform.platform(),
        "machine": platform.machine(),
        "qt": _qt_version(),
        "playwright": _package_version("playwright"),
    }


def _about_keyring() -> Dict[str, Any]:
    try:
        info = _keyring_backend()
    except Exception:
        info = {}
    return {
        "available": bool(info.get("available")),
        "backend": info.get("backend"),
        "plaintext": bool(info.get("plaintext")),
    }


def _about_browsers() -> Dict[str, Any]:
    try:
        probe = _probe_browsers(launch=False)
    except ImportError:
        return {"status": "playwright_missing", "installed": {}}
    except Exception:
        return {"status": "error", "installed": {}}
    return {
        "status": "ok",
        "installed": {name: bool(probe.get(name, {}).get("installed"))
                      for name in REQUIRED_BROWSERS},
    }


def about_checks() -> Dict[str, Any]:
    """Slow About fields: keyring backend and Playwright browsers.

    Starts the Playwright driver, so run it off the GUI thread. Never
    raises.
    """
    return {"keyring": _about_keyring(), "browsers": _about_browsers()}


def _yes_no(value) -> str:
    return "yes" if value else "no"


def _browsers_text(browsers) -> str:
    if not browsers:
        return CHECKING
    status = browsers.get("status")
    if status == "playwright_missing":
        return "Playwright is not installed"
    if status != "ok":
        return "could not be checked"
    installed = browsers.get("installed", {})
    return ", ".join(f"{name} {'installed' if installed.get(name) else 'missing'}"
                     for name in REQUIRED_BROWSERS)


def _keyring_text(keyring_info) -> str:
    if not keyring_info:
        return CHECKING
    backend = keyring_info.get("backend") or "none"
    if keyring_info.get("plaintext"):
        state = "plain text file"
    elif keyring_info.get("available"):
        state = "available"
    else:
        state = "unavailable"
    return f"{backend} ({state})"


def about_rows(info: Dict[str, Any]) -> List[Tuple[str, str]]:
    """``(label, value)`` pairs for display and copying, in order.

    ``info`` is :func:`about_basics` merged with :func:`about_checks`;
    fields from checks that have not finished read "Checking…".
    """
    mode = info.get("install_mode") or "unknown"
    # A packaged build names itself; a run from source has no such row.
    build = [("Build", str(info["build"]))] if info.get("build") else []
    return [
        ("MeManga", str(info.get("version") or "unknown")),
        *build,
        ("Install", _INSTALL_LABELS.get(mode, mode)),
        ("Frozen", _yes_no(info.get("frozen"))),
        ("Python", str(info.get("python") or "unknown")),
        ("OS", str(info.get("os") or "unknown")),
        ("Architecture", str(info.get("machine") or "unknown")),
        ("Qt", str(info.get("qt") or "not installed")),
        ("Playwright", str(info.get("playwright") or "not installed")),
        ("Browsers", _browsers_text(info.get("browsers"))),
        ("Keyring", _keyring_text(info.get("keyring"))),
    ]


def format_about(info: Dict[str, Any]) -> str:
    """Plain-text About summary that is safe to paste into a bug report."""
    from .output import redact_diagnostic
    text = "\n".join(f"{label}: {value}" for label, value in about_rows(info))
    # Only allowlisted fields go in; redact anyway as a safety net.
    return redact_diagnostic(text, limit=None)


# ============================================================================
# Runner / report
# ============================================================================

def run_checks(config, state, only=None, smtp: bool = False,
               launch_browsers: bool = False) -> List[CheckResult]:
    """Run the selected checks (all by default) in `CHECK_NAMES` order."""
    checks = {
        "runtime": check_runtime,
        "config": check_config,
        "state": check_state,
        "download_dir": check_download_dir,
        "email": check_email,
        "keyring": check_keyring,
        "trackers": check_trackers,
        "smtp": lambda c, s: check_smtp(c, s, live=smtp),
        "scheduler": check_scheduler,
        "sources": check_sources,
        "browsers": lambda c, s: check_browsers(c, s, launch=launch_browsers),
    }
    results = []
    for name in CHECK_NAMES:
        if only and name not in only:
            continue
        try:
            results.append(checks[name](config, state))
        except Exception as e:
            results.append(CheckResult(name, FAIL, f"Check crashed: {type(e).__name__}: {e}"))
    return results


def overall_status(results: List[CheckResult]) -> str:
    """Worst status across results; skipped checks don't count."""
    statuses = {r.status for r in results}
    if FAIL in statuses:
        return FAIL
    if WARNING in statuses:
        return WARNING
    return OK


def build_report(results: List[CheckResult]) -> Dict[str, Any]:
    summary = {OK: 0, WARNING: 0, FAIL: 0, SKIP: 0}
    for r in results:
        summary[r.status] += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "status": overall_status(results),
        "summary": summary,
        "checks": [r.to_dict() for r in results],
    }


def exit_code(results: List[CheckResult], strict: bool = False) -> int:
    """0 when healthy, 1 when any check failed (or warned, with strict)."""
    status = overall_status(results)
    if status == FAIL or (strict and status == WARNING):
        return 1
    return 0
