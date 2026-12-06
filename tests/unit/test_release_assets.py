"""The files of a GitHub release: the asset set and SHA256SUMS (#320).

`packaging/release_assets.py assemble` runs in the release job of
release.yml after it downloads the MeManga-* artifacts. These tests pin the
asset set against the names desktop-build.yml uploads (every download is
required but the snaps, whose job may fail without failing the build), the
flattening (duplicates fail), the set check (a missing required file and
any extra file fail; missing snaps are reported) and the SHA256SUMS
format, which `sha256sum -c`, actions/attest and the Homebrew cask renderer
all read. Attestation and publishing run on a real tag only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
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

SNAPS = ("MeManga-linux-amd64.snap", "MeManga-linux-arm64.snap")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ra = _load("memanga_release_assets", SCRIPT)
render_cask = _load("memanga_render_cask_for_assets",
                    REPO_ROOT / "packaging" / "homebrew" / "render_cask.py")
REQUIRED = list(ra.REQUIRED_ASSETS)


def _jobs():
    return yaml.safe_load(DESKTOP.read_text(encoding="utf-8"))["jobs"]


def _required_uploads() -> set[str]:
    """The file names the jobs that must pass upload as MeManga-* artifacts."""
    jobs = _jobs()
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


def test_required_set_is_what_the_jobs_that_must_pass_upload():
    assert len(ra.REQUIRED_ASSETS) == len(set(ra.REQUIRED_ASSETS)) == 12
    assert set(ra.REQUIRED_ASSETS) == _required_uploads()


def test_optional_set_is_the_snaps_of_the_job_that_may_fail():
    assert ra.OPTIONAL_ASSETS == SNAPS
    cells = _jobs()["snap-packages"]["strategy"]["matrix"]["include"]
    assert {cell["snap_name"] for cell in cells} == set(SNAPS)
    assert ra.RELEASE_ASSETS == ra.REQUIRED_ASSETS + ra.OPTIONAL_ASSETS
    assert not set(ra.REQUIRED_ASSETS) & set(ra.OPTIONAL_ASSETS)


def test_expected_set_has_no_notices_or_macos_zips():
    for name in ra.RELEASE_ASSETS:
        assert "NOTICES" not in name.upper(), name
        assert not (name.startswith("MeManga-macos") and name.endswith(".zip")), name
        # Versionless, so releases/latest/download/<name> keeps working.
        assert name.startswith("MeManga-") and not re.search(r"\d+\.\d+", name), name
    assert ra.SUMS_NAME not in ra.RELEASE_ASSETS


def test_the_cask_disk_images_are_required_assets():
    assert set(render_cask.DMG_ASSETS.values()) <= set(ra.REQUIRED_ASSETS)


def _artifacts(root: Path, names=None) -> Path:
    """Downloaded artifacts as download-artifact lays them out: one folder
    per artifact."""
    names = list(ra.RELEASE_ASSETS if names is None else names)
    for i, name in enumerate(names):
        folder = root / "artifacts" / f"MeManga-artifact-{i % 4}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(f"content of {name}\n".encode())
    return root / "artifacts"


def _sums_names(sums: Path) -> list[str]:
    return [line.split("  ", 1)[1] for line in sums.read_text(encoding="utf-8").splitlines()]


def test_assemble_writes_sha256sums_in_c_order(tmp_path):
    artifacts = _artifacts(tmp_path)
    release = tmp_path / "release"
    result = ra.assemble(artifacts, release)
    sums = result.sums
    assert sums == release / "SHA256SUMS"
    assert result.missing == []
    assert result.assets == sorted(ra.RELEASE_ASSETS, key=lambda n: n.encode())
    assert sorted(p.name for p in release.iterdir()) == sorted(
        [*ra.RELEASE_ASSETS, "SHA256SUMS"])
    lines = sums.read_text(encoding="utf-8").splitlines()
    names = _sums_names(sums)
    # LC_ALL=C order: by bytes, so capitals sort first (AppImage before deb).
    assert names == sorted(ra.RELEASE_ASSETS, key=lambda n: n.encode())
    assert names.index("MeManga-linux-aarch64.AppImage") < names.index(
        "MeManga-linux-aarch64.flatpak")
    for line in lines:
        digest, name = line.split("  ", 1)
        assert digest == hashlib.sha256((release / name).read_bytes()).hexdigest()
    assert sums.read_bytes().endswith(b"\n") and b"\r" not in sums.read_bytes()


@pytest.mark.skipif(shutil.which("sha256sum") is None, reason="GNU coreutils")
@pytest.mark.parametrize("names", [None, REQUIRED], ids=["all", "without-snaps"])
def test_sha256sum_checks_the_written_file(tmp_path, names):
    release = tmp_path / "release"
    result = ra.assemble(_artifacts(tmp_path, names), release)
    proc = subprocess.run([shutil.which("sha256sum"), "--check", "--strict", "SHA256SUMS"],
                          cwd=release, capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.count(": OK") == len(result.assets)


def test_the_cask_renders_from_the_written_sums(tmp_path):
    release = tmp_path / "release"
    sums = ra.assemble(_artifacts(tmp_path, REQUIRED), release).sums
    dmg = {asset: hashlib.sha256((release / asset).read_bytes()).hexdigest()
           for asset in render_cask.DMG_ASSETS.values()}
    assert render_cask.read_sums(sums.read_text(encoding="utf-8")) == dmg


@pytest.mark.parametrize("left_out", [SNAPS[:1], SNAPS[1:], SNAPS],
                         ids=["no-amd64-snap", "no-arm64-snap", "no-snaps"])
def test_missing_snaps_are_reported_and_left_out_of_the_sums(tmp_path, left_out):
    names = [n for n in ra.RELEASE_ASSETS if n not in left_out]
    release = tmp_path / "release"
    result = ra.assemble(_artifacts(tmp_path, names), release)
    assert result.missing == list(left_out)
    assert result.assets == sorted(names, key=lambda n: n.encode())
    assert _sums_names(result.sums) == result.assets
    for name in left_out:
        assert not (release / name).exists()


@pytest.mark.parametrize("left_out", [
    "MeManga-macos-x64.dmg",
    "MeManga-linux-aarch64.flatpak",
    "MeManga-linux-x64.tar.gz",
    "MeManga-windows-x64-setup.exe",
])
def test_a_missing_required_download_fails(tmp_path, left_out):
    names = [n for n in ra.RELEASE_ASSETS if n != left_out]
    with pytest.raises(ra.AssetError, match=f"missing: {re.escape(left_out)}\\)"):
        ra.assemble(_artifacts(tmp_path, names), tmp_path / "release")
    assert not (tmp_path / "release" / "SHA256SUMS").exists()


def test_a_missing_required_download_fails_without_the_snaps_too(tmp_path):
    names = [n for n in REQUIRED if n != "MeManga-macos-x64.dmg"]
    with pytest.raises(ra.AssetError, match=r"missing: MeManga-macos-x64\.dmg\)"):
        ra.assemble(_artifacts(tmp_path, names), tmp_path / "release")


@pytest.mark.parametrize("extra", [
    "MeManga-linux-x64-THIRD_PARTY_NOTICES.txt",
    "MeManga-macos-arm64.zip",
    "THIRD_PARTY_NOTICES.txt",
    "SHA256SUMS",
    "MeManga-linux-riscv64.snap",
])
def test_any_other_file_fails(tmp_path, extra):
    artifacts = _artifacts(tmp_path, [*ra.RELEASE_ASSETS, extra])
    with pytest.raises(ra.AssetError, match=f"not expected: {re.escape(extra)}"):
        ra.assemble(artifacts, tmp_path / "release")


def test_two_artifacts_with_one_name_fail(tmp_path):
    artifacts = _artifacts(tmp_path)
    other = artifacts / "MeManga-other"
    other.mkdir()
    (other / "MeManga-macos-x64.dmg").write_bytes(b"another build")
    with pytest.raises(ra.AssetError, match="two artifacts hold MeManga-macos-x64.dmg"):
        ra.assemble(artifacts, tmp_path / "release")


@pytest.mark.parametrize("name", ["MeManga-windows-x64.zip", "MeManga-linux-arm64.snap"])
def test_an_empty_download_fails(tmp_path, name):
    artifacts = _artifacts(tmp_path)
    (next(artifacts.rglob(name))).write_bytes(b"")
    with pytest.raises(ra.AssetError, match=f"empty release assets: {re.escape(name)}"):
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


def test_an_asset_cannot_be_required_and_optional(tmp_path):
    with pytest.raises(ra.AssetError, match="both required and optional"):
        ra.assemble(_artifacts(tmp_path), tmp_path / "release",
                    required=ra.RELEASE_ASSETS, optional=SNAPS)


def test_cli_assembles_and_reports_errors(tmp_path, capsys):
    artifacts = _artifacts(tmp_path)
    missing = tmp_path / "missing.txt"
    assert ra.main(["assemble", "--artifacts", str(artifacts),
                    "--release", str(tmp_path / "release"), "--missing", str(missing)]) == 0
    out = capsys.readouterr().out
    assert f"wrote {tmp_path / 'release' / 'SHA256SUMS'} (14 assets)" in out
    assert "optional assets not in this release" not in out
    assert missing.read_bytes() == b""
    assert ra.main(["assemble", "--artifacts", str(tmp_path / "none"),
                    "--release", str(tmp_path / "release2")]) == 1
    assert "error:" in capsys.readouterr().err


def test_cli_lists_the_missing_snaps(tmp_path, capsys):
    artifacts = _artifacts(tmp_path, REQUIRED)
    missing = tmp_path / "missing.txt"
    assert ra.main(["assemble", "--artifacts", str(artifacts),
                    "--release", str(tmp_path / "release"), "--missing", str(missing)]) == 0
    out = capsys.readouterr().out
    assert "(12 assets)" in out
    assert ("optional assets not in this release: "
            "MeManga-linux-amd64.snap, MeManga-linux-arm64.snap") in out
    assert missing.read_text(encoding="utf-8") == (
        "MeManga-linux-amd64.snap\nMeManga-linux-arm64.snap\n")


def test_script_runs_with_the_system_python(tmp_path):
    artifacts = _artifacts(tmp_path)
    result = subprocess.run([sys.executable, "-I", str(SCRIPT), "assemble",
                             "--artifacts", str(artifacts),
                             "--release", str(tmp_path / "release")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
