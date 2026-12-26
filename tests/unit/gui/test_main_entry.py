"""Tests for the frozen-entry helpers in memanga/gui/__main__.py.

The module body is gated on ``sys.frozen`` and imports the GUI at the
bottom, so the helper functions are exec'd from the file header instead
of imported.

Core regression (issue #28): ``PLAYWRIGHT_BROWSERS_PATH`` must be pinned
unconditionally. Playwright's driver transport forces the variable to
``"0"`` (browsers inside the application bundle) for frozen builds when
it is unset, and no browsers ship in the bundle — so the old "set it
only if the directory already exists" logic broke every Playwright
source for the entire first session on a fresh machine.
"""

from __future__ import annotations

import ast
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import memanga
from memanga.gui import runtime_log
from memanga.gui.runtime_log import RuntimeLog


def _entry_helpers() -> dict:
    src = (Path(memanga.__file__).parent / "gui" / "__main__.py").read_text()
    header = src.split("if getattr(sys")[0]
    ns: dict = {}
    exec(header, ns)
    return ns



class TestConfigDirFlag:
    """The packaged app honours ``--config-dir`` (like the command line):
    the flag leaves the arguments and selects the folder through
    ``$MEMANGA_CONFIG_DIR``, before anything opens a file there."""

    @pytest.mark.parametrize("argv", [["app", "--config-dir", "x"], ["app", "--config-dir=x"]])
    def test_the_flag_selects_the_folder(self, monkeypatch, tmp_path, argv):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("MEMANGA_CONFIG_DIR", "/preset")  # the flag wins
        ns = _entry_helpers()
        assert ns["_take_config_dir"](argv, os.environ) is None
        assert argv == ["app"]
        assert os.environ["MEMANGA_CONFIG_DIR"] == str(Path.cwd() / "x")
        assert Path(os.environ["MEMANGA_CONFIG_DIR"]).is_absolute()
        assert ns["_config_dir"]() == Path.cwd() / "x"

    def test_the_last_flag_wins_and_home_is_expanded(self):
        env = {"MEMANGA_CONFIG_DIR": "/preset"}
        argv = ["app", "--config-dir", "first", "--config-dir=~/second"]
        assert _entry_helpers()["_take_config_dir"](argv, env) is None
        assert argv == ["app"]
        assert env == {"MEMANGA_CONFIG_DIR": str(Path("~/second").expanduser().absolute())}

    def test_a_folder_starting_with_a_dash_is_named_with_equals_or_a_path(self):
        env = {}
        argv = ["app", "--config-dir=-odd"]
        assert _entry_helpers()["_take_config_dir"](argv, env) is None
        assert argv == ["app"]
        assert env == {"MEMANGA_CONFIG_DIR": str(Path("-odd").absolute())}
        assert env["MEMANGA_CONFIG_DIR"].endswith("-odd")
        env = {}
        argv = ["app", "--config-dir", "./-odd", "-platform", "xcb"]
        assert _entry_helpers()["_take_config_dir"](argv, env) is None
        assert argv == ["app", "-platform", "xcb"]
        assert env == {"MEMANGA_CONFIG_DIR": str(Path("./-odd").absolute())}

    def test_other_arguments_keep_their_order(self):
        env = {}
        argv = ["app", "--verify-qml", "--config-dir", "lib", "-style", "fusion", "file.cbz"]
        assert _entry_helpers()["_take_config_dir"](argv, env) is None
        assert argv == ["app", "--verify-qml", "-style", "fusion", "file.cbz"]
        assert env == {"MEMANGA_CONFIG_DIR": str(Path("lib").absolute())}

    def test_without_the_flag_nothing_changes(self):
        env = {"MEMANGA_CONFIG_DIR": "/preset"}
        argv = ["app", "--verify-playwright"]
        assert _entry_helpers()["_take_config_dir"](argv, env) is None
        assert argv == ["app", "--verify-playwright"]
        assert env == {"MEMANGA_CONFIG_DIR": "/preset"}

    @pytest.mark.parametrize("argv", [
        ["app", "--config-dir"],
        ["app", "--config-dir="],
        ["app", "--config-dir", "--verify-qml"],
        ["app", "--config-dir", ""],
        ["app", "--config-dir=good", "--config-dir"],
        ["app", "--config-dir", "-platform", "xcb"],
        ["app", "--config-dir", "-style", "fusion"],
        ["app", "--config-dir", "-"],
        ["app", "--config-dir", "good", "--config-dir", "-platform", "xcb"],
    ])
    def test_a_flag_without_a_directory_is_an_error(self, argv):
        env = {"HOME": "/h"}
        before = list(argv)
        error = _entry_helpers()["_take_config_dir"](argv, env)
        assert error == "--config-dir needs a directory"
        assert env == {"HOME": "/h"} and argv == before

    def test_the_start_stops_with_code_2_and_says_why(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["app", "--config-dir"])
        monkeypatch.delenv("MEMANGA_CONFIG_DIR", raising=False)
        with pytest.raises(SystemExit) as stopped:
            _entry_helpers()["_apply_config_dir_flag"]()
        assert stopped.value.code == 2
        assert capsys.readouterr().err == "error: --config-dir needs a directory\n"
        assert "MEMANGA_CONFIG_DIR" not in os.environ

    def test_without_a_stderr_it_still_stops(self, monkeypatch):
        # The windowed build, before its streams are repaired.
        monkeypatch.setattr(sys, "argv", ["app", "--config-dir="])
        monkeypatch.setattr(sys, "stderr", None)
        with pytest.raises(SystemExit) as stopped:
            _entry_helpers()["_apply_config_dir_flag"]()
        assert stopped.value.code == 2

    def test_it_is_the_first_step_of_both_starts(self):
        src = (Path(memanga.__file__).parent / "gui" / "__main__.py").read_text()
        start = src.split("if getattr(sys, 'frozen', False):", 1)[1]
        frozen, source = start.split("\nelse:\n", 1)
        steps = [line.strip() for line in frozen.splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        assert steps[0] == "_apply_config_dir_flag()"
        assert steps[1] == "_windowed = _ensure_valid_std_streams()"
        steps = [line.strip() for line in source.splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        assert steps[:2] == ["_apply_config_dir_flag()", "_configure_logging()"]
        assert src.count("\n    _apply_config_dir_flag()\n") == 2


class TestRestoreChildLibraryPath:
    """Issue #320: children of the frozen Linux app (the Playwright driver
    and browsers) get the system's library path, not the bundle's."""

    def test_original_value_is_restored(self):
        env = {"LD_LIBRARY_PATH": "/opt/MeManga/_internal:/usr/local/lib",
               "LD_LIBRARY_PATH_ORIG": "/usr/local/lib", "HOME": "/h"}
        _entry_helpers()["_restore_child_library_path"](env, "linux")
        assert env == {"LD_LIBRARY_PATH": "/usr/local/lib", "HOME": "/h"}

    def test_variable_is_dropped_when_there_was_none(self):
        env = {"LD_LIBRARY_PATH": "/opt/MeManga/_internal", "HOME": "/h"}
        _entry_helpers()["_restore_child_library_path"](env, "linux")
        assert env == {"HOME": "/h"}

    def test_an_empty_original_value_leaves_it_unset(self):
        env = {"LD_LIBRARY_PATH": "/opt/MeManga/_internal", "LD_LIBRARY_PATH_ORIG": ""}
        _entry_helpers()["_restore_child_library_path"](env, "linux")
        assert env == {}

    def test_without_the_launcher_variables_nothing_is_added(self):
        env = {"HOME": "/h"}
        _entry_helpers()["_restore_child_library_path"](env, "linux")
        assert env == {"HOME": "/h"}

    @pytest.mark.parametrize("original, expected", [
        ("/usr/local/lib", "/usr/local/lib"),
        (None, None),
        ("", None),
    ])
    def test_a_real_child_process_inherits_the_restored_path(
            self, monkeypatch, original, expected):
        # What the bootloader leaves in the app's environment.
        monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/MeManga/_internal")
        if original is None:
            monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
        else:
            monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", original)
        _entry_helpers()["_restore_child_library_path"](None, "linux")
        child = subprocess.run(
            [sys.executable, "-c",
             "import os, json; print(json.dumps([os.environ.get('LD_LIBRARY_PATH'),"
             " os.environ.get('LD_LIBRARY_PATH_ORIG')]))"],
            capture_output=True, text=True, check=True)
        assert json.loads(child.stdout) == [expected, None]

    @pytest.mark.parametrize("platform", ["win32", "darwin"])
    def test_other_platforms_are_untouched(self, platform):
        env = {"LD_LIBRARY_PATH": "/x", "LD_LIBRARY_PATH_ORIG": "/y"}
        _entry_helpers()["_restore_child_library_path"](env, platform)
        assert env == {"LD_LIBRARY_PATH": "/x", "LD_LIBRARY_PATH_ORIG": "/y"}

    def test_frozen_entry_restores_it_before_playwright_runs(self):
        src = (Path(memanga.__file__).parent / "gui" / "__main__.py").read_text()
        frozen = src.split("if getattr(sys, 'frozen', False):", 1)[1]
        call = frozen.index("_restore_child_library_path()")
        assert call < frozen.index("_configure_playwright_browsers()")
        assert call < frozen.index('if "--verify-playwright" in sys.argv:')
        # In the frozen branch only, never for a source run.
        assert call < frozen.index("\nelse:\n")
        # Before the GUI (and with it every scraper) is imported.
        assert call < frozen.index("from memanga.gui import launch_gui")
        # Right after the logging setup, the first thing that may start a
        # child process; nothing before it imports Playwright.
        before = frozen[:call]
        assert before.rstrip().splitlines()[-2].strip() == "_configure_logging()"
        assert not re.search(r"^\s*(from|import)\s+\S*(playwright|memanga)",
                             before, re.MULTILINE)


def test_playwright_verifier_uses_absolute_required_browsers_import():
    src = (Path(memanga.__file__).parent / "gui" / "__main__.py").read_text()
    verifier = src.split("def _verify_playwright", 1)[1].split(
        "def main", 1,
    )[0]

    assert "from memanga.gui import _REQUIRED_BROWSERS" in verifier
    assert "from . import _REQUIRED_BROWSERS" not in verifier


def test_a_failing_playwright_self_test_exits_with_1_and_the_reason(monkeypatch, capsys):
    driver = pytest.importorskip("playwright._impl._driver")

    def broken():
        raise Exception("driver is gone")

    monkeypatch.setattr(driver, "compute_driver_executable", broken)
    with pytest.raises(SystemExit) as end:
        _entry_helpers()["_verify_playwright"]()
    assert end.value.code == 1
    out = capsys.readouterr().out
    assert "[Verify] FAIL:\nTraceback" in out
    assert "Exception: driver is gone" in out


def _verify_qml_block(src: str) -> str:
    start = src.index('if "--verify-qml" in sys.argv:')
    return src[start:src.index("\n\n", start)]


def test_verify_qml_runs_before_the_gui_import():
    src = (Path(memanga.__file__).parent / "gui" / "__main__.py").read_text()
    block = src.index('if "--verify-qml" in sys.argv:')
    # After the Playwright check, at the top level, before the interface.
    assert src.index('if "--verify-playwright" in sys.argv:') < block
    assert block < src.index("from memanga.gui import launch_gui")
    assert src[block - 1] == "\n"
    assert src.count('"--verify-qml"') == 1


def test_verify_qml_exits_with_the_check_result():
    src = (Path(memanga.__file__).parent / "gui" / "__main__.py").read_text()
    block = _verify_qml_block(src)
    assert "from memanga.gui.quick.launch import verify as _verify_qml" in block
    assert block.rstrip().endswith("sys.exit(_verify_qml())")


class TestConfigurePlaywrightBrowsers:
    def test_env_pinned_even_when_dir_missing(self, monkeypatch, tmp_path):
        ns = _entry_helpers()
        monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
        # Point every platform cache root at an empty location so the
        # computed browsers dir definitely does not exist yet (a fresh
        # machine before the first-launch install).
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "nope"))
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nope"))
        monkeypatch.setattr(
            ns["Path"], "home", classmethod(lambda cls: tmp_path / "home"),
        )

        result = ns["_configure_playwright_browsers"]()

        assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == str(result)
        assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] != "0"
        assert result.name == "ms-playwright"
        # The whole point: pinned before the directory exists, so the
        # transport's frozen setdefault("0") can never engage.
        assert not result.exists()

    def test_explicit_user_value_is_honoured(self, monkeypatch, tmp_path):
        ns = _entry_helpers()
        custom = tmp_path / "my-browsers"
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(custom))

        result = ns["_configure_playwright_browsers"]()

        assert result == custom
        assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == str(custom)

    def test_bundle_sentinel_is_replaced(self, monkeypatch):
        # "0" means "inside the bundle" — never valid for this app, the
        # bundle ships no browsers. It must be replaced with a real dir.
        ns = _entry_helpers()
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "0")

        result = ns["_configure_playwright_browsers"]()

        assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] != "0"
        assert result.name == "ms-playwright"

    def test_browsers_dir_matches_playwright_default_layout(self):
        ns = _entry_helpers()
        d = ns["_playwright_browsers_dir"]()
        assert d.name == "ms-playwright"
        assert d.is_absolute()


def _cacert(root: Path) -> Path:
    pem = root / "certifi" / "cacert.pem"
    pem.parent.mkdir(parents=True)
    pem.write_text("bundle\n")
    return pem


class TestConfigureCaBundle:
    """Issue #300: certificate setup stays local; no request is made."""

    @pytest.fixture(autouse=True)
    def _offline(self, monkeypatch, tmp_path):
        def no_network(*args, **kwargs):
            raise AssertionError("startup made a network connection")
        monkeypatch.setattr(socket, "create_connection", no_network)
        monkeypatch.setattr(socket.socket, "connect", no_network)
        monkeypatch.delenv("SSL_CERT_FILE", raising=False)
        monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
        monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "MeManga"))

    def test_bundled_certifi_wins(self, tmp_path):
        pem = _cacert(tmp_path / "bundle")
        _cacert(tmp_path / "app" / "_internal")

        result = _entry_helpers()["_configure_ca_bundle"](
            str(tmp_path / "bundle"))

        assert result == str(pem)
        assert os.environ["SSL_CERT_FILE"] == str(pem)
        assert os.environ["REQUESTS_CA_BUNDLE"] == str(pem)

    def test_internal_dir_next_to_executable(self, tmp_path):
        pem = _cacert(tmp_path / "app" / "_internal")

        result = _entry_helpers()["_configure_ca_bundle"](
            str(tmp_path / "bundle"))

        assert result == str(pem)
        assert os.environ["SSL_CERT_FILE"] == str(pem)
        assert os.environ["REQUESTS_CA_BUNDLE"] == str(pem)

    def test_falls_back_to_certifi(self, tmp_path):
        import certifi

        result = _entry_helpers()["_configure_ca_bundle"](
            str(tmp_path / "bundle"))

        assert result == certifi.where()
        assert os.environ["SSL_CERT_FILE"] == certifi.where()
        assert os.environ["REQUESTS_CA_BUNDLE"] == certifi.where()

    def test_no_bundle_leaves_environment_alone(self, monkeypatch, tmp_path):
        monkeypatch.setitem(sys.modules, "certifi", None)

        result = _entry_helpers()["_configure_ca_bundle"](
            str(tmp_path / "bundle"))

        assert result is None
        assert "SSL_CERT_FILE" not in os.environ
        assert "REQUESTS_CA_BUNDLE" not in os.environ


def test_entry_module_makes_no_network_request():
    """Issue #300: the frozen startup used to block on an HTTPS request
    to a third-party host before the window could open. The entry module
    must not import an HTTP/socket client or contact any host."""
    src = (Path(memanga.__file__).parent / "gui" / "__main__.py").read_text()
    network = {"urllib.request", "http.client", "socket", "ssl",
               "requests", "httpx", "aiohttp", "curl_cffi", "cloudscraper"}
    imported = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{alias.name}"
                            for alias in node.names)

    assert not imported & network
    assert "urlopen" not in src
    assert "httpbin" not in src


def test_log_dir_is_the_shared_default_config_dir(isolated_home, monkeypatch):
    """Issue #249: runtime.log and crash.log go to the folder the GUI and
    CLI use, after a legacy ~/.config/memanga was moved there."""
    from memanga import config as config_mod
    legacy = isolated_home / ".config" / "memanga"
    native = isolated_home / "platform" / "memanga"
    monkeypatch.setattr(config_mod, "platform_config_dir", lambda: native)
    (legacy / "state.json").write_text("{}", encoding="utf-8")

    assert _entry_helpers()["_config_dir"]() == native
    assert (native / "state.json").exists()


def test_log_dir_follows_env_config_dir(isolated_home, monkeypatch, tmp_path):
    """Issue #249: with $MEMANGA_CONFIG_DIR the logs go to that directory,
    like Config and State, and the legacy folder is not moved."""
    from memanga import config as config_mod
    legacy = isolated_home / ".config" / "memanga"
    native = isolated_home / "platform" / "memanga"
    monkeypatch.setattr(config_mod, "platform_config_dir", lambda: native)
    (legacy / "state.json").write_text("{}", encoding="utf-8")
    root = tmp_path / "from-env"
    monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(root))

    assert _entry_helpers()["_config_dir"]() == root
    assert (legacy / "state.json").exists()
    assert not native.exists()


def _end_session(session):
    """End one launch: close its runtime.log and release the config
    directory lock it took."""
    session.file.close()
    if session.lock is not None:
        session.lock.release()
    session.lock = None


def test_runtime_log_rotates_instead_of_truncating(tmp_path):
    """Issue #226: each launch keeps the earlier sessions' runtime.log
    (newest in .1) rather than wiping the only diagnostic trail."""
    for name in ("first", "second", "third", "fourth", "fifth"):
        session = RuntimeLog()
        log = session.open(tmp_path)
        assert session.lock.acquired
        log.write(f"{name}\n")
        _end_session(session)

    assert (tmp_path / "runtime.log").read_text() == "fifth\n"
    assert (tmp_path / "runtime.log.1").read_text() == "fourth\n"
    assert (tmp_path / "runtime.log.2").read_text() == "third\n"
    assert (tmp_path / "runtime.log.3").read_text() == "second\n"
    assert not (tmp_path / "runtime.log.4").exists()


def test_second_launch_does_not_touch_running_instance_log(tmp_path,
                                                           lock_holder):
    """Issue #226: a launch while another instance holds the config
    directory (it then stops at the "already running" dialog) appends
    instead of rotating or truncating the running instance's log."""
    (tmp_path / "runtime.log").write_text("running instance\n")
    lock_holder.hold(tmp_path)
    session = RuntimeLog()

    log = session.open(tmp_path)
    log.write("second launch\n")
    _end_session(session)

    assert (tmp_path / "runtime.log").read_text() == (
        "running instance\nsecond launch\n")
    assert not (tmp_path / "runtime.log.1").exists()


def test_running_session_keeps_lines_of_a_second_launch(tmp_path):
    """A refused second launch appends to the running session's log; what
    the session writes afterwards must follow those lines, not replace
    them."""
    session = RuntimeLog()
    log = session.open(tmp_path)
    log.write("session, line 1\n")
    # What a second launch does without the lock: open for appending.
    with open(tmp_path / "runtime.log", "a", encoding="utf-8") as second:
        second.write("second launch\n")
    log.write("session, line 2\n")
    _end_session(session)

    assert (tmp_path / "runtime.log").read_text() == (
        "session, line 1\nsecond launch\nsession, line 2\n")


def test_runtime_log_appends_when_rotation_fails(tmp_path, monkeypatch):
    """A log that could not be moved aside (open elsewhere on Windows) is
    appended to, never truncated."""
    from memanga import output

    (tmp_path / "runtime.log").write_text("earlier\n")
    monkeypatch.setattr(output, "rotate_log_file", lambda *a, **k: False)
    session = RuntimeLog()

    log = session.open(tmp_path)
    log.write("this session\n")
    _end_session(session)

    assert (tmp_path / "runtime.log").read_text() == "earlier\nthis session\n"


def test_runtime_log_appends_when_lock_cannot_be_taken(tmp_path, monkeypatch):
    """Issue #226: without the lock (a file system without lock support)
    nothing proves no other instance is writing runtime.log, so it is
    appended to, never rotated or truncated."""
    import errno

    from memanga import output, process_lock

    (tmp_path / "runtime.log").write_text("running instance\n")

    def no_lock(self):
        raise process_lock.ConfigDirLockError(
            self.config_dir, OSError(errno.ENOLCK, "No locks available"))
    monkeypatch.setattr(process_lock.ConfigDirLock, "acquire", no_lock)
    rotated = []
    monkeypatch.setattr(output, "rotate_log_file",
                        lambda *a, **k: rotated.append(a) or True)
    session = RuntimeLog()

    log = session.open(tmp_path)
    log.write("this launch\n")
    _end_session(session)

    assert rotated == []
    assert session.lock is None
    assert (tmp_path / "runtime.log").read_text() == (
        "running instance\nthis launch\n")
    assert not (tmp_path / "runtime.log.1").exists()


def test_runtime_log_stays_when_window_uses_its_folder(tmp_path, monkeypatch):
    """launch_gui() locking the folder the entry chose changes nothing."""
    import sys

    session = RuntimeLog()
    log = session.open(tmp_path)
    monkeypatch.setattr(sys, "stderr", log)

    session.move(tmp_path)

    assert sys.stderr is log
    assert session.lock.acquired
    assert session.lock.config_dir == tmp_path
    _end_session(session)


def _fail_open_in(monkeypatch, folder):
    """Make opening a runtime.log in ``folder`` fail; returns the failing
    folders, to be emptied when it may work again."""
    import builtins

    def _open(path, *args, **kwargs):
        if Path(path).parent in failing:
            raise PermissionError(13, "Permission denied", str(path))
        return builtins.open(path, *args, **kwargs)
    failing = [folder]
    monkeypatch.setattr(runtime_log, "open", _open, raising=False)
    return failing


def _runtime_log_session(session, folder, monkeypatch):
    """Start a session whose stdout and stderr write to runtime.log in
    ``folder``; returns the log and the os.dup2 targets used later."""
    import sys

    log = session.open(folder)
    monkeypatch.setattr(sys, "stdout", log)
    monkeypatch.setattr(sys, "stderr", log)
    dup2 = []
    monkeypatch.setattr(os, "dup2", lambda fd, target: dup2.append(target))
    return log, dup2


def test_failed_runtime_log_move_keeps_old_log_locked(tmp_path, monkeypatch,
                                                      lock_holder):
    """Issue #226: when runtime.log cannot be opened in the window's
    folder, the old log stays in use, so its folder stays locked; another
    launch there must not rotate a file this session still writes."""
    import sys

    old, new = tmp_path / "old", tmp_path / "new"
    session = RuntimeLog()
    log, dup2 = _runtime_log_session(session, old, monkeypatch)
    old_lock = session.lock
    _fail_open_in(monkeypatch, new)

    session.move(new)

    assert sys.stdout is log and sys.stderr is log
    assert dup2 == []
    assert session.file is log
    assert session.lock is old_lock and old_lock.acquired
    assert not lock_holder.can_lock(old)
    assert lock_holder.can_lock(new)
    log.write("still here\n")

    _end_session(session)
    assert lock_holder.can_lock(old)
    assert (old / "runtime.log").read_text().endswith("still here\n")
    assert not (old / "runtime.log.1").exists()


def test_runtime_log_move_after_failed_one_hands_over_lock(tmp_path,
                                                           monkeypatch,
                                                           lock_holder):
    """The lock kept after a failed move is let go once a later move
    switches the streams to the new folder's runtime.log."""
    import sys

    old, new = tmp_path / "old", tmp_path / "new"
    session = RuntimeLog()
    log, dup2 = _runtime_log_session(session, old, monkeypatch)
    failing = _fail_open_in(monkeypatch, new)
    session.move(new)
    failing.clear()

    session.move(new)

    new_log = sys.stderr
    try:
        assert new_log is not log and sys.stdout is new_log
        assert dup2 == [1, 2]
        assert lock_holder.can_lock(old)
        assert not lock_holder.can_lock(new)
        assert session.lock.config_dir == new
        new_log.write("window\n")
    finally:
        log.close()
    _end_session(session)
    assert lock_holder.can_lock(new)
    assert (new / "runtime.log").read_text().endswith("window\n")


# A windowed start: standard descriptors closed and sys streams None.
# Repairs the streams like the frozen entry, writes to runtime.log, then
# stays alive until the test is done with it.
_WINDOWED_SESSION = """
import os, sys, time, traceback
from pathlib import Path
entry, cfg = Path(sys.argv[1]), Path(sys.argv[2])
os.close(0); os.close(1); os.close(2)
sys.stdin = sys.stdout = sys.stderr = None
try:
    ns = {}
    exec(entry.read_text().split("if getattr(sys")[0], ns)
    ns["_ensure_valid_std_streams"]()
    print("first session", flush=True)
    (cfg / "ready").write_text("ok")
except BaseException:
    (cfg / "error").write_text(traceback.format_exc())
    raise
deadline = time.monotonic() + 60
while not (cfg / "done").exists() and time.monotonic() < deadline:
    time.sleep(0.05)
"""


def test_std_stream_repair_keeps_config_dir_lock(tmp_path, lock_holder):
    """Issue #226: with descriptors 0-2 closed, the lock taken for
    runtime.log used to land on descriptor 0 and the stdin repair closed
    it. The folder must stay locked, so a second launch appends to the
    running session's log instead of rotating it."""
    import subprocess
    import sys
    import time

    entry = Path(memanga.__file__).parent / "gui" / "__main__.py"
    env = dict(os.environ, MEMANGA_CONFIG_DIR=str(tmp_path))
    proc = subprocess.Popen(
        [sys.executable, "-c", _WINDOWED_SESSION, str(entry), str(tmp_path)],
        cwd=str(Path(memanga.__file__).parent.parent), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60
        while not (tmp_path / "ready").exists():
            assert not (tmp_path / "error").exists(), (
                (tmp_path / "error").read_text())
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)

        assert not lock_holder.can_lock(tmp_path)
        session = RuntimeLog()
        log = session.open(tmp_path)
        assert session.lock is None
        log.write("second launch\n")
        log.close()
    finally:
        (tmp_path / "done").write_text("ok")
        proc.wait(timeout=60)

    assert proc.returncode == 0
    assert not (tmp_path / "runtime.log.1").exists()
    text = (tmp_path / "runtime.log").read_text()
    assert "first session\n" in text and text.endswith("second launch\n")


class TestCrashLog:
    """Uncaught errors reach crash.log and stderr masked like the logs:
    registered secrets, passwords in URLs and the home folder never
    appear, and writing the entry never raises."""

    SECRET = "crash-secret-7Q2x"
    SEPARATOR = "\n" + "=" * 70 + "\n"

    @pytest.fixture
    def secrets(self, monkeypatch):
        import memanga.output
        monkeypatch.setattr(memanga.output, "_secrets", set())
        memanga.output.register_secret(self.SECRET)

    @staticmethod
    def _caught(error_factory):
        try:
            error_factory()
        except BaseException:
            return sys.exc_info()
        raise AssertionError("nothing was raised")

    def _record(self, log, info, thread_name=""):
        _entry_helpers()["_record_crash"](log, *info, thread_name)

    def _entries(self, log):
        text = log.read_text(encoding="utf-8")
        first, *entries = text.split(self.SEPARATOR)
        assert first == ""
        return entries

    def test_a_registered_secret_is_masked_in_the_whole_chain(
            self, tmp_path, capsys, secrets):
        secret = self.SECRET

        def chained():
            try:
                try:
                    raise KeyError(f"cause {secret}")
                except KeyError as cause:
                    raise ValueError(f"middle {secret}") from cause
            except ValueError:
                raise RuntimeError(f"outer {secret}")

        log = tmp_path / "crash.log"
        self._record(log, self._caught(chained))
        text = log.read_text(encoding="utf-8")
        err = capsys.readouterr().err
        for shown in (text, err):
            assert secret not in shown
            assert shown.count("***") >= 3
            assert "KeyError" in shown and "ValueError" in shown
            assert "RuntimeError" in shown

    @pytest.mark.skipif(sys.version_info < (3, 11), reason="add_note is Python 3.11+")
    def test_a_secret_in_a_note_is_masked(self, tmp_path, capsys, secrets):
        secret = self.SECRET

        def noted():
            error = RuntimeError("plain")
            error.add_note(f"note {secret}")
            raise error

        log = tmp_path / "crash.log"
        self._record(log, self._caught(noted))
        text = log.read_text(encoding="utf-8")
        err = capsys.readouterr().err
        for shown in (text, err):
            assert secret not in shown
            assert "note ***" in shown

    def test_url_password_token_and_home_are_masked(self, tmp_path, capsys, secrets):
        home_file = str(Path.home() / "secret.txt")
        message = (f"boom https://user:hunter2@example.test/x?token=abc123 "
                   f"{home_file}")

        def fail():
            raise RuntimeError(message)

        log = tmp_path / "crash.log"
        self._record(log, self._caught(fail))
        text = log.read_text(encoding="utf-8")
        err = capsys.readouterr().err
        for shown in (text, err):
            assert "://***@" in shown and "token=***" in shown
            assert "~" + os.sep + "secret.txt" in shown
            assert "hunter2" not in shown and "abc123" not in shown
            assert home_file not in shown

    @pytest.mark.parametrize("failure", [RuntimeError, KeyError, type("Odd", (Exception,), {})])
    def test_a_failing_mask_writes_only_the_error_type(
            self, tmp_path, capsys, monkeypatch, secrets, failure):
        import memanga.output

        def broken(*args, **kwargs):
            raise failure("mask failed")

        monkeypatch.setattr(memanga.output, "redact_diagnostic", broken)
        secret = self.SECRET

        def fail():
            raise ValueError(f"boom {secret}")

        log = tmp_path / "crash.log"
        self._record(log, self._caught(fail))
        [entry] = self._entries(log)
        stamp, line = entry.rstrip("\n").split("\n")
        from datetime import datetime
        datetime.fromisoformat(stamp)
        assert line == "ValueError: the error text could not be made safe to write."
        err = capsys.readouterr().err
        assert secret not in err and secret not in entry
        assert err == line + "\n"

    def test_an_error_that_breaks_its_own_traceback_writes_only_its_type(
            self, tmp_path, capsys, secrets):
        def fail():
            error = NameError(f"boom {self.SECRET}")
            error.name = []
            raise error

        log = tmp_path / "crash.log"
        self._record(log, self._caught(fail))
        [entry] = self._entries(log)
        line = "NameError: the error text could not be made safe to write.\n"
        assert entry.split("\n", 1)[1] == line
        assert capsys.readouterr().err == line

    def test_an_object_that_fails_while_its_error_is_written_leaks_nothing(
            self, tmp_path, capsys, secrets):
        class Account:
            @property
            def token(self):
                raise KeyError("no token")

            def sign_in(self):
                try:
                    raise ValueError(TestCrashLog.SECRET)
                except ValueError:
                    raise NameError("name 'token' is not defined", name="token")

        log = tmp_path / "crash.log"
        self._record(log, self._caught(Account().sign_in))
        for shown in (log.read_text(encoding="utf-8"), capsys.readouterr().err):
            assert "NameError: " in shown
            assert self.SECRET not in shown

    def test_an_unwritable_log_still_prints(self, tmp_path, capsys):
        def fail():
            raise RuntimeError("shown anyway")

        self._record(tmp_path, self._caught(fail))
        assert "RuntimeError: shown anyway" in capsys.readouterr().err

    def test_a_closed_stderr_does_not_raise(self, tmp_path, monkeypatch):
        closed = open(tmp_path / "stderr", "w")
        closed.close()
        monkeypatch.setattr(sys, "stderr", closed)

        def fail():
            raise RuntimeError("only in the log")

        log = tmp_path / "crash.log"
        self._record(log, self._caught(fail))
        assert "only in the log" in log.read_text(encoding="utf-8")

    def test_each_crash_is_one_entry(self, tmp_path, capsys):
        from datetime import datetime

        def fail():
            raise RuntimeError("first")

        def fail_again():
            raise KeyError("second")

        log = tmp_path / "crash.log"
        self._record(log, self._caught(fail))
        self._record(log, self._caught(fail_again))
        entries = self._entries(log)
        assert len(entries) == 2
        for entry, last in zip(entries, ("RuntimeError: first", "KeyError: 'second'")):
            stamp, body = entry.split("\n", 1)
            datetime.fromisoformat(stamp)
            assert body.startswith("Traceback (most recent call last):")
            assert body.rstrip("\n").endswith(last)

    def test_an_unwritable_log_and_no_stderr_do_not_raise(self, tmp_path, monkeypatch):
        log = tmp_path / "crash.log"
        log.mkdir()
        monkeypatch.setattr(sys, "stderr", None)

        def fail():
            raise RuntimeError("no place to write")

        self._record(log, self._caught(fail))
        assert log.is_dir()

    def test_a_lone_surrogate_is_written(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sys, "stderr", None)

        def fail():
            raise RuntimeError("bad \udcff byte")

        log = tmp_path / "crash.log"
        self._record(log, self._caught(fail))
        assert "bad \\udcff byte" in log.read_text(encoding="utf-8")

    def test_thread_errors_are_logged_with_the_thread_name(
            self, tmp_path, monkeypatch, capsys, secrets):
        import threading

        monkeypatch.setattr(sys, "excepthook", sys.excepthook)
        monkeypatch.setattr(threading, "excepthook", threading.excepthook)
        monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(tmp_path))
        _entry_helpers()["_install_crash_logger"]()
        secret = self.SECRET

        def leave():
            raise SystemExit(3)

        def fail():
            raise RuntimeError(f"thread {secret}")

        for name, target in (("quiet", leave), ("probe", fail)):
            thread = threading.Thread(target=target, name=name)
            thread.start()
            thread.join()

        log = tmp_path / "crash.log"
        [entry] = self._entries(log)
        stamp, thread_line, body = entry.split("\n", 2)
        assert thread_line == "Thread: probe"
        assert body.startswith("Traceback (most recent call last):")
        assert "RuntimeError: thread ***" in body
        assert secret not in entry
        assert secret not in capsys.readouterr().err
