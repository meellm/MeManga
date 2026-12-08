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


def test_verify_fails_when_the_qml_files_are_missing(qapp, capsys, monkeypatch, tmp_path):
    from memanga.gui.quick import launch, runtime

    monkeypatch.setattr(launch, "qml_dir", lambda: tmp_path)
    assert launch.verify() == 1
    _lines, last = _last_line(capsys)
    assert last == "[Verify] FAIL: the QML files are not in this build"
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
