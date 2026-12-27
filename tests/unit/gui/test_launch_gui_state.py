"""launch_gui() with a broken config or a damaged state file (issue #243).

Qt entry points are replaced with fakes so the test never opens a window
or enters the event loop. The fakes forward every other class attribute to
the real Qt class: pytest-qt calls QApplication.instance() around every
test, and runs while these patches are in place. The Qt Quick start is
faked; ``windows`` records the config and state it got. The limit on the
process's exit is faked too (``exit_limit`` records its code): the real one
would end a slow test run with the window's exit code.
"""

from __future__ import annotations

import types

import pytest


@pytest.fixture
def cfg_dir(isolated_home):
    d = isolated_home / ".config" / "memanga"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _forwarding(real):
    """Metaclass that sends unknown class attributes to ``real``."""
    class Forward(type):
        def __getattr__(cls, name):
            return getattr(real, name)
    return Forward


@pytest.fixture
def fake_qt(qapp, monkeypatch):
    import PySide6.QtWidgets
    import memanga.gui as gui
    import memanga.gui.exit_limit as exit_limit
    import memanga.gui.quick.launch as quick_launch

    calls = {"critical": [], "warning": [], "windows": [], "explicit": [],
             "startup": [], "runtime_log": [], "exit_limit": []}
    real_app = PySide6.QtWidgets.QApplication

    class FakeApplication(metaclass=_forwarding(real_app)):
        # launch_gui() builds its own QApplication; the session already
        # has one (``qapp``), so the constructor must not create another.
        def __init__(self, argv):
            calls["startup"].append("application")

        @staticmethod
        def setDesktopFileName(name):
            calls["startup"].append(("desktop file name", name))

        def setStyle(self, style):
            pass

        def setWindowIcon(self, icon):
            pass

    class FakeMessageBox(metaclass=_forwarding(PySide6.QtWidgets.QMessageBox)):
        @staticmethod
        def critical(parent, title, text):
            calls["critical"].append(text)

        @staticmethod
        def warning(parent, title, text):
            calls["warning"].append(text)

    def run_quick(qapp, config, state, explicit_config_dir=None):
        # The Qt Quick interface shows the start notices itself (its first
        # run sequence, tested on its own).
        calls["windows"].append((config, state))
        calls["explicit"].append(explicit_config_dir)
        return 0

    # One log per process, and it takes over the standard streams: its own
    # tests (test_runtime_log.py) start it.
    monkeypatch.setattr(gui, "_ensure_runtime_log", calls["runtime_log"].append)
    monkeypatch.setattr(PySide6.QtWidgets, "QApplication", FakeApplication)
    monkeypatch.setattr(PySide6.QtWidgets, "QMessageBox", FakeMessageBox)
    monkeypatch.setattr(quick_launch, "run", run_quick)
    monkeypatch.setattr(exit_limit, "limit_exit", calls["exit_limit"].append)
    monkeypatch.setattr(gui, "_set_windows_app_user_model_id", lambda: None)
    monkeypatch.setattr(gui, "_load_app_icon", lambda: None)
    return calls


def _launch():
    from memanga.gui import launch_gui
    with pytest.raises(SystemExit) as exc:
        launch_gui()
    return exc.value.code


def test_broken_config_shows_error_instead_of_crashing(cfg_dir, fake_qt):
    (cfg_dir / "config.yaml").write_text("manga: [unclosed\n", encoding="utf-8")
    assert _launch() == 1
    assert "config file" in fake_qt["critical"][0]
    assert fake_qt["windows"] == [] == fake_qt["exit_limit"]
    assert (cfg_dir / "config.yaml").read_text(encoding="utf-8") == "manga: [unclosed\n"


def test_unloadable_state_shows_error_and_keeps_file(cfg_dir, fake_qt):
    (cfg_dir / "state.json").mkdir()
    assert _launch() == 1
    assert "state file" in fake_qt["critical"][0]
    assert fake_qt["windows"] == []
    assert (cfg_dir / "state.json").is_dir()


def test_healthy_files_show_no_dialog(cfg_dir, fake_qt):
    assert _launch() == 0
    assert fake_qt["critical"] == [] and fake_qt["warning"] == []
    assert len(fake_qt["windows"]) == 1
    assert fake_qt["exit_limit"] == [0]


def test_desktop_file_name_is_set_before_the_application(cfg_dir, fake_qt):
    """Issue #320: Wayland desktops match the window to the Linux desktop
    entry (packaging/linux/io.github.meellm.MeManga.desktop) by this name,
    for its icon and taskbar entry. It is set before the application and
    its window exist."""
    from memanga.gui import DESKTOP_FILE_ID
    assert DESKTOP_FILE_ID == "io.github.meellm.MeManga"
    assert _launch() == 0
    assert fake_qt["startup"] == [("desktop file name", DESKTOP_FILE_ID), "application"]


def test_desktop_file_name_reaches_qt(qapp):
    """The real call: a class-level setter, readable back from Qt."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    from memanga.gui import DESKTOP_FILE_ID
    before = QGuiApplication.desktopFileName()
    try:
        QApplication.setDesktopFileName(DESKTOP_FILE_ID)
        assert QGuiApplication.desktopFileName() == DESKTOP_FILE_ID
    finally:
        QApplication.setDesktopFileName(before)


def test_passed_objects_reach_the_window(cfg_dir, fake_qt):
    """The CLI hands over its loaded config/state (`memanga --gui`); the
    window must get those, not reload a repaired state file. The Qt
    Quick window shows the recovery notice itself (its first run)."""
    from memanga.config import Config
    from memanga.gui import launch_gui
    from memanga.state import State
    (cfg_dir / "state.json").write_text("{bad", encoding="utf-8")
    config = Config(cfg_dir, tolerate_errors=True)
    state = State(cfg_dir)
    assert state.recovery_notice
    with pytest.raises(SystemExit) as exc:
        launch_gui(config=config, state=state)
    assert exc.value.code == 0
    assert fake_qt["windows"] == [(config, state)]
    assert fake_qt["critical"] == [] and fake_qt["warning"] == []


def test_startup_problem_none_for_healthy_objects():
    from memanga.gui import _startup_problem
    ok = types.SimpleNamespace(load_error=None, config_path="c")
    assert _startup_problem(ok, types.SimpleNamespace(load_error=None)) is None


def test_locked_config_dir_shows_error_and_loads_nothing(cfg_dir, fake_qt,
                                                          lock_holder):
    """Issue #244: another process (a check, another window) holds the
    config directory; the GUI must not load and later overwrite it."""
    (cfg_dir / "state.json").write_text("{bad", encoding="utf-8")
    lock_holder.hold(cfg_dir)
    assert _launch() == 1
    assert "already running" in fake_qt["critical"][0]
    assert str(cfg_dir) in fake_qt["critical"][0]
    assert fake_qt["windows"] == []
    # Not even loaded: a damaged file would have been copied aside.
    assert (cfg_dir / "state.json").read_text(encoding="utf-8") == "{bad"


def test_window_holds_the_config_dir_lock(cfg_dir, fake_qt, lock_holder):
    assert _launch() == 0
    assert len(fake_qt["windows"]) == 1
    assert not lock_holder.can_lock(cfg_dir)


def test_direct_launch_uses_the_cli_default_folder(isolated_home, fake_qt,
                                                   monkeypatch):
    """Issue #249: started on its own, the GUI picks (and moves to) the
    same platform folder the CLI uses by default."""
    from memanga import config as config_mod
    legacy = isolated_home / ".config" / "memanga"
    native = isolated_home / "platform" / "memanga"
    monkeypatch.setattr(config_mod, "platform_config_dir", lambda: native)
    (legacy / "config.yaml").write_text(
        "manga:\n- title: Blue Lock\n  url: https://example.org/b\n",
        encoding="utf-8")
    assert _launch() == 0
    config, state = fake_qt["windows"][0]
    assert config.config_dir == state.config_dir == native
    assert config.get("manga")[0]["title"] == "Blue Lock"
    assert config_mod.default_config_dir() == native
    assert (legacy / config_mod.MOVED_NOTE).exists()


def test_direct_launch_uses_env_config_dir(isolated_home, fake_qt,
                                           monkeypatch, tmp_path, lock_holder):
    """Issue #249: started on its own, the GUI selects like the CLI:
    $MEMANGA_CONFIG_DIR before the platform folder, and an explicit
    directory never moves the legacy folder."""
    from memanga import config as config_mod
    legacy = isolated_home / ".config" / "memanga"
    native = isolated_home / "platform" / "memanga"
    monkeypatch.setattr(config_mod, "platform_config_dir", lambda: native)
    (legacy / "state.json").write_text("{}", encoding="utf-8")
    root = tmp_path / "from-env"
    monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(root))
    assert _launch() == 0
    config, state = fake_qt["windows"][0]
    assert config.config_dir == state.config_dir == root
    assert fake_qt["explicit"] == [root]
    assert not lock_holder.can_lock(root)
    assert (legacy / "state.json").exists()
    assert not native.exists()


def test_explicit_argument_wins_over_env(isolated_home, fake_qt, monkeypatch,
                                         tmp_path):
    from memanga.gui import launch_gui
    monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(tmp_path / "from-env"))
    root = tmp_path / "chosen"
    with pytest.raises(SystemExit) as exc:
        launch_gui(explicit_config_dir=root)
    assert exc.value.code == 0
    config, state = fake_qt["windows"][0]
    assert config.config_dir == state.config_dir == root
    assert fake_qt["explicit"] == [root]
    assert not (tmp_path / "from-env").exists()


def test_cli_explicit_dir_reaches_the_window(cfg_dir, fake_qt, tmp_path):
    """`memanga --config-dir DIR --gui`: the loaded objects and the
    explicit choice both reach the window."""
    from memanga.config import Config
    from memanga.gui import launch_gui
    from memanga.state import State
    root = tmp_path / "portable"
    config = Config(root, tolerate_errors=True)
    state = State(root)
    with pytest.raises(SystemExit) as exc:
        launch_gui(config=config, state=state, explicit_config_dir=root)
    assert exc.value.code == 0
    assert fake_qt["windows"] == [(config, state)]
    assert fake_qt["explicit"] == [root]


class TestMoveRaceWithDirectGui:
    """Issue #249, direct GUI launch: the window picks the legacy folder
    while another process holds its migration lock, which then renames it
    before the GUI takes its lock. The GUI must never load or save in the
    recreated, orphaned legacy folder. Counterpart of
    tests/unit/test_config_dir.py::TestMoveRaceWithCommand."""

    @pytest.fixture
    def dirs(self, isolated_home, monkeypatch):
        from memanga import config as config_mod
        legacy = isolated_home / ".config" / "memanga"
        native = isolated_home / "platform" / "memanga"
        monkeypatch.setattr(config_mod, "platform_config_dir", lambda: native)
        (legacy / "config.yaml").write_text(
            "manga:\n- title: Blue Lock\n  url: https://example.org/b\n",
            encoding="utf-8")
        (legacy / "state.json").write_text("{}", encoding="utf-8")
        return legacy, native

    @staticmethod
    def _stale_selection(monkeypatch, legacy, native, after_move=None):
        """First default_config_dir() call returns legacy, then "the other
        process" finishes its move; later calls resolve normally."""
        import os
        from memanga import config as config_mod
        real = config_mod.default_config_dir
        calls = []

        def selected_then_moved():
            calls.append(1)
            if len(calls) == 1:
                # The mover creates the parent first (migrate_legacy_config_dir).
                native.parent.mkdir(parents=True, exist_ok=True)
                os.rename(legacy, native)
                legacy.mkdir()
                (legacy / config_mod.MOVED_NOTE).write_text("moved", encoding="utf-8")
                if after_move is not None:
                    after_move()
                return legacy
            return real()

        monkeypatch.setattr(config_mod, "default_config_dir", selected_then_moved)
        return calls

    def test_window_loads_and_locks_platform_folder(self, dirs, fake_qt,
                                                    monkeypatch, lock_holder):
        legacy, native = dirs
        calls = self._stale_selection(monkeypatch, legacy, native)

        assert _launch() == 0

        assert len(calls) == 2
        config, state = fake_qt["windows"][0]
        assert config.config_dir == state.config_dir == native
        assert config.get("manga")[0]["title"] == "Blue Lock"
        assert fake_qt["explicit"] == [None]
        assert not lock_holder.can_lock(native)
        # The legacy lock was let go and nothing was saved there.
        assert lock_holder.can_lock(legacy)
        config.set("delivery.output_format", "epub")
        config.save()
        assert "epub" in (native / "config.yaml").read_text(encoding="utf-8")
        assert not (legacy / "config.yaml").exists()
        assert not (legacy / "state.json").exists()

    def test_runtime_log_and_lock_follow_the_window(self, dirs, fake_qt,
                                                    monkeypatch, lock_holder):
        """Issue #226: the windowed entry locked the recreated legacy
        folder for runtime.log after the move. When the window switches
        to the platform folder, the log follows it there and the legacy
        lock is let go instead of being held for the whole session."""
        import os
        import sys

        from memanga import config as config_mod
        from memanga import gui
        from memanga.gui.runtime_log import RuntimeLog

        legacy, native = dirs
        # The other process finished its move before the entry started.
        native.parent.mkdir(parents=True, exist_ok=True)
        os.rename(legacy, native)
        legacy.mkdir()
        (legacy / config_mod.MOVED_NOTE).write_text("moved", encoding="utf-8")
        (native / "runtime.log").write_text("earlier session\n", encoding="utf-8")

        session = RuntimeLog()
        old_log = session.open(legacy)
        old_log.write("entry\n")
        monkeypatch.setattr(sys, "stderr", old_log)
        dup2 = []
        monkeypatch.setattr(os, "dup2", lambda fd, target: dup2.append(target))
        monkeypatch.setattr(gui, "_runtime_log_mover", session.move)
        real = config_mod.default_config_dir
        calls = []

        def stale_then_real():
            calls.append(1)
            return legacy if len(calls) == 1 else real()
        monkeypatch.setattr(config_mod, "default_config_dir", stale_then_real)
        # The entry configures logging before launch_gui() (which then
        # keeps it, issue #342); WARNING keeps its INFO lines out of the
        # exact log contents checked below.
        import logging
        from memanga import output
        output.configure_logging(logging.WARNING)

        try:
            assert _launch() == 0
            new_log = sys.stderr
            assert new_log is not old_log
            new_log.write("window\n")
            new_log.flush()
        finally:
            old_log.close()

        config, _ = fake_qt["windows"][0]
        assert config.config_dir == native
        assert lock_holder.can_lock(legacy)
        assert not lock_holder.can_lock(native)
        assert dup2 == [2]
        assert fake_qt["runtime_log"] == [native]
        assert (legacy / "runtime.log").read_text(encoding="utf-8") == "entry\n"
        assert (native / "runtime.log").read_text(encoding="utf-8") == "window\n"
        # The platform folder's previous session was rotated, not lost.
        assert (native / "runtime.log.1").read_text(
            encoding="utf-8") == "earlier session\n"
        lock = session.lock
        assert lock.acquired and lock.config_dir == native
        new_log.close()
        lock.release()

    def test_busy_platform_folder_shows_error_and_loads_nothing(
            self, dirs, fake_qt, monkeypatch, lock_holder):
        """The mover still holds the platform folder: the window is not
        opened and nothing is written anywhere."""
        legacy, native = dirs
        before = (legacy / "config.yaml").read_text(encoding="utf-8")
        self._stale_selection(monkeypatch, legacy, native,
                              after_move=lambda: lock_holder.hold(native))

        assert _launch() == 1

        assert "already running" in fake_qt["critical"][0]
        assert fake_qt["windows"] == []
        assert (native / "config.yaml").read_text(encoding="utf-8") == before
        assert not (legacy / "config.yaml").exists()
        assert not (legacy / "state.json").exists()

    def test_explicit_legacy_path_is_kept(self, dirs, fake_qt, monkeypatch):
        """$MEMANGA_CONFIG_DIR naming the old folder is a choice, not a
        stale default: it is used even though the platform folder has
        data."""
        import os
        legacy, native = dirs
        native.parent.mkdir(parents=True, exist_ok=True)
        os.rename(legacy, native)
        legacy.mkdir()
        monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(legacy))

        assert _launch() == 0

        config, state = fake_qt["windows"][0]
        assert config.config_dir == state.config_dir == legacy
        assert fake_qt["explicit"] == [legacy]


# ─────────────────────────────────────────────────────────────────────────
# Issue #342: a direct start (the `memanga-gui` script) logs redacted
# ─────────────────────────────────────────────────────────────────────────

_CREDENTIAL_ERROR = (
    "All sources failed for 'T': src.test: HTTPSConnectionPool("
    "host='127.0.0.1', port=9): Max retries exceeded with url: "
    "/manga/https://some-user:some-pass@host/path (Caused by "
    "NewConnectionError('Connection refused'))"
)


def _own_handlers():
    import logging
    from memanga import output
    return [h for h in logging.getLogger().handlers
            if getattr(h, output._OWN_HANDLER, False)]


def test_console_script_is_main():
    # The regressions below cover the installed script only while it
    # still points here: main() applies --config-dir, then launch_gui().
    from pathlib import Path
    tomllib = pytest.importorskip("tomllib")
    pyproject = Path(__file__).resolve().parents[3] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text(encoding="utf-8"))[
        "project"]["scripts"]
    assert scripts["memanga-gui"] == "memanga.gui:main"


class TestScriptConfigDirOption:
    """The ``memanga-gui`` script honours ``--config-dir`` like
    ``python -m memanga.gui`` and the packaged app. ``setenv`` first in
    every test, so the variable the option writes is undone after it."""

    def test_the_option_wins_over_the_variable(self, isolated_home, fake_qt,
                                               monkeypatch, tmp_path):
        import sys

        import memanga.gui as gui
        root = tmp_path / "chosen"
        monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(tmp_path / "from-env"))
        monkeypatch.setattr(sys, "argv", ["memanga-gui", "--config-dir", str(root)])
        with pytest.raises(SystemExit) as exc:
            gui.main()
        assert exc.value.code == 0
        config, state = fake_qt["windows"][0]
        assert config.config_dir == state.config_dir == root
        assert fake_qt["explicit"] == [root]
        assert not (tmp_path / "from-env").exists()
        assert sys.argv == ["memanga-gui"]

    def test_a_missing_folder_stops_before_the_window(self, isolated_home,
                                                      monkeypatch, capsys,
                                                      tmp_path):
        import os
        import sys

        import memanga.gui as gui

        def never(*args, **kwargs):
            pytest.fail("launch_gui() ran without a folder")

        monkeypatch.setattr(gui, "launch_gui", never)
        monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(tmp_path / "from-env"))
        monkeypatch.setattr(sys, "argv", ["memanga-gui", "--config-dir"])
        with pytest.raises(SystemExit) as exc:
            gui.main()
        assert exc.value.code == 2
        assert capsys.readouterr().err == "error: --config-dir needs a directory\n"
        assert os.environ["MEMANGA_CONFIG_DIR"] == str(tmp_path / "from-env")
        assert sys.argv == ["memanga-gui", "--config-dir"]

    @pytest.mark.parametrize("form", ["separate", "equals"])
    def test_the_folder_is_chosen_before_launch_gui_runs(self, isolated_home,
                                                         monkeypatch, tmp_path,
                                                         form):
        import os
        import sys

        import memanga.gui as gui
        seen = []
        monkeypatch.setattr(gui, "launch_gui", lambda *a, **k: seen.append(
            (os.environ.get("MEMANGA_CONFIG_DIR"), list(sys.argv))))
        monkeypatch.setenv("MEMANGA_CONFIG_DIR", str(tmp_path / "from-env"))
        monkeypatch.chdir(tmp_path)
        option = (["--config-dir", "lib"] if form == "separate"
                  else ["--config-dir=lib"])
        monkeypatch.setattr(sys, "argv", ["memanga-gui", "-style", "fusion", *option])
        gui.main()
        from pathlib import Path
        assert seen == [(str(Path.cwd() / "lib"), ["memanga-gui", "-style", "fusion"])]


def test_direct_launch_redacts_url_credentials_in_logs(cfg_dir, fake_qt,
                                                       capsys):
    import logging
    from memanga import output
    output.reset_logging()
    assert not output.logging_configured()

    assert _launch() == 0
    capsys.readouterr()
    logging.getLogger("memanga.gui.quick.launch").error(
        "Check failed: %s: %s", "T", _CREDENTIAL_ERROR)
    try:
        raise RuntimeError(_CREDENTIAL_ERROR)
    except RuntimeError:
        logging.getLogger("memanga.gui.workers").exception("Check failed")
    err = capsys.readouterr().err

    assert "some-user" not in err and "some-pass" not in err
    assert "/manga/https://***@host/path" in err
    assert "host='127.0.0.1', port=9" in err
    assert "Connection refused" in err
    assert "ERROR memanga.gui.quick.launch: Check failed: T:" in err


def test_launch_keeps_logging_set_up_by_the_caller(cfg_dir, fake_qt):
    # `memanga --gui` and `python -m memanga.gui` configure logging
    # first: no second handler, and their level stays.
    import logging
    from memanga import output
    output.configure_logging(logging.ERROR)
    before = _own_handlers()
    level = logging.getLogger().level

    assert _launch() == 0
    assert _launch() == 0

    assert _own_handlers() == before
    assert logging.getLogger().level == level


def test_repeated_direct_launch_adds_no_handlers(cfg_dir, fake_qt):
    from memanga import output
    output.reset_logging()
    assert _launch() == 0
    first = _own_handlers()
    assert len(first) == 1
    assert _launch() == 0
    assert _own_handlers() == first
