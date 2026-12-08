"""What the build scripts show when PyInstaller fails: its own output as it
comes, then its last lines again under the failure (build_app.py, and
build.py through it)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_APP = REPO_ROOT / "build_app.py"
BUILD_DEV = REPO_ROOT / "build.py"

CHILD = """\
import sys
for i in range(50):
    print(i)
print("Qt libraries that must not ship: X", file=sys.stderr)
sys.exit(3)
"""


def _load_build_app():
    spec = importlib.util.spec_from_file_location("memanga_build_app_output", BUILD_APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_run_logged_passes_the_output_through_and_keeps_its_end(capsys):
    build_app = _load_build_app()
    code, tail = build_app.run_logged([sys.executable, "-u", "-c", CHILD], tail_lines=4)
    assert code == 3
    assert tail == ["47", "48", "49", "Qt libraries that must not ship: X"]
    out = capsys.readouterr().out
    # Everything, stderr included, in order, as it came.
    lines = out.splitlines()
    assert lines == [str(i) for i in range(50)] + ["Qt libraries that must not ship: X"]


def test_run_logged_success_and_short_output(capsys):
    build_app = _load_build_app()
    code, tail = build_app.run_logged([sys.executable, "-u", "-c", "print('done')"])
    assert (code, tail) == (0, ["done"])
    assert capsys.readouterr().out == "done\n"


def test_a_failed_pyinstaller_run_ends_with_its_last_lines(monkeypatch, capsys):
    build_app = _load_build_app()
    seen = []

    def fake(cmd):
        seen.append(cmd)
        return 1, ["INFO: Looking for dynamic libraries",
                   "Qt libraries that must not ship: Qt6Quick3DUtils.dll"]

    monkeypatch.setattr(build_app, "run_logged", fake)
    assert build_app.run_pyinstaller() is False
    assert seen and seen[0][1:4] == ["-m", "PyInstaller", str(build_app.SPEC)]
    out = capsys.readouterr().out
    assert "! PyInstaller exited with code 1; the end of its output:" in out
    assert out.rstrip().endswith(
        "  | INFO: Looking for dynamic libraries\n"
        "  | Qt libraries that must not ship: Qt6Quick3DUtils.dll")


def test_a_passing_pyinstaller_run_prints_no_tail(monkeypatch, capsys):
    build_app = _load_build_app()
    monkeypatch.setattr(build_app, "run_logged", lambda cmd: (0, ["last line"]))
    assert build_app.run_pyinstaller() is True
    assert "  | " not in capsys.readouterr().out


def test_both_scripts_run_pyinstaller_through_run_logged():
    app = BUILD_APP.read_text(encoding="utf-8")
    dev = BUILD_DEV.read_text(encoding="utf-8")
    assert "from build_app import print_tail, run_logged" in dev
    for text in (app, dev):
        body = text.split("def run_pyinstaller()", 1)[1].split("\ndef ", 1)[0]
        assert "code, tail = run_logged(cmd)" in body
        assert 'print_tail("PyInstaller", code, tail)' in body
        assert "subprocess.run(cmd)" not in body
        # Our own lines stay in order with the tools' output.
        assert re.search(r'sys\.stdout\.reconfigure\(encoding="utf-8", line_buffering=True\)',
                         text)
