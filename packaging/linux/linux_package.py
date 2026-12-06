#!/usr/bin/env python3
"""Linux AppImage, .deb, Flatpak and snap downloads for the MeManga release
build (issue #320).

The build job of .github/workflows/desktop-build.yml makes the one-folder
app (MeManga and _internal/) in Debian 11, so it needs glibc 2.31 or later,
and ships it as MeManga-linux-<arch>.tar.gz. Its linux-packages job unpacks
that tarball and makes the other two Linux downloads from the same files:

    python3 packaging/linux/linux_package.py appimage \\
        --app MeManga-linux-x64 --arch x86_64 --out MeManga-linux-x86_64.AppImage
    python3 packaging/linux/linux_package.py deb \\
        --app MeManga-linux-x64 --arch amd64 --out MeManga-linux-amd64.deb
    python3 packaging/linux/linux_package.py metainfo --out <file>

Its flatpak-packages and snap-packages jobs make the Flatpak bundle and
the snap the same way:

    python3 packaging/linux/linux_package.py flatpak \\
        --app MeManga-linux-x64 --arch x86_64 --out MeManga-linux-x86_64.flatpak \\
        --work <new dir>
    sudo python3 packaging/linux/linux_package.py snap \\
        --app MeManga-linux-x64 --arch amd64 --out MeManga-linux-amd64.snap \\
        --work <new dir>

`appimage` stages an AppDir (AppRun, the desktop entry and icon at its
top, the app in usr/lib/memanga, the icons and AppStream metadata in
usr/share) and packs it with appimagetool and the static type 2 runtime,
so the AppImage needs no libfuse2 on the user's system. Both tools are
downloaded from their GitHub releases and checked against the SHA256
below before they run.

`deb` stages /opt/MeManga (the app), /usr/bin/memanga-desktop, the desktop
entry, icons, AppStream metadata and the copyright file, writes
DEBIAN/control and builds the package with dpkg-deb. It has no maintainer
scripts: the triggers of desktop-file-utils and hicolor-icon-theme refresh
the menu and icon caches.

`flatpak` stages flatpak/io.github.meellm.MeManga.yml and its payload/
(the app, the memanga-desktop command, usr/share and LICENSE) and runs
flatpak-builder with the org.freedesktop.Platform runtime from Flathub,
then flatpak build-bundle. Nothing is built from source: the bundle holds
the tarball's files, so it is shipped on the release page, not on
Flathub. `snap` fills in snap/snapcraft.yaml.in (core24, strict), stages
the app in lib/memanga and runs snapcraft pack --destructive-mode, which
adds the system libraries the app and its browsers need. snapcraft writes
the package inside the work dir, from where it is moved to --out. The snap
is installed with snap install --dangerous, not from the Snap Store.

The version is __version__ from memanga/__init__.py, and the release date
is its CHANGELOG.md entry ("## [<version>] - <YYYY-MM-DD>"). A version
without a dated entry fails. The app's launcher must be built for the
architecture asked for.

Pure stdlib. Staging, the control file and the metadata are unit tested;
appimagetool, dpkg-deb, flatpak-builder and snapcraft run on Linux, and
the workflow checks their output (check_appimage.sh, check_deb.sh,
check_deb_debian11.sh, check_deb_debian13.sh, check_flatpak.sh,
check_snap.sh).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

APP_ID = "io.github.meellm.MeManga"
DESKTOP = HERE / f"{APP_ID}.desktop"
METAINFO_TEMPLATE = HERE / f"{APP_ID}.metainfo.xml.in"
ICON_DIR = ROOT / "memanga" / "gui" / "assets" / "icon"
ICON_SIZES = (16, 32, 48, 64, 128, 256, 512)
# The icon at the top of the AppDir (and its .DirIcon).
APPDIR_ICON_SIZE = 256

LAUNCHER = "MeManga"
CONTENTS_DIR = "_internal"
# The command on PATH. `memanga` and `memanga-gui` belong to the PyPI package.
COMMAND = "memanga-desktop"
APPIMAGE_APP_DIR = "usr/lib/memanga"
DEB_APP_DIR = "opt/MeManga"
DEB_PACKAGE = "memanga"

HOMEPAGE = "https://github.com/meellm/MeManga"
THIRD_PARTY_LICENSES = "https://meellm.github.io/MeManga/guide/install#third-party-licenses"
# There is no project email address to name.
MAINTAINER = "meellm <https://github.com/meellm/MeManga/issues>"
SUMMARY = "Keep up with the manga you follow"

# ELF e_machine of the launcher for each architecture name.
ELF_MACHINES = {"x86_64": 62, "aarch64": 183, "amd64": 62, "arm64": 183}
APPIMAGE_ARCHES = ("x86_64", "aarch64")
DEB_ARCHES = ("amd64", "arm64")
FLATPAK_ARCHES = ("x86_64", "aarch64")
# Each snap architecture and its multiarch library folder.
SNAP_ARCHES = {"amd64": "x86_64-linux-gnu", "arm64": "aarch64-linux-gnu"}

FLATPAK_MANIFEST = HERE / "flatpak" / f"{APP_ID}.yml"
# The runtime comes from Flathub; the bundle names it so installing the
# bundle can fetch the runtime.
FLATPAK_REMOTE = "flathub"
FLATPAK_REMOTE_URL = "https://dl.flathub.org/repo/flathub.flatpakrepo"
FLATPAK_BRANCH = "master"
FLATPAK_APP_DIR = "app/lib/memanga"
SNAP_TEMPLATE = HERE / "snap" / "snapcraft.yaml.in"
SNAP_APP_DIR = "lib/memanga"
SNAP_ICON_SIZE = 512

# The system libraries the bundle does not carry: the Qt XCB platform
# plugin's XCB / xkbcommon libraries, OpenGL / EGL, fontconfig and D-Bus.
# Every name exists in Debian 11 and Ubuntu 20.04 and later; none was
# renamed in the 64-bit time_t transition.
DEPENDS = (
    "libc6 (>= 2.31)",
    "libxcb-cursor0", "libxcb-icccm4", "libxcb-image0", "libxcb-keysyms1",
    "libxcb-randr0", "libxcb-render-util0", "libxcb-shape0", "libxcb-sync1",
    "libxcb-xfixes0", "libxcb-xkb1", "libxkbcommon-x11-0",
    "libegl1", "libgl1", "libfontconfig1", "libdbus-1-3",
)
# Libraries of the browsers Playwright downloads on first run (GTK 3 and
# what it brings for Firefox; NSS and GBM, which it does not, for
# Chromium), and a keyring service for the stored logins. The t64 names
# are Debian 13 and Ubuntu 24.04; the others are the older releases.
RECOMMENDS = (
    "libgtk-3-0t64 | libgtk-3-0",
    "libasound2t64 | libasound2",
    "libx11-xcb1",
    "libnss3",
    "libgbm1",
    "gnome-keyring | kwalletmanager",
)

APPIMAGETOOL_VERSION = "1.9.1"
RUNTIME_VERSION = "20251108"
_APPIMAGETOOL_URL = ("https://github.com/AppImage/appimagetool/releases/download/"
                     f"{APPIMAGETOOL_VERSION}/appimagetool-{{arch}}.AppImage")
_RUNTIME_URL = ("https://github.com/AppImage/type2-runtime/releases/download/"
                f"{RUNTIME_VERSION}/runtime-{{arch}}")


class Tool(NamedTuple):
    name: str
    url: str
    sha256: str


def _tools(arch: str, appimagetool: str, runtime: str) -> tuple[Tool, Tool]:
    return (Tool(f"appimagetool-{arch}.AppImage", _APPIMAGETOOL_URL.format(arch=arch),
                 appimagetool),
            Tool(f"runtime-{arch}", _RUNTIME_URL.format(arch=arch), runtime))


# (appimagetool, runtime) for each AppImage architecture.
TOOLS = {
    "x86_64": _tools(
        "x86_64",
        "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
        "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"),
    "aarch64": _tools(
        "aarch64",
        "f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158",
        "00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444"),
}

APPRUN = """\
#!/bin/sh
# Starts the one-folder app inside the AppImage. The AppImage runtime sets
# APPDIR; an extracted squashfs-root run directly uses this file's folder.
HERE="$(dirname "$(readlink -f "$0")")"
exec "${APPDIR:-$HERE}/usr/lib/memanga/MeManga" "$@"
"""

# Runs the launcher by its own path (a symlink would make the command name
# argv[0]), so the window's WM_CLASS is MeManga, the desktop entry's
# StartupWMClass.
COMMAND_SCRIPT = f"""\
#!/bin/sh
# Starts MeManga, installed in /{DEB_APP_DIR}.
exec /{DEB_APP_DIR}/{LAUNCHER} "$@"
"""

# Starts the app inside the Flatpak sandbox, by its own path as above.
FLATPAK_COMMAND_SCRIPT = f"""\
#!/bin/sh
# Starts MeManga, installed in /{FLATPAK_APP_DIR}.
exec /{FLATPAK_APP_DIR}/{LAUNCHER} "$@"
"""

_VERSION = re.compile(r"^[0-9][0-9A-Za-z.+~-]*$")
# snapcraft's rule for a snap version: at most 32 characters.
_SNAP_VERSION = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9:.+~-]{0,30}[a-zA-Z0-9+~])?$")


class PackagingError(Exception):
    """The Linux download could not be made."""


# ── Version and metadata ────────────────────────────────────────────────

def source_version(root: Path = ROOT) -> str:
    """`__version__` from memanga/__init__.py, the version the app shows."""
    init = Path(root) / "memanga" / "__init__.py"
    for line in init.read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            version = line.split("=", 1)[1].strip().strip('"').strip("'")
            if not _VERSION.match(version):
                raise PackagingError(f"{init}: {version!r} is not a release version")
            return version
    raise PackagingError(f"{init} declares no __version__")


def release_date(version: str, root: Path = ROOT) -> str:
    """The date of `version` in CHANGELOG.md, as YYYY-MM-DD."""
    changelog = Path(root) / "CHANGELOG.md"
    pattern = re.compile(rf"^## \[{re.escape(version)}\] - (\S+)\s*$", re.MULTILINE)
    found = pattern.findall(changelog.read_text(encoding="utf-8"))
    if len(found) != 1:
        raise PackagingError(f"{changelog} needs exactly one dated '## [{version}] - "
                             f"YYYY-MM-DD' entry, found {len(found)}")
    try:
        datetime.date.fromisoformat(found[0])
    except ValueError:
        raise PackagingError(f"{changelog}: {found[0]!r} is not a YYYY-MM-DD date "
                             f"for {version}") from None
    return found[0]


def render_metainfo(version: str, date: str, template: Path = METAINFO_TEMPLATE) -> str:
    """The AppStream metadata with the release filled in."""
    if not _VERSION.match(version):
        raise PackagingError(f"{version!r} is not a release version")
    try:
        datetime.date.fromisoformat(date)
    except ValueError:
        raise PackagingError(f"{date!r} is not a YYYY-MM-DD date") from None
    text = Path(template).read_text(encoding="utf-8")
    for placeholder, value in (("@VERSION@", version), ("@DATE@", date)):
        if text.count(placeholder) != 1:
            raise PackagingError(f"{template}: {placeholder} must appear exactly once")
        text = text.replace(placeholder, value)
    left = re.findall(r"@[A-Z_]+@", text)
    if left:
        raise PackagingError(f"{template}: left unfilled: {', '.join(left)}")
    return text


def deb_version(version: str) -> str:
    """The Debian version of a project version: a "-" pre-release suffix
    becomes "~", so 1.0.0-rc.1 sorts before 1.0.0 (and is not read as
    a Debian revision)."""
    if not _VERSION.match(version):
        raise PackagingError(f"{version!r} is not a release version")
    return version.replace("-", "~")


# ── The app ─────────────────────────────────────────────────────────────

def elf_machine(path: Path) -> int:
    """The e_machine field of an ELF file."""
    with open(path, "rb") as f:
        header = f.read(20)
    if len(header) < 20 or header[:4] != b"\x7fELF" or header[5] not in (1, 2):
        raise PackagingError(f"{path} is not an ELF file")
    return struct.unpack("<H" if header[5] == 1 else ">H", header[18:20])[0]


def check_app(app_dir: Path, arch: str) -> None:
    """The one-folder app, with an executable launcher built for `arch`."""
    app_dir = Path(app_dir)
    launcher = app_dir / LAUNCHER
    if not launcher.is_file() or not (app_dir / CONTENTS_DIR).is_dir():
        raise PackagingError(f"{app_dir} has no {LAUNCHER} and {CONTENTS_DIR}/ "
                             "(not the one-folder build)")
    if not os.access(launcher, os.X_OK):
        raise PackagingError(f"{launcher} is not executable")
    machine = elf_machine(launcher)
    if machine != ELF_MACHINES[arch]:
        raise PackagingError(f"{launcher} is built for ELF machine {machine}, not {arch}")


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(mode)


def _copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    dest.chmod(0o644)


def stage_shared(root: Path, version: str, date: str) -> None:
    """The desktop entry, the hicolor icons and the AppStream metadata
    under `root`/usr/share."""
    share = Path(root) / "usr" / "share"
    _copy(DESKTOP, share / "applications" / DESKTOP.name)
    for size in ICON_SIZES:
        _copy(ICON_DIR / f"icon-{size}.png",
              share / "icons" / "hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png")
    _write(share / "metainfo" / f"{APP_ID}.metainfo.xml", render_metainfo(version, date))


def _copy_app(app_dir: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(app_dir, dest, symlinks=True)


# ── AppImage ────────────────────────────────────────────────────────────

def stage_appdir(app_dir: Path, appdir: Path, version: str, date: str) -> None:
    appdir = Path(appdir)
    _copy_app(Path(app_dir), appdir / APPIMAGE_APP_DIR)
    stage_shared(appdir, version, date)
    _copy(DESKTOP, appdir / DESKTOP.name)
    _copy(ICON_DIR / f"icon-{APPDIR_ICON_SIZE}.png", appdir / f"{APP_ID}.png")
    os.symlink(f"{APP_ID}.png", appdir / ".DirIcon")
    _write(appdir / "AppRun", APPRUN, 0o755)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_tool(tool: Tool, dest_dir: Path, opener=urllib.request.urlopen) -> Path:
    """`tool` in `dest_dir`, downloaded unless a copy with its SHA256 is
    there; a download with another SHA256 is deleted and fails."""
    dest_dir = Path(dest_dir)
    dest = dest_dir / tool.name
    if dest.is_file() and sha256(dest) == tool.sha256:
        return dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        with opener(tool.url, timeout=120) as response, open(part, "wb") as out:
            shutil.copyfileobj(response, out)
        got = sha256(part)
        if got != tool.sha256:
            raise PackagingError(f"{tool.url} has SHA256 {got}, expected {tool.sha256}")
        part.chmod(0o755)
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    return dest


def appimagetool_command(appimagetool: Path, runtime: Path, appdir: Path,
                         out: Path) -> list[str]:
    # The tool is an AppImage itself; extract-and-run needs no FUSE. Its
    # own AppStream run is off: check_appimage.sh validates the metadata
    # with appstreamcli.
    return [str(appimagetool), "--appimage-extract-and-run", "--no-appstream",
            "--runtime-file", str(runtime), str(appdir), str(out)]


def build_appimage(app_dir, arch: str, out, *, tools_dir, version: str | None = None,
                   run=subprocess.run, opener=urllib.request.urlopen) -> Path:
    if arch not in APPIMAGE_ARCHES:
        raise PackagingError(f"no AppImage architecture {arch!r}")
    check_app(Path(app_dir), arch)
    version = version or source_version()
    date = release_date(version)
    out = Path(out).resolve()
    appimagetool, runtime = (fetch_tool(t, Path(tools_dir), opener) for t in TOOLS[arch])
    with tempfile.TemporaryDirectory(prefix="memanga-appdir-") as work:
        appdir = Path(work) / "MeManga.AppDir"
        stage_appdir(Path(app_dir), appdir, version, date)
        out.unlink(missing_ok=True)
        # VERSION becomes X-AppImage-Version in the AppImage's desktop entry.
        env = dict(os.environ, ARCH=arch, VERSION=version)
        run(appimagetool_command(appimagetool, runtime, appdir, out), env=env, check=True)
    if not out.is_file():
        raise PackagingError(f"appimagetool wrote no {out}")
    out.chmod(0o755)
    return out


# ── deb ─────────────────────────────────────────────────────────────────

def installed_size_kib(root: Path) -> int:
    """Installed-Size as dpkg-gencontrol counts it: each file's size in
    KiB rounded up, plus 1 for each directory and symlink; DEBIAN/ is not
    installed."""
    total = 0
    for dirpath, dirnames, filenames in os.walk(root):
        if Path(dirpath) == Path(root):
            dirnames[:] = [d for d in dirnames if d != "DEBIAN"]
        for name in dirnames + filenames:
            path = Path(dirpath) / name
            if path.is_symlink() or path.is_dir():
                total += 1
            else:
                total += max(1, math.ceil(path.stat().st_size / 1024))
    return total


def control_text(version: str, arch: str, installed_size: int) -> str:
    if arch not in DEB_ARCHES:
        raise PackagingError(f"no Debian architecture {arch!r}")
    return (
        f"Package: {DEB_PACKAGE}\n"
        f"Version: {deb_version(version)}\n"
        f"Architecture: {arch}\n"
        f"Maintainer: {MAINTAINER}\n"
        f"Installed-Size: {installed_size}\n"
        f"Depends: {', '.join(DEPENDS)}\n"
        f"Recommends: {', '.join(RECOMMENDS)}\n"
        "Section: graphics\n"
        "Priority: optional\n"
        f"Homepage: {HOMEPAGE}\n"
        f"Description: {SUMMARY}\n"
        " MeManga tracks the manga series you follow, downloads new chapters\n"
        " and lets you read them in the app.\n"
        " .\n"
        f" The app is installed in /{DEB_APP_DIR} with the Python and Qt it\n"
        f" runs on. Start it from the menu or with {COMMAND}.\n"
    )


def copyright_text(license_file: Path = ROOT / "LICENSE") -> str:
    """debian/copyright (DEP-5) for MeManga's MIT license, from LICENSE."""
    lines = [line.rstrip() for line in
             Path(license_file).read_text(encoding="utf-8").strip().splitlines()]
    if not lines or lines[0] != "MIT License":
        raise PackagingError(f"{license_file} is not the MIT License")
    found = [(i, m.group(1)) for i, line in enumerate(lines)
             if (m := re.match(r"^Copyright \(c\) (.+)$", line))]
    if len(found) != 1:
        raise PackagingError(f"{license_file} needs one 'Copyright (c) ...' line")
    start, holder = found[0]
    text = lines[start + 1:]
    while text and not text[0]:
        text.pop(0)
    if not text:
        raise PackagingError(f"{license_file} has no license text")
    # DEP-5: each line indented by one space, an empty line as " .".
    body = "\n".join(f" {line}" if line else " ." for line in text)
    return (
        "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n"
        "Upstream-Name: MeManga\n"
        f"Source: {HOMEPAGE}\n"
        "\n"
        "Files: *\n"
        f"Copyright: {holder}\n"
        "License: MIT\n"
        f"Comment: MeManga itself. The app folder /{DEB_APP_DIR} also holds\n"
        " third-party components (Python, Qt for Python, Playwright and others),\n"
        " each under its own license; see\n"
        f" {THIRD_PARTY_LICENSES}\n"
        "\n"
        "License: MIT\n"
        f"{body}\n"
    )


def normalise_modes(root: Path) -> None:
    """0755 for directories and executables, 0644 for other files, as
    dpkg-deb and the installed system expect; symlinks are kept."""
    for dirpath, dirnames, filenames in os.walk(root):
        Path(dirpath).chmod(0o755)
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            path.chmod(0o755 if path.stat().st_mode & 0o111 else 0o644)


def stage_deb(app_dir: Path, root: Path, arch: str, version: str, date: str) -> None:
    root = Path(root)
    _copy_app(Path(app_dir), root / DEB_APP_DIR)
    _write(root / "usr" / "bin" / COMMAND, COMMAND_SCRIPT, 0o755)
    stage_shared(root, version, date)
    _write(root / "usr" / "share" / "doc" / DEB_PACKAGE / "copyright", copyright_text())
    normalise_modes(root)
    _write(root / "DEBIAN" / "control",
           control_text(version, arch, installed_size_kib(root)))
    (root / "DEBIAN").chmod(0o755)


def dpkg_deb_command(root: Path, out: Path) -> list[str]:
    # Files owned by root:root whoever builds it; xz like the archive.
    return ["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(root), str(out)]


def build_deb(app_dir, arch: str, out, *, version: str | None = None,
              run=subprocess.run) -> Path:
    if arch not in DEB_ARCHES:
        raise PackagingError(f"no Debian architecture {arch!r}")
    check_app(Path(app_dir), arch)
    version = version or source_version()
    date = release_date(version)
    out = Path(out).resolve()
    with tempfile.TemporaryDirectory(prefix="memanga-deb-") as work:
        root = Path(work) / "root"
        stage_deb(Path(app_dir), root, arch, version, date)
        out.unlink(missing_ok=True)
        run(dpkg_deb_command(root, out), check=True)
    if not out.is_file():
        raise PackagingError(f"dpkg-deb wrote no {out}")
    return out


# ── Flatpak and snap ────────────────────────────────────────────────────

def _new_dir(path: Path) -> Path:
    """`path` as a new or empty directory: what the build leaves in it is
    the build's own."""
    path = Path(path)
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise PackagingError(f"{path} must be a new or empty directory")
    path.mkdir(parents=True, exist_ok=True)
    return path


def stage_flatpak(app_dir: Path, work: Path, version: str, date: str) -> Path:
    """The manifest and its payload/ in `work`; returns the manifest."""
    work = _new_dir(work)
    manifest = work / FLATPAK_MANIFEST.name
    _copy(FLATPAK_MANIFEST, manifest)
    payload = work / "payload"
    _copy_app(Path(app_dir), payload / "app")
    _write(payload / COMMAND, FLATPAK_COMMAND_SCRIPT, 0o755)
    stage_shared(payload, version, date)
    _copy(ROOT / "LICENSE", payload / "LICENSE")
    return manifest


def flatpak_remote_command() -> list[str]:
    return ["flatpak", "remote-add", "--user", "--if-not-exists",
            FLATPAK_REMOTE, FLATPAK_REMOTE_URL]


def flatpak_builder_command(manifest: Path, work: Path, arch: str) -> list[str]:
    # The runtime and SDK are installed for the user from Flathub. FUSE is
    # not needed (rofiles-fuse off). The result goes to work/repo, which
    # check_flatpak.sh also lints.
    work = Path(work)
    return ["flatpak-builder", "--user", f"--install-deps-from={FLATPAK_REMOTE}",
            "--assumeyes", "--force-clean", "--disable-rofiles-fuse", f"--arch={arch}",
            f"--default-branch={FLATPAK_BRANCH}", f"--state-dir={work / 'state'}",
            f"--repo={work / 'repo'}", str(work / "build"), str(manifest)]


def flatpak_bundle_command(work: Path, arch: str, out: Path) -> list[str]:
    return ["flatpak", "build-bundle", f"--arch={arch}",
            f"--runtime-repo={FLATPAK_REMOTE_URL}", str(Path(work) / "repo"), str(out),
            APP_ID, FLATPAK_BRANCH]


def build_flatpak(app_dir, arch: str, out, *, work, version: str | None = None,
                  run=subprocess.run) -> Path:
    """The .flatpak bundle of the one-folder app. `work` (new or empty)
    keeps the staged manifest and the repository for the checks."""
    if arch not in FLATPAK_ARCHES:
        raise PackagingError(f"no Flatpak architecture {arch!r}")
    check_app(Path(app_dir), arch)
    version = version or source_version()
    date = release_date(version)
    out = Path(out).resolve()
    work = Path(work).resolve()
    manifest = stage_flatpak(Path(app_dir), work, version, date)
    out.unlink(missing_ok=True)
    run(flatpak_remote_command(), check=True)
    run(flatpak_builder_command(manifest, work, arch), check=True)
    run(flatpak_bundle_command(work, arch, out), check=True)
    if not out.is_file():
        raise PackagingError(f"flatpak build-bundle wrote no {out}")
    return out


def render_snapcraft(version: str, arch: str, template: Path = SNAP_TEMPLATE) -> str:
    """snapcraft.yaml for `arch`, with the version filled in."""
    if arch not in SNAP_ARCHES:
        raise PackagingError(f"no snap architecture {arch!r}")
    if not _VERSION.match(version) or not _SNAP_VERSION.match(version):
        raise PackagingError(f"{version!r} is not a snap version")
    text = Path(template).read_text(encoding="utf-8")
    for placeholder, value in (("@VERSION@", version), ("@ARCH@", arch),
                               ("@TRIPLET@", SNAP_ARCHES[arch])):
        if placeholder not in text:
            raise PackagingError(f"{template}: {placeholder} is missing")
        text = text.replace(placeholder, value)
    left = re.findall(r"@[A-Z_]+@", text)
    if left:
        raise PackagingError(f"{template}: left unfilled: {', '.join(left)}")
    return text


def stage_snap(app_dir: Path, work: Path, arch: str, version: str, date: str) -> None:
    """snap/snapcraft.yaml, the icon and payload/ (the app in lib/memanga,
    the desktop entry, icons and metadata in usr/share) in `work`."""
    work = _new_dir(work)
    _write(work / "snap" / "snapcraft.yaml", render_snapcraft(version, arch))
    _copy(ICON_DIR / f"icon-{SNAP_ICON_SIZE}.png", work / "icon.png")
    payload = work / "payload"
    _copy_app(Path(app_dir), payload / SNAP_APP_DIR)
    stage_shared(payload, version, date)


def snapcraft_command(out: Path) -> list[str]:
    # On the Ubuntu 24.04 host of the core24 base: no LXD or Multipass.
    return ["snapcraft", "pack", "--destructive-mode", "--output", str(out)]


def build_snap(app_dir, arch: str, out, *, work, version: str | None = None,
               run=subprocess.run) -> Path:
    """The .snap of the one-folder app, built in `work` (new or empty).
    snapcraft's destructive mode installs packages, so this runs as root."""
    if arch not in SNAP_ARCHES:
        raise PackagingError(f"no snap architecture {arch!r}")
    check_app(Path(app_dir), arch)
    version = version or source_version()
    date = release_date(version)
    out = Path(out).resolve()
    work = Path(work).resolve()
    stage_snap(Path(app_dir), work, arch, version, date)
    out.unlink(missing_ok=True)
    # snapcraft writes the package only inside its project (`work`); it
    # is moved to `out` from there.
    packed = work / out.name
    env = dict(os.environ, LANG="C.UTF-8", LC_ALL="C.UTF-8")
    run(snapcraft_command(packed), cwd=work, env=env, check=True)
    if not packed.is_file():
        raise PackagingError(f"snapcraft wrote no {packed}")
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(packed), str(out))
    return out


# ── CLI ─────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Make the MeManga Linux downloads.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("appimage", help="pack the one-folder app as an AppImage")
    a.add_argument("--app", type=Path, required=True, help="the unpacked one-folder app")
    a.add_argument("--arch", choices=APPIMAGE_ARCHES, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--tools-dir", type=Path,
                   default=Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir()))
                   / "memanga-appimage-tools",
                   help="where appimagetool and the runtime are downloaded")
    d = sub.add_parser("deb", help="pack the one-folder app as a .deb")
    d.add_argument("--app", type=Path, required=True, help="the unpacked one-folder app")
    d.add_argument("--arch", choices=DEB_ARCHES, required=True)
    d.add_argument("--out", type=Path, required=True)
    f = sub.add_parser("flatpak", help="pack the one-folder app as a .flatpak bundle")
    f.add_argument("--app", type=Path, required=True, help="the unpacked one-folder app")
    f.add_argument("--arch", choices=FLATPAK_ARCHES, required=True)
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--work", type=Path, required=True,
                   help="a new or empty directory for the build and its repository")
    s = sub.add_parser("snap", help="pack the one-folder app as a .snap (as root)")
    s.add_argument("--app", type=Path, required=True, help="the unpacked one-folder app")
    s.add_argument("--arch", choices=tuple(SNAP_ARCHES), required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--work", type=Path, required=True,
                   help="a new or empty directory for the snapcraft project")
    m = sub.add_parser("metainfo", help="write the filled AppStream metadata")
    m.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "appimage":
            out = build_appimage(args.app, args.arch, args.out, tools_dir=args.tools_dir)
        elif args.cmd == "deb":
            out = build_deb(args.app, args.arch, args.out)
        elif args.cmd == "flatpak":
            out = build_flatpak(args.app, args.arch, args.out, work=args.work)
        elif args.cmd == "snap":
            out = build_snap(args.app, args.arch, args.out, work=args.work)
        else:
            version = source_version()
            out = args.out
            _write(out, render_metainfo(version, release_date(version)))
    except (PackagingError, OSError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
