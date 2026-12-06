"""Compatibility floors of the desktop build (issue #320).

The downloads must run on older systems: glibc 2.31 on Linux (built in
Debian 11), macOS 14.0 on Apple silicon and 13.0 on Intel. These tests pin
packaging/check_floors.py, which holds the build to those floors, the
Linux build base (packaging/linux/build_base.sh) and how the desktop
workflow wires both in.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "packaging" / "check_floors.py"
BUILD_BASE = REPO_ROOT / "packaging" / "linux" / "build_base.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "desktop-build.yml"


def _load_script():
    spec = importlib.util.spec_from_file_location("memanga_check_floors", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cf = _load_script()


class FakeDist:
    def __init__(self, name, version, tags):
        self.metadata = {"Name": name}
        self.version = version
        self._wheel = None if tags is None else (
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: false\n"
            + "".join(f"Tag: {tag}\n" for tag in tags))

    def read_text(self, name):
        return self._wheel if name == "WHEEL" else None


# ── Wheel tags ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("tag, floor", [
    ("cp312-cp312-manylinux_2_28_x86_64", ("glibc", (2, 28))),
    ("cp312-cp312-manylinux_2_17_aarch64", ("glibc", (2, 17))),
    ("cp312-cp312-manylinux2014_x86_64", ("glibc", (2, 17))),
    ("cp312-cp312-manylinux2010_x86_64", ("glibc", (2, 12))),
    ("py3-none-manylinux1_x86_64", ("glibc", (2, 5))),
    # A compressed tag set: the wheel works from the lowest.
    ("cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64", ("glibc", (2, 17))),
    ("cp312-cp312-macosx_11_0_arm64", ("macos", (11, 0))),
    ("cp312-cp312-macosx_10_13_universal2", ("macos", (10, 13))),
    ("py3-none-any", None),
    ("cp312-cp312-win_amd64", None),
    ("cp312-cp312-musllinux_1_2_x86_64", None),
])
def test_tag_floor_reads_the_system_version(tag, floor):
    assert cf.tag_floor(tag) == floor


def test_plain_linux_wheel_has_no_floor_and_fails():
    with pytest.raises(cf.FloorError):
        cf.tag_floor("cp312-cp312-linux_x86_64")


def test_wheel_floor_is_the_lowest_tag_of_each_wheel():
    dists = [
        FakeDist("PySide6-Essentials", "6.8.0.2",
                 ["cp39-abi3-manylinux_2_28_x86_64"]),
        FakeDist("pikepdf", "9.11.0",
                 ["cp312-cp312-manylinux_2_28_x86_64",
                  "cp312-cp312-manylinux_2_17_x86_64"]),
        FakeDist("pip", "25.0", ["py3-none-any"]),
        FakeDist("pillow", "12.0", ["cp312-cp312-macosx_11_0_arm64"]),
        # Not installed from a wheel: nothing to read.
        FakeDist("legacy", "1.0", None),
    ]
    floors = cf.wheel_floors(dists)
    assert floors["glibc"] == {"PySide6-Essentials 6.8.0.2": (2, 28),
                               "pikepdf 9.11.0": (2, 17)}
    assert floors["macos"] == {"pillow 12.0": (11, 0)}


def test_check_wheels_passes_at_or_below_the_floor():
    dists = [FakeDist("PySide6-Essentials", "6.8.0.2",
                      ["cp39-abi3-manylinux_2_28_x86_64"])]
    report, problems = cf.check_wheels(glibc=(2, 31), platform="linux", dists=dists,
                                       interpreter={"glibc": (2, 31)})
    assert problems == []
    assert report and "glibc floor 2.31: highest need 2.31" in report[0]


def test_check_wheels_names_every_wheel_above_the_floor():
    dists = [FakeDist("PySide6-Essentials", "6.10.0",
                      ["cp39-abi3-manylinux_2_34_x86_64"]),
             FakeDist("pikepdf", "10.0.0", ["cp312-cp312-manylinux_2_28_x86_64"])]
    _, problems = cf.check_wheels(glibc=(2, 31), platform="linux", dists=dists,
                                  interpreter={"glibc": (2, 31)})
    assert problems == ["PySide6-Essentials 6.10.0 needs glibc 2.34, "
                        "above the floor 2.31"]


def test_check_wheels_holds_the_interpreter_to_the_floor():
    # A build Python from a newer system makes the app need that system.
    _, problems = cf.check_wheels(glibc=(2, 31), platform="linux", dists=[],
                                  interpreter={"glibc": (2, 39)})
    assert len(problems) == 1 and "interpreter needs glibc 2.39" in problems[0]
    _, problems = cf.check_wheels(macos=(13, 0), platform="darwin", dists=[],
                                  interpreter={"macos": (15, 0)})
    assert len(problems) == 1 and "interpreter needs macOS 15.0" in problems[0]


def test_check_wheels_on_macos_compares_the_macos_tags():
    dists = [FakeDist("pillow", "12.0", ["cp312-cp312-macosx_14_0_arm64"])]
    _, problems = cf.check_wheels(macos=(13, 0), platform="darwin", dists=dists,
                                  interpreter={"macos": (10, 13)})
    assert problems == ["pillow 12.0 needs macOS 14.0, above the floor 13.0"]
    _, problems = cf.check_wheels(macos=(14, 0), platform="darwin", dists=dists,
                                  interpreter={"macos": (10, 13)})
    assert problems == []


@pytest.mark.parametrize("platform, flag", [("linux", "--glibc"), ("darwin", "--macos")])
def test_a_dropped_floor_fails_instead_of_checking_nothing(platform, flag):
    _, problems = cf.check_wheels(platform=platform, dists=[])
    assert problems and flag in problems[0]


def test_windows_has_no_tag_floor_to_check():
    report, problems = cf.check_wheels(platform="win32", dists=[
        FakeDist("PySide6-Essentials", "6.8.0.2", ["cp39-abi3-win_amd64"])])
    assert problems == []
    assert "no floor" in report[0]


# ── The interpreter ─────────────────────────────────────────────────────

def test_interpreter_glibc_reads_confstr():
    assert cf.interpreter_glibc(confstr=lambda name: "glibc 2.31") == (2, 31)


def test_interpreter_glibc_falls_back_to_ldd():
    def run(argv, **kwargs):
        assert argv == ["ldd", "--version"]
        return subprocess.CompletedProcess(
            argv, 0, stdout="ldd (Debian GLIBC 2.31-13+deb11u11) 2.31\nCopyright\n",
            stderr="")
    assert cf.interpreter_glibc(confstr=lambda name: "", run=run) == (2, 31)


def test_interpreter_macos_reads_the_deployment_target():
    assert cf.interpreter_macos(lambda name: "11.0") == (11, 0)
    with pytest.raises(cf.FloorError):
        cf.interpreter_macos(lambda name: None)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="glibc systems only")
def test_interpreter_glibc_on_this_system():
    try:
        version = cf.interpreter_glibc()
    except cf.FloorError:
        pytest.skip("not a glibc system")
    assert len(version) >= 2 and version >= (2, 5)


# ── Built ELF files ─────────────────────────────────────────────────────

OBJDUMP = """
libQt6Core.so.6:     file format elf64-x86-64

DYNAMIC SYMBOL TABLE:
0000000000000000      DF *UND*  0000000000000000 (GLIBC_2.2.5) free
0000000000000000      DF *UND*  0000000000000000 (GLIBC_2.28) fcntl64
0000000000000000      DF *UND*  0000000000000000 (GLIBCXX_3.4.29) _ZNSt
0000000000000000      DF *UND*  0000000000000000 (GLIBC_PRIVATE) __libc
"""


def test_glibc_needs_reads_numbered_glibc_versions_only():
    assert cf.glibc_needs(OBJDUMP) == {(2, 2, 5), (2, 28)}


def _app(tmp_path):
    root = tmp_path / "MeManga"
    (root / "_internal" / "PySide6").mkdir(parents=True)
    (root / "MeManga").write_bytes(cf.ELF_MAGIC + b"\x02\x01\x01")
    (root / "_internal" / "PySide6" / "libQt6Core.so.6").write_bytes(cf.ELF_MAGIC + b"x")
    (root / "_internal" / "base_library.zip").write_bytes(b"PK\x03\x04")
    return root


def _objdump(outputs, calls=None):
    def run(argv, **kwargs):
        if calls is not None:
            calls.append(argv)
        name = Path(argv[-1]).name
        code, text = outputs.get(name, (0, ""))
        return subprocess.CompletedProcess(argv, code, stdout=text, stderr="")
    return run


def test_check_elf_reads_every_elf_file_and_only_those(tmp_path):
    root, calls = _app(tmp_path), []
    report, problems = cf.check_elf(
        root, (2, 31), run=_objdump({"libQt6Core.so.6": (0, OBJDUMP),
                                     "MeManga": (0, "(GLIBC_2.17) dlopen")}, calls))
    assert problems == []
    assert sorted(Path(c[-1]).name for c in calls) == ["MeManga", "libQt6Core.so.6"]
    assert all(c[:2] == ["objdump", "-T"] for c in calls)
    assert "2 ELF files, highest need 2.28" in report[0]
    assert "_internal/PySide6/libQt6Core.so.6" in report[0]


def test_check_elf_fails_above_the_floor(tmp_path):
    _, problems = cf.check_elf(
        _app(tmp_path), (2, 31),
        run=_objdump({"libQt6Core.so.6": (0, "(GLIBC_2.34) pthread_create")}))
    assert problems == ["_internal/PySide6/libQt6Core.so.6 needs glibc 2.34, "
                        "above the floor 2.31"]


def test_check_elf_fails_closed(tmp_path):
    root = _app(tmp_path)
    _, problems = cf.check_elf(root, (2, 31),
                               run=_objdump({"MeManga": (1, "objdump: bad file")}))
    assert problems and "objdump -T failed on MeManga" in problems[0]
    # A static ELF has no dynamic symbols: not a failure.
    _, problems = cf.check_elf(
        root, (2, 31), run=_objdump({"MeManga": (1, "MeManga: not a dynamic object")}))
    assert problems == []
    empty = tmp_path / "empty"
    empty.mkdir()
    assert cf.check_elf(empty, (2, 31), run=_objdump({}))[1] == [
        f"{empty} holds no ELF file"]
    assert cf.check_elf(tmp_path / "missing", (2, 31))[1]


# ── CLI ─────────────────────────────────────────────────────────────────

def test_cli_exit_codes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cf, "check_wheels", lambda **kw: (["report"], []))
    assert cf.main(["wheels", "--glibc", "2.31"]) == 0
    assert "OK" in capsys.readouterr().out
    monkeypatch.setattr(cf, "check_wheels", lambda **kw: ([], ["too new"]))
    assert cf.main(["wheels", "--glibc", "2.31"]) == 1
    assert "error: too new" in capsys.readouterr().err
    assert cf.main(["wheels", "--glibc", "two"]) == 1
    with pytest.raises(SystemExit):
        cf.main(["elf", str(tmp_path)])  # --glibc is required


def test_cli_passes_parsed_floors(monkeypatch):
    seen = {}
    monkeypatch.setattr(cf, "check_wheels",
                        lambda **kw: (seen.update(kw), ([], []))[1])
    cf.main(["wheels", "--macos", "13.0"])
    assert seen == {"glibc": None, "macos": (13, 0)}


# ── The Linux build base ────────────────────────────────────────────────

def test_build_base_reads_one_fixed_debian_11_snapshot():
    text = BUILD_BASE.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in text
    assert "SNAPSHOT=20250724T000000Z" in text
    assert "ARCHIVE=https://snapshot.debian.org/archive" in text
    for suite in ("$ARCHIVE/debian/$SNAPSHOT bullseye main",
                  "$ARCHIVE/debian/$SNAPSHOT bullseye-updates main",
                  "$ARCHIVE/debian-security/$SNAPSHOT bullseye-security main"):
        assert f"deb [check-valid-until=no] {suite}" in text
    assert 'VERSION_CODENAME:-}" != "bullseye"' in text
    # Root in the container: no sudo.
    assert "sudo" not in text


def test_build_base_installs_the_qt_libraries_and_binutils():
    text = BUILD_BASE.read_text(encoding="utf-8")
    block = text.split("PACKAGES=(", 1)[1].split(")", 1)[0].split()
    assert block == [
        "libxcb-cursor0", "libxcb-icccm4", "libxcb-image0",
        "libxcb-keysyms1", "libxcb-randr0", "libxcb-render-util0",
        "libxcb-shape0", "libxcb-sync1", "libxcb-util1",
        "libxcb-xfixes0", "libxcb-xkb1", "libxkbcommon-x11-0",
        "libegl1", "libgl1", "libfontconfig1", "libdbus-1-3",
        "binutils",
    ]
    assert 'install -y "${PACKAGES[@]}"' in text
    assert "Acquire::Retries=" in text and "Acquire::https::Timeout=" in text


# ── Workflow wiring ─────────────────────────────────────────────────────

def _job():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build"]


def _index(steps, name):
    found = [i for i, step in enumerate(steps) if step.get("name") == name]
    assert len(found) == 1, name
    return found[0]


def test_every_leg_names_its_floor():
    cells = {c["platform"]: c for c in _job()["strategy"]["matrix"]["include"]}
    assert cells["linux-x64"]["glibc_floor"] == "2.31"
    assert cells["linux-arm64"]["glibc_floor"] == "2.31"
    assert cells["macos-arm64"]["macos_min"] == "14.0"
    assert cells["macos-x64"]["macos_min"] == "13.0"
    assert "glibc_floor" not in cells["windows-x64"]
    assert "macos_min" not in cells["windows-x64"]


def test_wheel_floors_are_checked_on_every_leg_before_the_build():
    steps = _job()["steps"]
    check = _index(steps, "Check the installed wheels meet the compatibility floors")
    step = steps[check]
    assert "if" not in step
    assert step["shell"] == "bash"
    assert step["env"] == {"GLIBC_FLOOR": "${{ matrix.glibc_floor }}",
                           "MACOS_FLOOR": "${{ matrix.macos_min }}"}
    run = " ".join(step["run"].replace("\\\n", " ").split())
    assert run == ('python packaging/check_floors.py wheels '
                   '${GLIBC_FLOOR:+--glibc "$GLIBC_FLOOR"} '
                   '${MACOS_FLOOR:+--macos "$MACOS_FLOOR"}')
    assert (_index(steps, "Check the build environment holds only the lock")
            < check < _index(steps, "Build release executable"))


def test_linux_app_is_checked_against_the_glibc_floor_before_packaging():
    steps = _job()["steps"]
    check = _index(steps, "Check the Linux app needs no newer glibc than its floor")
    step = steps[check]
    assert step["if"] == "runner.os == 'Linux'"
    assert step["env"] == {"GLIBC_FLOOR": "${{ matrix.glibc_floor }}"}
    assert step["run"].strip() == (
        'python packaging/check_floors.py elf release/MeManga --glibc "$GLIBC_FLOOR"')
    # On the built folder, before the package step renames it.
    assert (_index(steps, "Build release executable") < check
            < _index(steps, "Package artifact for upload"))


def test_linux_system_libraries_come_from_the_build_base_script():
    steps = _job()["steps"]
    step = steps[_index(steps, "Install Linux system libraries for Qt/XCB + image plugins")]
    assert step["if"] == "runner.os == 'Linux'"
    assert step["run"].strip() == "bash packaging/linux/build_base.sh"
    assert step["timeout-minutes"] <= 15
    # Before anything is installed into the build environment.
    assert step is steps[_index(steps, "Install dependencies") - 1]
    assert "sudo" not in WORKFLOW.read_text(encoding="utf-8").split(
        "Install Linux system libraries", 1)[1].split("- name:", 1)[0]


def test_existing_linux_gates_are_kept():
    names = [step.get("name") for step in _job()["steps"]]
    for name in ("Check third-party notices",
                 "Verify Linux archive preserves the executable bit",
                 "Upload third-party notices"):
        assert name in names, name
