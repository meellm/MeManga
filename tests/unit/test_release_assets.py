"""The files of a GitHub release: the exact asset set and SHA256SUMS (#320).

`packaging/release_assets.py assemble` runs in the release job of
release.yml after it downloads the MeManga-* artifacts. These tests pin the
expected set against the names desktop-build.yml uploads, the flattening
(duplicates fail), the exact-set check (missing and extra files fail) and the
SHA256SUMS format, which `sha256sum -c`, actions/attest and the Homebrew cask
renderer all read. Attestation and publishing run on a real tag only.
"""

from __future__ import annotations

import hashlib
import os
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "packaging" / "release_assets.py"
DESKTOP = REPO_ROOT / ".github" / "workflows" / "desktop-build.yml"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ra = _load("memanga_release_assets", SCRIPT)
render_cask = _load("memanga_render_cask_for_assets",
                    REPO_ROOT / "packaging" / "homebrew" / "render_cask.py")


def _uploaded_names() -> set[str]:
    """The file names the desktop build uploads as MeManga-* artifacts."""
    jobs = yaml.safe_load(DESKTOP.read_text(encoding="utf-8"))["jobs"]
    names = set()
    for cell in jobs["build"]["strategy"]["matrix"]["include"]:
        asset = cell["asset_name"]
        # Linux legs pack their folder as <asset_name>.tar.gz.
        names.add(asset if "." in asset else f"{asset}.tar.gz")
        if "setup_name" in cell:
            names.add(cell["setup_name"])
    for cell in jobs["linux-packages"]["strategy"]["matrix"]["include"]:
        names |= {cell["appimage_name"], cell["deb_name"]}
    for cell in jobs["flatpak-packages"]["strategy"]["matrix"]["include"]:
        names.add(cell["flatpak_name"])
    return names


def test_expected_set_is_what_the_desktop_build_uploads():
    assert len(ra.RELEASE_ASSETS) == len(set(ra.RELEASE_ASSETS)) == 12
    assert set(ra.RELEASE_ASSETS) == _uploaded_names()


def test_expected_set_is_the_twelve_downloads():
    assert sorted(ra.RELEASE_ASSETS) == sorted([
        "MeManga-windows-x64.zip", "MeManga-windows-x64-setup.exe",
        "MeManga-macos-arm64.dmg", "MeManga-macos-x64.dmg",
        "MeManga-linux-x64.tar.gz", "MeManga-linux-arm64.tar.gz",
        "MeManga-linux-x86_64.AppImage", "MeManga-linux-aarch64.AppImage",
        "MeManga-linux-amd64.deb", "MeManga-linux-arm64.deb",
        "MeManga-linux-x86_64.flatpak", "MeManga-linux-aarch64.flatpak",
    ])


def test_expected_set_has_no_notices_or_macos_zips():
    for name in ra.RELEASE_ASSETS:
        assert "NOTICES" not in name.upper(), name
        assert not (name.startswith("MeManga-macos") and name.endswith(".zip")), name
        # Versionless, so releases/latest/download/<name> keeps working.
        assert name.startswith("MeManga-") and not re.search(r"\d+\.\d+", name), name
    assert ra.SUMS_NAME not in ra.RELEASE_ASSETS


def test_the_cask_disk_images_are_release_assets():
    assert set(render_cask.DMG_ASSETS.values()) <= set(ra.RELEASE_ASSETS)


def _artifacts(root: Path, names=None) -> Path:
    """Downloaded artifacts as download-artifact lays them out: one folder
    per artifact."""
    names = list(ra.RELEASE_ASSETS if names is None else names)
    for i, name in enumerate(names):
        folder = root / "artifacts" / f"MeManga-artifact-{i % 4}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(f"content of {name}\n".encode())
    return root / "artifacts"


def test_assemble_writes_sha256sums_in_c_order(tmp_path):
    artifacts = _artifacts(tmp_path)
    release = tmp_path / "release"
    sums = ra.assemble(artifacts, release)
    assert sums == release / "SHA256SUMS"
    assert sorted(p.name for p in release.iterdir()) == sorted(
        [*ra.RELEASE_ASSETS, "SHA256SUMS"])
    lines = sums.read_text(encoding="utf-8").splitlines()
    names = [line.split("  ", 1)[1] for line in lines]
    # LC_ALL=C order: by bytes, so capitals sort first (AppImage before deb).
    assert names == sorted(ra.RELEASE_ASSETS, key=lambda n: n.encode())
    assert names.index("MeManga-linux-aarch64.AppImage") < names.index(
        "MeManga-linux-aarch64.flatpak")
    for line in lines:
        digest, name = line.split("  ", 1)
        assert digest == hashlib.sha256((release / name).read_bytes()).hexdigest()
    assert sums.read_bytes().endswith(b"\n") and b"\r" not in sums.read_bytes()


@pytest.mark.skipif(shutil.which("sha256sum") is None, reason="GNU coreutils")
def test_sha256sum_checks_the_written_file(tmp_path):
    release = tmp_path / "release"
    ra.assemble(_artifacts(tmp_path), release)
    result = subprocess.run([shutil.which("sha256sum"), "--check", "--strict", "SHA256SUMS"],
                            cwd=release, capture_output=True, text=True,
                            env={**os.environ, "LC_ALL": "C"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count(": OK") == len(ra.RELEASE_ASSETS)


def test_the_cask_renders_from_the_written_sums(tmp_path):
    release = tmp_path / "release"
    sums = ra.assemble(_artifacts(tmp_path), release)
    dmg = {asset: hashlib.sha256((release / asset).read_bytes()).hexdigest()
           for asset in render_cask.DMG_ASSETS.values()}
    assert render_cask.read_sums(sums.read_text(encoding="utf-8")) == dmg


def test_a_missing_download_fails(tmp_path):
    names = [n for n in ra.RELEASE_ASSETS if n != "MeManga-linux-aarch64.flatpak"]
    with pytest.raises(ra.AssetError, match="missing: MeManga-linux-aarch64.flatpak"):
        ra.assemble(_artifacts(tmp_path, names), tmp_path / "release")
    assert not (tmp_path / "release" / "SHA256SUMS").exists()


@pytest.mark.parametrize("extra", [
    "MeManga-linux-x64-THIRD_PARTY_NOTICES.txt",
    "MeManga-macos-arm64.zip",
    "THIRD_PARTY_NOTICES.txt",
    "SHA256SUMS",
    # No snap is built or published.
    "MeManga-linux-amd64.snap",
])
def test_any_other_file_fails(tmp_path, extra):
    artifacts = _artifacts(tmp_path, [*ra.RELEASE_ASSETS, extra])
    with pytest.raises(ra.AssetError, match=f"not expected: {extra}"):
        ra.assemble(artifacts, tmp_path / "release")


def test_two_artifacts_with_one_name_fail(tmp_path):
    artifacts = _artifacts(tmp_path)
    other = artifacts / "MeManga-other"
    other.mkdir()
    (other / "MeManga-macos-x64.dmg").write_bytes(b"another build")
    with pytest.raises(ra.AssetError, match="two artifacts hold MeManga-macos-x64.dmg"):
        ra.assemble(artifacts, tmp_path / "release")


def test_an_empty_download_fails(tmp_path):
    artifacts = _artifacts(tmp_path)
    (next(artifacts.rglob("MeManga-windows-x64.zip"))).write_bytes(b"")
    with pytest.raises(ra.AssetError, match="empty release assets: MeManga-windows-x64.zip"):
        ra.assemble(artifacts, tmp_path / "release")


def test_the_release_folder_must_be_new_or_empty(tmp_path):
    artifacts = _artifacts(tmp_path)
    release = tmp_path / "release"
    release.mkdir()
    (release / "left-over").write_text("x", encoding="utf-8")
    with pytest.raises(ra.AssetError, match="new or empty folder"):
        ra.assemble(artifacts, release)


def test_check_rejects_folders_in_the_release(tmp_path):
    release = tmp_path / "release"
    release.mkdir()
    for name in ra.RELEASE_ASSETS:
        (release / name).write_bytes(b"x")
    (release / "nested").mkdir()
    with pytest.raises(ra.AssetError, match="more than plain files: nested"):
        ra.check(release)


def test_cli_assembles_and_reports_errors(tmp_path, capsys):
    artifacts = _artifacts(tmp_path)
    assert ra.main(["assemble", "--artifacts", str(artifacts),
                    "--release", str(tmp_path / "release")]) == 0
    out = capsys.readouterr().out
    assert f"wrote {tmp_path / 'release' / 'SHA256SUMS'} (12 assets)" in out
    assert ra.main(["assemble", "--artifacts", str(tmp_path / "none"),
                    "--release", str(tmp_path / "release2")]) == 1
    assert "error:" in capsys.readouterr().err


def test_script_runs_with_the_system_python(tmp_path):
    artifacts = _artifacts(tmp_path)
    result = subprocess.run([sys.executable, "-I", str(SCRIPT), "assemble",
                             "--artifacts", str(artifacts),
                             "--release", str(tmp_path / "release")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
