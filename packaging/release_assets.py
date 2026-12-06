#!/usr/bin/env python3
"""Assemble the files of a GitHub release (issue #320).

The release job of .github/workflows/release.yml downloads every MeManga-*
artifact of the desktop build into one folder, then runs

    python3 packaging/release_assets.py assemble --artifacts artifacts --release release

which
- copies every downloaded file into the release folder (a new or empty
  folder), failing when two artifacts hold a file of the same name;
- checks that the folder holds exactly RELEASE_ASSETS: a missing download,
  or any other file (a notices file, a macOS .zip, a stray build output),
  fails the release before anything is published;
- writes SHA256SUMS next to them: one "<sha256>  <name>" line per asset,
  sorted by the bytes of the name (the order of `LC_ALL=C sort`), as
  `sha256sum` writes it, so `sha256sum -c SHA256SUMS` checks a download.

The release job then attests the assets listed in SHA256SUMS, renders the
Homebrew cask from it (packaging/homebrew/render_cask.py) and publishes the
folder. The names carry no version, so the
releases/latest/download/<name> links keep working.

Pure stdlib, so the unit tests run it on any system.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

SUMS_NAME = "SHA256SUMS"

# Every file a release publishes besides SHA256SUMS, as desktop-build.yml
# uploads them: the build job's portable archives, Windows installer and
# macOS disk images, the linux-packages job's AppImages and .debs, and the
# sandbox-packages job's Flatpak bundles and snaps.
RELEASE_ASSETS = (
    "MeManga-windows-x64.zip",
    "MeManga-windows-x64-setup.exe",
    "MeManga-macos-arm64.dmg",
    "MeManga-macos-x64.dmg",
    "MeManga-linux-x64.tar.gz",
    "MeManga-linux-arm64.tar.gz",
    "MeManga-linux-x86_64.AppImage",
    "MeManga-linux-aarch64.AppImage",
    "MeManga-linux-amd64.deb",
    "MeManga-linux-arm64.deb",
    "MeManga-linux-x86_64.flatpak",
    "MeManga-linux-aarch64.flatpak",
    "MeManga-linux-amd64.snap",
    "MeManga-linux-arm64.snap",
)


class AssetError(Exception):
    """The release folder is not the expected set of downloads."""


def c_sorted(names) -> list[str]:
    """`names` in the order of `LC_ALL=C sort`: by their bytes."""
    return sorted(names, key=lambda name: name.encode("utf-8"))


def flatten(artifacts: Path, release: Path) -> list[str]:
    """Copy every file under `artifacts` into `release` (new or empty);
    returns the copied names. Two files of the same name fail."""
    artifacts, release = Path(artifacts), Path(release)
    if not artifacts.is_dir():
        raise AssetError(f"{artifacts} is not a folder")
    if release.exists() and (not release.is_dir() or any(release.iterdir())):
        raise AssetError(f"{release} must be a new or empty folder")
    release.mkdir(parents=True, exist_ok=True)
    sources: dict[str, Path] = {}
    for path in sorted(artifacts.rglob("*")):
        if path.is_symlink():
            raise AssetError(f"{path} is a symbolic link, not a download")
        if not path.is_file():
            continue
        if path.name in sources:
            raise AssetError(f"two artifacts hold {path.name}: {sources[path.name]} and {path}")
        sources[path.name] = path
    for name, path in sources.items():
        shutil.copy2(path, release / name)
    return c_sorted(sources)


def check(release: Path, expected=RELEASE_ASSETS) -> None:
    """`release` holds exactly the `expected` files, none of them empty."""
    release = Path(release)
    entries = {path.name: path for path in release.iterdir()}
    folders = c_sorted(n for n, p in entries.items() if not p.is_file() or p.is_symlink())
    if folders:
        raise AssetError(f"{release} holds more than plain files: {', '.join(folders)}")
    missing = c_sorted(set(expected) - set(entries))
    extra = c_sorted(set(entries) - set(expected))
    problems = []
    if missing:
        problems.append(f"missing: {', '.join(missing)}")
    if extra:
        problems.append(f"not expected: {', '.join(extra)}")
    if problems:
        raise AssetError(f"{release} is not the release asset set ({'; '.join(problems)})")
    empty = c_sorted(n for n, p in entries.items() if p.stat().st_size == 0)
    if empty:
        raise AssetError(f"empty release assets: {', '.join(empty)}")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sums_text(release: Path, names=RELEASE_ASSETS) -> str:
    """The SHA256SUMS text of `names` in `release`, as `sha256sum` writes
    it ("<hash>  <name>", text mode), in `LC_ALL=C` order."""
    release = Path(release)
    return "".join(f"{sha256(release / name)}  {name}\n" for name in c_sorted(names))


def assemble(artifacts: Path, release: Path, expected=RELEASE_ASSETS) -> Path:
    """Flatten, check the set and write SHA256SUMS; returns its path."""
    if SUMS_NAME in expected:
        raise AssetError(f"{SUMS_NAME} is written here, not downloaded")
    flatten(artifacts, release)
    check(release, expected)
    sums = Path(release) / SUMS_NAME
    sums.write_text(sums_text(release, expected), encoding="utf-8", newline="\n")
    return sums


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Assemble the files of a release.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("assemble", help="flatten the artifacts, check them, write SHA256SUMS")
    a.add_argument("--artifacts", type=Path, required=True,
                   help="the downloaded MeManga-* artifacts")
    a.add_argument("--release", type=Path, required=True,
                   help="a new or empty folder for the release files")
    args = parser.parse_args(argv)
    try:
        sums = assemble(args.artifacts, args.release)
    except (AssetError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(sums.read_text(encoding="utf-8"), end="")
    print(f"wrote {sums} ({len(RELEASE_ASSETS)} assets)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
