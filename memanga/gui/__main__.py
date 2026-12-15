#!/usr/bin/env python3
"""
Entry point for MeManga GUI (.exe / standalone).
Sets up SSL certificates and Playwright browser path for frozen builds.
"""

import logging
import os
import sys
from pathlib import Path

# Not __name__: run as a script that is "__main__", which the logging
# setup would treat as a third-party logger.
logger = logging.getLogger("memanga.gui.entry")


def _config_dir() -> Path:
    """Directory the app uses for state, logs and crash reports.

    Selected like the CLI and launch_gui() do (issue #249):
    ``$MEMANGA_CONFIG_DIR``, else the platform default. Resolving the
    default here also moves a legacy ~/.config/memanga before any log
    is written.
    """
    from memanga.config import selected_config_dir
    return selected_config_dir()


CONFIG_DIR_FLAG = "--config-dir"
CONFIG_DIR_ERROR = "--config-dir needs a directory"


def _take_config_dir(argv: list, environ) -> str | None:
    """Apply ``--config-dir DIR`` / ``--config-dir=DIR`` from ``argv``.

    The last one wins, and it wins over an existing
    ``$MEMANGA_CONFIG_DIR`` (the command line's rule, issue #221). The
    flags and their values leave ``argv`` (Qt never sees them) and the
    absolute folder goes into ``environ["MEMANGA_CONFIG_DIR"]``: the
    config folder, the logs, the self-tests and child processes all
    follow that variable.

    Returns an error text, with ``argv`` and ``environ`` untouched, when a
    flag has no directory: given last, empty, or, in the separated form,
    followed by anything starting with ``-`` (an option such as
    ``-platform``, or a lone ``-``). None otherwise (no flag is no
    change). A folder whose name starts with a dash is named with the
    equals form (``--config-dir=-odd``) or a path (``--config-dir ./-odd``).
    """
    kept = argv[:1]
    chosen = None
    index = 1
    while index < len(argv):
        arg = argv[index]
        if arg == CONFIG_DIR_FLAG:
            value = argv[index + 1] if index + 1 < len(argv) else ""
            if not value or value.startswith("-"):
                return CONFIG_DIR_ERROR
            chosen = value
            index += 2
            continue
        if arg.startswith(CONFIG_DIR_FLAG + "="):
            value = arg[len(CONFIG_DIR_FLAG) + 1:]
            if not value:
                return CONFIG_DIR_ERROR
            chosen = value
        else:
            kept.append(arg)
        index += 1
    if chosen is None:
        return None
    argv[:] = kept
    environ["MEMANGA_CONFIG_DIR"] = str(Path(chosen).expanduser().absolute())
    return None


def _apply_config_dir_flag() -> None:
    """The first step of the start-up, before anything opens a file in
    the config folder (the windowed build's stream repair opens
    runtime.log there). A flag without a directory ends the start with
    exit code 2: never the default library instead of the one named. The
    error goes to stderr when there is one (not in the windowed build,
    whose streams are not repaired yet)."""
    problem = _take_config_dir(sys.argv, os.environ)
    if problem is None:
        return
    try:
        sys.stderr.write(f"error: {problem}\n")
        sys.stderr.flush()
    except (AttributeError, OSError, ValueError):
        pass
    sys.exit(2)


def _playwright_browsers_dir() -> Path:
    """Per-user browser cache dir, matching Playwright's own defaults.

    Mirrors the driver registry's platform defaults so the path computed
    here is the same one ``playwright install`` writes to when the env
    var is absent: ``%LOCALAPPDATA%\\ms-playwright`` on Windows,
    ``~/Library/Caches/ms-playwright`` on macOS, ``$XDG_CACHE_HOME`` or
    ``~/.cache`` elsewhere.
    """
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches"
    else:
        base = os.environ.get("XDG_CACHE_HOME")
        root = Path(base) if base else Path.home() / ".cache"
    return root / "ms-playwright"


def _configure_playwright_browsers() -> Path:
    """Pin ``PLAYWRIGHT_BROWSERS_PATH`` to the per-user cache dir.

    Playwright's driver transport forces ``PLAYWRIGHT_BROWSERS_PATH=0``
    ("browsers live inside the application bundle") for frozen builds
    whenever the variable is unset. No browsers ship inside the bundle,
    so every ``firefox.launch()`` then fails with "Executable doesn't
    exist".

    Setting the variable only when the directory already exists — the
    old behaviour — broke the entire first session on a fresh machine:
    the first-launch installer downloads Firefox into the per-user
    cache, but the running process still has no variable set, so the
    driver resolves to the empty bundle for the rest of the session.
    Search, get_chapters and get_pages fail for every Playwright source
    until the app is restarted. Set it unconditionally; the installer
    creates the directory on first run.

    An explicit pre-set value other than the bundle sentinel ``"0"`` is
    honoured so a user-managed browser cache keeps working.
    """
    existing = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if existing and existing != "0":
        return Path(existing)
    pw_browsers = _playwright_browsers_dir()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(pw_browsers)
    return pw_browsers


def _restore_child_library_path(environ=None, platform=None) -> None:
    """Give child processes the system's library search path (Linux).

    The frozen app's launcher (PyInstaller's bootloader) puts the app's
    ``_internal`` folder first on ``LD_LIBRARY_PATH`` and keeps the value
    it found in ``LD_LIBRARY_PATH_ORIG`` (unset when there was none).
    Every child process inherits the variable, so the browsers Playwright
    downloads would load the app's own GLib, Cairo and Pango, from the
    Debian 11 system the app is built on, in front of the newer GTK and
    accessibility libraries of the system or Flatpak runtime they were
    built for. Firefox then fails with "Couldn't load XPCOM" on any
    newer distribution (issue #320).

    This puts the original value back for every child: the Playwright
    driver and browsers, the first-run browser install, and any other
    program the app starts (all of them copy ``os.environ`` when they
    start). An empty or missing original leaves the variable unset. The
    app itself keeps its libraries: the dynamic loader reads the variable
    only when a process starts, and its own libraries are already found.
    Nothing changes on Windows and macOS.
    """
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    if not platform.startswith("linux"):
        return
    original = environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original:
        environ["LD_LIBRARY_PATH"] = original
    else:
        environ.pop("LD_LIBRARY_PATH", None)


def _configure_ca_bundle(bundle_dir: str) -> str | None:
    """Point ``SSL_CERT_FILE`` and ``REQUESTS_CA_BUNDLE`` at a CA bundle.

    Tries the bundled ``certifi/cacert.pem``, then the one under
    ``_internal`` next to the executable, then ``certifi.where()``.
    Returns the chosen path, or None when none is available.

    Local file checks only: startup makes no network request, so an
    offline or firewalled machine opens the window without waiting
    (issue #300).
    """
    candidates = (
        os.path.join(bundle_dir, 'certifi', 'cacert.pem'),
        os.path.join(os.path.dirname(sys.executable), '_internal',
                     'certifi', 'cacert.pem'),
    )
    ca_bundle = next((p for p in candidates if os.path.exists(p)), None)
    if ca_bundle is None:
        try:
            import certifi
            ca_bundle = certifi.where()
        except Exception:
            return None
    os.environ['SSL_CERT_FILE'] = ca_bundle
    os.environ['REQUESTS_CA_BUNDLE'] = ca_bundle
    return ca_bundle


def _ensure_valid_std_streams() -> bool:
    """Point standard streams nobody can read at ``runtime.log`` (see
    :meth:`memanga.gui.runtime_log.RuntimeLog.repair_std_streams`).

    Returns ``True`` when streams had to be repaired (the windowed build),
    so the caller can apply the other windowed-only workarounds."""
    from memanga.gui.runtime_log import session
    return session.repair_std_streams(_config_dir)


def _configure_logging() -> None:
    """Log to stderr and ``runtime.log`` with timestamps. INFO by default;
    ``MEMANGA_LOG_LEVEL`` overrides it."""
    from memanga.gui import _ensure_runtime_log
    from memanga.output import configure_logging, resolve_log_level

    configure_logging(resolve_log_level(default=logging.INFO),
                      timestamps=True)
    _ensure_runtime_log(_config_dir())


CRASH_TEXT_FAILED = "{name}: the error text could not be made safe to write."


def _crash_text(exc_type, exc, tb, thread_name: str = "") -> str:
    """The traceback of an uncaught error, masked like the logs.

    Secrets, passwords in URLs and the home folder are masked
    (``memanga.output.redact_diagnostic``). When that fails, only the
    error's type is returned, never the raw text."""
    try:
        import traceback

        from memanga.output import redact_diagnostic

        text = "".join(traceback.format_exception(exc_type, exc, tb))
        if thread_name:
            text = f"Thread: {thread_name}\n{text}"
        return redact_diagnostic(text, limit=None)
    except Exception:
        return CRASH_TEXT_FAILED.format(name=getattr(exc_type, "__name__", "Error"))


def _record_crash(log_path, exc_type, exc, tb, thread_name: str = "") -> None:
    """Append an uncaught error to ``log_path`` and print it to stderr,
    masked. Never raises: the file and stderr are tried on their own."""
    from datetime import datetime

    text = _crash_text(exc_type, exc, tb, thread_name)
    try:
        with open(log_path, "a", encoding="utf-8", errors="backslashreplace") as f:
            f.write(f"\n{'=' * 70}\n{datetime.now().isoformat()}\n{text}\n")
    except Exception:
        pass
    # Still also print to stderr: caught by the dev build's console,
    # ignored in the release build.
    try:
        if sys.stderr is not None:
            sys.stderr.write(text + "\n")
    except Exception:
        pass


def _install_crash_logger():
    """Route uncaught exceptions to a log file.

    The release exe is built with `console=False` so a Python traceback
    that escapes `launch_gui()` would otherwise vanish into the void —
    the user sees the window blink shut and has no idea why. Hooking
    sys.excepthook lets us drop a one-file crash log under the same
    config dir we already use for state, which they can attach to a
    bug report. Errors that end a background thread go to the same file
    with the thread's name; a thread that exits with ``SystemExit`` is
    not an error.
    """
    import threading

    config_dir = _config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    log_path = config_dir / "crash.log"

    def _hook(exc_type, exc, tb):
        _record_crash(log_path, exc_type, exc, tb)

    def _thread_hook(args):
        if args.exc_type is SystemExit:
            return
        _record_crash(log_path, args.exc_type, args.exc_value, args.exc_traceback,
                      getattr(args.thread, "name", ""))

    sys.excepthook = _hook
    threading.excepthook = _thread_hook


def _install_windowed_subprocess_defaults() -> None:
    """Spawn child processes without a console in the windowed build.

    A ``console=False`` (GUI-subsystem) process has no console to share
    with its children. When it spawns a console program such as
    Playwright's Node driver, Windows allocates a fresh console for the
    child; combined with the ``SW_HIDE`` startup flag Playwright already
    sets, that allocation is what stops the driver from coming up in the
    release exe — so every Playwright source fails (no search results,
    zero chapters, page-fetch errors) while the console dev build, whose
    children inherit its console, works from the identical bundle.

    ``CREATE_NO_WINDOW`` tells Windows not to allocate a console for the
    child, which is exactly what a background driver wants — its stdio
    already travel over the pipes Playwright sets up. Default it on every
    ``subprocess.Popen`` (the API asyncio uses under the hood to spawn the
    driver) that doesn't already request creation flags, so the existing
    ``no_window_kwargs()`` callers are left as-is.
    """
    if os.name != "nt":
        return
    import subprocess
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    _orig_popen_init = subprocess.Popen.__init__

    def _popen_init(self, *args, **kwargs):
        if not kwargs.get("creationflags"):
            kwargs["creationflags"] = flags
        _orig_popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _popen_init


def _verify_playwright() -> int:
    """End-to-end Playwright self-test. Returns a process exit code.

    Invoked via ``--verify-playwright``, primarily by the release
    pipeline: after building the windowed executable, CI runs it with
    this flag on a pristine runner — the same "fresh machine, first
    session" conditions issue #28 kept reproducing under. The test
    installs Firefox and Chromium through the bundled driver (exactly
    like the first-launch dialog), launches each through the regular
    Playwright transport, and loads a page. A release cannot ship unless this
    passes, which turns "the windowed exe can drive Playwright" from a
    claim into a release invariant.

    All progress goes through ``print`` so a windowed build writes it
    to ``runtime.log`` via the repaired streams; the exit code is the
    machine-readable verdict either way.
    """
    import subprocess
    import traceback

    print(f"[Verify] platform={sys.platform} frozen={getattr(sys, 'frozen', False)}",
          flush=True)
    print(f"[Verify] PLAYWRIGHT_BROWSERS_PATH="
          f"{os.environ.get('PLAYWRIGHT_BROWSERS_PATH')!r}", flush=True)
    try:
        from playwright._impl._driver import (
            compute_driver_executable, get_driver_env,
        )
        node, cli = compute_driver_executable()
        from memanga.gui import _REQUIRED_BROWSERS
        names = " + ".join(_REQUIRED_BROWSERS)
        print(f"[Verify] installing {names} via bundled driver…", flush=True)
        result = subprocess.run(
            [str(node), str(cli), "install", *_REQUIRED_BROWSERS],
            env=get_driver_env(), capture_output=True, text=True,
            timeout=900,
        )
        if result.returncode != 0:
            print(f"[Verify] FAIL: install exited {result.returncode}:\n"
                  f"{(result.stderr or result.stdout or '')[-2000:]}",
                  flush=True)
            return 1

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in _REQUIRED_BROWSERS:
                browser_type = getattr(pw, name)
                print(f"[Verify] {name} expected at: "
                      f"{browser_type.executable_path}", flush=True)
                browser = browser_type.launch(headless=True)
                page = browser.new_page()
                page.goto("data:text/html,<title>memanga-verify</title>",
                          wait_until="domcontentloaded")
                title = page.title()
                browser.close()
                if title != "memanga-verify":
                    print(f"[Verify] FAIL: {name}: unexpected page title "
                          f"{title!r}", flush=True)
                    return 1
        print(f"[Verify] PASS: driver started, {names} launched, pages loaded",
              flush=True)
        return 0
    except Exception:
        print(f"[Verify] FAIL:\n{traceback.format_exc()}", flush=True)
        return 1


if getattr(sys, 'frozen', False):
    # First the config folder: the stream repair opens its runtime.log.
    _apply_config_dir_flag()
    # Must run before anything else in the frozen build: a windowed
    # (console=False) exe has null std streams, and Playwright's driver
    # reads sys.stderr.fileno() the moment a scraper starts.
    _windowed = _ensure_valid_std_streams()
    if _windowed:
        # Windowed build only: keep Windows from allocating a console for
        # the Playwright Node driver, which otherwise fails to start.
        _install_windowed_subprocess_defaults()
    _configure_logging()
    # Before any child process starts (the Playwright driver and browsers).
    _restore_child_library_path()

    bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))

    # --- SSL certificates ---
    ca_bundle = _configure_ca_bundle(bundle_dir)
    if ca_bundle:
        logger.info("CA bundle: %s", ca_bundle)
    else:
        logger.warning("No CA bundle found")

    # --- Playwright browsers ---
    # Pin the browser cache location unconditionally; see
    # _configure_playwright_browsers for why "only if it exists" broke
    # every Playwright source on a fresh machine's first session.
    pw_browsers = _configure_playwright_browsers()
    if pw_browsers.exists():
        logger.info("Playwright browsers: %s", pw_browsers)
    else:
        logger.info("Playwright browser dir not present yet "
                    "(first-launch install creates it): %s", pw_browsers)
else:
    _apply_config_dir_flag()
    _configure_logging()
    logger.info("Running from source")

# Release-pipeline self-test — must run before the GUI import so the
# verdict is pure Playwright, with no Qt/display dependency.
if "--verify-playwright" in sys.argv:
    sys.exit(_verify_playwright())

# Release-pipeline self-test of the Qt Quick interface: the QML files, the
# fonts and the Qt modules they need are in this build and load.
if "--verify-qml" in sys.argv:
    from memanga.gui.quick.launch import verify as _verify_qml
    sys.exit(_verify_qml())

from memanga.gui import launch_gui


if __name__ == "__main__":
    _install_crash_logger()
    launch_gui()
