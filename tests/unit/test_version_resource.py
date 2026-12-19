"""Which build this is: packaging/version_resource.py writes the build
identity file the bundles carry and the Windows version resource, both from
memanga/__init__.py. The specs that use them run PyInstaller on the desktop
build legs; these tests pin the values and the wiring."""

from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from memanga import __version__

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE = REPO_ROOT / "packaging" / "version_resource.py"
RELEASE_SPEC = REPO_ROOT / "packaging" / "memanga-release.spec"
DEV_SPEC = REPO_ROOT / "packaging" / "memanga-dev.spec"
SHA = "C9C75AA1B2C3D4E5F60718293A4B5C6D7E8F9012"


def _load():
    spec = importlib.util.spec_from_file_location("memanga_version_resource_test", MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vr = _load()


def _git(stdout="", returncode=0, calls=None):
    def run(cmd, **kwargs):
        if calls is not None:
            calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr="")
    return run


def _no_git(cmd, **kwargs):
    raise FileNotFoundError("git")


# ── build identity ──────────────────────────────────────────────────────

def test_the_commit_comes_from_the_environment_first():
    calls = []
    assert vr.build_commit({"GITHUB_SHA": SHA}, run=_git("ffff\n", calls=calls)) \
        == "c9c75aa1b2c3"
    assert calls == []


def test_the_commit_comes_from_git_without_the_environment(tmp_path):
    calls = []
    commit = vr.build_commit({}, run=_git(SHA.lower() + "\n", calls=calls), root=tmp_path)
    assert commit == "c9c75aa1b2c3"
    ((cmd, kwargs),) = calls
    assert cmd == ["git", "rev-parse", "HEAD"]
    assert kwargs["cwd"] == str(tmp_path) and kwargs["timeout"] > 0


@pytest.mark.parametrize("run", [_no_git, _git("", returncode=128), _git("not a sha\n")])
def test_no_commit_is_left_out(run):
    assert vr.build_commit({"GITHUB_SHA": "x"}, run=run) is None
    info = vr.build_info({}, run=run, today=dt.date(2026, 12, 11))
    assert info == {"built": "2026-12-11"}


def test_the_date_follows_source_date_epoch():
    assert vr.build_date({"SOURCE_DATE_EPOCH": "1765411200"}) == "2025-12-11"
    assert vr.build_date({}, today=dt.date(2026, 12, 11)) == "2026-12-11"
    assert vr.build_date({"SOURCE_DATE_EPOCH": "soon"}, today=dt.date(2026, 1, 2)) \
        == "2026-01-02"


def test_the_identity_file_is_written_into_the_work_folder(tmp_path):
    info = vr.build_info({"GITHUB_SHA": SHA}, run=_no_git, today=dt.date(2026, 12, 11))
    path = vr.write_build_info(tmp_path / "work", info)
    assert path == tmp_path / "work" / "build_info.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "commit": "c9c75aa1b2c3", "built": "2026-12-11"}


def test_the_app_reads_what_the_build_writes(tmp_path, monkeypatch):
    import sys

    from memanga import doctor

    vr.write_build_info(tmp_path, {"commit": "c9c75aa1b2c3", "built": "2026-12-11"})
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert vr.FILENAME == doctor.BUILD_INFO_FILE
    assert doctor.about_basics()["build"] == "c9c75aa1b2c3 · 2026-12-11"


# ── Windows version resource ────────────────────────────────────────────

@pytest.mark.parametrize("version, numbers", [
    ("0.6.0", (0, 6, 0, 0)),
    ("1.0.0", (1, 0, 0, 0)),
    ("1.0.0rc1", (1, 0, 0, 0)),
    ("1.2", (1, 2, 0, 0)),
    ("2.3.4.5", (2, 3, 4, 5)),
    ("1.2.3.4.5", (1, 2, 3, 4)),
    ("1.0.0.dev3", (1, 0, 0, 0)),
    ("70000.1.0", (0xFFFF, 1, 0, 0)),
    ("dev", (0, 0, 0, 0)),
])
def test_version_numbers(version, numbers):
    assert vr.version_numbers(version) == numbers
    assert vr.file_version(version) == ".".join(map(str, numbers))


def test_the_source_version_is_the_app_version():
    assert vr.source_version() == __version__


def test_the_copyright_comes_from_the_licence():
    lines = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8").splitlines()
    expected = next(line.strip() for line in lines if line.startswith("Copyright"))
    assert vr.copyright_line() == expected
    assert vr.copyright_line(Path("/nonexistent-root")) == ""


def _parsed(text):
    """The resource text as PyInstaller evaluates it, with stand-ins for its
    version classes (which need a Windows-only library)."""
    def node(kind):
        def make(*args, **kwargs):
            return (kind, args, kwargs)
        return make

    names = {name: node(name) for name in (
        "VSVersionInfo", "FixedFileInfo", "StringFileInfo", "StringTable",
        "StringStruct", "VarFileInfo", "VarStruct")}
    ast.parse(text, mode="eval")
    return eval(text, names)  # noqa: S307 (our own rendered text)


def test_the_resource_text_carries_the_numbers_and_strings():
    text = vr.resource_text("0.6.0", "c9c75aa1b2c3", "Copyright (c) 2026 Someone")
    kind, _args, top = _parsed(text)
    assert kind == "VSVersionInfo"
    _ffi, _a, fixed = top["ffi"]
    assert fixed["filevers"] == fixed["prodvers"] == (0, 6, 0, 0)
    assert fixed["fileType"] == 0x1 and fixed["OS"] == 0x40004
    string_info, var_info = top["kids"]
    ((table_kind, (lang, rows), _k),) = string_info[1][0]
    assert table_kind == "StringTable" and lang == "040904B0"
    strings = dict(row[1] for row in rows)
    assert strings == {
        "CompanyName": "MeManga",
        "FileDescription": "MeManga",
        "FileVersion": "0.6.0",
        "InternalName": "MeManga",
        "LegalCopyright": "Copyright (c) 2026 Someone",
        "OriginalFilename": "MeManga.exe",
        "ProductName": "MeManga",
        "ProductVersion": "0.6.0+c9c75aa1b2c3",
    }
    ((_vs, (key, translation), _k2),) = var_info[1][0]
    assert (key, translation) == ("Translation", [0x0409, 1200])


def test_a_pre_release_keeps_its_text_and_maps_its_numbers():
    _kind, _args, top = _parsed(vr.resource_text("1.0.0rc1"))
    assert top["ffi"][2]["filevers"] == (1, 0, 0, 0)
    strings = dict(row[1] for row in top["kids"][0][1][0][0][1][1])
    assert strings["FileVersion"] == "1.0.0rc1"
    assert strings["ProductVersion"] == "1.0.0rc1"  # no commit: the version alone
    assert "LegalCopyright" not in strings


def test_quotes_stay_inside_one_string():
    text = vr.resource_text("0.6.0", None, "Copyright (c) 'odd' \"name\")")
    strings = dict(row[1] for row in _parsed(text)[2]["kids"][0][1][0][0][1][1])
    assert strings["LegalCopyright"] == "Copyright (c) 'odd' \"name\")"


def test_write_resource(tmp_path):
    path = vr.write_resource(tmp_path / "work", "0.6.0", "c9c75aa1b2c3")
    assert path.parent == tmp_path / "work"
    assert path.read_text(encoding="utf-8") == vr.resource_text("0.6.0", "c9c75aa1b2c3")


# ── the specs ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("spec", [RELEASE_SPEC, DEV_SPEC], ids=["release", "dev"])
def test_each_spec_bundles_the_identity_file_from_its_work_folder(spec):
    text = spec.read_text(encoding="utf-8")
    assert 'os.path.join(project_root, "packaging", "version_resource.py")' in text
    assert "write_build_info(workpath" in text
    assert text.index("datas.append((str(_version_resource.write_build_info(workpath") \
        < text.index("a = Analysis(")
    # Nothing is written into the source tree.
    assert "write_build_info(project_root" not in text


def test_the_release_exe_gets_the_version_resource_on_windows_only():
    text = RELEASE_SPEC.read_text(encoding="utf-8")
    block = text[text.index("_version_file = None"):text.index("exe = EXE(")]
    assert "if _IS_WINDOWS:" in block
    assert "_version_resource.write_resource(" in block
    assert "workpath, _version_resource.source_version(Path(project_root))" in block
    assert '_build_info.get("commit")' in block
    assert "_version_resource.copyright_line(Path(project_root))" in block
    exe = text[text.index("exe = EXE("):text.index("coll = COLLECT(")]
    assert "version=_version_file," in exe
    # The dev build is a one-file tool without a version resource.
    assert "version=" not in DEV_SPEC.read_text(encoding="utf-8").split("exe = EXE(", 1)[1]
