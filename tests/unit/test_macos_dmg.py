"""The macOS disk image scripts (issue #320).

The release ships MeManga.app on a `.dmg`: `packaging/macos/adhoc_sign.sh`
seals the unsigned app, `packaging/macos/make_dmg.sh` builds the image and
`packaging/macos/check_dmg.sh` is the release gate on it. They drive
Apple's tools (codesign, ditto, hdiutil), so the real run is the macOS CI
legs. Here they run against small stand-ins for those tools on PATH,
which proves the scripts' own logic: the arguments they pass, the retry
on "Resource busy", which checks fail the gate, and that the image is
always detached.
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

REPO_ROOT = Path(__file__).resolve().parents[2]
MACOS_DIR = REPO_ROOT / "packaging" / "macos"
ADHOC_SIGN = MACOS_DIR / "adhoc_sign.sh"
MAKE_DMG = MACOS_DIR / "make_dmg.sh"
CHECK_DMG = MACOS_DIR / "check_dmg.sh"
SCRIPTS = (ADHOC_SIGN, MAKE_DMG, CHECK_DMG)

needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="the scripts run in bash on the macOS release legs")


def _load_macos_app():
    spec = importlib.util.spec_from_file_location(
        "memanga_macos_app_dmg", REPO_ROOT / "packaging" / "macos_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


macos_app = _load_macos_app()


# ── what the scripts say (static) ───────────────────────────────────────

def _code(path):
    """The script without comment lines."""
    return "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("#"))


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_are_strict_ascii_bash(script):
    raw = script.read_bytes()
    assert raw.isascii(), script.name
    assert b"\r" not in raw, script.name
    text = raw.decode("ascii")
    assert text.startswith("#!/usr/bin/env bash\n"), script.name
    assert "\nset -euo pipefail\n" in text, script.name
    if sys.platform != "win32":
        assert os.stat(script).st_mode & 0o111 == 0o111, f"{script.name} is not executable"


def test_adhoc_sign_seals_the_bundle_and_proves_it():
    code = _code(ADHOC_SIGN)
    # The libraries inside are signed before the bundle is sealed.
    assert 'codesign --force --deep --sign - "$app"' in code
    assert 'codesign --verify --deep --strict --verbose=2 "$app"' in code
    assert 'grep -qx "Signature=adhoc"' in code
    assert 'grep -qx "Identifier=$bundle_id"' in code
    # No Developer ID or hardened runtime on this path.
    assert "--options runtime" not in code and "--timestamp" not in code


def test_make_dmg_uses_plain_hdiutil_udzo_with_an_applications_link():
    code = _code(MAKE_DMG)
    assert 'ditto "$app" "$stage/$(basename "$app")"' in code
    assert 'ln -s /Applications "$stage/Applications"' in code
    assert ('hdiutil create -volname "$volname" -srcfolder "$stage" \\\n'
            '      -fs HFS+ -format UDZO -ov "$out"') in code
    assert 'volname="MeManga"' in code and "max_attempts=5" in code
    assert 'grep -q "Resource busy"' in code
    assert "create-dmg" not in code


def test_check_dmg_mounts_read_only_and_always_detaches():
    code = _code(CHECK_DMG)
    assert ('hdiutil attach "$dmg" -nobrowse -readonly -noautoopen '
            '-mountpoint "$mnt"') in code
    assert "trap cleanup EXIT" in code
    assert code.index("trap cleanup EXIT") < code.index("hdiutil attach")
    assert 'hdiutil detach "$mnt" -force' in code
    assert "validate_args=(--path \"$app\" --arch \"$arch\" --require-signed)" in code
    assert 'codesign --verify --deep --strict --verbose=2 "$app"' in code
    assert '"$app/Contents/MacOS/MeManga" --verify-playwright' in code
    # Everything else is checked before the app is run.
    assert code.index("--require-signed") < code.index("--verify-playwright")
    # The Qt Quick self-test's time is printed, not judged.
    assert 'echo "Qt Quick self-test, start to exit: $((SECONDS - started)) s"' in code


def test_check_dmg_developer_id_path_checks_notarization():
    code = _code(CHECK_DMG)
    branch = code.split('if [ "$signing" = "adhoc" ]; then', 1)[1].split("\nfi\n", 1)[0]
    developer_id = branch.split("else", 1)[1]
    assert 'grep -q "^Authority=Developer ID Application"' in developer_id
    assert 'xcrun stapler validate "$app"' in developer_id
    assert 'spctl --assess --type execute --verbose=4 "$app"' in developer_id
    assert "source=Notarized Developer ID" in developer_id
    assert developer_id.index("--global-enable") < developer_id.index("spctl --assess")
    assert "assessments enabled" in developer_id
    assert "validate_args+=(--require-stapled)" in code


# ── running the scripts against stand-in tools ───────────────────────────

HDIUTIL = r"""#!/usr/bin/env bash
echo "hdiutil $*" >> "$STUB_LOG"
case "$1" in
  create)
    n=$(( $(cat "$STUB_DIR/create-count" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "$STUB_DIR/create-count"
    if [ "$n" -le "${BUSY_TIMES:-0}" ]; then
      echo "hdiutil: create failed - ${FAIL_MESSAGE:-Resource busy}" >&2
      exit 1
    fi
    prev=""
    for arg in "$@"; do
      if [ "$prev" = "-srcfolder" ]; then
        (cd "$arg" && ls -A | LC_ALL=C sort && readlink Applications) > "$STUB_DIR/stage"
        if [ -x "$arg/MeManga.app/Contents/MacOS/MeManga" ]; then
          echo "launcher executable" >> "$STUB_DIR/stage"
        fi
      fi
      prev="$arg"
    done
    : > "${@: -1}"
    ;;
  imageinfo)
    echo "Format Description: UDIF read-only compressed (zlib)"
    echo "Format: ${IMAGE_FORMAT:-UDZO}"
    ;;
  verify)
    echo "verified CRC32"
    ;;
  attach)
    prev=""
    for arg in "$@"; do
      if [ "$prev" = "-mountpoint" ]; then
        cp -RPp "$FAKE_VOLUME/." "$arg/"
      fi
      prev="$arg"
    done
    ;;
  detach)
    find "$2" -mindepth 1 -delete
    ;;
esac
"""

CODESIGN = r"""#!/usr/bin/env bash
echo "codesign $*" >> "$STUB_LOG"
for arg in "$@"; do
  if [ "$arg" = "--display" ]; then
    printf '%s\n' "$CODESIGN_DISPLAY" >&2
    exit 0
  fi
done
exit 0
"""

DITTO = r"""#!/usr/bin/env bash
echo "ditto $*" >> "$STUB_LOG"
cp -RPp "$1" "$2"
"""

SLEEP = r"""#!/usr/bin/env bash
echo "sleep $*" >> "$STUB_LOG"
"""


def _display(signature="Signature=adhoc", identifier=macos_app.BUNDLE_IDENTIFIER,
             arch="arm64"):
    """`codesign --display --verbose=4` output, trimmed to what the scripts read."""
    return "\n".join([
        "Executable=/Volumes/MeManga/MeManga.app/Contents/MacOS/MeManga",
        f"Identifier={identifier}",
        f"Format=app bundle with Mach-O thin ({arch})",
        signature,
    ])


@pytest.fixture
def tools(tmp_path):
    """Stand-in Apple tools first on PATH; returns a runner and the log."""
    stub_dir = tmp_path / "stubs"
    bin_dir = stub_dir / "bin"
    bin_dir.mkdir(parents=True)
    for name, body in (("hdiutil", HDIUTIL), ("codesign", CODESIGN),
                       ("ditto", DITTO), ("sleep", SLEEP)):
        path = bin_dir / name
        path.write_text(body, encoding="utf-8", newline="\n")
        path.chmod(0o755)
    temp = tmp_path / "tmp"
    temp.mkdir()
    # A home of its own, so a real runtime.log is never read.
    home = tmp_path / "home"
    home.mkdir()
    log = stub_dir / "log"
    log.touch()
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "TMPDIR": str(temp),
        "HOME": str(home),
        "PYTHON": sys.executable,
        "STUB_DIR": str(stub_dir),
        "STUB_LOG": str(log),
        "CODESIGN_DISPLAY": _display(),
    }

    class Tools:
        dir = stub_dir
        tmp = temp

        @staticmethod
        def run(script, *args, **extra_env):
            return subprocess.run(
                ["bash", str(script), *map(str, args)], cwd=tmp_path,
                env={**env, **{k: str(v) for k, v in extra_env.items()}},
                capture_output=True, text=True, timeout=120)

        @staticmethod
        def calls(tool):
            return [line[len(tool) + 1:] for line in log.read_text().splitlines()
                    if line.startswith(tool + " ")]

    return Tools


def _fake_signed_macho(arch):
    """A 64-bit Mach-O header with one LC_CODE_SIGNATURE load command."""
    cpu = {"x86_64": macos_app._CPU_TYPE_X86_64,
           "arm64": macos_app._CPU_TYPE_ARM64}[arch]
    header = struct.pack("<IIIIIIII", 0xFEEDFACF, cpu, 0, 2, 1, 16, 0, 0)
    return header + struct.pack("<IIII", 0x1D, 16, 0, 0) + b"\x00" * 32


def _app(dest, arch="arm64", *, sealed=True):
    """MeManga.app in `dest`, laid out as PyInstaller's BUNDLE does."""
    app = dest / "MeManga.app"
    for rel in ("MacOS/MeManga", "Frameworks/Python.framework/Versions/3.12/Python",
                "Frameworks/PySide6/Qt/lib/QtCore.framework/Versions/A/QtCore"):
        path = app / "Contents" / rel
        path.parent.mkdir(parents=True)
        path.write_bytes(_fake_signed_macho(arch))
    (app / "Contents" / "Frameworks" / "Python").symlink_to(
        "Python.framework/Versions/3.12/Python")
    macos_app.finish_app_bundle(app, version="1.0.0")
    if sealed:
        seal = app / macos_app.SIGNATURE_SEAL_REL
        seal.parent.mkdir(parents=True)
        seal.write_bytes(b"<plist/>")
    return app


def _volume(tmp_path, arch="arm64", *, link="/Applications", extra=None):
    """What the image holds: MeManga.app and the Applications link."""
    volume = tmp_path / "volume"
    volume.mkdir()
    _app(volume, arch)
    if link is not None:
        os.symlink(link, volume / "Applications")
    if extra:
        (volume / extra).write_text("x")
    return volume


@needs_bash
def test_adhoc_sign_signs_verifies_and_accepts_an_adhoc_signature(tools, tmp_path):
    app = _app(tmp_path / "release", sealed=False)
    result = tools.run(ADHOC_SIGN, app)
    assert result.returncode == 0, result.stderr
    calls = tools.calls("codesign")
    assert calls[0] == f"--force --deep --sign - {app}"
    assert calls[1] == f"--verify --deep --strict --verbose=2 {app}"
    assert f"OK: {app} is ad-hoc signed as {macos_app.BUNDLE_IDENTIFIER}" in result.stdout


@needs_bash
@pytest.mark.parametrize("display", [
    _display(signature="Authority=Developer ID Application: Someone (TEAMID)"),
    _display(identifier="org.example.Other"),
], ids=["not-adhoc", "wrong-identifier"])
def test_adhoc_sign_fails_on_an_unexpected_signature(tools, tmp_path, display):
    app = _app(tmp_path / "release", sealed=False)
    result = tools.run(ADHOC_SIGN, app, CODESIGN_DISPLAY=display)
    assert result.returncode == 1
    assert "::error::" in result.stderr


@needs_bash
def test_make_dmg_builds_a_udzo_image_with_the_app_and_link(tools, tmp_path):
    app = _app(tmp_path / "release")
    out = tmp_path / "MeManga-macos-arm64.dmg"
    result = tools.run(MAKE_DMG, app, out)
    assert result.returncode == 0, result.stderr
    assert out.is_file()
    (create,) = tools.calls("hdiutil")
    stage = create.split(" -srcfolder ", 1)[1].split(" ", 1)[0]
    assert create == (f"create -volname MeManga -srcfolder {stage} "
                      f"-fs HFS+ -format UDZO -ov {out}")
    assert (tools.dir / "stage").read_text().splitlines() == [
        "Applications", "MeManga.app", "/Applications", "launcher executable"]
    # The staging folder is temporary.
    assert not Path(stage).exists()
    assert list(tools.tmp.iterdir()) == []


@needs_bash
def test_make_dmg_retries_while_hdiutil_is_busy(tools, tmp_path):
    app = _app(tmp_path / "release")
    out = tmp_path / "MeManga-macos-arm64.dmg"
    result = tools.run(MAKE_DMG, app, out, BUSY_TIMES=2)
    assert result.returncode == 0, result.stderr
    assert len(tools.calls("hdiutil")) == 3
    assert tools.calls("sleep") == ["5", "10"]
    assert out.is_file()


@needs_bash
def test_make_dmg_gives_up_after_five_busy_attempts(tools, tmp_path):
    app = _app(tmp_path / "release")
    out = tmp_path / "MeManga-macos-arm64.dmg"
    result = tools.run(MAKE_DMG, app, out, BUSY_TIMES=9)
    assert result.returncode == 1
    assert len(tools.calls("hdiutil")) == 5
    assert "still busy after 5 attempts" in result.stderr
    assert not out.exists()


@needs_bash
def test_make_dmg_fails_at_once_on_any_other_error(tools, tmp_path):
    app = _app(tmp_path / "release")
    out = tmp_path / "MeManga-macos-arm64.dmg"
    result = tools.run(MAKE_DMG, app, out, BUSY_TIMES=1, FAIL_MESSAGE="No space left on device")
    assert result.returncode == 1
    assert len(tools.calls("hdiutil")) == 1
    assert tools.calls("sleep") == []


@needs_bash
@pytest.mark.parametrize("args", [
    ("release/MeManga", "out.dmg"),
    ("release/MeManga.app", "out.zip"),
    ("release/MeManga.app",),
], ids=["not-an-app", "not-a-dmg", "missing-output"])
def test_make_dmg_rejects_bad_arguments(tools, tmp_path, args):
    _app(tmp_path / "release")
    result = tools.run(MAKE_DMG, *args)
    assert result.returncode != 0
    assert tools.calls("hdiutil") == []


def _check(tools, volume, *, arch="arm64", signing="adhoc", **env):
    dmg = volume.parent / f"MeManga-macos-{arch}.dmg"
    dmg.write_bytes(b"image")
    return tools.run(CHECK_DMG, "--dmg", dmg, "--arch", arch, "--signing", signing,
                     FAKE_VOLUME=volume, **env)


def _assert_detached(tools):
    attach = [c for c in tools.calls("hdiutil") if c.startswith("attach ")]
    detach = [c for c in tools.calls("hdiutil") if c.startswith("detach ")]
    assert len(attach) == 1 and len(detach) == 1, tools.calls("hdiutil")
    mount = attach[0].rsplit(" -mountpoint ", 1)[1]
    assert detach[0] == f"detach {mount}"
    assert not Path(mount).exists()


@needs_bash
def test_check_dmg_reaches_the_self_test_when_the_image_is_right(tools, tmp_path):
    """Every check before the app runs passes for a correct image. The
    stand-in launcher is a Mach-O header, which cannot run off macOS, so
    the self-test is the check that fails here, and the image is still
    detached."""
    result = _check(tools, _volume(tmp_path))
    assert result.returncode == 1
    assert "OK: " in result.stdout and "signed" in result.stdout  # macos_app validate
    assert "Playwright self-test failed" in result.stderr
    _assert_detached(tools)
    assert [c for c in tools.calls("hdiutil") if c.startswith("attach ")][0].startswith(
        f"attach {tmp_path / 'MeManga-macos-arm64.dmg'} -nobrowse -readonly -noautoopen")
    assert any(c.startswith("--verify --deep --strict") for c in tools.calls("codesign"))


@needs_bash
@pytest.mark.parametrize("volume_kwargs, env, message", [
    ({"link": None}, {}, "instead of exactly Applications and MeManga.app"),
    ({"link": "/Users/Shared"}, {}, "not /Applications"),
    ({"extra": "README.txt"}, {}, "instead of exactly Applications and MeManga.app"),
    ({"arch": "x86_64"}, {}, "INVALID macOS app package"),
    ({}, {"CODESIGN_DISPLAY": _display(signature="Signature=none")}, "not ad-hoc signed"),
    ({}, {"CODESIGN_DISPLAY": _display(identifier="org.example.Other")}, "is not signed as"),
], ids=["no-link", "wrong-link", "extra-file", "wrong-arch", "not-adhoc", "wrong-identifier"])
def test_check_dmg_fails_before_running_the_app(tools, tmp_path, volume_kwargs, env, message):
    volume_kwargs = dict(volume_kwargs)
    volume_arch = volume_kwargs.pop("arch", "arm64")
    result = _check(tools, _volume(tmp_path, volume_arch, **volume_kwargs), **env)
    assert result.returncode == 1
    assert message in result.stdout + result.stderr
    assert "Playwright self-test failed" not in result.stderr
    _assert_detached(tools)


@needs_bash
def test_check_dmg_rejects_an_uncompressed_image_before_mounting(tools, tmp_path):
    result = _check(tools, _volume(tmp_path), IMAGE_FORMAT="UDRW")
    assert result.returncode == 1
    assert "is not a compressed UDZO image" in result.stderr
    assert not [c for c in tools.calls("hdiutil") if c.startswith("attach ")]
    assert list(tools.tmp.iterdir()) == []


@needs_bash
@pytest.mark.parametrize("args", [
    ("--dmg", "x.dmg", "--arch", "arm64"),
    ("--dmg", "x.dmg", "--arch", "ppc", "--signing", "adhoc"),
    ("--dmg", "x.dmg", "--arch", "arm64", "--signing", "self"),
    ("--dmg",),
], ids=["no-signing", "bad-arch", "bad-signing", "missing-value"])
def test_check_dmg_rejects_bad_arguments(tools, args):
    result = tools.run(CHECK_DMG, *args)
    assert result.returncode == 2
    assert "usage:" in result.stderr
    assert tools.calls("hdiutil") == []
