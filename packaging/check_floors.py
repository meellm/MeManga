#!/usr/bin/env python3
"""Compatibility floors of the desktop build (issue #320).

The release downloads must run on older systems, not only on the newest
ones. A frozen app needs at least the system the build used and that every
bundled wheel declares. So the build is held to fixed floors:

    Linux    glibc 2.31 (Debian 11, Ubuntu 20.04 and later)
    macOS    14.0 on Apple silicon, 13.0 on Intel

Two checks, both run by .github/workflows/desktop-build.yml:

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

Exits 1 with the reasons on any problem. Pure stdlib, plus objdump for
`elf`.
"""

from __future__ import annotations

import argparse
import os
import re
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
    args = parser.parse_args(argv)
    try:
        if args.cmd == "wheels":
            report, problems = check_wheels(
                glibc=parse_version(args.glibc) if args.glibc else None,
                macos=parse_version(args.macos) if args.macos else None)
        else:
            report, problems = check_elf(args.path, parse_version(args.glibc))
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
