#!/usr/bin/env python3
"""Compatibility floors of the desktop build (issue #320).

The release downloads must run on older systems, not only on the newest
ones. A frozen app needs at least the system the build used and that every
bundled wheel declares. So the build is held to fixed floors:

    Linux    glibc 2.31 (Debian 11, Ubuntu 20.04 and later)
    macOS    14.0 on Apple silicon, 13.5 on Intel

Three checks, all run by .github/workflows/desktop-build.yml:

    python packaging/check_floors.py wheels --glibc 2.31     (Linux)
    python packaging/check_floors.py wheels --macos 14.0     (macOS)
    python packaging/check_floors.py wheels                  (Windows)

before the build. It reads the `Tag:` lines of every installed
distribution's WHEEL file (a manylinux_X_Y tag needs glibc X.Y, a
macosx_X_Y tag macOS X.Y; a wheel works from the lowest of its tags), and
the running interpreter's own floor (the glibc it runs on, or the macOS
it was built for, MACOSX_DEPLOYMENT_TARGET). Linux needs --glibc and
macOS --macos, so a dropped flag fails instead of checking nothing.
Windows wheels carry no version in their tags; the Windows floor is the
installer's MinVersion.

    python packaging/check_floors.py elf release/MeManga --glibc 2.31

after the Linux build. It reads every ELF file in the one-folder app with
`objdump -T` and fails if any needs a GLIBC_ symbol version above the
floor, which is what the downloaded app asks of the user's system.

    python packaging/check_floors.py macho release/MeManga --macos 14.0 --arch arm64

after the macOS build. It reads the minimum macOS (LC_BUILD_VERSION, or
LC_VERSION_MIN_MACOSX of older binaries) of the one-file executable and of
every binary packed inside it, of a universal binary the leg's slice, and
fails if any is above the floor.

Exits 1 with the reasons on any problem. Pure stdlib, plus objdump for
`elf` and PyInstaller's archive reader for `macho`.
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import subprocess
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

# Legacy manylinux tags and the glibc they stand for (PEP 600).
_LEGACY_MANYLINUX = {"manylinux1": (2, 5), "manylinux2010": (2, 12),
                     "manylinux2014": (2, 17)}
_MANYLINUX = re.compile(r"^manylinux_(\d+)_(\d+)_")
_MACOSX = re.compile(r"^macosx_(\d+)_(\d+)_")
_GLIBC_NEED = re.compile(r"\bGLIBC_(\d+(?:\.\d+)+)\b")
ELF_MAGIC = b"\x7fELF"


class FloorError(Exception):
    """The floors could not be checked."""


def parse_version(text: str) -> tuple[int, ...]:
    """(2, 31) for "2.31"; FloorError for anything else."""
    parts = str(text).strip().split(".")
    if not parts or not all(p.isdigit() for p in parts):
        raise FloorError(f"not a version such as 2.31: {text!r}")
    return tuple(int(p) for p in parts)


def show(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def tag_floor(tag: str) -> tuple[str, tuple[int, ...]] | None:
    """("glibc", (2, 28)) or ("macos", (11, 0)) for a wheel tag such as
    cp312-cp312-manylinux_2_28_x86_64; None for a tag without a system
    version (any, win_amd64, musllinux_*). A plain linux_* tag has no floor
    and fails: PyPI accepts no such wheel, so it was built locally."""
    platform = tag.strip().rsplit("-", 1)[-1]
    floors = []
    for plat in platform.split("."):
        m = _MANYLINUX.match(plat)
        if m:
            floors.append(("glibc", (int(m.group(1)), int(m.group(2)))))
            continue
        legacy = plat.split("_", 1)[0]
        if legacy in _LEGACY_MANYLINUX:
            floors.append(("glibc", _LEGACY_MANYLINUX[legacy]))
            continue
        m = _MACOSX.match(plat)
        if m:
            floors.append(("macos", (int(m.group(1)), int(m.group(2)))))
            continue
        if plat.startswith("linux_"):
            raise FloorError(f"wheel tag {tag!r} declares no glibc floor")
    if not floors:
        return None
    kinds = {kind for kind, _ in floors}
    if len(kinds) != 1:
        raise FloorError(f"wheel tag {tag!r} mixes platforms")
    return floors[0][0], min(version for _, version in floors)


def wheel_floors(dists=None) -> dict[str, dict[str, tuple[int, ...]]]:
    """{"glibc": {"name version": (2, 28)}, "macos": {...}} for the
    installed distributions: each one's lowest tag of that platform."""
    dists = metadata.distributions() if dists is None else dists
    out: dict[str, dict[str, tuple[int, ...]]] = {"glibc": {}, "macos": {}}
    for dist in dists:
        wheel = dist.read_text("WHEEL")
        if not wheel:
            continue
        label = f"{dist.metadata['Name']} {dist.version}"
        lowest: dict[str, tuple[int, ...]] = {}
        for line in wheel.splitlines():
            if not line.startswith("Tag:"):
                continue
            floor = tag_floor(line.split(":", 1)[1])
            if floor is None:
                continue
            kind, version = floor
            lowest[kind] = min(version, lowest.get(kind, version))
        for kind, version in lowest.items():
            out[kind][label] = version
    return out


def interpreter_glibc(confstr=None, run=subprocess.run) -> tuple[int, ...]:
    """The glibc the running interpreter uses: the build system's."""
    confstr = getattr(os, "confstr", None) if confstr is None else confstr
    text = ""
    if confstr is not None:
        try:
            text = confstr("CS_GNU_LIBC_VERSION") or ""
        except (OSError, ValueError):
            text = ""
    m = re.fullmatch(r"glibc (\d+(?:\.\d+)+)", text.strip())
    if m:
        return parse_version(m.group(1))
    try:
        result = run(["ldd", "--version"], capture_output=True, text=True)
    except OSError as exc:
        raise FloorError(f"cannot read the glibc version: {exc}") from None
    first = (result.stdout or result.stderr or "").splitlines()[:1]
    m = re.search(r"(\d+\.\d+)\s*$", first[0]) if first else None
    if not m:
        raise FloorError("cannot read the glibc version from `ldd --version`")
    return parse_version(m.group(1))


def interpreter_macos(get_var=sysconfig.get_config_var) -> tuple[int, ...]:
    """The oldest macOS the running interpreter was built for."""
    target = get_var("MACOSX_DEPLOYMENT_TARGET")
    if not target:
        raise FloorError("the interpreter names no MACOSX_DEPLOYMENT_TARGET")
    return parse_version(target)


def over_floor(found: dict[str, tuple[int, ...]], limit: tuple[int, ...],
               what: str) -> list[str]:
    return [f"{label} needs {what} {show(version)}, above the floor {show(limit)}"
            for label, version in sorted(found.items()) if version > limit]


def check_wheels(*, glibc=None, macos=None, platform=sys.platform, dists=None,
                 interpreter=None) -> tuple[list[str], list[str]]:
    """(report lines, problems) for the installed wheels and the
    interpreter. `interpreter` maps "glibc"/"macos" to the interpreter's
    floor; by default it is read from the running Python."""
    if platform.startswith("linux") and glibc is None:
        return [], ["the Linux build needs --glibc (its floor)"]
    if platform == "darwin" and macos is None:
        return [], ["the macOS build needs --macos (its floor)"]
    floors = wheel_floors(dists)
    report, problems = [], []
    for kind, limit, what, read in (
            ("glibc", glibc, "glibc", interpreter_glibc),
            ("macos", macos, "macOS", interpreter_macos)):
        if limit is None:
            continue
        found = dict(floors[kind])
        own = (interpreter or {}).get(kind) or read()
        found[f"the Python {sys.version.split()[0]} interpreter"] = own
        top = max(found.values())
        setters = sorted(label for label, v in found.items() if v == top)
        report.append(f"{what} floor {show(limit)}: highest need {show(top)} "
                      f"({', '.join(setters)}); {len(found)} checked")
        problems += over_floor(found, limit, what)
    if glibc is None and macos is None:
        report.append(f"no floor to check from wheel tags on {platform}")
    return report, problems


def is_elf(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(4) == ELF_MAGIC
    except OSError:
        return False


def glibc_needs(objdump_text: str) -> set[tuple[int, ...]]:
    """The numbered GLIBC_ versions in `objdump -T` output (GLIBC_PRIVATE
    and GLIBCXX_ are not glibc versions)."""
    return {parse_version(v) for v in _GLIBC_NEED.findall(objdump_text)}


def check_elf(root, glibc, run=subprocess.run) -> tuple[list[str], list[str]]:
    """(report lines, problems) for every ELF file under `root`."""
    root = Path(root)
    if not root.is_dir():
        return [], [f"{root} is not a folder"]
    files = sorted(p for p in root.rglob("*")
                   if p.is_file() and not p.is_symlink() and is_elf(p))
    if not files:
        return [], [f"{root} holds no ELF file"]
    problems, highest = [], {}
    for path in files:
        try:
            result = run(["objdump", "-T", str(path)], capture_output=True, text=True,
                         errors="replace")
        except OSError as exc:
            return [], [f"objdump could not run: {exc}"]
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0 and "not a dynamic object" not in output:
            problems.append(f"objdump -T failed on {path.relative_to(root)}: "
                            f"{output.strip()[:200]}")
            continue
        needs = glibc_needs(result.stdout or "")
        if needs:
            highest[path.relative_to(root).as_posix()] = max(needs)
    problems += over_floor(highest, glibc, "glibc")
    top = max(highest.values(), default=())
    setters = sorted(label for label, v in highest.items() if v == top)
    report = [f"glibc floor {show(glibc)}: {len(files)} ELF files, highest need "
              f"{show(top) if top else 'none'}"
              + (f" ({', '.join(setters[:5])}{', ...' if len(setters) > 5 else ''})"
                 if setters else "")]
    return report, problems


# ── Mach-O: the macOS each built binary asks for ────────────────────────

_MH_MAGIC_64, _MH_MAGIC = 0xFEEDFACF, 0xFEEDFACE
_FAT_MAGIC, _FAT_MAGIC_64 = 0xCAFEBABE, 0xCAFEBABF
_LC_VERSION_MIN_MACOSX, _LC_BUILD_VERSION = 0x24, 0x32
_PLATFORM_MACOS = 1
# Java class files share the fat magic; a real fat file has a few slices.
_MAX_FAT_ARCHES = 16
# Mach-O CPU types of the two macOS legs.
CPU_TYPES = {"x86_64": 0x01000007, "arm64": 0x0100000C}


def _decode_version(packed: int) -> tuple[int, int, int]:
    """X.Y.Z from the Mach-O encoding xxxx.yy.zz (one nibble pair each)."""
    return packed >> 16, (packed >> 8) & 0xFF, packed & 0xFF


def _three(version: tuple[int, ...]) -> tuple[int, ...]:
    """`version` as X.Y.Z, so 14.0 and 14.0.0 compare equal."""
    return (tuple(version) + (0, 0, 0))[:3] if len(version) < 3 else tuple(version)


def _thin_macos_min(data: bytes, start: int = 0) -> tuple[int, ...] | None:
    """The minimum macOS of the thin Mach-O image at `start`: its
    LC_BUILD_VERSION (platform macOS) or LC_VERSION_MIN_MACOSX. None when
    it is not a Mach-O image or names no macOS version."""
    if len(data) < start + 28:
        return None
    for order in ("<", ">"):
        (magic,) = struct.unpack_from(order + "I", data, start)
        if magic in (_MH_MAGIC_64, _MH_MAGIC):
            break
    else:
        return None
    _, _, _, ncmds, _, _ = struct.unpack_from(order + "6I", data, start + 4)
    offset = start + (32 if magic == _MH_MAGIC_64 else 28)
    found = None
    for _ in range(ncmds):
        if len(data) < offset + 8:
            raise FloorError("a Mach-O load command runs past the end of the file")
        cmd, size = struct.unpack_from(order + "2I", data, offset)
        if size < 8:
            raise FloorError("a Mach-O load command has a bad size")
        if cmd == _LC_BUILD_VERSION and len(data) >= offset + 12:
            platform, minos = struct.unpack_from(order + "2I", data, offset + 8)
            if platform == _PLATFORM_MACOS:
                found = _decode_version(minos)
        elif cmd == _LC_VERSION_MIN_MACOSX and len(data) >= offset + 12:
            (version,) = struct.unpack_from(order + "I", data, offset + 8)
            found = found or _decode_version(version)
        offset += size
    return found


def macos_min(data: bytes, arch: str | None = None) -> tuple[int, ...] | None:
    """The minimum macOS of a thin Mach-O file, or of a universal file's
    `arch` slice (the one the leg runs; every slice when `arch` is None or
    the file has no such slice); None for other files."""
    if len(data) < 8:
        return None
    magic, count = struct.unpack_from(">2I", data, 0)
    if magic in (_FAT_MAGIC, _FAT_MAGIC_64) and 0 < count <= _MAX_FAT_ARCHES:
        entry, fmt = (20, ">2I2I") if magic == _FAT_MAGIC else (32, ">2I2Q")
        slices = []
        for i in range(count):
            if len(data) < 8 + (i + 1) * entry:
                raise FloorError("a universal Mach-O header runs past the end of the file")
            cputype, _, offset, _ = struct.unpack_from(fmt, data, 8 + i * entry)
            slices.append((cputype, offset))
        wanted = [s for s in slices if arch and s[0] == CPU_TYPES.get(arch)] or slices
        mins = [m for _, offset in wanted if (m := _thin_macos_min(data, offset))]
        return max(mins) if mins else None
    return _thin_macos_min(data)


def archive_members(path: Path) -> list[tuple[str, bytes]] | None:
    """(name, bytes) of every binary and data file a PyInstaller one-file
    executable packs inside; None when `path` is no such executable."""
    from PyInstaller.archive.readers import ArchiveReadError, CArchiveReader
    try:
        archive = CArchiveReader(str(path))
    except (ArchiveReadError, OSError, struct.error):
        return None
    return [(name, archive.extract(name)) for name, entry in sorted(archive.toc.items())
            if entry[-1] in ("b", "x")]


def check_macho(root, macos, arch=None, members=None) -> tuple[list[str], list[str]]:
    """(report lines, problems) for every Mach-O file of the built macOS
    app, which is the PyInstaller one-file executable: the file itself and
    every binary packed inside it (of a universal one, the `arch` slice).
    `members` reads the packed files (archive_members by default, which
    needs PyInstaller, as the build environment has)."""
    root = Path(root)
    if arch is not None and arch not in CPU_TYPES:
        return [], [f"no macOS architecture {arch!r}"]
    macos = _three(macos)
    if not root.is_file():
        return [], [f"{root} is not a file"]
    try:
        packed = (members or archive_members)(root)
    except ImportError as exc:
        return [], [f"cannot read the packed files without PyInstaller: {exc}"]
    if not packed:
        # Fail closed: the bootloader alone says nothing about the
        # libraries the app unpacks and loads.
        return [], [f"{root} is not a PyInstaller one-file executable with packed files"]
    files = [(root.name, root.read_bytes())]
    files += [(f"{root.name}/{name}", data) for name, data in packed]
    highest = {}
    for label, data in files:
        found = macos_min(data, arch)
        if found is not None:
            highest[label] = _three(found)
        elif data[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
            return [], [f"{label} is a Mach-O file that names no minimum macOS"]
    if root.name not in highest:
        return [], [f"{root} is not a Mach-O executable that names its minimum macOS"]
    count = len(highest)
    problems = over_floor(highest, macos, "macOS")
    top = max(highest.values())
    setters = sorted(label for label, v in highest.items() if v == top)
    report = [f"macOS floor {show(macos)}: {count} Mach-O files, highest need {show(top)}"
              f" ({', '.join(setters[:5])}{', ...' if len(setters) > 5 else ''})"]
    return report, problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the desktop build against its compatibility floors.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wheels", help="the installed wheels and the interpreter")
    w.add_argument("--glibc", help="the Linux floor, e.g. 2.31")
    w.add_argument("--macos", help="the macOS floor, e.g. 14.0")
    e = sub.add_parser("elf", help="every ELF file of the built Linux app")
    e.add_argument("path", type=Path, help="the one-folder app")
    e.add_argument("--glibc", required=True, help="the Linux floor, e.g. 2.31")
    m = sub.add_parser("macho", help="every Mach-O file of the built macOS app")
    m.add_argument("path", type=Path, help="the one-file executable or the .app")
    m.add_argument("--macos", required=True, help="the macOS floor, e.g. 14.0")
    m.add_argument("--arch", choices=tuple(CPU_TYPES), required=True,
                   help="the leg's architecture (the slice of a universal binary)")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "wheels":
            report, problems = check_wheels(
                glibc=parse_version(args.glibc) if args.glibc else None,
                macos=parse_version(args.macos) if args.macos else None)
        elif args.cmd == "elf":
            report, problems = check_elf(args.path, parse_version(args.glibc))
        else:
            report, problems = check_macho(args.path, parse_version(args.macos), args.arch)
    except FloorError as exc:
        report, problems = [], [str(exc)]
    for line in report:
        print(line)
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1
    print("OK: within the compatibility floors")
    return 0


if __name__ == "__main__":
    sys.exit(main())
