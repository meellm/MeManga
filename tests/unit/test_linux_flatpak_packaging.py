"""Linux downloads: the Flatpak bundle (issue #320).

The flatpak-packages job of the desktop build makes it from the tarball
each Linux leg checked (the Debian 11 build, glibc 2.31) with
packaging/linux/linux_package.py, then gates it with check_flatpak.sh. It
is not built from source, so it ships on the release page rather than on
Flathub. It is a required download: a failed Flatpak leg fails the build.

flatpak-builder and flatpak run on the CI runners only. These tests pin the
manifest (runtime and sandbox permissions), the staged tree, how the tools
are called, the gate's own checks against the manifest, and the workflow
wiring.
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
CHECK_FLATPAK = LINUX / "check_flatpak.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "desktop-build.yml"
APP_ID = "io.github.meellm.MeManga"

needs_posix = pytest.mark.skipif(sys.platform == "win32",
                                 reason="file modes and symlinks of the Linux packages")
needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="the gate script runs in bash on the Linux release legs")


def _load_script():
    spec = importlib.util.spec_from_file_location("memanga_linux_package_flatpak", SCRIPT)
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


@needs_posix
def test_cli_reports_flatpak_errors_without_a_traceback(tmp_path, app, capsys):
    out = tmp_path / "x.flatpak"
    assert lp.main(["flatpak", "--app", str(app), "--arch", "aarch64", "--out", str(out),
                    "--work", str(tmp_path / "work")]) == 1
    assert "error:" in capsys.readouterr().err
    assert not out.exists()


def test_cli_makes_only_the_published_kinds(capsys):
    # AppImage, .deb and Flatpak; there is no snap.
    with pytest.raises(SystemExit) as exc:
        lp.main(["snap"])
    assert exc.value.code == 2
    assert "invalid choice: 'snap'" in capsys.readouterr().err


# ── The gate script ─────────────────────────────────────────────────────

def test_gate_script_is_strict_ascii_bash():
    raw = CHECK_FLATPAK.read_bytes()
    assert raw.isascii() and b"\r" not in raw
    text = raw.decode()
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "\nset -euo pipefail\n" in text
    if sys.platform != "win32":
        assert os.access(CHECK_FLATPAK, os.X_OK)


@needs_bash
def test_gate_script_parses():
    subprocess.run(["bash", "-n", str(CHECK_FLATPAK)], check=True)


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
    # The window goes to Xvfb even on a host with a Wayland desktop: the
    # sandbox gets no Wayland socket, so fallback-x11 gives it X11.
    launch = ('timeout 20 flatpak run --user --nosocket=wayland '
              '--unset-env=WAYLAND_DISPLAY "$app_id"')
    assert verify in code and launch in code
    xvfb = 'with_session_bus xvfb-run -a -s "-ac -screen 0 1280x800x24"'
    assert code.index(xvfb) < code.index(launch)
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


def test_gate_prints_diagnostics_on_failure():
    code = _code(CHECK_FLATPAK)
    assert 'if [ "$status" -ne 0 ]; then\n    diagnose\n  fi' in code
    assert "-name runtime.log" in code and "ldd" in code
    # The trap is set before the first check that can fail.
    assert code.index("\ntrap on_exit EXIT\n") < code.index("\nflatpak --version\n")
    for line in ('flatpak info --user --show-permissions "$app_id"',
                 'flatpak run --user --command=sh "$app_id"',
                 'flatpak run -v --user --command=true "$app_id"'):
        assert line in code


# ── Workflow wiring ─────────────────────────────────────────────────────

FLATPAK_JOB = "flatpak-packages"


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _job(name):
    return _workflow()["jobs"][name]


def _step(job, name):
    (found,) = [s for s in _job(job)["steps"] if s.get("name") == name]
    return found


def _flat(step):
    return " ".join(step["run"].replace("\\\n", " ").split())


def test_flatpak_job_takes_each_checked_tarball():
    job = _job(FLATPAK_JOB)
    assert job["needs"] == "build"
    assert job["if"] == "${{ !cancelled() }}"
    assert "container" not in job and "permissions" not in job
    assert "continue-on-error" not in job
    assert job["runs-on"] == "${{ matrix.os }}"
    assert job["strategy"]["fail-fast"] is False
    cells = [
        {"os": "ubuntu-24.04", "platform": "linux-x64",
         "flatpak_arch": "x86_64", "flatpak_name": "MeManga-linux-x86_64.flatpak"},
        {"os": "ubuntu-24.04-arm", "platform": "linux-arm64",
         "flatpak_arch": "aarch64", "flatpak_name": "MeManga-linux-aarch64.flatpak"}]
    assert job["strategy"]["matrix"]["include"] == cells
    build_cells = {c["platform"]: c for c in
                   _workflow()["jobs"]["build"]["strategy"]["matrix"]["include"]}
    for cell in cells:
        # Each bundle is made on a runner of its tarball's architecture.
        assert build_cells[cell["platform"]]["os"] == cell["os"]
        assert cell["flatpak_arch"] in lp.FLATPAK_ARCHES
    for step_name in ("Checkout", "Download the Linux app",
                      "Download its third-party notices", "Unpack the checked Linux app"):
        _step(FLATPAK_JOB, step_name)
    assert _step(FLATPAK_JOB, "Checkout")["uses"] == "actions/checkout@v6"
    app = _step(FLATPAK_JOB, "Download the Linux app")
    notices = _step(FLATPAK_JOB, "Download its third-party notices")
    assert app["uses"] == notices["uses"] == "actions/download-artifact@v8"
    assert app["with"] == {"name": "MeManga-${{ matrix.platform }}", "path": "dist"}
    assert notices["with"] == {"name": "third-party-notices-${{ matrix.platform }}",
                               "path": "notices"}
    unpack = _step(FLATPAK_JOB, "Unpack the checked Linux app")["run"]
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
