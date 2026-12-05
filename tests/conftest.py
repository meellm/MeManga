"""
Shared pytest fixtures for the MeManga test suite.

Everything every test needs lives here:
- A single QApplication for the whole session (PySide6 forbids multiple)
- An isolated temp HOME so config/state never touch the user's real
  ~/.config/memanga
- A clean QSettings instance per test
- Helpers to build mock manga + mock scrapers
"""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from pathlib import Path
from typing import Iterator

import pytest


# ─────────────────────────────────────────────────────────────────────────
# Process-level environment — must run before any Qt imports
# ─────────────────────────────────────────────────────────────────────────
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Force the Geist warning off — clutters every test run.
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.*=false")


# Make `memanga` importable when pytest is invoked from the repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


# ─────────────────────────────────────────────────────────────────────────
# Isolation: every test gets a clean HOME
# ─────────────────────────────────────────────────────────────────────────


@pytest.fixture
def isolated_home(monkeypatch, tmp_path) -> Path:
    """Redirect HOME (and APPDATA/XDG_CONFIG_HOME) to a tmp dir so the
    test never writes to the developer's real config.
    Returns the new home path so tests can poke at created files.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    # Path.home() on Windows resolves USERPROFILE and ignores HOME
    # (Python 3.8+), so without this the suite reads and writes the
    # developer's real config/state and download directories.
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    # A developer's MEMANGA_CONFIG_DIR would point the CLI elsewhere.
    monkeypatch.delenv("MEMANGA_CONFIG_DIR", raising=False)
    # Nor may their log level or NO_COLOR change what the CLI prints.
    monkeypatch.delenv("MEMANGA_LOG_LEVEL", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    # Nor may an injected SMTP password replace the stored one (#247).
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("MEMANGA_SMTP_PASSWORD_FILE", raising=False)
    # Issue #249: the default root is the platform config folder. Pin it
    # to the isolated ~/.config/memanga on every OS so the suite behaves
    # the same on Windows and macOS as on Linux.
    from memanga import config as config_mod
    monkeypatch.setattr(config_mod, "platform_config_dir",
                        lambda *args, **kwargs: tmp_path / ".config" / "memanga")
    (tmp_path / ".config" / "memanga").mkdir(parents=True, exist_ok=True)
    return tmp_path


@pytest.fixture(autouse=True)
def _reset_output_setup():
    """Undo what a `cli.main()` run set up for output (issue #226).

    main() installs logging handlers and may swap the CLI consoles for
    plain ones; neither may leak into the next test.
    """
    cli = sys.modules.get("memanga.cli")
    saved = (cli.console, cli.err_console) if cli is not None else None
    yield
    output = sys.modules.get("memanga.output")
    if output is not None:
        output.reset_logging()
    cli = sys.modules.get("memanga.cli")
    if cli is None:
        return
    if saved is None:
        from rich.console import Console
        saved = (Console(), Console(stderr=True))
    cli.console, cli.err_console = saved


@pytest.fixture(scope="session")
def _empty_root(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("empty-root")


@pytest.fixture(autouse=True)
def _not_in_container(monkeypatch, _empty_root):
    """Run every test as if outside a container, so a suite run in Docker
    or Podman still covers `cron install` (issue #335). Only the root the
    real container markers are looked up under moves, to an empty
    directory; tests that need a container create a marker under their
    own root."""
    from memanga import cron
    monkeypatch.setattr(cron, "CONTAINER_ROOT", str(_empty_root))


@pytest.fixture(autouse=True)
def _reset_scraper_cache():
    """get_scraper() reuses instances and request spacing is shared per
    scraper class (issue #254); neither may carry over to the next test,
    nor may a host's request to wait."""
    yield
    scrapers = sys.modules.get("memanga.scrapers")
    if scrapers is not None:
        scrapers.clear_scraper_cache()
    base = sys.modules.get("memanga.scrapers.base")
    if base is not None:
        base.reset_request_spacing()
        base.reset_source_refusals()


# ─────────────────────────────────────────────────────────────────────────
# Config directory lock (issue #244): a real second process holds it
# ─────────────────────────────────────────────────────────────────────────

_HOLD_LOCK = """
import sys
from memanga.process_lock import ConfigDirLock
ConfigDirLock(sys.argv[1]).acquire()
print("locked", flush=True)
sys.stdin.readline()
"""

_TRY_LOCK = """
import sys
from memanga.process_lock import ConfigDirBusy, ConfigDirLock
try:
    ConfigDirLock(sys.argv[1]).acquire()
except ConfigDirBusy:
    sys.exit(3)
"""


class LockHolder:
    """Holds config directory locks from separate Python processes."""

    def __init__(self):
        self._procs = []

    def _python(self, code, config_dir, **kwargs):
        return [sys.executable, "-c", code, str(config_dir)], dict(
            cwd=str(_REPO_ROOT), text=True, **kwargs)

    def hold(self, config_dir) -> subprocess.Popen:
        """Start a process that holds the lock until release()/kill()."""
        cmd, kwargs = self._python(_HOLD_LOCK, config_dir)
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, **kwargs)
        self._procs.append(proc)
        if proc.stdout.readline().strip() != "locked":
            proc.kill()
            _, err = proc.communicate(timeout=30)
            raise RuntimeError(f"lock holder failed: {err}")
        return proc

    def release(self, proc):
        """Let the holder exit normally, releasing its lock."""
        proc.stdin.close()
        proc.wait(timeout=30)

    def can_lock(self, config_dir) -> bool:
        """True when another process could take the lock right now."""
        cmd, kwargs = self._python(_TRY_LOCK, config_dir)
        result = subprocess.run(cmd, capture_output=True, timeout=60, **kwargs)
        if result.returncode not in (0, 3):
            raise RuntimeError(f"lock probe failed: {result.stderr}")
        return result.returncode == 0

    def close(self):
        for proc in self._procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=30)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                pipe.close()


@pytest.fixture
def lock_holder() -> Iterator[LockHolder]:
    holder = LockHolder()
    try:
        yield holder
    finally:
        holder.close()


# ─────────────────────────────────────────────────────────────────────────
# Qt: one QApplication for the whole session
# ─────────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def qapp_session():
    """Single QApplication shared across the suite — PySide6 only allows
    one QApplication per process and tearing it down between tests is
    flaky on macOS, so we hold one for the session."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
        app.setStyle("Fusion")
    yield app
    # Don't call app.quit() — pytest-qt does its own shutdown.


@pytest.fixture
def fake_trash(monkeypatch, tmp_path) -> Path:
    """Stand in for the system trash (issue #393) so GUI tests never move
    anything into the developer's real Trash or Recycle Bin. Files moved
    to the trash land in the returned folder instead. Mirrors the QFile
    member API: moveToTrash() returns a bool and, on success, fileName()
    becomes the path in the trash."""
    from memanga.gui import trash
    trash_dir = tmp_path / "fake-trash"

    class _FakeQFile:
        def __init__(self, path: str):
            self._path = path

        def fileName(self) -> str:
            return self._path

        def moveToTrash(self) -> bool:
            trash_dir.mkdir(exist_ok=True)
            target = trash_dir / Path(self._path).name
            os.replace(self._path, target)
            self._path = str(target)
            return True

    monkeypatch.setattr(trash, "QFile", _FakeQFile)
    return trash_dir


# Temporary diagnostic for the CI gui shards: when MEMANGA_TEST_TRACE names
# a folder, `qapp` and `theme` append one line per step to
# <folder>/<xdist worker>.log, flushed at once so the lines written before
# a crash survive it. Unset (the default), nothing is written and the
# fixtures behave as before. Each line: monotonic time, step, widget,
# top-level and thread counts, extra values, then the test's node id.
_TRACE_DIR = os.environ.get("MEMANGA_TEST_TRACE") or None


def _trace(request, app, step, **extra):
    if _TRACE_DIR is None:
        return
    # Counted at once: the wrapper lists are dropped before anything else.
    widgets = len(app.allWidgets())
    top = len(app.topLevelWidgets())
    fields = [f"{time.monotonic():.3f}", step, f"widgets={widgets}",
              f"top={top}", f"threads={threading.active_count()}"]
    fields += [f"{key}={value}" for key, value in extra.items()]
    fields.append(request.node.nodeid)
    folder = Path(_TRACE_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    with open(folder / f"{worker}.log", "a", encoding="utf-8") as out:
        out.write(" ".join(fields) + "\n")
        out.flush()


@pytest.fixture
def qapp(qapp_session, isolated_home, fake_trash, request):
    """Per-test alias that pulls in HOME and trash isolation
    automatically.

    Widgets an earlier test left in a reference cycle are freed here,
    before the test applies the theme. Otherwise the cyclic garbage
    collector frees them at an arbitrary moment, which can be inside
    one of Qt's loops over every widget (an application style sheet or
    palette change, with a Python event filter running per widget), and
    the process then crashes on the widget it just freed."""
    _trace(request, qapp_session, "before-gc")
    started = time.monotonic()
    collected = gc.collect()
    _trace(request, qapp_session, "after-gc", collected=collected,
           secs=f"{time.monotonic() - started:.3f}")
    return qapp_session


@pytest.fixture
def fresh_settings(monkeypatch, isolated_home):
    """Reset QSettings so theme persistence and other QSettings-backed
    state start clean each test."""
    from PySide6.QtCore import QSettings
    # QSettings writes under HOME/Library on macOS, HOME/.config on
    # Linux — both are inside our isolated_home tmpdir already.
    s = QSettings("MeManga", "desktop-test")
    s.clear()
    s.sync()
    yield s
    s.clear()
    s.sync()


# ─────────────────────────────────────────────────────────────────────────
# Theme: reload tokens fresh each test so persisted theme doesn't leak
# ─────────────────────────────────────────────────────────────────────────


@pytest.fixture
def theme(qapp, fresh_settings, request):
    """Import the theme package + reset _current so tests pick the
    default dark theme. Returns the module so tests can call
    `theme.set_theme()`, `theme.tokens()` etc."""
    from memanga.gui import theme as T
    # Not None, which would read the persisted theme: Qt fixes the
    # QSettings location the first time a process uses it, so a theme an
    # earlier test on the same worker saved would leak in.
    T._current = T.DEFAULT_THEME
    # The legacy colour constants (T.BG, T.ACCENT, ...) follow the active
    # theme only through a theme switch; repoint them too.
    T._refresh_legacy_constants()
    started = time.monotonic()
    T.apply(qapp)
    _trace(request, qapp, "theme", secs=f"{time.monotonic() - started:.3f}")
    return T


# ─────────────────────────────────────────────────────────────────────────
# Domain models: State, Config
# ─────────────────────────────────────────────────────────────────────────


@pytest.fixture
def state(isolated_home):
    """Fresh State instance with no manga / no history."""
    from memanga.state import State
    return State(config_dir=isolated_home / ".config" / "memanga")


@pytest.fixture
def config(isolated_home, monkeypatch):
    """Fresh Config instance pointed at the isolated home."""
    from memanga import config as cfg_mod
    # Some Config implementations infer the path from $HOME, so the
    # isolated_home fixture already did the work.
    return cfg_mod.Config()


@pytest.fixture
def sample_manga():
    """A canonical manga dict used as input by many tests."""
    return {
        "title": "Test Manga",
        "url": "https://mangadex.org/title/abc/test-manga",
        "source": "mangadex.org",
        "status": "reading",
        "mode": "manual",
        "fallback_delay_days": 2,
    }


@pytest.fixture
def sample_manga_with_backup():
    return {
        "title": "Backup Manga",
        "status": "reading",
        "mode": "auto",
        "fallback_delay_days": 3,
        "sources": [
            {"source": "mangadex.org",
             "url": "https://mangadex.org/title/abc/backup-manga"},
            {"source": "mangafire.to",
             "url": "https://mangafire.to/manga/abc.def"},
        ],
    }


# ─────────────────────────────────────────────────────────────────────────
# Mock scrapers — never hit the network
# ─────────────────────────────────────────────────────────────────────────


class MockScraper:
    """Minimal scraper that returns a deterministic chapter list.
    Use as a drop-in for any real scraper in `downloader` tests.
    """

    name = "mock"
    base_url = "https://mock.test"

    def __init__(self, chapters: int = 5, raise_on_fetch: bool = False):
        from memanga.scrapers.base import Chapter
        self._chapters = [
            Chapter(number=str(i), title=f"Mock Chapter {i}",
                    url=f"https://mock.test/c/{i}")
            for i in range(1, chapters + 1)
        ]
        self._raise_on_fetch = raise_on_fetch
        self._page_count = 3

    def search(self, query: str):
        from memanga.scrapers.base import Manga
        return [Manga(title=f"{query} result", url="https://mock.test/r")]

    def get_chapters(self, url: str):
        if self._raise_on_fetch:
            raise RuntimeError("simulated scraper failure")
        return self._chapters

    def get_pages(self, chapter_url: str):
        return [f"https://mock.test/page/{i}.jpg" for i in range(self._page_count)]

    def download_image(self, url: str, path):
        from pathlib import Path
        from PIL import Image
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (200, 300), "white").save(path)
        return True

    def get_cover_url(self, manga_url: str):
        return "https://mock.test/cover.jpg"


@pytest.fixture
def mock_scraper():
    return MockScraper()


@pytest.fixture
def patch_get_scraper(monkeypatch, mock_scraper):
    """Make `memanga.scrapers.get_scraper(...)` always return the mock."""
    import memanga.scrapers as scrapers_pkg
    import memanga.downloader as dl
    monkeypatch.setattr(scrapers_pkg, "get_scraper", lambda d: mock_scraper)
    monkeypatch.setattr(dl.updates, "get_scraper", lambda d: mock_scraper)
    monkeypatch.setattr(dl.chapter, "get_scraper", lambda d: mock_scraper)
    return mock_scraper


# ─────────────────────────────────────────────────────────────────────────
# MainWindow construction — slow, gated behind a fixture
# ─────────────────────────────────────────────────────────────────────────

# How long a closed window's reader workers get to end before the window is
# left undeleted (the close itself already waits for a removal).
_WINDOW_IDLE_S = 10.0


def _top_level_addresses(app) -> set:
    """Addresses of the top-level widgets now: no widget object is kept."""
    import shiboken6
    return {shiboken6.getCppPointer(w)[0] for w in app.topLevelWidgets()}


def _delete_now(widgets):
    """Delete widgets through Qt, now. A deferred delete posted outside a
    running event loop is otherwise delivered inside a later test."""
    from PySide6.QtCore import QCoreApplication, QEvent
    for widget in widgets:
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _retire_window(app, window, known: set) -> bool:
    """Close *window* and delete it with everything it owns, then any
    top-level widget that was not there before (*known* addresses). False,
    with a warning, when that is not safe: the window is then left closed
    and alive, as before.

    close() only hides a window. Closed test windows were found never to
    be freed: each stayed for the rest of the worker's run and every later
    test restyled all of them. What keeps them is not established;
    deleting the C++ side through Qt does not depend on it."""
    import shiboken6
    try:
        window.worker.shutdown()
    except Exception:
        pass
    window.config.flush_pending()
    if not window.close():
        warnings.warn("test window refused to close; left alive")
        return False
    reader = window._pages.get("reader")
    if reader is not None and not reader._files_in_use.wait_idle(_WINDOW_IDLE_S):
        warnings.warn("reader workers still running after close; "
                      "test window left alive")
        return False
    _delete_now([window])
    _delete_now([w for w in app.topLevelWidgets()
                 if shiboken6.getCppPointer(w)[0] not in known])
    return True


@pytest.fixture
def retire_window(qapp):
    """Closes and deletes a main window: ``retire_window(window)``. The
    teardown of ``app_window``, for tests that build a window themselves.
    Top-level widgets that existed before this fixture are kept."""
    known = _top_level_addresses(qapp)
    return lambda window: _retire_window(qapp, window, known)


@pytest.fixture
def app_window(qapp, theme, isolated_home, monkeypatch, retire_window):
    """Fully-constructed MeMangaApp window. Use sparingly — each
    construction registers every page and starts a few QTimers.

    The reader indexes a chapter on a worker and finishes opening in the
    same call when the index is done within OPEN_GRACE_MS. Here that
    grace is long, so a test sees the chapter open when show_page()
    returns, through the same quick path as in use. Tests of a slow open
    set it to 0 themselves. Restored after the test.

    The same holds for a chapter entered from another page
    (ENTER_GRACE_MS), and the continuous strip's build reach is wide
    enough that every page gets its widget in that call: no stand-in and
    no fill, as for a chapter that fits its build window. Tests of the
    strip fill set the product reach themselves.

    The reader's chrome is not built ahead (CHROME_PREBUILD_MS None), so
    no test meets a toolbar it did not open a chapter for; tests of the
    prebuild switch it on themselves. A reader choice still waiting to be
    saved (Config.save_later) is written before the window closes, so no
    writer thread outlives the test's folder. After it closes, the window
    is deleted (see ``_retire_window``)."""
    from memanga.gui.app import MeMangaApp
    from memanga.gui.pages.reader import ReaderPage
    monkeypatch.setattr(ReaderPage, "OPEN_GRACE_MS", 30_000)
    monkeypatch.setattr(ReaderPage, "ENTER_GRACE_MS", 30_000)
    monkeypatch.setattr(ReaderPage, "STRIP_BUILD_REACH", 1_000_000)
    monkeypatch.setattr(ReaderPage, "CHROME_PREBUILD_MS", None)
    w = MeMangaApp()
    yield w
    retire_window(w)


# ─────────────────────────────────────────────────────────────────────────
# Misc helpers
# ─────────────────────────────────────────────────────────────────────────


@pytest.fixture
def event_bus():
    from memanga.gui.events import EventBus
    return EventBus()


@pytest.fixture
def make_cbz(tmp_path):
    """Factory: build a CBZ at the given path with N JPEG pages."""
    import io, zipfile
    from PIL import Image

    def _make(pages: int = 3, name: str = "test.cbz") -> Path:
        out = tmp_path / name
        with zipfile.ZipFile(out, "w") as zf:
            for i in range(pages):
                buf = io.BytesIO()
                Image.new("RGB", (400, 600), "white").save(buf, "JPEG")
                zf.writestr(f"page{i:03d}.jpg", buf.getvalue())
        return out
    return _make


@pytest.fixture
def declared_png():
    """Factory: PNG bytes whose header declares *width* x *height* pixels
    with no image data behind it, the shape of a decompression bomb. Only
    the header is real, so building one costs nothing. With
    ``filled=True`` it is a real, white RGB image instead, compressed row
    by row so even a huge one is cheap to build."""
    import struct, zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    def _make(width: int, height: int, filled: bool = False) -> bytes:
        colour_type = 2 if filled else 0
        ihdr = struct.pack(">IIBBBBB", width, height, 8, colour_type, 0, 0, 0)
        if filled:
            comp = zlib.compressobj(9)
            row = b"\x00" + b"\xff" * (width * 3)
            idat = b"".join(comp.compress(row) for _ in range(height))
            idat += comp.flush()
        else:
            idat = zlib.compress(b"")
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                + chunk(b"IDAT", idat) + chunk(b"IEND", b""))
    return _make
