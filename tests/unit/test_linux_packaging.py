"""Linux downloads: the AppImage and the .deb (issue #320).

Each Linux leg of the desktop build (x86_64 and aarch64, both built in
Debian 11 for glibc 2.31) ships its one-folder app as a tarball. The
linux-packages job makes an AppImage and a .deb from that tarball with
packaging/linux/linux_package.py, then gates them with check_appimage.sh,
check_deb.sh, check_deb_debian11.sh and check_deb_debian13.sh (the app's
Playwright self-test on a current system). The packages share the desktop entry
and the AppStream metadata in packaging/linux.

appimagetool, dpkg-deb, apt and Docker run on the CI runners only. These
tests pin the metadata, the staged AppDir and package tree, the control and
copyright files, the tool hashes, how the tools are called, the AppImage
gate's own checks (against stand-ins for the AppImage and the validators),
and the workflow wiring.
"""

from __future__ import annotations

import configparser
import hashlib
import importlib.util
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
LINUX = REPO_ROOT / "packaging" / "linux"
SCRIPT = LINUX / "linux_package.py"
CHECK_APPIMAGE = LINUX / "check_appimage.sh"
CHECK_DEB = LINUX / "check_deb.sh"
CHECK_DEB_DEBIAN11 = LINUX / "check_deb_debian11.sh"
CHECK_DEB_DEBIAN13 = LINUX / "check_deb_debian13.sh"
BUILD_BASE = LINUX / "build_base.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "desktop-build.yml"
APP_ID = "io.github.meellm.MeManga"

needs_posix = pytest.mark.skipif(sys.platform == "win32",
                                 reason="file modes and symlinks of the Linux packages")
needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="the gate scripts run in bash on the Linux release legs")


def _load_script():
    spec = importlib.util.spec_from_file_location("memanga_linux_package", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lp = _load_script()


def _elf(machine: int) -> bytes:
    """The start of a little-endian 64-bit ELF file for `machine`."""
    return b"\x7fELF\x02\x01\x01" + bytes(11) + struct.pack("<H", machine) + bytes(42)


@pytest.fixture
def app(tmp_path):
    """A stand-in for the one-folder x86_64 app of the tarball."""
    folder = tmp_path / "MeManga-linux-x64"
    (folder / "_internal" / "PySide6").mkdir(parents=True)
    launcher = folder / "MeManga"
    launcher.write_bytes(_elf(62))
    launcher.chmod(0o775)
    (folder / "_internal" / "libQt6Core.so.6").write_bytes(_elf(62))
    (folder / "_internal" / "PySide6" / "__init__.py").write_text("", encoding="utf-8")
    return folder


def _png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


# ── Desktop entry ───────────────────────────────────────────────────────

def _desktop_entry() -> dict:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read_string(lp.DESKTOP.read_text(encoding="utf-8"))
    assert parser.sections() == ["Desktop Entry"]
    return dict(parser["Desktop Entry"])


def test_desktop_entry_launches_memanga_desktop_with_its_icon():
    entry = _desktop_entry()
    assert entry == {
        "Type": "Application",
        "Name": "MeManga",
        "GenericName": "Manga Reader",
        "Comment": "Track manga series, download new chapters and read them",
        "Exec": "memanga-desktop",
        "Icon": APP_ID,
        "Terminal": "false",
        "Categories": "Graphics;Viewer;",
        "Keywords": "manga;comics;reader;",
        # Qt's WM_CLASS for the launcher, which both packages run by its
        # own path.
        "StartupWMClass": "MeManga",
    }


def test_desktop_file_id_is_the_one_the_app_sets():
    """Wayland matches the window to the entry by the name the app gives
    QGuiApplication.setDesktopFileName."""
    from memanga.gui import DESKTOP_FILE_ID
    assert lp.DESKTOP.name == f"{DESKTOP_FILE_ID}.desktop"
    assert lp.APP_ID == DESKTOP_FILE_ID == APP_ID


@pytest.mark.parametrize("path", [
    LINUX / f"{APP_ID}.desktop", LINUX / f"{APP_ID}.metainfo.xml.in",
], ids=lambda p: p.name)
def test_metadata_files_are_ascii_with_unix_newlines(path):
    raw = path.read_bytes()
    assert raw.isascii() and b"\r" not in raw and raw.endswith(b"\n")


# ── AppStream metadata ──────────────────────────────────────────────────

def _metainfo(version="1.2.3", date="2026-01-31"):
    return ET.fromstring(lp.render_metainfo(version, date).encode("utf-8"))


def test_metainfo_describes_the_desktop_app():
    root = _metainfo()
    assert root.tag == "component" and root.get("type") == "desktop-application"
    assert root.findtext("id") == APP_ID
    assert root.findtext("metadata_license") == "CC0-1.0"
    assert root.findtext("name") == "MeManga"
    assert not root.findtext("summary").endswith(".")
    launchable = root.find("launchable")
    assert launchable.get("type") == "desktop-id"
    assert launchable.text == lp.DESKTOP.name
    assert root.find("content_rating").get("type") == "oars-1.1"
    assert root.findtext("provides/binary") == "memanga-desktop"
    assert root.find("developer").get("id") and root.findtext("developer/name")
    assert root.find("description/p") is not None


def _pyproject(key, section="[project]"):
    """A string value of pyproject.toml (no tomllib on Python 3.10)."""
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    body = text.split(f"\n{section}\n", 1)[1].split("\n[", 1)[0]
    (value,) = re.findall(rf'^{key} = "([^"]+)"$', body, re.MULTILINE)
    return value


def test_metainfo_license_and_links_match_the_project():
    root = _metainfo()
    assert root.findtext("project_license") == _pyproject("license")
    urls = {u.get("type"): u.text for u in root.findall("url")}
    assert urls == {
        "homepage": _pyproject("Homepage", "[project.urls]"),
        "bugtracker": _pyproject("Issues", "[project.urls]"),
        "help": _pyproject("Documentation", "[project.urls]"),
        "vcs-browser": _pyproject("Repository", "[project.urls]"),
    }


def test_metainfo_screenshot_is_a_published_docs_image():
    (image,) = [s.findtext("image") for s in _metainfo().findall("screenshots/screenshot")]
    prefix = "https://meellm.github.io/MeManga/media/"
    assert image.startswith(prefix)
    assert (REPO_ROOT / "docs" / "public" / "media" / image[len(prefix):]).is_file()


def test_metainfo_release_is_filled_in():
    (release,) = _metainfo("1.2.3", "2026-01-31").findall("releases/release")
    assert release.attrib == {"version": "1.2.3", "date": "2026-01-31"}
    assert "@" not in lp.render_metainfo("1.2.3", "2026-01-31")


@pytest.mark.parametrize("version, date, message", [
    ("", "2026-01-31", "not a release version"),
    ('1.0"/><x a="', "2026-01-31", "not a release version"),
    ("1.2.3", "31.01.2026", "not a YYYY-MM-DD date"),
    ("1.2.3", "", "not a YYYY-MM-DD date"),
])
def test_metainfo_rejects_bad_release_values(version, date, message):
    with pytest.raises(lp.PackagingError, match=message):
        lp.render_metainfo(version, date)


@pytest.mark.parametrize("edit, message", [
    (lambda t: t.replace("@DATE@", "@DATE@ @DATE@"), "@DATE@ must appear exactly once"),
    (lambda t: t.replace("@VERSION@", "1.0"), "@VERSION@ must appear exactly once"),
    (lambda t: t + "<!-- @NEW@ -->\n", "left unfilled: @NEW@"),
])
def test_metainfo_template_must_be_complete(tmp_path, edit, message):
    template = tmp_path / "t.xml.in"
    template.write_text(edit(lp.METAINFO_TEMPLATE.read_text(encoding="utf-8")),
                        encoding="utf-8")
    with pytest.raises(lp.PackagingError, match=re.escape(message)):
        lp.render_metainfo("1.2.3", "2026-01-31", template)


# ── Version and date ────────────────────────────────────────────────────

def test_version_and_date_come_from_the_project():
    import memanga
    assert lp.source_version() == memanga.__version__
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    date = lp.release_date(memanga.__version__)
    assert f"## [{memanga.__version__}] - {date}\n" in changelog


def _project(tmp_path, changelog, version="1.2.3"):
    (tmp_path / "memanga").mkdir()
    (tmp_path / "memanga" / "__init__.py").write_text(
        f'__version__ = "{version}"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return tmp_path


def test_release_date_reads_the_dated_changelog_entry(tmp_path):
    root = _project(tmp_path, "## [Unreleased]\n\n## [1.2.3] - 2026-01-31\n\n"
                              "## [1.2.2] - 2025-12-01\n")
    assert lp.source_version(root) == "1.2.3"
    assert lp.release_date("1.2.3", root) == "2026-01-31"


@pytest.mark.parametrize("changelog, message", [
    ("## [Unreleased]\n", "found 0"),
    ("## [1.2.3]\n", "found 0"),
    ("## [1.2.3] - 2026-01-31\n## [1.2.3] - 2026-02-01\n", "found 2"),
    ("## [1.2.3] - soon\n", "'soon' is not a YYYY-MM-DD date"),
    ("## [1.2.30] - 2026-01-31\n", "found 0"),
])
def test_release_date_fails_without_one_dated_entry(tmp_path, changelog, message):
    root = _project(tmp_path, changelog)
    with pytest.raises(lp.PackagingError, match=re.escape(message)):
        lp.release_date("1.2.3", root)


@pytest.mark.parametrize("version, expected", [
    ("0.5.0", "0.5.0"), ("1.0.0-rc.1", "1.0.0~rc.1"), ("1.0.0rc1", "1.0.0rc1"),
])
def test_deb_version_sorts_pre_releases_first(version, expected):
    assert lp.deb_version(version) == expected


@pytest.mark.parametrize("version", ["", "v1.0", "1:2.0", "1.0 beta"])
def test_deb_version_rejects_non_release_versions(version):
    with pytest.raises(lp.PackagingError, match="not a release version"):
        lp.deb_version(version)


# ── The app ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("arch, machine", [
    ("x86_64", 62), ("amd64", 62), ("aarch64", 183), ("arm64", 183),
])
def test_check_app_accepts_the_launcher_of_its_architecture(tmp_path, app, arch, machine):
    (app / "MeManga").write_bytes(_elf(machine))
    lp.check_app(app, arch)


@needs_posix
def test_check_app_rejects_another_architecture_and_non_apps(tmp_path, app):
    with pytest.raises(lp.PackagingError, match="ELF machine 62, not aarch64"):
        lp.check_app(app, "aarch64")
    (app / "MeManga").chmod(0o644)
    with pytest.raises(lp.PackagingError, match="is not executable"):
        lp.check_app(app, "x86_64")
    (app / "MeManga").chmod(0o755)
    (app / "MeManga").write_bytes(b"#!/bin/sh\n" + bytes(20))
    with pytest.raises(lp.PackagingError, match="is not an ELF file"):
        lp.check_app(app, "x86_64")
    shutil.rmtree(app / "_internal")
    with pytest.raises(lp.PackagingError, match="not the one-folder build"):
        lp.check_app(app, "x86_64")


def test_big_endian_elf_is_read_too(tmp_path):
    path = tmp_path / "be"
    path.write_bytes(b"\x7fELF\x02\x02\x01" + bytes(11) + struct.pack(">H", 183) + bytes(4))
    assert lp.elf_machine(path) == 183


# ── AppImage ────────────────────────────────────────────────────────────

def test_appimage_tools_are_pinned_to_the_checked_releases():
    """appimagetool 1.9.1 and the static type 2 runtime 20251108: the
    runtime needs no libfuse2 on the user's system."""
    assert {arch: [(t.name, t.url, t.sha256) for t in tools]
            for arch, tools in lp.TOOLS.items()} == {
        "x86_64": [
            ("appimagetool-x86_64.AppImage",
             "https://github.com/AppImage/appimagetool/releases/download/1.9.1/"
             "appimagetool-x86_64.AppImage",
             "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"),
            ("runtime-x86_64",
             "https://github.com/AppImage/type2-runtime/releases/download/20251108/"
             "runtime-x86_64",
             "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"),
        ],
        "aarch64": [
            ("appimagetool-aarch64.AppImage",
             "https://github.com/AppImage/appimagetool/releases/download/1.9.1/"
             "appimagetool-aarch64.AppImage",
             "f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158"),
            ("runtime-aarch64",
             "https://github.com/AppImage/type2-runtime/releases/download/20251108/"
             "runtime-aarch64",
             "00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444"),
        ],
    }


@needs_posix
def test_appdir_holds_apprun_the_app_and_its_metadata(tmp_path, app):
    appdir = tmp_path / "AppDir"
    lp.stage_appdir(app, appdir, "1.2.3", "2026-01-31")
    assert (appdir / "AppRun").read_text(encoding="utf-8").endswith(
        'exec "${APPDIR:-$HERE}/usr/lib/memanga/MeManga" "$@"\n')
    assert os.access(appdir / "AppRun", os.X_OK)
    launcher = appdir / "usr" / "lib" / "memanga" / "MeManga"
    assert launcher.read_bytes() == (app / "MeManga").read_bytes()
    assert os.access(launcher, os.X_OK)
    assert (appdir / "usr/lib/memanga/_internal/libQt6Core.so.6").is_file()
    assert (appdir / f"{APP_ID}.desktop").read_bytes() == lp.DESKTOP.read_bytes()
    assert (appdir / f"usr/share/applications/{APP_ID}.desktop").read_bytes() \
        == lp.DESKTOP.read_bytes()
    # appimagetool takes the icon named by Icon= from the AppDir's top.
    assert _png_size(appdir / f"{APP_ID}.png") == (256, 256)
    assert os.readlink(appdir / ".DirIcon") == f"{APP_ID}.png"
    for size in lp.ICON_SIZES:
        icon = appdir / f"usr/share/icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
        assert _png_size(icon) == (size, size)
    metainfo = (appdir / f"usr/share/metainfo/{APP_ID}.metainfo.xml").read_text(
        encoding="utf-8")
    assert '<release version="1.2.3" date="2026-01-31"/>' in metainfo
    assert not list(appdir.rglob("THIRD_PARTY_NOTICES*"))


def _tool(name, content):
    return lp.Tool(name, f"https://example.invalid/{name}",
                   hashlib.sha256(content).hexdigest())


@needs_posix
def test_fetch_tool_downloads_checks_and_reuses(tmp_path):
    tool = _tool("appimagetool", b"tool")
    opened = []

    def opener(url, timeout):
        opened.append((url, timeout))
        return io.BytesIO(b"tool")

    path = lp.fetch_tool(tool, tmp_path / "tools", opener)
    assert path.read_bytes() == b"tool" and os.access(path, os.X_OK)
    assert opened == [(tool.url, 120)]
    assert lp.fetch_tool(tool, tmp_path / "tools", opener) == path
    assert len(opened) == 1


def test_fetch_tool_deletes_a_download_with_another_hash(tmp_path):
    tool = _tool("runtime", b"expected")
    with pytest.raises(lp.PackagingError, match="has SHA256"):
        lp.fetch_tool(tool, tmp_path, lambda url, timeout: io.BytesIO(b"tampered"))
    assert list(tmp_path.iterdir()) == []


def test_fetch_tool_replaces_a_cached_file_with_another_hash(tmp_path):
    tool = _tool("runtime", b"good")
    (tmp_path / "runtime").write_bytes(b"stale")
    assert lp.fetch_tool(tool, tmp_path, lambda url, timeout: io.BytesIO(b"good")
                         ).read_bytes() == b"good"


@needs_posix
def test_build_appimage_runs_appimagetool_with_the_static_runtime(tmp_path, app, monkeypatch):
    monkeypatch.setitem(lp.TOOLS, "x86_64", (_tool("appimagetool-x86_64.AppImage", b"t"),
                                             _tool("runtime-x86_64", b"r")))
    seen = {}

    def run(cmd, env, check):
        seen.update(cmd=cmd, arch=env["ARCH"], version=env["VERSION"], check=check)
        appdir = Path(cmd[-2])
        seen["apprun"] = (appdir / "AppRun").is_file()
        Path(cmd[-1]).write_bytes(b"AppImage")

    out = lp.build_appimage(
        app, "x86_64", tmp_path / "MeManga-linux-x86_64.AppImage",
        tools_dir=tmp_path / "tools", version="0.5.0", run=run,
        opener=lambda url, timeout: io.BytesIO(b"t" if "appimagetool" in url else b"r"))
    tools = tmp_path / "tools"
    assert seen["cmd"][:5] == [str(tools / "appimagetool-x86_64.AppImage"),
                               "--appimage-extract-and-run", "--no-appstream",
                               "--runtime-file", str(tools / "runtime-x86_64")]
    assert seen["cmd"][-1] == str(out)
    assert seen["arch"] == "x86_64" and seen["version"] == "0.5.0"
    assert seen["check"] is True and seen["apprun"]
    assert out.read_bytes() == b"AppImage" and os.access(out, os.X_OK)


def test_build_appimage_checks_the_app_before_downloading(tmp_path, app):
    def opener(url, timeout):
        raise AssertionError("downloaded for the wrong app")

    with pytest.raises(lp.PackagingError, match="not aarch64"):
        lp.build_appimage(app, "aarch64", tmp_path / "x.AppImage",
                          tools_dir=tmp_path, version="0.5.0", opener=opener)
    with pytest.raises(lp.PackagingError, match="no AppImage architecture 'amd64'"):
        lp.build_appimage(app, "amd64", tmp_path / "x.AppImage",
                          tools_dir=tmp_path, version="0.5.0", opener=opener)


# ── deb ─────────────────────────────────────────────────────────────────

def _control(text: str) -> dict:
    fields, key = {}, None
    for line in text.splitlines():
        if line.startswith(" "):
            fields[key] += "\n" + line
        else:
            key, value = line.split(": ", 1)
            assert key not in fields, key
            fields[key] = value
    return fields


def test_control_names_the_package_and_its_libraries():
    fields = _control(lp.control_text("1.0.0-rc.1", "arm64", 1234))
    assert {k: v for k, v in fields.items() if k != "Description"} == {
        "Package": "memanga",
        "Version": "1.0.0~rc.1",
        "Architecture": "arm64",
        "Maintainer": "meellm <https://github.com/meellm/MeManga/issues>",
        "Installed-Size": "1234",
        "Depends": "libc6 (>= 2.31), libxcb-cursor0, libxcb-icccm4, libxcb-image0, "
                   "libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, "
                   "libxcb-sync1, libxcb-xfixes0, libxcb-xkb1, libxkbcommon-x11-0, "
                   "libegl1, libgl1, libfontconfig1, libdbus-1-3",
        "Recommends": "libgtk-3-0t64 | libgtk-3-0, libasound2t64 | libasound2, "
                      "libx11-xcb1, libnss3, libgbm1, gnome-keyring | kwalletmanager",
        "Section": "graphics",
        "Priority": "optional",
        "Homepage": "https://github.com/meellm/MeManga",
    }
    summary, *body = fields["Description"].split("\n")
    assert summary == lp.SUMMARY and len(summary) <= 80
    assert all(line.startswith(" ") and line.strip() for line in body)
    assert " ." in body


def test_control_lists_no_email_address():
    assert "@" not in lp.control_text("1.0.0", "amd64", 1)


def test_control_floor_is_the_build_glibc():
    """libc6 (>= 2.31) is the glibc floor of the Linux legs."""
    cells = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[
        "jobs"]["build"]["strategy"]["matrix"]["include"]
    floors = {c["glibc_floor"] for c in cells if "glibc_floor" in c}
    assert floors == {"2.31"}
    assert f"libc6 (>= {floors.pop()})" in lp.DEPENDS


@pytest.mark.parametrize("arch", ["x86_64", "i386", ""])
def test_control_takes_debian_architectures_only(arch):
    with pytest.raises(lp.PackagingError, match="no Debian architecture"):
        lp.control_text("1.0.0", arch, 1)


def test_copyright_is_dep5_with_the_whole_mit_license():
    text = lp.copyright_text()
    head, files, license_ = text.split("\n\n")
    assert head.startswith(
        "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n")
    assert "Upstream-Name: MeManga\n" in head
    assert files.startswith("Files: *\nCopyright: 2026 meellm\nLicense: MIT\nComment: ")
    assert lp.THIRD_PARTY_LICENSES in files
    assert license_.startswith("License: MIT\n")
    body = [line[1:] if line != " ." else "" for line in license_.splitlines()[1:]]
    original = [line.rstrip() for line in
                (REPO_ROOT / "LICENSE").read_text(encoding="utf-8").strip().splitlines()]
    assert body == original[original.index("Copyright (c) 2026 meellm") + 2:]
    assert text.endswith("SOFTWARE.\n")


@pytest.mark.parametrize("license_text, message", [
    ("Apache License\n", "not the MIT License"),
    ("MIT License\n\nPermission is granted.\n", "one 'Copyright (c) ...' line"),
    ("MIT License\n\nCopyright (c) 2026 x\n", "no license text"),
])
def test_copyright_needs_the_mit_license_file(tmp_path, license_text, message):
    license_file = tmp_path / "LICENSE"
    license_file.write_text(license_text, encoding="utf-8")
    with pytest.raises(lp.PackagingError, match=re.escape(message)):
        lp.copyright_text(license_file)


@needs_posix
def test_installed_size_counts_kib_per_file_and_one_per_entry(tmp_path):
    (tmp_path / "DEBIAN").mkdir()
    (tmp_path / "DEBIAN" / "control").write_bytes(bytes(5000))
    (tmp_path / "opt").mkdir()
    (tmp_path / "opt" / "a").write_bytes(bytes(1025))
    (tmp_path / "opt" / "b").write_bytes(b"")
    os.symlink("a", tmp_path / "opt" / "c")
    # opt (1) + a (2) + b (1) + c (1); DEBIAN is not installed.
    assert lp.installed_size_kib(tmp_path) == 5


@needs_posix
def test_deb_tree_holds_the_app_command_and_metadata(tmp_path, app):
    (app / "_internal" / "libQt6Core.so.6").chmod(0o600)
    root = tmp_path / "root"
    lp.stage_deb(app, root, "amd64", "1.2.3", "2026-01-31")
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    icons = [f"usr/share/icons/hicolor/{n}x{n}/apps/{APP_ID}.png" for n in lp.ICON_SIZES]
    assert files == sorted([
        "DEBIAN/control",
        "opt/MeManga/MeManga",
        "opt/MeManga/_internal/PySide6/__init__.py",
        "opt/MeManga/_internal/libQt6Core.so.6",
        "usr/bin/memanga-desktop",
        f"usr/share/applications/{APP_ID}.desktop",
        "usr/share/doc/memanga/copyright",
        f"usr/share/metainfo/{APP_ID}.metainfo.xml",
        *icons,
    ])
    # A script, not a symlink: the launcher runs by its own path, so the
    # window class is MeManga.
    command = root / "usr" / "bin" / "memanga-desktop"
    assert not command.is_symlink()
    assert command.read_text(encoding="utf-8") == (
        "#!/bin/sh\n# Starts MeManga, installed in /opt/MeManga.\n"
        'exec /opt/MeManga/MeManga "$@"\n')
    modes = {p.relative_to(root).as_posix(): p.stat().st_mode & 0o7777
             for p in root.rglob("*")}
    assert modes["usr/bin/memanga-desktop"] == 0o755
    assert modes["opt/MeManga/MeManga"] == 0o755
    assert modes["opt/MeManga/_internal/libQt6Core.so.6"] == 0o644
    assert modes["DEBIAN"] == 0o755 and modes["DEBIAN/control"] == 0o644
    assert all(mode == 0o755 for path, mode in modes.items() if (root / path).is_dir())
    fields = _control((root / "DEBIAN" / "control").read_text(encoding="utf-8"))
    assert fields["Version"] == "1.2.3" and fields["Architecture"] == "amd64"
    assert int(fields["Installed-Size"]) == lp.installed_size_kib(root)


@needs_posix
def test_build_deb_runs_dpkg_deb_on_the_staged_tree(tmp_path, app):
    seen = {}

    def run(cmd, check):
        seen.update(cmd=cmd, check=check)
        seen["control"] = (Path(cmd[-2]) / "DEBIAN" / "control").read_text(encoding="utf-8")
        Path(cmd[-1]).write_bytes(b"deb")

    out = lp.build_deb(app, "amd64", tmp_path / "MeManga-linux-amd64.deb",
                       version="0.5.0", run=run)
    assert seen["cmd"][:4] == ["dpkg-deb", "--root-owner-group", "-Zxz", "--build"]
    assert seen["cmd"][-1] == str(out) and seen["check"] is True
    assert "Version: 0.5.0\n" in seen["control"]
    assert out.read_bytes() == b"deb"


def test_build_deb_rejects_the_wrong_architecture(tmp_path, app):
    with pytest.raises(lp.PackagingError, match="not arm64"):
        lp.build_deb(app, "arm64", tmp_path / "x.deb", version="0.5.0",
                     run=lambda *a, **k: None)
    with pytest.raises(lp.PackagingError, match="no Debian architecture 'aarch64'"):
        lp.build_deb(app, "aarch64", tmp_path / "x.deb", version="0.5.0",
                     run=lambda *a, **k: None)


def test_cli_reports_errors_without_a_traceback(tmp_path, app, capsys):
    assert lp.main(["deb", "--app", str(app), "--arch", "arm64",
                    "--out", str(tmp_path / "x.deb")]) == 1
    assert "error:" in capsys.readouterr().err
    assert not (tmp_path / "x.deb").exists()


def test_cli_writes_the_metainfo(tmp_path, capsys):
    out = tmp_path / "m.xml"
    assert lp.main(["metainfo", "--out", str(out)]) == 0
    root = ET.fromstring(out.read_bytes())
    assert root.find("releases/release").get("version") == lp.source_version()


# ── The gate scripts ────────────────────────────────────────────────────

GATES = (CHECK_APPIMAGE, CHECK_DEB, CHECK_DEB_DEBIAN11, CHECK_DEB_DEBIAN13)


@pytest.mark.parametrize("script", GATES, ids=lambda p: p.name)
def test_gate_scripts_are_strict_ascii_bash(script):
    raw = script.read_bytes()
    assert raw.isascii() and b"\r" not in raw
    text = raw.decode()
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "\nset -euo pipefail\n" in text
    if sys.platform != "win32":
        assert os.access(script, os.X_OK)


@needs_bash
@pytest.mark.parametrize("script", GATES, ids=lambda p: p.name)
def test_gate_scripts_parse(script):
    subprocess.run(["bash", "-n", str(script)], check=True)


def _code(path):
    return "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("#"))


def test_deb_gate_installs_validates_and_removes():
    code = _code(CHECK_DEB)
    assert '[ "$arch" = "$(dpkg --print-architecture)" ]' in code
    assert "grep -qi 'THIRD_PARTY_NOTICES'" in code
    assert 'lintian --no-tag-display-limit "$deb" || true' in code
    assert ('sudo DEBIAN_FRONTEND=noninteractive apt-get install -y '
            '--no-install-recommends "$deb"') in code
    assert "grep -qx 'Status: install ok installed'" in code
    assert 'desktop-file-validate "/usr/share/applications/$app_id.desktop"' in code
    assert 'appstreamcli validate --no-net "/usr/share/metainfo/$app_id.metainfo.xml"' in code
    assert ('third_party_notices.py" check-bundle /opt/MeManga '
            '--notices "$notices"') in code
    assert 'check_floors.py" elf /opt/MeManga --glibc "$floor"' in code
    assert code.index("apt-get install") < code.index("apt-get remove -y memanga")
    assert "[ ! -e /opt/MeManga ]" in code and "[ ! -e /usr/bin/memanga-desktop ]" in code


def test_debian_11_gate_uses_the_build_base_snapshot_and_depends_only():
    code = _code(CHECK_DEB_DEBIAN11)
    base = BUILD_BASE.read_text(encoding="utf-8")
    (snapshot,) = re.findall(r"^SNAPSHOT=(\S+)$", base, re.MULTILINE)
    assert f"\nSNAPSHOT={snapshot}\n" in code
    # The slim image has no CA certificates; apt checks the signatures.
    assert "ARCHIVE=http://snapshot.debian.org/archive" in code
    for suite in ("bullseye main", "bullseye-updates main", "bullseye-security main"):
        assert suite in code
    assert 'VERSION_CODENAME:-}" != "bullseye"' in code
    assert "sudo" not in code
    install_deb = code.index('--no-install-recommends "$deb"')
    ldd_gate = code.index('fail "the Depends of the package are incomplete"')
    xvfb = code.index("--no-install-recommends xvfb xauth")
    assert install_deb < ldd_gate < xvfb
    assert 'LD_LIBRARY_PATH="$APP/_internal" ldd "$file"' in code
    assert 'HOME="$home" xvfb-run -a sh -c' in code
    assert "timeout 20 memanga-desktop" in code
    assert '[ "$status" -eq 124 ]' in code


def test_debian_11_gate_checks_the_core_files_of_the_bundle():
    text = CHECK_DEB_DEBIAN11.read_text(encoding="utf-8")
    core = text.split("CORE=(", 1)[1].split(")", 1)[0].split()
    assert core == [
        "MeManga",
        "_internal/libpython3.12.so.1.0",
        "_internal/libQt6Core.so.6",
        "_internal/libQt6Gui.so.6",
        "_internal/libQt6Widgets.so.6",
        "_internal/libQt6DBus.so.6",
        "_internal/libQt6XcbQpa.so.6",
        "_internal/PySide6/QtWidgets.abi3.so",
        "_internal/PySide6/Qt/plugins/platforms/libqxcb.so",
    ]
    # libpython3.12: the Python of the build image.
    cells = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[
        "jobs"]["build"]["strategy"]["matrix"]["include"]
    images = {c["container"] for c in cells if c["platform"].startswith("linux-")}
    assert len(images) == 1 and images.pop().startswith("python:3.12-bullseye@sha256:")


# AppImage gate against stand-ins: the AppImage extracts a staged AppDir,
# and the validators and python3 record their arguments.
FAKE_APPIMAGE = r"""#!/usr/bin/env bash
case "$1" in
  --appimage-version) [ -z "${FAKE_RUNTIME_FAILS:-}" ] || exit 1; echo "fake runtime" ;;
  --appimage-extract) cp -a "$FAKE_APPDIR" squashfs-root ;;
  *) exit 3 ;;
esac
"""
RECORDER = r"""#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$STUB_LOG"
"""


@pytest.fixture
def appimage_gate(tmp_path, app):
    appdir = tmp_path / "AppDir"
    lp.stage_appdir(app, appdir, "1.2.3", "2026-01-31")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("desktop-file-validate", "appstreamcli", "python3"):
        (bin_dir / name).write_text(RECORDER, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    appimage = tmp_path / "MeManga-linux-x86_64.AppImage"
    appimage.write_text(FAKE_APPIMAGE, encoding="utf-8")
    appimage.chmod(0o755)
    notices = tmp_path / "THIRD_PARTY_NOTICES.txt"
    notices.write_text("notices\n", encoding="utf-8")
    log = tmp_path / "log"

    def run(*args, env=None):
        environ = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                       FAKE_APPDIR=str(appdir), STUB_LOG=str(log), **(env or {}))
        result = subprocess.run(
            ["bash", str(CHECK_APPIMAGE), *map(str, args or (appimage, notices, "2.31"))],
            cwd=tmp_path, env=environ, capture_output=True, text=True)
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return result, calls

    run.appdir = appdir
    run.appimage = appimage
    run.notices = notices
    return run


@needs_bash
def test_appimage_gate_validates_and_checks_the_extracted_app(appimage_gate):
    result, calls = appimage_gate()
    assert result.returncode == 0, result.stderr
    assert "AppImage runtime: fake runtime" in result.stdout
    root = calls[0].split(" ", 1)[1].rsplit(f"/{APP_ID}.desktop", 1)[0]
    assert root.endswith("/squashfs-root")
    assert calls == [
        f"desktop-file-validate {root}/{APP_ID}.desktop",
        f"desktop-file-validate {root}/usr/share/applications/{APP_ID}.desktop",
        f"appstreamcli validate --no-net {root}/usr/share/metainfo/{APP_ID}.metainfo.xml",
        f"python3 {REPO_ROOT}/packaging/third_party_notices.py check-bundle "
        f"{root}/usr/lib/memanga --notices {appimage_gate.notices.resolve()}",
        f"python3 {REPO_ROOT}/packaging/check_floors.py elf {root}/usr/lib/memanga "
        "--glibc 2.31",
    ]


@needs_bash
@pytest.mark.parametrize("damage, message", [
    (lambda d: (d / "usr/share/icons/hicolor/48x48/apps" / f"{APP_ID}.png").unlink(),
     "has no usr/share/icons/hicolor/48x48/apps"),
    (lambda d: (d / f"usr/share/metainfo/{APP_ID}.metainfo.xml").unlink(),
     "has no usr/share/metainfo"),
    (lambda d: (d / ".DirIcon").unlink(), "has no .DirIcon"),
    (lambda d: (d / "AppRun").write_text("#!/bin/sh\nexec true\n", encoding="utf-8"),
     "AppRun does not start usr/lib/memanga/MeManga"),
    (lambda d: (d / "usr/lib/memanga/MeManga").chmod(0o644),
     "usr/lib/memanga/MeManga is not executable"),
    (lambda d: (d / "usr/lib/memanga/THIRD_PARTY_NOTICES.txt").write_text("x"),
     "carries 1 notices file(s)"),
], ids=["icon", "metainfo", "diricon", "apprun", "exec-bit", "notices"])
def test_appimage_gate_fails_on_a_broken_appdir(appimage_gate, damage, message):
    damage(appimage_gate.appdir)
    result, calls = appimage_gate()
    assert result.returncode == 1
    assert message in result.stderr
    assert not any(c.startswith("python3") for c in calls)


@needs_bash
def test_appimage_gate_fails_when_the_runtime_does_not_run(appimage_gate):
    result, calls = appimage_gate(env={"FAKE_RUNTIME_FAILS": "1"})
    assert result.returncode == 1
    assert "the AppImage runtime does not run" in result.stderr
    assert calls == []


@needs_bash
def test_appimage_gate_needs_an_executable_appimage_and_three_arguments(appimage_gate):
    appimage_gate.appimage.chmod(0o644)
    result, _ = appimage_gate()
    assert result.returncode == 1 and "is not an executable file" in result.stderr
    result, _ = appimage_gate(appimage_gate.appimage, appimage_gate.notices)
    assert result.returncode == 2 and "usage:" in result.stderr


_WC = re.compile(r"\bwc\s+-[a-z]+")
_TRIMMED = re.compile(r"\bwc\s+-[a-z]+[^|]*\|\s*tr -d '\[:space:\]'")


def test_gate_counts_are_trimmed_on_every_system():
    # BSD wc (macOS) pads its count with spaces ("       1"), GNU wc does
    # not. A count that goes into a message or a comparison is trimmed
    # first, so a gate says the same on every system its tests run on.
    found = []
    for script in sorted((REPO_ROOT / "packaging").rglob("*.sh")):
        for number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#") or not _WC.search(line):
                continue
            where = f"{script.relative_to(REPO_ROOT).as_posix()}:{number}"
            found.append(where)
            assert _TRIMMED.search(line), f"{where} uses a wc count without tr -d '[:space:]'"
    # The two notices counts, at least; the scan must not pass by finding none.
    assert any(w.startswith("packaging/linux/check_appimage.sh:") for w in found), found
    assert any(w.startswith("packaging/macos/check_dmg.sh:") for w in found), found


# ── Workflow wiring ─────────────────────────────────────────────────────

def _workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_both_linux_legs_build_in_the_same_debian_11_image():
    cells = {c["platform"]: c for c in _workflow()["jobs"]["build"]["strategy"]["matrix"]["include"]}
    x64, arm64 = cells["linux-x64"], cells["linux-arm64"]
    assert (x64["os"], arm64["os"]) == ("ubuntu-24.04", "ubuntu-24.04-arm")
    assert arm64["asset_name"] == "MeManga-linux-arm64"
    same = {k: v for k, v in x64.items() if k not in ("os", "platform", "asset_name")}
    assert same == {k: v for k, v in arm64.items()
                    if k not in ("os", "platform", "asset_name")}
    assert same["glibc_floor"] == "2.31"


def test_packages_job_takes_each_checked_tarball():
    job = _workflow()["jobs"]["linux-packages"]
    assert job["needs"] == "build"
    assert job["if"] == "${{ !cancelled() }}"
    assert "container" not in job and "permissions" not in job
    assert job["runs-on"] == "${{ matrix.os }}"
    assert job["strategy"]["fail-fast"] is False
    assert job["strategy"]["matrix"]["include"] == [
        {"os": "ubuntu-24.04", "platform": "linux-x64",
         "appimage_arch": "x86_64", "appimage_name": "MeManga-linux-x86_64.AppImage",
         "deb_arch": "amd64", "deb_name": "MeManga-linux-amd64.deb",
         "glibc_floor": "2.31"},
        {"os": "ubuntu-24.04-arm", "platform": "linux-arm64",
         "appimage_arch": "aarch64", "appimage_name": "MeManga-linux-aarch64.AppImage",
         "deb_arch": "arm64", "deb_name": "MeManga-linux-arm64.deb",
         "glibc_floor": "2.31"},
    ]
    build_cells = {c["platform"]: c for c in
                   _workflow()["jobs"]["build"]["strategy"]["matrix"]["include"]}
    for cell in job["strategy"]["matrix"]["include"]:
        assert build_cells[cell["platform"]]["os"] == cell["os"]
        assert build_cells[cell["platform"]]["glibc_floor"] == cell["glibc_floor"]


def _steps(job="linux-packages"):
    return _workflow()["jobs"][job]["steps"]


def _step(name):
    (found,) = [s for s in _steps() if s.get("name") == name]
    return found


def test_packages_job_builds_gates_and_uploads_in_order():
    names = [s["name"] for s in _steps()]
    assert names == [
        "Checkout",
        "Download the Linux app",
        "Download its third-party notices",
        "Install the packaging tools",
        "Unpack the checked Linux app",
        "Build the AppImage",
        "Verify the AppImage",
        "Build the .deb",
        "Verify the .deb installs and removes cleanly",
        "Verify the .deb on Debian 11",
        "Verify the .deb on Debian 13",
        "Upload the AppImage and .deb",
    ]
    assert _step("Checkout")["uses"] == "actions/checkout@v6"
    app, notices = _step("Download the Linux app"), _step("Download its third-party notices")
    assert app["uses"] == notices["uses"] == "actions/download-artifact@v8"
    assert app["with"] == {"name": "MeManga-${{ matrix.platform }}", "path": "dist"}
    assert notices["with"] == {"name": "third-party-notices-${{ matrix.platform }}",
                               "path": "notices"}
    tools = _step("Install the packaging tools")["run"]
    assert "desktop-file-utils appstream lintian binutils" in tools
    assert "--no-install-recommends" in tools
    unpack = _step("Unpack the checked Linux app")["run"]
    assert 'tar -xzf "dist/MeManga-${{ matrix.platform }}.tar.gz" -C app' in unpack


def _flat(step):
    return " ".join(step["run"].replace("\\\n", " ").split())


def test_packages_job_calls_the_scripts():
    assert _flat(_step("Build the AppImage")) == (
        'python3 packaging/linux/linux_package.py appimage '
        '--app "app/MeManga-${{ matrix.platform }}" '
        '--arch "${{ matrix.appimage_arch }}" --out "${{ matrix.appimage_name }}"')
    assert _flat(_step("Verify the AppImage")) == (
        'bash packaging/linux/check_appimage.sh "${{ matrix.appimage_name }}" '
        'notices/THIRD_PARTY_NOTICES.txt "${{ matrix.glibc_floor }}"')
    assert _flat(_step("Build the .deb")) == (
        'python3 packaging/linux/linux_package.py deb '
        '--app "app/MeManga-${{ matrix.platform }}" '
        '--arch "${{ matrix.deb_arch }}" --out "${{ matrix.deb_name }}"')
    assert _flat(_step("Verify the .deb installs and removes cleanly")) == (
        'bash packaging/linux/check_deb.sh "${{ matrix.deb_name }}" '
        'notices/THIRD_PARTY_NOTICES.txt "${{ matrix.glibc_floor }}"')
    debian11 = _step("Verify the .deb on Debian 11")
    assert debian11["env"] == {"DEBIAN_11_IMAGE": (
        "debian:bullseye-20250721-slim@sha256:"
        "c2c58af6e3ceeb3ed40adba85d24cfa62b7432091597ada9b76b56a51b62f4c6")}
    assert _flat(debian11) == (
        'docker run --rm -v "$PWD:/work" -w /work "$DEBIAN_11_IMAGE" '
        'bash packaging/linux/check_deb_debian11.sh "${{ matrix.deb_name }}"')
    assert debian11["timeout-minutes"] <= 15
    debian13 = _step("Verify the .deb on Debian 13")
    assert debian13["env"] == {"DEBIAN_13_IMAGE": (
        "debian:trixie-20261104-slim@sha256:"
        "a72b4433de1cf7d6bae0c4cee74d0547f58601a643b3375f070c51600d63b6b2")}
    assert _flat(debian13) == (
        'docker run --rm -v "$PWD:/work" -w /work "$DEBIAN_13_IMAGE" '
        'bash packaging/linux/check_deb_debian13.sh "${{ matrix.deb_name }}"')
    assert debian13["timeout-minutes"] <= 25


def test_debian_13_gate_runs_the_browsers_from_the_installed_app():
    """Issue #320: the app carries Debian 11's GLib; on a current system
    the browsers Playwright downloads must still start from the app (they
    once got the app's library path and Firefox could not load XPCOM)."""
    code = _code(CHECK_DEB_DEBIAN13)
    assert '[ "${VERSION_CODENAME:-}" != "trixie" ]' in code
    # Installed as a user installs it: the Recommends are the browsers'
    # libraries.
    install = [line for line in code.splitlines() if '"$deb"' in line
               and "apt-get" in line]
    assert install and all("--no-install-recommends" not in line for line in install)
    assert 'runuser -u "$USER_NAME" -- env HOME="$USER_HOME" "$@"' in code
    verify = 'as_user memanga-desktop --verify-playwright 2>&1'
    launch = "as_user xvfb-run -a sh -c"
    assert verify in code and launch in code
    assert "timeout 20 memanga-desktop" in code
    assert code.index(verify) < code.index(launch)
    assert "grep -q '^\\[Verify\\] PASS'" in code
    assert '[ "$status" -eq 124 ]' in code


def _stand_in(folder, name, text):
    file = folder / name
    file.write_text("#!/bin/sh\n" + text, encoding="utf-8")
    file.chmod(0o755)


@needs_bash
@pytest.mark.parametrize("gate, app", [
    (CHECK_DEB_DEBIAN11, "memanga-desktop"),
    (CHECK_DEB_DEBIAN13, "memanga-desktop"),
    (LINUX / "check_flatpak.sh", "flatpak"),
], ids=["debian11", "debian13", "flatpak"])
@pytest.mark.parametrize("app_exit, display, passes, said", [
    (124, '"$@"; exit $?', True, ""),
    (124, '"$@"; exit 5', True, ""),
    (3, '"$@"; exit $?', False, "3"),
    (0, '"$@"; exit 124', False, "0"),
    (124, "exit 1", False, "did not start"),
    (124, '"$@"; exit 1', False, "display was lost"),
], ids=["runs", "cleanup-fails", "app-ends", "app-closes", "never-started", "no-display"])
def test_the_gates_judge_the_app_by_its_own_exit_status(
        tmp_path, gate, app, app_exit, display, passes, said):
    """xvfb-run reports 5 when it cannot clean up after a good run, and 1
    when Xvfb never started or died; the app can go on without a window."""
    code = _code(gate)
    launch = code[code.rindex('report="$('):]
    launch = launch[:re.search(r'^.*the X display was lost.*$', launch, re.MULTILINE).end()]
    _stand_in(tmp_path, app, f"exit {app_exit}\n")
    _stand_in(tmp_path, "timeout", 'shift\n"$@"\n')
    _stand_in(tmp_path, "xvfb-run",
              'while [ "$1" != sh ]; do shift; done\n' + display + "\n")
    result = subprocess.run(
        ["bash", "-c", 'set -euo pipefail\nfail() { echo "$*" >&2; exit 1; }\n'
         'as_user() { "$@"; }\nwith_session_bus() { "$@"; }\nprint_logs() { :; }\n'
         f'home="$HOME"\napp_id=io.example.App\n{launch}'],
        env={"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)},
        capture_output=True, text=True)
    assert (result.returncode == 0) is passes, result.stderr
    assert said in result.stderr


def test_deb_recommends_the_libraries_of_both_browsers():
    recommends = ", ".join(lp.RECOMMENDS)
    for name in ("libgtk-3-0", "libasound2", "libx11-xcb1", "libnss3", "libgbm1"):
        assert name in recommends, name


def test_packages_job_uploads_both_packages_as_release_assets():
    upload = _step("Upload the AppImage and .deb")
    assert upload["uses"] == "actions/upload-artifact@v7"
    assert upload["with"]["name"] == "MeManga-${{ matrix.platform }}-packages"
    paths = [line.strip() for line in upload["with"]["path"].splitlines() if line.strip()]
    assert paths == ["${{ matrix.appimage_name }}", "${{ matrix.deb_name }}"]
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["retention-days"] == 7
