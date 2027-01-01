"""The start-up self-test of the Qt Quick interface (``--verify-qml``):
it passes in this checkout, names what is missing, leaves no services
installed, and never touches the user's settings."""

from __future__ import annotations

import pytest


def _last_line(capsys):
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert lines, "verify printed nothing"
    return lines, lines[-1]


def test_verify_passes_in_this_checkout(qapp, capsys):
    from memanga.gui.quick import launch, runtime

    assert launch.verify() == 0
    lines, last = _last_line(capsys)
    assert last.startswith("[Verify] PASS: QML interface loaded (7 fonts, ")
    assert all(line.startswith("[Verify] ") for line in lines)
    with pytest.raises(RuntimeError):
        runtime.services()


def test_verify_cleans_up_without_theme_errors(qapp, capsys, caplog):
    # Its probe controls go before the engine: deleted with it, they read
    # the Theme singleton's palette after it had gone.
    from memanga.gui.quick import launch

    with caplog.at_level("WARNING", logger="memanga.gui.quick"):
        assert launch.verify() == 0
    assert "TypeError" not in caplog.text
    assert "of null" not in caplog.text


def test_verify_fails_when_the_qml_files_are_missing(qapp, capsys, monkeypatch, tmp_path):
    from memanga.gui.quick import launch, runtime

    monkeypatch.setattr(launch, "qml_dir", lambda: tmp_path)
    assert launch.verify() == 1
    _lines, last = _last_line(capsys)
    assert last == "[Verify] FAIL: the QML files are not in this build"
    with pytest.raises(RuntimeError):
        runtime.services()


def test_verify_fails_when_the_window_chrome_backend_is_missing(qapp, capsys, monkeypatch):
    from memanga.gui.quick import launch, runtime

    problem = ("memanga.gui.quick.platform.chrome_linux: ModuleNotFoundError: "
               "No module named 'memanga.gui.quick.platform.chrome_linux'")
    asked = []
    monkeypatch.setattr(launch, "backend_problem",
                        lambda platform: asked.append(platform) or problem)
    assert launch.verify() == 1
    _lines, last = _last_line(capsys)
    assert last == f"[Verify] FAIL: window chrome backend missing: {problem}"
    assert asked == [launch.sys.platform]
    with pytest.raises(RuntimeError):
        runtime.services()


def test_verify_fails_when_a_font_is_missing(qapp, capsys, monkeypatch):
    from memanga.gui.quick import launch, runtime

    monkeypatch.setattr(launch, "FONT_FILES", launch.FONT_FILES + ("Missing-Regular.ttf",))
    assert launch.verify() == 1
    _lines, last = _last_line(capsys)
    assert last == "[Verify] FAIL: fonts missing or rejected: Missing-Regular.ttf"
    with pytest.raises(RuntimeError):
        runtime.services()


def test_verify_refuses_to_replace_installed_services(qapp, capsys, quick_services):
    from memanga.gui.quick import launch, runtime

    assert launch.verify() == 1
    _lines, last = _last_line(capsys)
    assert last.startswith("[Verify] FAIL: the interface's services are already installed")
    assert runtime.services() is quick_services


def test_verify_never_touches_the_user_settings(qapp, capsys, monkeypatch):
    from pathlib import Path

    from PySide6.QtCore import QSettings

    from memanga.gui.quick import launch

    real = launch.build_services
    seen = []

    def spy(config, state, settings=None, **kwargs):
        seen.append((settings is not None,
                     settings.fileName() if settings is not None else "",
                     settings.format() if settings is not None else None))
        return real(config, state, settings=settings, **kwargs)

    monkeypatch.setattr(launch, "build_services", spy)
    assert launch.verify() == 0
    ((given, file_name, kind),) = seen
    assert given is True
    assert kind == QSettings.Format.IniFormat
    assert Path(file_name).name == "settings.ini"
    assert Path(file_name).parent.name.startswith("memanga-verify-")
    # The throw-away folder is gone afterwards.
    assert not Path(file_name).parent.exists()


def test_verify_reports_engine_warnings_as_failure(qapp, capsys, monkeypatch):
    from memanga.gui.quick import launch, runtime

    real = launch.build_engine

    def noisy():
        engine, warnings = real()
        warnings.append("file:///Fake.qml:1:1: a made-up warning")
        return engine, warnings

    monkeypatch.setattr(launch, "build_engine", noisy)
    assert launch.verify() == 1
    lines, last = _last_line(capsys)
    assert "[Verify] warning: file:///Fake.qml:1:1: a made-up warning" in lines
    assert last == ("[Verify] FAIL: Main.qml did not load cleanly "
                    "(1 root objects, 1 warnings)")
    with pytest.raises(RuntimeError):
        runtime.services()


def test_verify_puts_the_text_render_type_back(qapp, capsys):
    from PySide6.QtQuick import QQuickWindow

    from memanga.gui.quick import launch

    before = QQuickWindow.textRenderType()
    assert launch.verify() == 0
    assert QQuickWindow.textRenderType() == before


PHASES = ("window chrome backend", "application", "graphics", "fonts", "services", "engine",
          "modules", "images", "first frame", "clean-up")


def test_verify_prints_each_phase_in_order(qapp, capsys):
    from memanga.gui.quick import launch

    codes = []
    assert launch.verify(exit_process=codes.append) == 0
    lines = capsys.readouterr().out.splitlines()
    phases = [line.split("phase ", 1)[1].split(" (at ", 1)[0]
              for line in lines if line.startswith("[Verify] phase ")]
    assert tuple(phases) == PHASES
    assert any(line.startswith("[Verify] graphics requested=") for line in lines)
    assert any(line.startswith("[Verify] first frame after ")
               or line.startswith("[Verify] no frame after ") for line in lines)
    assert codes == []


def test_a_stuck_phase_is_reported_and_ends_the_run(qapp, capsys, monkeypatch):
    """The countdown starts once the engine is reached: a slow machine must
    not run out of time in an earlier phase."""
    import threading

    from memanga.gui.quick import launch
    from memanga.gui.quick.core.deadline import Deadline

    ended = threading.Event()
    codes = []
    waiting = []
    count_down = Deadline.start

    def exit_process(code):
        codes.append(code)
        ended.set()

    def stuck():
        count_down(waiting.pop())
        # Blocked until the deadline "ends the process".
        assert ended.wait(30)
        raise RuntimeError("the engine never returned")

    monkeypatch.setattr(Deadline, "start", lambda self: waiting.append(self))
    monkeypatch.setattr(launch, "build_engine", stuck)
    with pytest.raises(SystemExit) as end:
        launch.verify(deadline_seconds=0.2, exit_process=exit_process)
    assert end.value.code == 1
    out = capsys.readouterr().out
    assert codes == [1]
    assert "[Verify] FAIL: no result after 0 s; stuck in phase 'engine'." in out


def test_an_error_is_told_in_full_and_ends_the_process_with_1(qapp, capsys, monkeypatch):
    from memanga.gui.quick import launch, runtime

    def broken():
        raise Exception("no engine here")

    monkeypatch.setattr(launch, "build_engine", broken)
    with pytest.raises(SystemExit) as end:
        launch.verify()
    assert end.value.code == 1
    lines, last = _last_line(capsys)
    assert "[Verify] FAIL:" in lines
    assert last == "Exception: no engine here"
    with pytest.raises(RuntimeError):
        runtime.services()


def test_a_failed_clean_up_step_fails_the_check_and_the_others_still_run(
        qapp, capsys, monkeypatch):
    from pathlib import Path

    from memanga.gui.quick import launch, runtime

    real = launch.build_services
    folders, closed, told_before_reader = [], [], []

    def services_that_close_badly(config, state, settings=None, **kwargs):
        folders.append(Path(settings.fileName()).parent)
        services = real(config, state, settings=settings, **kwargs)
        close_reader, close_shell = services.reader.close, services.shell.close

        def reader_fails():
            closed.append("reader")
            told_before_reader.append(capsys.readouterr().out)
            close_reader()
            raise KeyError("reader")

        def shell_fails():
            closed.append("shell")
            close_shell()
            raise ValueError("shell")

        services.reader.close, services.shell.close = reader_fails, shell_fails
        return services

    monkeypatch.setattr(launch, "build_services", services_that_close_badly)
    with pytest.raises(SystemExit) as end:
        launch.verify()
    assert end.value.code == 1
    assert "[Verify] clean-up failed:" in told_before_reader[0]
    assert "ValueError: shell" in told_before_reader[0]
    lines, last = _last_line(capsys)
    assert "KeyError: 'reader'" in lines
    assert last == "[Verify] FAIL: the clean-up failed"
    assert closed == ["shell", "reader"]
    assert not folders[0].exists()
    with pytest.raises(RuntimeError):
        runtime.services()
