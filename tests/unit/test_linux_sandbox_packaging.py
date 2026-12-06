"""Linux downloads: the Flatpak bundle and the snap (issue #320).

The flatpak-packages and snap-packages jobs of the desktop build make them
from the tarball each Linux leg checked (the Debian 11 build, glibc 2.31)
with packaging/linux/linux_package.py, then gate them with check_flatpak.sh
and check_snap.sh. Neither is built from source, so both ship on the
release page rather than on Flathub or the Snap Store. The Flatpak bundle
is a required download; the snap is optional, so a failed snap leg does
not fail the build.

flatpak-builder, snapcraft, flatpak and snapd run on the CI runners only.
These tests pin the manifest and snapcraft.yaml (runtime, base, sandbox
permissions and plugs), the staged trees, how the tools are called, the
gates' own checks against the manifest, and the workflow wiring.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
LINUX = REPO_ROOT / "packaging" / "linux"
SCRIPT = LINUX / "linux_package.py"
MANIFEST = LINUX / "flatpak" / "io.github.meellm.MeManga.yml"
SNAPCRAFT = LINUX / "snap" / "snapcraft.yaml.in"
CHECK_FLATPAK = LINUX / "check_flatpak.sh"
CHECK_SNAP = LINUX / "check_snap.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "desktop-build.yml"
APP_ID = "io.github.meellm.MeManga"

needs_posix = pytest.mark.skipif(sys.platform == "win32",
                                 reason="file modes and symlinks of the Linux packages")
needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="the gate scripts run in bash on the Linux release legs")


def _load_script():
    spec = importlib.util.spec_from_file_location("memanga_linux_package_sandbox", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lp = _load_script()


def _elf(machine: int) -> bytes:
    return b"\x7fELF\x02\x01\x01" + bytes(11) + struct.pack("<H", machine) + bytes(42)


def _make_app(folder: Path, machine: int) -> Path:
    (folder / "_internal" / "PySide6").mkdir(parents=True)
    launcher = folder / "MeManga"
    launcher.write_bytes(_elf(machine))
    launcher.chmod(0o775)
    (folder / "_internal" / "libQt6Core.so.6").write_bytes(_elf(machine))
    (folder / "_internal" / "PySide6" / "__init__.py").write_text("", encoding="utf-8")
    return folder


@pytest.fixture
def app(tmp_path):
    """A stand-in for the one-folder x86_64 app of the tarball."""
    return _make_app(tmp_path / "MeManga-linux-x64", 62)


@pytest.fixture
def arm_app(tmp_path):
    """A stand-in for the one-folder aarch64 app of the tarball."""
    return _make_app(tmp_path / "MeManga-linux-arm64", 183)


def _png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def _manifest() -> dict:
    return yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))


def _snapcraft(arch="amd64", version="1.2.3") -> dict:
    return yaml.safe_load(lp.render_snapcraft(version, arch))


# ── Flatpak manifest ────────────────────────────────────────────────────

def test_manifest_repackages_the_app_on_the_freedesktop_runtime():
    manifest = _manifest()
    assert manifest["id"] == APP_ID == lp.APP_ID
    assert lp.FLATPAK_MANIFEST == MANIFEST
    # Qt is inside the app, so the plain freedesktop runtime is enough;
    # 24.08 is end of life on Flathub.
    assert manifest["runtime"] == "org.freedesktop.Platform"
    assert manifest["runtime-version"] == "26.08"
    assert manifest["sdk"] == "org.freedesktop.Sdk"
    assert manifest["command"] == lp.COMMAND == "memanga-desktop"
    (module,) = manifest["modules"]
    assert module["name"] == "memanga"
    assert module["buildsystem"] == "simple"
    assert module["sources"] == [{"type": "dir", "path": "payload"}]
    # The launcher keeps the app's archive in an ELF section: no stripping.
    assert module["build-options"] == {"strip": False, "no-debuginfo": True}


def test_manifest_installs_the_staged_payload():
    (module,) = _manifest()["modules"]
    assert module["build-commands"] == [
        "mkdir -p /app/lib /app/share",
        "cp -a app /app/lib/memanga",
        "install -Dm755 memanga-desktop /app/bin/memanga-desktop",
        "cp -a usr/share/. /app/share/",
        f"install -Dm644 LICENSE /app/share/licenses/{APP_ID}/LICENSE",
    ]
    assert lp.FLATPAK_APP_DIR == "app/lib/memanga"


def test_manifest_sandbox_permissions_are_the_designed_ones():
    # Network for the sources, a window (Wayland, X11 only without it), the
    # GPU, the Downloads folder for saved chapters and the keyring for
    # stored logins; nothing else of the home folder or the host.
    assert _manifest()["finish-args"] == [
        "--share=network",
        "--share=ipc",
        "--socket=wayland",
        "--socket=fallback-x11",
        "--device=dri",
        "--filesystem=xdg-download",
        "--talk-name=org.freedesktop.secrets",
    ]


def test_manifest_is_ascii_with_unix_newlines():
    raw = MANIFEST.read_bytes()
    assert raw.isascii() and b"\r" not in raw and raw.endswith(b"\n")


# ── Flatpak staging and build ───────────────────────────────────────────

@needs_posix
def test_flatpak_payload_holds_what_the_manifest_installs(tmp_path, app):
    work = tmp_path / "work"
    manifest = lp.stage_flatpak(app, work, "1.2.3", "2026-01-31")
    assert manifest == work / f"{APP_ID}.yml"
    assert manifest.read_bytes() == MANIFEST.read_bytes()
    payload = work / "payload"
    assert (payload / "app" / "MeManga").read_bytes() == (app / "MeManga").read_bytes()
    assert os.access(payload / "app" / "MeManga", os.X_OK)
    assert (payload / "app/_internal/libQt6Core.so.6").is_file()
    command = payload / "memanga-desktop"
    assert os.access(command, os.X_OK)
    text = command.read_text(encoding="utf-8")
    assert text.startswith("#!/bin/sh\n")
    assert text.endswith('exec /app/lib/memanga/MeManga "$@"\n')
    share = payload / "usr" / "share"
    assert (share / f"applications/{APP_ID}.desktop").read_bytes() == lp.DESKTOP.read_bytes()
    for size in lp.ICON_SIZES:
        icon = share / f"icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
        assert _png_size(icon) == (size, size)
    metainfo = (share / f"metainfo/{APP_ID}.metainfo.xml").read_text(encoding="utf-8")
    assert '<release version="1.2.3" date="2026-01-31"/>' in metainfo
    assert (payload / "LICENSE").read_bytes() == (REPO_ROOT / "LICENSE").read_bytes()
    assert not list(work.rglob("*THIRD_PARTY_NOTICES*"))


@needs_posix
def test_flatpak_staging_needs_a_new_or_empty_work_dir(tmp_path, app):
    work = tmp_path / "work"
    work.mkdir()
    (work / "left-over").write_text("x", encoding="utf-8")
    with pytest.raises(lp.PackagingError, match="new or empty directory"):
        lp.stage_flatpak(app, work, "1.2.3", "2026-01-31")
    empty = tmp_path / "empty"
    empty.mkdir()
    lp.stage_flatpak(app, empty, "1.2.3", "2026-01-31")


@needs_posix
def test_build_flatpak_adds_flathub_builds_and_bundles(tmp_path, app):
    calls = []

    def run(cmd, check):
        assert check is True
        calls.append(cmd)
        if cmd[:2] == ["flatpak", "build-bundle"]:
            Path(cmd[-3]).write_bytes(b"flatpak")

    work = tmp_path / "work"
    out = lp.build_flatpak(app, "x86_64", tmp_path / "MeManga-linux-x86_64.flatpak",
                           work=work, version="0.5.0", run=run)
    remote, builder, bundle = calls
    assert remote == ["flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
                      "https://dl.flathub.org/repo/flathub.flatpakrepo"]
    assert builder == [
        "flatpak-builder", "--user", "--install-deps-from=flathub", "--assumeyes",
        "--force-clean", "--disable-rofiles-fuse", "--arch=x86_64",
        "--default-branch=master", f"--state-dir={work / 'state'}",
        f"--repo={work / 'repo'}", str(work / "build"), str(work / f"{APP_ID}.yml")]
    assert bundle == [
        "flatpak", "build-bundle", "--arch=x86_64",
        "--runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo",
        str(work / "repo"), str(out), APP_ID, "master"]
    assert out.read_bytes() == b"flatpak"
    assert "0.5.0" in (work / "payload/usr/share/metainfo" /
                       f"{APP_ID}.metainfo.xml").read_text(encoding="utf-8")


@needs_posix
def test_build_flatpak_checks_the_architecture_first(tmp_path, app, arm_app):
    def run(*a, **k):
        raise AssertionError("no tool may run")

    with pytest.raises(lp.PackagingError, match="not aarch64"):
        lp.build_flatpak(app, "aarch64", tmp_path / "x.flatpak", work=tmp_path / "w1",
                         version="0.5.0", run=run)
    with pytest.raises(lp.PackagingError, match="no Flatpak architecture 'arm64'"):
        lp.build_flatpak(arm_app, "arm64", tmp_path / "x.flatpak", work=tmp_path / "w2",
                         version="0.5.0", run=run)
    assert not (tmp_path / "w1").exists() and not (tmp_path / "w2").exists()


@needs_posix
def test_build_flatpak_fails_when_no_bundle_was_written(tmp_path, app):
    with pytest.raises(lp.PackagingError, match="wrote no"):
        lp.build_flatpak(app, "x86_64", tmp_path / "x.flatpak", work=tmp_path / "w",
                         version="0.5.0", run=lambda cmd, check: None)


# ── snapcraft.yaml ──────────────────────────────────────────────────────

def test_snap_is_strict_on_core24_with_the_given_version():
    snap = _snapcraft()
    assert snap["name"] == "memanga"
    assert snap["title"] == "MeManga"
    assert snap["version"] == "1.2.3"
    assert snap["summary"] == lp.SUMMARY
    assert snap["license"] == "MIT"
    # core22 would need the Ubuntu 22.04 runners GitHub is retiring; the
    # base does not limit the user's system, which only needs snapd.
    assert snap["base"] == "core24"
    assert snap["confinement"] == "strict"
    assert snap["grade"] == "stable"
    assert snap["icon"] == "icon.png"
    for key in ("website", "source-code", "issues", "contact"):
        assert str(snap[key]).startswith(lp.HOMEPAGE)


@pytest.mark.parametrize("arch, triplet", [("amd64", "x86_64-linux-gnu"),
                                           ("arm64", "aarch64-linux-gnu")])
def test_snap_is_built_on_and_for_one_architecture(arch, triplet):
    snap = _snapcraft(arch)
    assert snap["platforms"] == {arch: {"build-on": [arch], "build-for": [arch]}}
    env = snap["apps"]["memanga"]["environment"]
    assert env == {"LD_LIBRARY_PATH": f"$SNAP/usr/lib/{triplet}:$SNAP/lib/{triplet}",
                   # The browsers go to the folder every revision shares.
                   "XDG_CACHE_HOME": "$SNAP_USER_COMMON/.cache"}


def test_snap_app_runs_the_launcher_with_the_designed_plugs():
    (name,) = _snapcraft()["apps"]
    app = _snapcraft()["apps"][name]
    assert name == "memanga"
    assert app["command"] == f"{lp.SNAP_APP_DIR}/MeManga" == "lib/memanga/MeManga"
    assert app["desktop"] == f"usr/share/applications/{APP_ID}.desktop"
    assert app["plugs"] == [
        "desktop", "desktop-legacy", "wayland", "x11", "opengl", "network", "home",
        "removable-media", "password-manager-service", "browser-support"]


def test_snap_parts_dump_the_payload_and_stage_the_system_libraries():
    parts = _snapcraft()["parts"]
    assert set(parts) == {"memanga", "system-libraries"}
    assert parts["memanga"] == {"plugin": "dump", "source": "payload"}
    libs = parts["system-libraries"]
    assert libs["plugin"] == "nil"
    staged = libs["stage-packages"]
    assert len(staged) == len(set(staged))
    # What the .deb depends on (but glibc, which the base has) ...
    depends = {d.split()[0] for d in lp.DEPENDS} - {"libc6"}
    assert depends <= set(staged)
    # ... and what the browsers Playwright downloads need, under their
    # Ubuntu 24.04 names.
    assert {"libgtk-3-0t64", "libasound2t64", "libx11-xcb1", "libdbus-glib-1-2",
            "libnss3", "libnspr4", "libgbm1"} <= set(staged)


def test_snapcraft_template_is_ascii_with_unix_newlines():
    raw = SNAPCRAFT.read_bytes()
    assert raw.isascii() and b"\r" not in raw and raw.endswith(b"\n")


@pytest.mark.parametrize("version, arch, message", [
    ("1.2.3", "x86_64", "no snap architecture"),
    ("1.2.3", "aarch64", "no snap architecture"),
    ("1." + "0" * 40, "amd64", "not a snap version"),
    ("1.2.3_4", "amd64", "not a snap version"),
    ("v1.2.3", "amd64", "not a snap version"),
])
def test_render_snapcraft_rejects_bad_values(version, arch, message):
    with pytest.raises(lp.PackagingError, match=message):
        lp.render_snapcraft(version, arch)


def test_render_snapcraft_needs_a_complete_template(tmp_path):
    text = SNAPCRAFT.read_text(encoding="utf-8")
    missing = tmp_path / "missing.in"
    missing.write_text(text.replace("@TRIPLET@", "x86_64-linux-gnu"), encoding="utf-8")
    with pytest.raises(lp.PackagingError, match="@TRIPLET@ is missing"):
        lp.render_snapcraft("1.2.3", "amd64", missing)
    extra = tmp_path / "extra.in"
    extra.write_text(text + "# @OTHER@\n", encoding="utf-8")
    with pytest.raises(lp.PackagingError, match="left unfilled: @OTHER@"):
        lp.render_snapcraft("1.2.3", "amd64", extra)


# ── Snap staging and build ──────────────────────────────────────────────

@needs_posix
def test_snap_project_holds_the_yaml_icon_and_payload(tmp_path, app):
    work = tmp_path / "work"
    lp.stage_snap(app, work, "amd64", "1.2.3", "2026-01-31")
    snap = yaml.safe_load((work / "snap" / "snapcraft.yaml").read_text(encoding="utf-8"))
    assert snap == _snapcraft("amd64", "1.2.3")
    assert _png_size(work / snap["icon"]) == (512, 512)
    payload = work / "payload"
    launcher = payload / snap["apps"]["memanga"]["command"]
    assert launcher.read_bytes() == (app / "MeManga").read_bytes()
    assert os.access(launcher, os.X_OK)
    assert (payload / "lib/memanga/_internal/libQt6Core.so.6").is_file()
    # snapcraft finds the desktop entry in the staged payload.
    assert (payload / snap["apps"]["memanga"]["desktop"]).read_bytes() \
        == lp.DESKTOP.read_bytes()
    for size in lp.ICON_SIZES:
        icon = payload / f"usr/share/icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
        assert _png_size(icon) == (size, size)
    metainfo = (payload / f"usr/share/metainfo/{APP_ID}.metainfo.xml").read_text(
        encoding="utf-8")
    assert '<release version="1.2.3" date="2026-01-31"/>' in metainfo
    assert not list(work.rglob("*THIRD_PARTY_NOTICES*"))


@needs_posix
def test_snap_staging_needs_a_new_or_empty_work_dir(tmp_path, app):
    work = tmp_path / "work"
    (work / "snap").mkdir(parents=True)
    with pytest.raises(lp.PackagingError, match="new or empty directory"):
        lp.stage_snap(app, work, "amd64", "1.2.3", "2026-01-31")


@needs_posix
def test_build_snap_packs_in_destructive_mode(tmp_path, app):
    seen = {}

    def run(cmd, cwd, env, check):
        seen.update(cmd=cmd, cwd=cwd, env=env, check=check)
        seen["yaml"] = (Path(cwd) / "snap" / "snapcraft.yaml").read_text(encoding="utf-8")
        packed = Path(cmd[-1])
        # snapcraft 9 refuses to write a package outside its project tree.
        assert packed.resolve().is_relative_to(Path(cwd).resolve()), packed
        packed.write_bytes(b"snap")

    work = tmp_path / "work"
    # The output goes to another folder, as the checkout is in CI.
    out = lp.build_snap(app, "amd64", tmp_path / "checkout" / "MeManga-linux-amd64.snap",
                        work=work, version="0.5.0", run=run)
    packed = work.resolve() / "MeManga-linux-amd64.snap"
    assert seen["cmd"] == ["snapcraft", "pack", "--destructive-mode", "--output", str(packed)]
    assert seen["cwd"] == work.resolve() and seen["check"] is True
    assert seen["env"]["LANG"] == seen["env"]["LC_ALL"] == "C.UTF-8"
    assert "version: '0.5.0'" in seen["yaml"]
    assert out == (tmp_path / "checkout" / "MeManga-linux-amd64.snap").resolve()
    assert out.read_bytes() == b"snap"
    # Moved, not copied: the work dir keeps no second package.
    assert not packed.exists()


@needs_posix
def test_build_snap_fails_when_snapcraft_wrote_no_package(tmp_path, app):
    out = tmp_path / "MeManga-linux-amd64.snap"
    with pytest.raises(lp.PackagingError, match="snapcraft wrote no"):
        lp.build_snap(app, "amd64", out, work=tmp_path / "w", version="0.5.0",
                      run=lambda cmd, cwd, env, check: None)
    assert not out.exists()


@needs_posix
def test_build_snap_checks_the_architecture_first(tmp_path, app, arm_app):
    def run(*a, **k):
        raise AssertionError("no tool may run")

    with pytest.raises(lp.PackagingError, match="not arm64"):
        lp.build_snap(app, "arm64", tmp_path / "x.snap", work=tmp_path / "w1",
                      version="0.5.0", run=run)
    with pytest.raises(lp.PackagingError, match="no snap architecture 'aarch64'"):
        lp.build_snap(arm_app, "aarch64", tmp_path / "x.snap", work=tmp_path / "w2",
                      version="0.5.0", run=run)


@needs_posix
@pytest.mark.parametrize("cmd, arch", [("flatpak", "aarch64"), ("snap", "arm64")])
def test_cli_reports_sandbox_errors_without_a_traceback(tmp_path, app, capsys, cmd, arch):
    out = tmp_path / f"x.{cmd}"
    assert lp.main([cmd, "--app", str(app), "--arch", arch, "--out", str(out),
                    "--work", str(tmp_path / "work")]) == 1
    assert "error:" in capsys.readouterr().err
    assert not out.exists()


# ── The gate scripts ────────────────────────────────────────────────────

GATES = (CHECK_FLATPAK, CHECK_SNAP)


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


def test_flatpak_gate_checks_the_manifest_runtime_and_permissions():
    code = _code(CHECK_FLATPAK)
    manifest = _manifest()
    assert f"runtime_branch={manifest['runtime-version']}\n" in code
    assert f"remote_url={lp.FLATPAK_REMOTE_URL}\n" in code
    assert 'flatpak install --user -y --noninteractive --bundle "$bundle"' in code
    assert '"org.freedesktop.Platform/$arch/$runtime_branch"' in code
    # Each permission set of the gate is the manifest's.
    granted = {}
    for arg in manifest["finish-args"]:
        key, value = arg[2:].split("=", 1)
        granted.setdefault(key, []).append(value)
    for key, plural in (("share", "shared"), ("device", "devices"),
                        ("filesystem", "filesystems")):
        expected = " ".join(sorted(granted.pop(key)))
        assert f'expect_perms {plural} "{expected}"' in code, key
    # flatpak may list fallback-x11 as x11 too; x11 alone is never accepted.
    sockets = " ".join(sorted(granted.pop("socket")))
    assert sockets == "fallback-x11 wayland"
    assert f'"{sockets}" | "{sockets} x11") ;;' in code
    (name,) = granted.pop("talk-name")
    assert f'[ "$names" = "{name}=talk" ]' in code
    assert not granted
    # No other kind of permission (features, persistent, ...).
    assert '[ "$keys" = "devices filesystems shared sockets" ]' in code
    assert 'echo "$perms"\ncheck_permissions\n' in code


# What `flatpak info --user --show-permissions` printed for the bundle on
# the ubuntu-24.04 runner (flatpak 1.14.6): fallback-x11 shows as x11 too.
FLATPAK_1_14_PERMISSIONS = """\
[Context]
shared=network;ipc;
sockets=x11;wayland;fallback-x11;
devices=dri;
filesystems=xdg-download;

[Session Bus Policy]
org.freedesktop.secrets=talk
"""


def _check_permissions(text):
    return subprocess.run(["bash", str(CHECK_FLATPAK), "--permissions"], input=text,
                          capture_output=True, text=True)


@needs_bash
@pytest.mark.parametrize("text", [
    FLATPAK_1_14_PERMISSIONS,
    FLATPAK_1_14_PERMISSIONS.replace("sockets=x11;wayland;fallback-x11;",
                                     "sockets=wayland;fallback-x11;"),
    FLATPAK_1_14_PERMISSIONS.replace("shared=network;ipc;", "shared=ipc;network"),
], ids=["flatpak-1.14", "fallback-x11-alone", "other-order"])
def test_flatpak_gate_accepts_the_manifest_permissions(text):
    result = _check_permissions(text)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK: the permissions are the manifest's" in result.stdout


@needs_bash
@pytest.mark.parametrize("old, new, message", [
    ("sockets=x11;wayland;fallback-x11;", "sockets=x11;wayland;fallback-x11;pulseaudio;",
     "sockets is 'fallback-x11 pulseaudio wayland x11'"),
    ("sockets=x11;wayland;fallback-x11;", "sockets=x11;wayland;fallback-x11;ssh-auth;",
     "sockets is 'fallback-x11 ssh-auth wayland x11'"),
    ("sockets=x11;wayland;fallback-x11;", "sockets=x11;wayland;", "sockets is 'wayland x11'"),
    ("sockets=x11;wayland;fallback-x11;", "sockets=wayland;", "sockets is 'wayland'"),
    ("shared=network;ipc;", "shared=network;", "shared is 'network'"),
    ("devices=dri;", "devices=dri;all;", "devices is 'all dri'"),
    ("filesystems=xdg-download;", "filesystems=xdg-download;home;",
     "filesystems is 'home xdg-download'"),
    ("filesystems=xdg-download;\n", "filesystems=xdg-download;\nfeatures=devel;\n",
     "the [Context] permissions are 'devices features filesystems shared sockets'"),
    ("org.freedesktop.secrets=talk", "org.freedesktop.secrets=own",
     "the D-Bus policy is 'org.freedesktop.secrets=own'"),
    ("org.freedesktop.secrets=talk",
     "org.freedesktop.secrets=talk\norg.freedesktop.Notifications=talk", "the D-Bus policy"),
    ("org.freedesktop.secrets=talk\n", "org.freedesktop.secrets=talk\n\n"
     "[System Bus Policy]\norg.freedesktop.NetworkManager=talk\n", "the D-Bus policy"),
    ("devices=dri;\n", "", "the [Context] permissions are 'filesystems shared sockets'"),
])
def test_flatpak_gate_rejects_other_permissions(old, new, message):
    assert old in FLATPAK_1_14_PERMISSIONS
    result = _check_permissions(FLATPAK_1_14_PERMISSIONS.replace(old, new))
    assert result.returncode == 1, result.stdout
    assert f"::error::{message}" in result.stderr


def test_flatpak_gate_installs_runs_and_uninstalls():
    code = _code(CHECK_FLATPAK)
    assert "[ -z \"$(find \"$location\" -iname '*THIRD_PARTY_NOTICES*')\" ]" in code
    assert ('third_party_notices.py" check-bundle "$files/lib/memanga"' in code)
    assert 'appstreamcli validate --no-net "$files/share/metainfo/$app_id.metainfo.xml"' in code
    assert 'desktop-file-validate "$desktop"' in code
    verify = 'with_session_bus flatpak run --user "$app_id" --verify-playwright'
    launch = 'timeout 20 flatpak run --user "$app_id"'
    assert verify in code and launch in code
    assert 'xvfb-run -a -s "-ac -screen 0 1280x800x24"' in code
    assert '[ "$status" -ne 124 ]' in code
    uninstall = 'flatpak uninstall --user -y --noninteractive --delete-data "$app_id"'
    assert code.index("--bundle") < code.index(verify) < code.index(launch) \
        < code.index(uninstall)
    # The linter's Flathub rules do not apply to a bundle: it never gates,
    # and it runs after every check, with time limits.
    for target in ('manifest "$work/$app_id.yml"', 'repo "$work/repo"'):
        line = [ln for ln in code.splitlines() if target in ln]
        assert line and line[0].rstrip().endswith("|| true"), target
        assert code.index(uninstall) < code.index(target)
    assert "timeout 900 flatpak install --user -y --noninteractive flathub " \
        "org.flatpak.Builder" in code


def test_gates_print_diagnostics_on_failure():
    for script, first_check in ((CHECK_FLATPAK, "\nflatpak --version\n"),
                                (CHECK_SNAP, "\nsnap version\n")):
        code = _code(script)
        assert 'if [ "$status" -ne 0 ]; then\n    diagnose\n  fi' in code, script.name
        assert "-name runtime.log" in code and "ldd" in code, script.name
        # The trap is set before the first check that can fail.
        assert code.index("\ntrap on_exit EXIT\n") < code.index(first_check), script.name
    flatpak = _code(CHECK_FLATPAK)
    for line in ('flatpak info --user --show-permissions "$app_id"',
                 'flatpak run --user --command=sh "$app_id"',
                 'flatpak run -v --user --command=true "$app_id"'):
        assert line in flatpak
    snap = _code(CHECK_SNAP)
    for line in ("snap changes", "snap tasks --last=install", 'snap connections "$name"',
                 "apparmor=\"DENIED\"|type=1326", "journalctl -u snapd",
                 'snap run --shell "$name"'):
        assert line in snap


def test_snap_gate_connections_match_the_snap_plugs():
    code = _code(CHECK_SNAP)
    auto = "desktop desktop-legacy wayland x11 opengl network home browser-support"
    manual = "removable-media password-manager-service"
    assert f"for plug in {auto}; do" in code
    assert f"for plug in {manual}; do" in code
    plugs = _snapcraft()["apps"]["memanga"]["plugs"]
    assert sorted(plugs) == sorted(auto.split() + manual.split())


def test_snap_gate_installs_runs_and_removes():
    code = _code(CHECK_SNAP)
    assert "grep -qi 'THIRD_PARTY_NOTICES' <<<\"$listing\"" in code
    for line in ("grep -qx 'base: core24'", "grep -qx 'confinement: strict'",
                 'grep -qxF -e "- $(dpkg --print-architecture)"'):
        assert line in code
    install = 'sudo snap install --dangerous "$snap_file"'
    verify = 'snap run "$name" --verify-playwright'
    launch = 'timeout 20 snap run "$name"'
    remove = 'sudo snap remove --purge "$name"'
    assert code.index(install) < code.index(verify) < code.index(launch) < code.index(remove)
    # The browsers went to the snap's XDG_CACHE_HOME, shared by its revisions.
    browsers = '[ -d "$data/common/.cache/ms-playwright" ]'
    assert code.index(verify) < code.index(browsers) < code.index(launch)
    assert 'data="$HOME/snap/$name"' in code
    assert _snapcraft()["apps"]["memanga"]["environment"]["XDG_CACHE_HOME"] == \
        "$SNAP_USER_COMMON/.cache"
    assert ('third_party_notices.py" check-bundle "/snap/$name/current/lib/memanga"'
            in code)
    assert 'desktop-file-validate "$desktop"' in code
    assert 'grep -q "^Icon=/snap/$name/" "$desktop"' in code
    assert '[ "$status" -ne 124 ]' in code


# ── Workflow wiring ─────────────────────────────────────────────────────

FLATPAK_JOB, SNAP_JOB = "flatpak-packages", "snap-packages"


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _job(name):
    return _workflow()["jobs"][name]


def _step(job, name):
    (found,) = [s for s in _job(job)["steps"] if s.get("name") == name]
    return found


def _flat(step):
    return " ".join(step["run"].replace("\\\n", " ").split())


@pytest.mark.parametrize("name, cells", [
    (FLATPAK_JOB, [
        {"os": "ubuntu-24.04", "platform": "linux-x64",
         "flatpak_arch": "x86_64", "flatpak_name": "MeManga-linux-x86_64.flatpak"},
        {"os": "ubuntu-24.04-arm", "platform": "linux-arm64",
         "flatpak_arch": "aarch64", "flatpak_name": "MeManga-linux-aarch64.flatpak"}]),
    (SNAP_JOB, [
        {"os": "ubuntu-24.04", "platform": "linux-x64",
         "snap_arch": "amd64", "snap_name": "MeManga-linux-amd64.snap"},
        {"os": "ubuntu-24.04-arm", "platform": "linux-arm64",
         "snap_arch": "arm64", "snap_name": "MeManga-linux-arm64.snap"}]),
])
def test_sandbox_jobs_take_each_checked_tarball(name, cells):
    job = _job(name)
    assert job["needs"] == "build"
    assert job["if"] == "${{ !cancelled() }}"
    assert "container" not in job and "permissions" not in job
    assert job["runs-on"] == "${{ matrix.os }}"
    assert job["strategy"]["fail-fast"] is False
    assert job["strategy"]["matrix"]["include"] == cells
    build_cells = {c["platform"]: c for c in
                   _workflow()["jobs"]["build"]["strategy"]["matrix"]["include"]}
    for cell in cells:
        # The core24 snap builds in destructive mode on an Ubuntu 24.04 host.
        assert build_cells[cell["platform"]]["os"] == cell["os"]
        assert cell["os"].startswith("ubuntu-24.04")
        assert cell.get("flatpak_arch", "x86_64") in lp.FLATPAK_ARCHES
        assert cell.get("snap_arch", "amd64") in lp.SNAP_ARCHES
    for step_name in ("Checkout", "Download the Linux app",
                      "Download its third-party notices", "Unpack the checked Linux app"):
        _step(name, step_name)
    assert _step(name, "Checkout")["uses"] == "actions/checkout@v6"
    app = _step(name, "Download the Linux app")
    notices = _step(name, "Download its third-party notices")
    assert app["uses"] == notices["uses"] == "actions/download-artifact@v8"
    assert app["with"] == {"name": "MeManga-${{ matrix.platform }}", "path": "dist"}
    assert notices["with"] == {"name": "third-party-notices-${{ matrix.platform }}",
                               "path": "notices"}
    unpack = _step(name, "Unpack the checked Linux app")["run"]
    assert 'tar -xzf "dist/MeManga-${{ matrix.platform }}.tar.gz" -C app' in unpack


def test_flatpak_job_builds_gates_and_uploads_in_order():
    names = [s["name"] for s in _job(FLATPAK_JOB)["steps"]]
    assert names == [
        "Checkout",
        "Download the Linux app",
        "Download its third-party notices",
        "Install the packaging tools",
        "Unpack the checked Linux app",
        "Build the Flatpak bundle",
        "Verify the Flatpak bundle",
        "Upload the Flatpak bundle",
    ]
    # A required download: every step must pass, nothing is skipped.
    for step in _job(FLATPAK_JOB)["steps"]:
        assert "if" not in step and "continue-on-error" not in step, step["name"]
    tools = _flat(_step(FLATPAK_JOB, "Install the packaging tools"))
    assert ("install -y --no-install-recommends flatpak flatpak-builder appstream "
            "desktop-file-utils xvfb xauth dbus-daemon") in tools
    assert "snap" not in tools
    assert "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0" in tools
    assert 'sudo loginctl enable-linger "$(id -un)"' in tools
    assert 'echo "XDG_RUNTIME_DIR=/run/user/$(id -u)" >> "$GITHUB_ENV"' in tools
    assert _flat(_step(FLATPAK_JOB, "Build the Flatpak bundle")) == (
        'python3 packaging/linux/linux_package.py flatpak '
        '--app "app/MeManga-${{ matrix.platform }}" '
        '--arch "${{ matrix.flatpak_arch }}" --out "${{ matrix.flatpak_name }}" '
        '--work "$RUNNER_TEMP/memanga-flatpak"')
    assert _flat(_step(FLATPAK_JOB, "Verify the Flatpak bundle")) == (
        'bash packaging/linux/check_flatpak.sh "${{ matrix.flatpak_name }}" '
        'notices/THIRD_PARTY_NOTICES.txt "$RUNNER_TEMP/memanga-flatpak"')
    for name in ("Build the Flatpak bundle", "Verify the Flatpak bundle"):
        assert _step(FLATPAK_JOB, name)["timeout-minutes"] <= 30, name
    upload = _step(FLATPAK_JOB, "Upload the Flatpak bundle")
    assert upload["uses"] == "actions/upload-artifact@v7"
    assert upload["with"] == {"name": "MeManga-${{ matrix.platform }}-flatpak",
                              "path": "${{ matrix.flatpak_name }}",
                              "if-no-files-found": "error", "retention-days": 7}


def test_snap_job_builds_gates_and_uploads_in_order():
    names = [s["name"] for s in _job(SNAP_JOB)["steps"]]
    assert names == [
        "Checkout",
        "Download the Linux app",
        "Download its third-party notices",
        "Install the packaging tools",
        "Unpack the checked Linux app",
        "Build the snap",
        "Verify the snap",
        "Upload the snap",
        "Record the snap result",
    ]
    tools = _flat(_step(SNAP_JOB, "Install the packaging tools"))
    assert ("install -y --no-install-recommends desktop-file-utils xvfb xauth "
            "squashfs-tools snapd") in tools
    assert "sudo snap wait system seed.loaded" in tools
    assert "sudo snap install snapcraft --classic --channel=9.x/stable" in tools
    assert 'sudo loginctl enable-linger "$(id -un)"' in tools
    assert 'echo "XDG_RUNTIME_DIR=/run/user/$(id -u)" >> "$GITHUB_ENV"' in tools
    assert _flat(_step(SNAP_JOB, "Build the snap")) == (
        'status=0 '
        'sudo python3 packaging/linux/linux_package.py snap '
        '--app "app/MeManga-${{ matrix.platform }}" '
        '--arch "${{ matrix.snap_arch }}" --out "${{ matrix.snap_name }}" '
        '--work "$RUNNER_TEMP/memanga-snap" || status=$? '
        'if [ "$status" -ne 0 ]; then '
        "sudo find /root -path '*/snapcraft/log/*.log' -exec tail -n 300 {} + || true "
        'exit "$status" fi '
        'sudo chown "$(id -u):$(id -g)" "${{ matrix.snap_name }}"')
    assert _flat(_step(SNAP_JOB, "Verify the snap")) == (
        'bash packaging/linux/check_snap.sh "${{ matrix.snap_name }}" '
        'notices/THIRD_PARTY_NOTICES.txt')
    for name in ("Build the snap", "Verify the snap"):
        assert _step(SNAP_JOB, name)["timeout-minutes"] <= 30, name
    upload = _step(SNAP_JOB, "Upload the snap")
    assert upload["uses"] == "actions/upload-artifact@v7"
    assert upload["with"] == {"name": "MeManga-${{ matrix.platform }}-snap",
                              "path": "${{ matrix.snap_name }}",
                              "if-no-files-found": "error", "retention-days": 7}


def test_a_failed_snap_step_does_not_fail_the_build_and_uploads_nothing():
    # The snap is optional (#320): the release needs the whole desktop
    # build, so a failed snap step must not fail the job. Each step runs
    # only after the one before passed, so only a checked snap is uploaded.
    job = _job(SNAP_JOB)
    assert "continue-on-error" not in job
    chain = [("Install the packaging tools", "tools", None),
             ("Build the snap", "build", "${{ steps.tools.outcome == 'success' }}"),
             ("Verify the snap", "verify", "${{ steps.build.outcome == 'success' }}"),
             ("Upload the snap", "upload", "${{ steps.verify.outcome == 'success' }}")]
    for name, step_id, condition in chain:
        step = _step(SNAP_JOB, name)
        assert step["id"] == step_id, name
        assert step["continue-on-error"] is True, name
        assert step.get("if") == condition, name
    for step in job["steps"]:
        if step["name"] not in [c[0] for c in chain]:
            assert "continue-on-error" not in step, step["name"]


def test_the_snap_result_is_recorded():
    record = _step(SNAP_JOB, "Record the snap result")
    assert record["if"] == "${{ !cancelled() }}"
    assert record["env"] == {
        "SNAP_NAME": "${{ matrix.snap_name }}",
        "TOOLS": "${{ steps.tools.outcome }}",
        "BUILD": "${{ steps.build.outcome }}",
        "VERIFY": "${{ steps.verify.outcome }}",
        "UPLOAD": "${{ steps.upload.outcome }}",
    }
    run = record["run"]
    assert 'if [ "$UPLOAD" = success ]; then' in run
    assert ("::warning::$SNAP_NAME was not uploaded ($result); "
            "a release from this run ships without it.") in run
    assert run.count('>> "$GITHUB_STEP_SUMMARY"') == 2


@needs_bash
@pytest.mark.parametrize("outcomes, uploaded", [
    (("success", "success", "success", "success"), True),
    (("success", "success", "failure", "skipped"), False),
    (("success", "failure", "skipped", "skipped"), False),
    (("failure", "skipped", "skipped", "skipped"), False),
    (("success", "success", "success", "failure"), False),
])
def test_the_snap_result_step_reports_each_outcome(tmp_path, outcomes, uploaded):
    record = _step(SNAP_JOB, "Record the snap result")
    summary = tmp_path / "summary.md"
    env = dict(os.environ, SNAP_NAME="MeManga-linux-amd64.snap",
               GITHUB_STEP_SUMMARY=str(summary),
               **dict(zip(("TOOLS", "BUILD", "VERIFY", "UPLOAD"), outcomes)))
    result = subprocess.run(["bash", "-e", "-c", record["run"]], env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    states = ("tools: {}, build: {}, checks: {}, upload: {}").format(*outcomes)
    if uploaded:
        assert "::warning::" not in result.stdout
        assert summary.read_text(encoding="utf-8") == (
            f"MeManga-linux-amd64.snap: uploaded ({states})\n")
    else:
        assert result.stdout == (
            f"::warning::MeManga-linux-amd64.snap was not uploaded ({states}); "
            "a release from this run ships without it.\n")
        assert "**MeManga-linux-amd64.snap: not uploaded**" in summary.read_text(
            encoding="utf-8")
