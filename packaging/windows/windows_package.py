#!/usr/bin/env python3
"""Windows downloads for the MeManga release build (issue #320).

`build_app.py` leaves the one-folder app in release/MeManga (MeManga.exe and
_internal/). This script turns it into the two Windows downloads:

    python packaging/windows/windows_package.py zip \\
        --app release/MeManga --out MeManga-windows-x64.zip
    python packaging/windows/windows_package.py installer \\
        --app release/MeManga --out-dir .
    python packaging/windows/windows_package.py version

`zip` writes the portable download: the folder inside the archive is named
after the archive (MeManga-windows-x64/MeManga.exe and _internal/), so it
extracts to one folder. `installer` compiles packaging/windows/memanga.iss
with Inno Setup's ISCC into MeManga-windows-x64-setup.exe. ISCC is found
through the ISCC environment variable, then PATH, then the default Inno
Setup 7 and 6 install folders. The script requires Inno Setup 6.3 or
later itself (see the guard at its top).

Pure stdlib; `zip` and the ISCC command are platform-independent and unit
tested on every CI platform. Compiling needs ISCC, so on Windows only.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
ISS = HERE / "memanga.iss"
LAUNCHER = "MeManga.exe"
# OutputBaseFilename in memanga.iss.
SETUP_NAME = "MeManga-windows-x64-setup.exe"
INNO_FOLDERS = ("Inno Setup 7", "Inno Setup 6")


class PackagingError(Exception):
    """The Windows download could not be made."""


def _version_resource():
    """packaging/version_resource.py, which owns the numeric file version."""
    spec = importlib.util.spec_from_file_location(
        "memanga_version_resource", HERE.parent / "version_resource.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source_version(root: Path = ROOT) -> str:
    """`__version__` from memanga/__init__.py, the version the app shows."""
    init = Path(root) / "memanga" / "__init__.py"
    for line in init.read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise PackagingError(f"{init} declares no __version__")


def _check_app(app_dir: Path) -> None:
    if not (app_dir / LAUNCHER).is_file():
        raise PackagingError(f"{app_dir} has no {LAUNCHER} (not the one-folder build)")


def make_zip(app_dir, out) -> Path:
    """Write the portable .zip of the one-folder app at `app_dir` to `out`,
    under a folder named after the archive. Entries are sorted, so the same
    files give the same listing."""
    app_dir, out = Path(app_dir), Path(out)
    _check_app(app_dir)
    if out.suffix.lower() != ".zip":
        raise PackagingError(f"{out} is not a .zip path")
    top = out.stem
    paths = sorted(app_dir.rglob("*"), key=lambda p: p.relative_to(app_dir).as_posix())
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(app_dir, top + "/")
        for path in paths:
            arcname = f"{top}/{path.relative_to(app_dir).as_posix()}"
            if path.is_dir():
                zf.write(path, arcname + "/")
            else:
                zf.write(path, arcname)
    os.replace(tmp, out)
    return out


def find_iscc(environ=None, which=shutil.which) -> Path | None:
    """The Inno Setup command-line compiler, or None."""
    environ = os.environ if environ is None else environ
    override = environ.get("ISCC")
    if override:
        return Path(override)
    found = which("ISCC")
    if found:
        return Path(found)
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = environ.get(var)
        if not base:
            continue
        for folder in INNO_FOLDERS:
            candidate = Path(base) / folder / "ISCC.exe"
            if candidate.is_file():
                return candidate
    return None


def iscc_command(iscc, *, version: str, app_dir, out_dir, script=ISS) -> list[str]:
    """argv that compiles the installer. Paths are absolute: ISCC resolves
    relative paths against the script's folder. AppFileVersion is the
    numeric form of the version (the setup's version resource)."""
    return [
        str(iscc),
        f"/DAppVersion={version}",
        f"/DAppFileVersion={_version_resource().file_version(version)}",
        f"/DAppSourceDir={Path(app_dir).resolve()}",
        f"/DOutputDir={Path(out_dir).resolve()}",
        str(Path(script).resolve()),
    ]


def build_installer(app_dir, out_dir, *, version: str | None = None, iscc=None,
                    run=subprocess.run, environ=None) -> Path:
    """Compile MeManga-windows-x64-setup.exe into `out_dir` and return it."""
    app_dir, out_dir = Path(app_dir), Path(out_dir)
    _check_app(app_dir)
    iscc = iscc or find_iscc(environ)
    if iscc is None:
        raise PackagingError(
            "Inno Setup's ISCC.exe was not found (ISCC environment variable, PATH, "
            "Program Files\\Inno Setup 7 or 6); install Inno Setup 6.3 or later")
    out_dir.mkdir(parents=True, exist_ok=True)
    setup = out_dir / SETUP_NAME
    if setup.exists():
        setup.unlink()
    cmd = iscc_command(iscc, version=version or source_version(), app_dir=app_dir,
                       out_dir=out_dir)
    print("+ " + " ".join(cmd), flush=True)
    result = run(cmd)
    if result.returncode != 0:
        raise PackagingError(f"ISCC failed with exit code {result.returncode}")
    if not setup.is_file():
        raise PackagingError(f"ISCC wrote no {setup}")
    return setup


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Make the MeManga Windows downloads.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    z = sub.add_parser("zip", help="write the portable .zip of the one-folder app")
    z.add_argument("--app", required=True, type=Path, help="the one-folder app")
    z.add_argument("--out", required=True, type=Path, help="the .zip to write")
    i = sub.add_parser("installer", help=f"compile {SETUP_NAME} with Inno Setup")
    i.add_argument("--app", required=True, type=Path, help="the one-folder app")
    i.add_argument("--out-dir", required=True, type=Path,
                   help=f"folder to write {SETUP_NAME} to")
    i.add_argument("--version", help="AppVersion; default: memanga/__init__.py")
    sub.add_parser("version", help="print the version the installer gets by default")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "version":
            print(source_version())
        elif args.cmd == "zip":
            print(f"wrote {make_zip(args.app, args.out)}")
        else:
            print(f"wrote {build_installer(args.app, args.out_dir, version=args.version)}")
    except PackagingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
