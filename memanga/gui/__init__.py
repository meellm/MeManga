"""
MeManga GUI - PySide6-based graphical interface.
"""

import logging
import sys

logger = logging.getLogger(__name__)


def _is_frozen():
    return getattr(sys, 'frozen', False)


# Playwright browsers the scrapers launch. Firefox drives most
# Playwright sources; Chromium is needed by MangaPark, whose Cloudflare
# check blocks Firefox. Both are installed and verified together.
_REQUIRED_BROWSERS = ("firefox", "chromium")

# The Linux desktop entry, packaging/linux/<id>.desktop (issue #320).
# Wayland desktops match the window to the entry by this name for its
# icon and taskbar entry.
DESKTOP_FILE_ID = "io.github.meellm.MeManga"


def _check_playwright_browsers():
    """True only when every required browser build matching the *bundled*
    Playwright package's expected revision is installed on disk.

    A "is there ANY firefox-* directory under ms-playwright?" check is
    too lenient — an older Firefox build from a previous Playwright
    install (e.g. ``firefox-1466``) satisfies it, then every
    Playwright-based scraper crashes at runtime when the newer bundled
    Playwright tries to launch a different build (``firefox-1522``).
    AJAX-only paths like MangaFire's chapter list keep working, which
    produces a confusing "some sources work, others don't" pattern.

    Ask Playwright itself where it expects each browser to live and
    check those exact paths. Slightly slower at startup (~200 ms for the
    Playwright import) but correctness over speed.
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return False
    try:
        from pathlib import Path
        with sync_playwright() as pw:
            for name in _REQUIRED_BROWSERS:
                try:
                    expected = getattr(pw, name).executable_path
                except Exception:
                    # `executable_path` is a property on BrowserType that
                    # raises if the binary is missing on older Playwright
                    # versions — treat that as "not installed".
                    return False
                if not expected or not Path(expected).exists():
                    return False
            return True
    except Exception:
        return False


def _resolve_install_strategies():
    """Yield ``(label, argv)`` for each Playwright install strategy.

    Tried in order by `_install_playwright_browsers_stream`.
    """
    import shutil

    browsers = list(_REQUIRED_BROWSERS)

    # Strategy 1: bundled driver (node + cli.js). compute_driver_executable
    # returns a (node_path, cli_js_path) tuple on playwright >= 1.40; the
    # tuple must be unpacked into argv, not stringified, or the spawn
    # raises FileNotFoundError.
    try:
        from playwright._impl._driver import compute_driver_executable
        driver = compute_driver_executable()
        if isinstance(driver, tuple) and len(driver) == 2:
            node_path, cli_path = driver
            yield "bundled driver", [node_path, cli_path, "install", *browsers]
        else:
            # Back-compat for older Playwright (single string).
            yield "bundled driver", [str(driver), "install", *browsers]
    except Exception as e:  # pragma: no cover - import-time guard
        yield "bundled driver", _ImportError(f"import failed: {e}")

    # Strategy 2: system-installed `playwright` CLI (dev machines).
    playwright_bin = shutil.which("playwright")
    if playwright_bin:
        yield "system cli", [playwright_bin, "install", *browsers]

    # Strategy 3: python -m playwright install (source-only, not frozen).
    if not _is_frozen():
        yield "python -m", [sys.executable, "-m", "playwright", "install", *browsers]


class _ImportError:
    """Sentinel for a strategy whose argv couldn't be resolved."""
    def __init__(self, msg: str):
        self.msg = msg


def _install_playwright_browsers_stream(on_line, cancelled):
    """Streaming variant — calls ``on_line(text)`` per stdout line.

    ``cancelled`` is a callable returning ``True`` when the operation
    should abort; checked between lines. Returns ``(ok, error_text)``:
    ``error_text`` is a short human-readable string the caller can show
    so the failure cause is visible instead of a generic "try again"
    message. Used by the browser components install of the settings and
    the first run (``quick/core/browser_install.py``).
    """
    import os
    import subprocess

    errors: list[str] = []

    def _stream(cmd, label):
        try:
            # Pass the environment through unchanged. The frozen entry
            # point pins PLAYWRIGHT_BROWSERS_PATH to the per-user cache
            # dir, and the install target must match the path the driver
            # resolves at launch time. Popping the variable here made the
            # installer write to the platform default while the running
            # process kept resolving to the empty bundle ("0"), so every
            # Playwright launch failed until the app was restarted.
            env = dict(os.environ)
            # no_window_kwargs() prevents Windows from flashing a cmd
            # window for the install subprocess — release builds use
            # console=False so any naked subprocess would otherwise pop
            # its own console.
            from ._subprocess import no_window_kwargs
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=env,
                **no_window_kwargs(),
            )
            tail: list[str] = []
            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, ""):
                if cancelled():
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    return False, "cancelled by user"
                tail.append(line)
                # Keep memory bounded — only the most recent 200 lines
                # are needed for failure diagnostics.
                if len(tail) > 200:
                    del tail[: len(tail) - 200]
                try:
                    on_line(line)
                except Exception:
                    # Never let a UI hiccup take down the install.
                    pass
            proc.stdout.close()
            rc = proc.wait()
            if rc == 0:
                return True, ""
            err = "".join(tail[-20:]).strip()
            errors.append(f"[{label}] exit {rc}: {err[:400]}")
            return False, err
        except FileNotFoundError as e:
            errors.append(f"[{label}] not found: {e}")
        except Exception as e:
            errors.append(f"[{label}] {type(e).__name__}: {e}")
        return False, ""

    for label, argv in _resolve_install_strategies():
        if cancelled():
            return False, "cancelled by user"
        if isinstance(argv, _ImportError):
            errors.append(f"[{label}] {argv.msg}")
            continue
        ok, _ = _stream(argv, label)
        if ok:
            return True, ""
        # If `_stream` returned because Cancel was clicked mid-
        # download, don't quietly fall through to the next strategy
        # and kick off another (potentially long) attempt — surface
        # the cancel.
        if cancelled():
            return False, "cancelled by user"

    return False, "\n".join(errors) if errors else "no install strategy available"


def _load_app_icon():
    """Return a multi-resolution :class:`QIcon` for the app, or ``None``.

    Looks up ``memanga/gui/assets/icon/icon-{32,64,128,256,512}.png``
    bundled alongside the package; works for both source installs and
    PyInstaller-frozen builds (PyInstaller stages the assets directory
    under ``sys._MEIPASS``).
    """
    from PySide6.QtGui import QIcon
    from pathlib import Path

    # When frozen, PyInstaller stages bundled data under sys._MEIPASS.
    # Source install: assets live next to this module.
    base = Path(getattr(sys, "_MEIPASS", "")) if _is_frozen() else None
    candidates = []
    if base is not None:
        candidates.append(base / "memanga" / "gui" / "assets" / "icon")
    candidates.append(Path(__file__).resolve().parent / "assets" / "icon")

    icon_dir = next((c for c in candidates if c.exists()), None)
    if icon_dir is None:
        return None

    icon = QIcon()
    found = False
    # Adding multiple sizes lets Qt pick the sharpest for the task bar
    # / dock / window title / about box without resampling. addFile
    # detects the native size from the PNG itself.
    for size in (16, 32, 48, 64, 128, 256, 512):
        p = icon_dir / f"icon-{size}.png"
        if p.exists():
            icon.addFile(str(p))
            found = True
    return icon if found else None


def _set_windows_app_user_model_id():
    """Tell Windows this process is its own application identity so
    the taskbar groups it under our custom icon rather than the
    default Python launcher icon.

    Without an explicit AppUserModelID, a PyInstaller-frozen Qt app
    on Windows inherits the python.exe AppID and the taskbar shows
    the generic Python feather even when the window itself has a
    custom QIcon set. No-op on non-Windows.
    """
    import os
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "MeManga.MeManga.GUI.1"
        )
    except Exception:
        pass


# Issue #226: the module entry (gui/__main__.py) opens runtime.log in
# the config folder it selected, under that folder's lock, and registers
# how to move both to the folder the window ends up locking, should
# another process have moved the legacy folder in between (#249).
_runtime_log_mover = None


def set_runtime_log_mover(mover) -> None:
    """Register ``mover(config_dir)``; ``None`` removes it."""
    global _runtime_log_mover
    _runtime_log_mover = mover


def _follow_runtime_log(config_dir) -> None:
    """Keep runtime.log, and its lock, with the folder the window locked."""
    mover = _runtime_log_mover
    if mover is None:
        return
    try:
        mover(config_dir)
    except Exception:
        # A diagnostic log must never stop the window from opening.
        logger.exception("Could not move runtime.log to %s", config_dir)


def _lock_problem(error):
    """Dialog text for a config directory the GUI could not lock (#244)."""
    from ..process_lock import ConfigDirBusy
    if isinstance(error, ConfigDirBusy):
        return (
            "MeManga is already running for this library:\n"
            f"{error.config_dir}\n\n"
            "Another window, a running check or another memanga command "
            "is using it. Close it or wait for it to finish, then start "
            "MeManga again."
        )
    return (
        f"MeManga could not lock its folder:\n{error.config_dir}\n\n"
        f"{error.error.strerror or error.error}\n\n"
        "MeManga needs a folder on a file system that supports file locks."
    )


def _startup_problem(config, state):
    """Message for a config or state file the GUI cannot run on, or None.

    Issue #243: the window used to crash on a broken config.yaml, and a
    state file that cannot be loaded must not be overwritten.
    """
    if config.load_error:
        return (
            f"MeManga could not load its config file:\n{config.config_path}"
            f"\n\n{config.load_error}\n\n"
            "Fix or move the file, then start MeManga again."
        )
    if state.load_error:
        return (
            f"MeManga could not load its state file:\n\n{state.load_error}"
            "\n\nFix or move the file, then start MeManga again."
        )
    return None


def _window_problem(config_dir):
    """Message for a window that could not open. The log is in the
    config folder, the folder Settings opens with "Open logs folder"."""
    return ("MeManga could not open its window.\n\n"
            f"The log has the details:\n{config_dir}")


def _ensure_logging() -> None:
    """Give a direct start the same redacting log setup as the others.

    ``memanga --gui`` and ``python -m memanga.gui`` (and the frozen
    builds) configure logging before calling :func:`launch_gui`; the
    ``memanga-gui`` script and other direct callers did not, so records
    went out through Python's fallback handler without
    :class:`memanga.output.RedactingFormatter` and printed URL
    credentials, tokens and passwords as they were (issue #342). Setup
    done by a caller wins: its level, log file and handlers are kept, and
    no second set of handlers is added.
    """
    from ..output import configure_logging, logging_configured, resolve_log_level
    if logging_configured():
        return
    # Same defaults as the module entry point (gui/__main__.py).
    configure_logging(resolve_log_level(default=logging.INFO), timestamps=True)


def _ensure_runtime_log(config_dir) -> None:
    """Write this session's ``runtime.log`` in ``config_dir``, however the
    app was started (:mod:`memanga.gui.runtime_log`). Called after the
    logging setup by the module entry (gui/__main__.py) and by
    :func:`launch_gui`; only the first call in a process does anything."""
    from .runtime_log import session
    try:
        session.start(config_dir)
    except Exception:
        # A diagnostic log must never stop the window from opening.
        logger.exception("Could not set up runtime.log in %s", config_dir)


# Issue #219: the Qt runtime comes with the ``gui`` extra, not with the
# default install the CLI and servers use. Import name -> the gui extra's
# requirement in pyproject.toml. The floor is there because the interface
# uses Popup.popupType, new in Qt 6.8, and 6.8.0.2 is the release the
# locks and the desktop downloads use.
GUI_REQUIREMENTS = {"PySide6": "PySide6>=6.8.0.2"}


# The Repository URL of pyproject.toml, for a build without the package
# metadata.
REPOSITORY_URL = "https://github.com/meellm/MeManga"


def _repository_url():
    """The Repository URL from the installed package metadata, else
    REPOSITORY_URL."""
    try:
        from importlib import metadata
        urls = metadata.metadata("memanga").get_all("Project-URL") or []
    except Exception:
        return REPOSITORY_URL
    for entry in urls:
        label, _, url = entry.partition(",")
        if label.strip().lower() == "repository" and url.strip():
            return url.strip()
    return REPOSITORY_URL


def _windows():
    import os
    return os.name == "nt"


def _python_commands(arguments):
    """Indented shell lines that run ``arguments`` with this Python.

    pip has to install into the environment MeManga runs in; a bare
    ``python`` may be another one (a venv that is not activated, pipx),
    so the interpreter path is kept and quoted where the shell needs it.
    On Windows a path that needs quotes gets a cmd line and a PowerShell
    line, which runs a quoted path only after ``&``.
    """
    import re
    exe = sys.executable or "python"
    if not _windows():
        import shlex
        return [f"    {shlex.quote(exe)} {arguments}"]
    if re.fullmatch(r"[A-Za-z0-9_.:\\/-]+", exe):
        return [f"    {exe} {arguments}"]
    powershell = "'" + exe.replace("'", "''") + "'"
    return [f'    "{exe}" {arguments}',
            f"    & {powershell} {arguments}  # PowerShell"]


def _gui_install_hint():
    """How to add the ``gui`` extra, for the missing-dependency error.

    The first command works for any install, without knowing where
    MeManga was installed from.
    """
    packages = " ".join(f'"{r}"' for r in GUI_REQUIREMENTS.values())
    lines = [
        "Install the gui extra's packages into the Python environment "
        "MeManga runs in:",
        *_python_commands(f"-m pip install {packages}"),
    ]
    url = _repository_url()
    if url:
        lines += [
            "or reinstall MeManga with the gui extra:",
            *_python_commands(f'-m pip install "memanga[gui] @ git+{url}"'),
        ]
    lines += [
        "In the folder of a source checkout, use instead:",
        *_python_commands('-m pip install -e ".[gui]"'),
        "The memanga command works without it.",
    ]
    return "\n".join(lines) + "\n"


def _missing_gui_dependency():
    """Name of the first GUI package that is not installed, else None.

    Only looks the package up: an installed Qt that fails to import
    (missing system libraries, for example) keeps its own error.
    """
    import importlib.util
    for name in GUI_REQUIREMENTS:
        try:
            if importlib.util.find_spec(name) is None:
                return name
        except (ImportError, ValueError):
            return name
    return None


def _release(version):
    """The leading numbers of a version as a tuple, without trailing
    zeros ("6.8.0" and "6.8" are the same release); None when there are
    none."""
    import re
    match = re.match(r"\d+(?:\.\d+)*", version) if isinstance(version, str) else None
    if match is None:
        return None
    numbers = [int(part) for part in match.group().split(".")]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def _outdated_gui_dependency():
    """``(name, installed version, required version)`` of the first GUI
    package that is installed but older than its floor, else None.

    Reads the package metadata, without importing Qt. An upgrade of
    MeManga alone does not upgrade the gui extra's packages, so an older
    Qt can stay installed; its window would not load. A version that
    cannot be read is left to Qt.
    """
    from importlib import metadata
    for name, requirement in GUI_REQUIREMENTS.items():
        required = requirement.partition(">=")[2]
        try:
            installed = metadata.version(name)
        except Exception:
            continue
        found, floor = _release(installed), _release(required)
        if found is not None and floor is not None and found < floor:
            return name, installed, required
    return None


def _require_gui_dependencies():
    """Exit with install guidance when the ``gui`` extra is missing or
    older than its floor."""
    missing = _missing_gui_dependency()
    if missing is not None:
        sys.stderr.write(
            f"error: the MeManga desktop app needs {missing}, which is not "
            "installed.\n" + _gui_install_hint()
        )
        sys.exit(1)
    outdated = _outdated_gui_dependency()
    if outdated is None:
        return
    name, installed, required = outdated
    sys.stderr.write(
        f"error: the MeManga desktop app needs {name} {required} or "
        f"later; {installed} is installed.\n" + _gui_install_hint()
    )
    sys.exit(1)


def _require_desktop_build():
    """Exit when this is the CLI-only Docker image (issue #314).

    The image installs the whole package, so ``memanga-gui`` exists
    there, but not the Qt runtime; pip install hints would be wrong.
    """
    import os
    if not os.environ.get("MEMANGA_CLI_ONLY"):
        return
    sys.stderr.write(
        "error: the MeManga desktop app is not available in this image "
        "(CLI-only Docker build)\n"
        "Use the memanga command instead.\n"
    )
    sys.exit(1)


def launch_gui(config=None, state=None, explicit_config_dir=None):
    """Launch the MeManga GUI application.

    ``config`` and ``state`` are the already loaded objects when the CLI
    starts the GUI; otherwise they are loaded here, in the directory the
    CLI would select (issue #249): ``explicit_config_dir``, else
    ``$MEMANGA_CONFIG_DIR``, else the platform default.
    ``explicit_config_dir`` is the directory chosen with ``--config-dir``
    or ``$MEMANGA_CONFIG_DIR`` (None for the default), so the daily check
    set up from Settings runs on the same directory.
    """
    # Before anything can log, imports included (issue #342).
    _ensure_logging()
    _require_desktop_build()
    # Before any Qt import: without the gui extra this exits with the
    # install command instead of a ModuleNotFoundError traceback.
    _require_gui_dependencies()

    # QApplication, not QGuiApplication: the file pickers and the
    # messages shown before the window are widgets.
    from PySide6.QtWidgets import QApplication, QMessageBox
    from ..config import (Config, default_config_dir, default_root_moved,
                          explicit_config_dir as _explicit)
    from ..process_lock import ConfigDirBusy, ConfigDirLock, ConfigDirLockError
    from ..state import State

    # Must run before QApplication() so the taskbar honours our icon.
    _set_windows_app_user_model_id()
    QApplication.setDesktopFileName(DESKTOP_FILE_ID)

    qapp = QApplication(sys.argv)
    # The messages shown before the window use it.
    qapp.setStyle("Fusion")

    # Set the app icon globally — covers the window title bar, dock /
    # task bar entry, and the About dialog without any per-window
    # plumbing. setWindowIcon on QApplication is the global fallback;
    # individual top-level windows inherit it.
    app_icon = _load_app_icon()
    if app_icon is not None:
        qapp.setWindowIcon(app_icon)

    # Issue #244: the window keeps config and state loaded and saves
    # them for the whole session, so it holds the config directory lock
    # until the process exits. Taken before loading; under `memanga --gui`
    # the CLI already holds it and this only joins that lock.
    if config is not None:
        config_dir = config.config_dir
    else:
        explicit_config_dir = _explicit(explicit_config_dir)
        config_dir = explicit_config_dir or default_config_dir()
    def _lock(directory):
        lock = ConfigDirLock(directory)
        try:
            lock.acquire()
        except (ConfigDirBusy, ConfigDirLockError) as e:
            QMessageBox.critical(None, "MeManga", _lock_problem(e))
            sys.exit(1)
        return lock

    lock = _lock(config_dir)
    # Issue #249: another process may have moved the legacy folder to the
    # platform folder between default_config_dir() and the lock, so this
    # lock is on a recreated, empty legacy folder. Switch to the platform
    # folder before loading anything, as the CLI does.
    if config is None and explicit_config_dir is None and default_root_moved(config_dir):
        lock.release()
        moved_from = config_dir
        config_dir = default_config_dir()
        if default_root_moved(config_dir):
            QMessageBox.critical(
                None, "MeManga",
                f"MeManga's folder was just moved from:\n{moved_from}\n\n"
                "Nothing was changed. Start MeManga again.")
            sys.exit(1)
        lock = _lock(config_dir)
    _follow_runtime_log(config_dir)
    # The module entry opened it already; the memanga-gui script and
    # `memanga --gui` start here.
    _ensure_runtime_log(config_dir)

    if config is None:
        config = Config(config_dir, tolerate_errors=True)
    if state is None:
        state = State(config_dir)
    problem = _startup_problem(config, state)
    if problem:
        QMessageBox.critical(None, "MeManga", problem)
        sys.exit(1)

    from .quick.launch import run
    code = run(qapp, config, state, explicit_config_dir)
    if code is None:
        # The window did not load; run() logged why and released what it
        # started.
        QMessageBox.critical(None, "MeManga", _window_problem(config_dir))
        sys.exit(1)
    sys.exit(code)
