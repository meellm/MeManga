"""Compatibility floors of the desktop build (issue #320).

The downloads must run on older systems: glibc 2.31 on Linux (built in
Debian 11), macOS 14.0 on Apple silicon and 13.5 on Intel. These tests pin
packaging/check_floors.py, which holds the build to those floors, the
Linux build base (packaging/linux/build_base.sh) and how the desktop
workflow wires both in.
"""

from __future__ import annotations

import importlib.util
import os
import struct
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


# ── Mach-O minimum macOS ────────────────────────────────────────────────

ARM64, X86_64 = cf.CPU_TYPES["arm64"], cf.CPU_TYPES["x86_64"]


def _version(major, minor=0, patch=0):
    return major << 16 | minor << 8 | patch


def _macho(cputype=ARM64, *, build=None, version_min=None, platform=1, order="<"):
    """A 64-bit Mach-O image with an LC_UUID-like filler command and the
    given LC_BUILD_VERSION and/or LC_VERSION_MIN_MACOSX."""
    commands = [struct.pack(order + "2I16s", 0x1B, 24, bytes(16))]
    if build is not None:
        commands.append(struct.pack(order + "6I", 0x32, 24, platform,
                                    _version(*build), _version(15), 0))
    if version_min is not None:
        commands.append(struct.pack(order + "4I", 0x24, 16, _version(*version_min),
                                    _version(15)))
    body = b"".join(commands)
    header = struct.pack(order + "8I", 0xFEEDFACF, cputype, 0, 6, len(commands),
                         len(body), 0, 0)
    return header + body


def _fat(*slices, magic=0xCAFEBABE):
    """A universal file of (cputype, image) slices."""
    entry = 20 if magic == 0xCAFEBABE else 32
    offset = 8 + entry * len(slices)
    head, data = struct.pack(">2I", magic, len(slices)), b""
    for cputype, image in slices:
        if magic == 0xCAFEBABE:
            head += struct.pack(">2I2I I", cputype, 0, offset + len(data), len(image), 0)
        else:
            head += struct.pack(">2I2Q2I", cputype, 0, offset + len(data), len(image), 0, 0)
        data += image
    return head + data


@pytest.mark.parametrize("data, expected", [
    (_macho(build=(14, 0)), (14, 0, 0)),
    (_macho(build=(13, 5, 1)), (13, 5, 1)),
    # Older binaries name LC_VERSION_MIN_MACOSX instead.
    (_macho(version_min=(10, 13)), (10, 13, 0)),
    (_macho(build=(12, 0), version_min=(10, 9)), (12, 0, 0)),
    (_macho(build=(11, 0), order=">"), (11, 0, 0)),
    # A build version for another platform (iOS) is not a macOS floor.
    (_macho(build=(17, 0), platform=2), None),
    (b"\x7fELF" + bytes(60), None),
    (b"PK\x03\x04", None),
    # A Java class file shares the universal magic.
    (b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + bytes(40), None),
])
def test_macos_min_reads_the_build_version(data, expected):
    assert cf.macos_min(data) == expected


@pytest.mark.parametrize("magic", [0xCAFEBABE, 0xCAFEBABF])
def test_macos_min_of_a_universal_file_is_the_legs_slice(magic):
    data = _fat((X86_64, _macho(X86_64, build=(10, 13))),
                (ARM64, _macho(ARM64, build=(14, 2))), magic=magic)
    assert cf.macos_min(data, "x86_64") == (10, 13, 0)
    assert cf.macos_min(data, "arm64") == (14, 2, 0)
    # Without the leg's architecture every slice must meet the floor.
    assert cf.macos_min(data) == (14, 2, 0)


def test_macos_min_fails_on_a_broken_load_command():
    broken = _macho(build=(14, 0))[:40]
    with pytest.raises(cf.FloorError, match="past the end"):
        cf.macos_min(broken)


def _mac_app(tmp_path, launcher=None, **files):
    """MeManga.app with ``files`` under Contents/Frameworks ("__" stands
    for "/")."""
    contents = tmp_path / "MeManga.app" / "Contents"
    files = {"Frameworks/" + name.replace("__", "/"): data for name, data in files.items()}
    files["MacOS/MeManga"] = _macho(build=(11, 0)) if launcher is None else launcher
    for rel, data in files.items():
        path = contents / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return contents.parent


def test_check_macho_reads_the_launcher_and_every_library(tmp_path):
    app = _mac_app(tmp_path, Python=_macho(build=(11, 0)),
                   PySide6__QtCore=_fat((X86_64, _macho(X86_64, build=(15, 0))),
                                        (ARM64, _macho(ARM64, build=(14, 0)))),
                   base_library_zip=b"PK\x03\x04")
    report, problems = cf.check_macho(app, (14, 0), "arm64")
    assert problems == []
    assert "macOS floor 14.0.0: 3 Mach-O files, highest need 14.0.0" in report[0]
    assert "MeManga.app/Contents/Frameworks/PySide6/QtCore" in report[0]


@pytest.mark.skipif(os.name != "posix", reason="links need extra rights on Windows")
def test_check_macho_reads_a_linked_library_once(tmp_path):
    app = _mac_app(tmp_path, lib__QtCore=_macho(build=(14, 0)))
    resources = app / "Contents" / "Resources"
    resources.mkdir()
    (resources / "lib").symlink_to("../Frameworks/lib")
    (resources / "QtCore").symlink_to("../Frameworks/lib/QtCore")
    report, problems = cf.check_macho(app, (14, 0), "arm64")
    assert problems == [] and "2 Mach-O files" in report[0]


def test_check_macho_fails_above_the_floor(tmp_path):
    app = _mac_app(tmp_path, playwright__driver__node=_macho(X86_64, build=(13, 5)))
    assert cf.check_macho(app, (13, 0), "x86_64")[1] == [
        "MeManga.app/Contents/Frameworks/playwright/driver/node needs macOS 13.5.0, "
        "above the floor 13.0.0"]
    # The floor's own version passes: 13.5 equals 13.5.0.
    assert cf.check_macho(app, (13, 5), "x86_64")[1] == []


def test_check_macho_fails_closed(tmp_path):
    def problem(name, **kwargs):
        (tmp_path / name).mkdir()
        return cf.check_macho(_mac_app(tmp_path / name, **kwargs), (14, 0), "arm64")[1][0]

    # No libraries: the launcher alone proves nothing.
    assert "no Mach-O file besides its launcher" in problem("alone")
    assert "no Mach-O file besides its launcher" in problem("data", base_library_zip=b"PK")
    # A Mach-O file that names no minimum macOS.
    assert "names no minimum macOS" in problem("unnamed", lib=_macho())
    assert "is not a Mach-O executable" in problem(
        "script", launcher=b"#!/bin/sh\n", lib=_macho(build=(11, 0)))
    assert "is not an app with a launcher" in cf.check_macho(
        tmp_path / "missing.app", (14, 0), "arm64")[1][0]
    assert cf.check_macho(tmp_path, (14, 0), "ppc")[1] == ["no macOS architecture 'ppc'"]


# ── CLI ─────────────────────────────────────────────────────────────────

def test_cli_checks_the_macos_app(tmp_path, monkeypatch, capsys):
    seen = {}
    monkeypatch.setattr(cf, "check_macho",
                        lambda path, macos, arch: (seen.update(path=path, macos=macos,
                                                               arch=arch), (["r"], []))[1])
    assert cf.main(["macho", str(tmp_path / "MeManga.app"), "--macos", "13.0",
                    "--arch", "x86_64"]) == 0
    assert seen == {"path": tmp_path / "MeManga.app", "macos": (13, 0), "arch": "x86_64"}
    with pytest.raises(SystemExit):
        cf.main(["macho", str(tmp_path / "MeManga.app"), "--macos", "13.0"])  # --arch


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
    # 13.5: the Node binary Playwright bundles needs it (#320).
    assert cells["macos-x64"]["macos_min"] == "13.5"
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


def test_macos_app_is_checked_against_the_macos_floor_before_packaging():
    steps = _job()["steps"]
    check = _index(steps, "Check the macOS app needs no newer macOS than its floor")
    step = steps[check]
    assert step["if"] == "runner.os == 'macOS'"
    assert step["env"] == {"MACOS_FLOOR": "${{ matrix.macos_min }}",
                           "TARGET_ARCH": "${{ matrix.target_arch }}"}
    run = " ".join(step["run"].replace("\\\n", " ").split())
    assert run == ('python packaging/check_floors.py macho '
                   'release/MeManga.app '
                   '--macos "$MACOS_FLOOR" --arch "$TARGET_ARCH"')
    # On the app as it was built, before its Info.plist is written.
    assert (_index(steps, "Verify macOS artifact architecture") < check
            < _index(steps, "Package macOS app bundle (MeManga.app)"))
    cells = [c for c in _job()["strategy"]["matrix"]["include"] if "macos_min" in c]
    assert sorted(c["target_arch"] for c in cells) == sorted(cf.CPU_TYPES)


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
