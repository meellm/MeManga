#!/usr/bin/env python3
"""
MeManga RELEASE build — end-user app.

    python build_app.py

Output:
    release/MeManga/MeManga.exe   (Windows; plus _internal/)
    release/MeManga/MeManga       (Linux; plus _internal/)
    release/MeManga.app           (macOS; finished and signed by
                                   packaging/macos_app.py and the release
                                   workflow)
    release/THIRD_PARTY_NOTICES.txt  (build record; not part of the app)

This produces the app that ships on the GitHub release page:
    - No console window (clean double-click on Windows)
    - GUI only — no separate CLI .exe
    - One folder (on macOS the app bundle), not UPX-compressed, so
      nothing is unpacked at the start and the LGPL components (Qt,
      PySide6, Shiboken6, img2pdf) stay separate files users can replace
      (issue #381). The release workflow archives the folder as .zip /
      .tar.gz and puts the bundle on a disk image.
    - On first launch the app downloads Playwright's Firefox driver
      under the user's local %APPDATA% (~80 MB, one-time) so we
      don't have to bundle 200 MB of browser into every download.

If you want a dev build with the console + tracebacks, run
`python build.py` instead.

    python build_app.py --no-install

builds from the packages already installed instead of reinstalling the
pinned ones first. The notices' LGPL section points users here to build
with a modified component, which a reinstall would overwrite (issue #381).
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path


# Force UTF-8 on stdout/stderr so the unicode glyphs we print (→ ✓ ✗ —)
# don't crash on Windows CI runners, whose default stdout encoding is
# cp1252 and explodes with UnicodeEncodeError on those characters.
# Safe to call on any platform — reconfigure exists since Python 3.7
# and a no-op when the stream is already UTF-8 (macOS, Linux).
# Line buffering keeps our own lines in order with the output of the
# tools we run, which goes straight to the same log.
try:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    # Stream isn't a TextIOWrapper (rare; some test runners) — skip.
    pass


ROOT = Path(__file__).resolve().parent
PACKAGING = ROOT / "packaging"
SPEC = PACKAGING / "memanga-release.spec"
BUILD_TMP = ROOT / "build"
DIST_TMP = ROOT / "dist"

# Final binary lands here. A dedicated subdirectory avoids the
# macOS / Windows case-insensitive filesystem trap where a
# repo-root file called `MeManga` collides with the lowercase
# `memanga/` source directory and Path.unlink() fails with EPERM
# trying to remove what is actually a directory.
RELEASE_DIR = ROOT / "release"
# Written by the release spec next to the binary; see
# packaging/third_party_notices.py. It is a build gate and record, kept out
# of the app itself.
NOTICES = "THIRD_PARTY_NOTICES.txt"
NOTICES_TOOL = PACKAGING / "third_party_notices.py"
# The same one-folder build (issue #381) is an app bundle on macOS.
MACOS = platform.system() == "Darwin"
# Lines of a failed tool's output printed again under the failure, so the
# cause stands next to it at the end of a long CI log.
TAIL_LINES = 40


def install_dependencies() -> bool:
    """Install deps for the release build.

    Release builds install from `requirements/build.txt`, generated from
    pyproject.toml with exact pins and hashes for every direct and
    transitive dependency, PyInstaller included, so that the binary we
    ship from GitHub Actions today and the one you can rebuild from the
    same tag in six months use IDENTICAL package versions. Every row
    must carry a hash and only wheels are installed, so no package is
    built from source with build tools the lock does not pin, and every
    row is reinstalled, so a copy already installed is replaced by the
    hash-checked download (#316).
    """
    print("=== Installing dependencies ===")
    name = "requirements/build.txt"
    lock = ROOT / name
    if not lock.exists():
        print(f"  ! {name} missing — regenerate it with:")
        print("  !   python scripts/lock_dependencies.py")
        return False
    print(f"  → installing from {name} (pinned for reproducible build)")
    r = subprocess.run(
        [sys.executable, "-m", "pip", "install",
         "--require-hashes", "--only-binary", ":all:", "--force-reinstall",
         "-r", str(lock), "--no-deps", "-q"],
    )
    if r.returncode != 0:
        print(f"  ! pip install -r {name} failed")
        return False
    print(f"  ✓ {name}")
    return True


def verify_imports() -> bool:
    print("\n=== Verifying imports ===")
    modules = [
        "img2pdf", "PIL", "bs4", "cloudscraper", "pikepdf",
        "yaml", "PySide6", "certifi", "requests", "rich", "playwright",
        "playwright_stealth",
    ]
    missing = []
    for mod in modules:
        try:
            __import__(mod)
            print(f"  ✓ {mod}")
        except ImportError:
            print(f"  ✗ {mod}")
            missing.append(mod)
    if missing:
        print(f"\nMissing: {' '.join(missing)} — run `pip install -r requirements/build.txt`")
        return False
    return True


def run_pyinstaller() -> bool:
    layout = "app bundle" if MACOS else "one-folder"
    print(f"\n=== Building release (PyInstaller, {layout}, no console) ===")
    if not SPEC.exists():
        print(f"  ! spec missing: {SPEC}")
        return False
    cmd = [
        sys.executable, "-m", "PyInstaller",
        str(SPEC),
        "--noconfirm",
        "--clean",
        "--distpath", str(DIST_TMP),
        "--workpath", str(BUILD_TMP),
    ]
    code, tail = run_logged(cmd)
    if code != 0:
        print_tail("PyInstaller", code, tail)
    return code == 0


def run_logged(cmd: list[str], tail_lines: int = TAIL_LINES) -> tuple[int, list[str]]:
    """Run ``cmd`` with its output passed through as it comes (stderr
    merged into stdout) and return its exit code and last ``tail_lines``
    lines."""
    sys.stdout.flush()
    sys.stderr.flush()
    tail: deque[str] = deque(maxlen=tail_lines)
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace") as proc:
        for line in proc.stdout or ():
            sys.stdout.write(line)
            tail.append(line.rstrip("\r\n"))
    sys.stdout.flush()
    return proc.returncode, list(tail)


def print_tail(tool: str, code: int, tail: list[str]) -> None:
    """Print the last lines of a failed tool's output under a heading."""
    print(f"\n! {tool} exited with code {code}; the end of its output:")
    for line in tail:
        print(f"  | {line}")


def _exe_name() -> str:
    return "MeManga.exe" if platform.system() == "Windows" else "MeManga"


def _remove(path: Path) -> None:
    # Removing `release/MeManga` is safe even on case-insensitive
    # filesystems: it cannot alias the `memanga/` package directory, they
    # live at different paths. A rerun may find the other layout here (an
    # older one-file binary where the folder goes, or the reverse).
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def collect_artifact() -> Path | None:
    # Windows / Linux: dist/MeManga/ holds the launcher and _internal/.
    # macOS: dist/MeManga.app is made from that folder, which stays behind.
    src = DIST_TMP / ("MeManga.app" if MACOS else "MeManga")
    launcher = Path("Contents", "MacOS", "MeManga") if MACOS else Path(_exe_name())
    if not (src / launcher).is_file():
        print(f"\n! Expected output not found: {src / launcher}")
        return None
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    dest = RELEASE_DIR / src.name
    _remove(dest)
    shutil.move(str(src), str(dest))
    exe = dest / launcher
    try:
        exe.chmod(exe.stat().st_mode | 0o755)
    except Exception:
        pass
    # The release spec writes the third-party notices next to the binary
    # (issue #380) and fails the build when a bundled component has no
    # license text, so a build without them is incomplete. They stay
    # beside the app in release/, never inside it.
    notices_src = DIST_TMP / NOTICES
    if not notices_src.is_file():
        print(f"\n! Third-party notices not found: {notices_src}")
        return None
    notices_dest = RELEASE_DIR / NOTICES
    _remove(notices_dest)
    shutil.move(str(notices_src), str(notices_dest))
    # Sweep PyInstaller scratch dirs — only the release/ output remains.
    for d in (BUILD_TMP, DIST_TMP):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    return dest


def check_bundle(folder: Path) -> bool:
    """The LGPL components must stay separate, unpacked files, the notices
    must list the third-party code inside the bundled libraries, and the
    folder must not carry the notices file (issue #381)."""
    print("\n=== Checking notices and replaceable LGPL files ===")
    r = subprocess.run(
        [sys.executable, str(NOTICES_TOOL), "check-bundle", str(folder),
         "--notices", str(RELEASE_DIR / NOTICES)])
    return r.returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MeManga release build")
    parser.add_argument(
        "--no-install", action="store_true",
        help="build from the packages already installed (e.g. a modified "
             "LGPL component) instead of reinstalling requirements/build.txt")
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    if args.no_install:
        print("=== Skipping dependency install (--no-install) ===")
    elif not install_dependencies():
        return 1
    if not verify_imports():
        return 1
    if not run_pyinstaller():
        print("\n! PyInstaller failed — leaving build/ + dist/ for inspection")
        return 1
    artifact = collect_artifact()
    if not artifact:
        return 1
    # The macOS bundle has its own gate: macos_app.py validate, on the disk
    # image (packaging/macos/check_dmg.sh).
    if not MACOS and not check_bundle(artifact):
        return 1
    files = [f for f in artifact.rglob("*") if f.is_file() and not f.is_symlink()]
    size_mb = sum(f.stat().st_size for f in files) / (1024 * 1024)
    print(f"\n=== Release build complete ===")
    print(f"Output: {artifact}  ({size_mb:.1f} MB)")
    print(f"Notices: {RELEASE_DIR / NOTICES}  (build record, not shipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
