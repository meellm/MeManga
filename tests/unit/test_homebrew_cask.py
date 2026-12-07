"""The Homebrew cask template and its renderer (issue #320).

`packaging/homebrew/render_cask.py` fills `packaging/homebrew/memanga.rb.in`
with the release version and the SHA256 of each macOS disk image from the
release's SHA256SUMS. These tests render it and check the cask text that a
tap would receive: the per-architecture downloads and macOS floors, the
cleanup paths and the first-launch note for the unsigned app. Homebrew's
own syntax check (`brew style`) runs on a Mac.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HOMEBREW = REPO_ROOT / "packaging" / "homebrew"
TEMPLATE = HOMEBREW / "memanga.rb.in"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "desktop-build.yml"


def _load_renderer():
    spec = importlib.util.spec_from_file_location(
        "memanga_render_cask", HOMEBREW / "render_cask.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


render_cask = _load_renderer()

ARM = "a" * 64
INTEL = "b" * 64
SUMS = f"""\
{'c' * 64}  MeManga-linux-x64.tar.gz
{ARM}  MeManga-macos-arm64.dmg
{INTEL}  MeManga-macos-x64.dmg
{'d' * 64}  MeManga-windows-x64-setup.exe
{'e' * 64}  MeManga-windows-x64.zip
"""


def _render(version="v1.2.3", sums=SUMS):
    return render_cask.render(TEMPLATE.read_text(encoding="utf-8"), version, sums)


def _stanzas(cask):
    """The first word of every line, in order (blank lines dropped)."""
    return [line.split()[0] for line in cask.splitlines() if line.strip()]


def test_rendered_cask_is_complete():
    cask = _render()
    assert cask.startswith('cask "memanga" do\n')
    assert cask.endswith("\nend\n")
    assert not re.search(r"@[A-Z0-9_]+@", cask)
    assert '  version "1.2.3"\n' in cask
    assert (f'  sha256 arm:   "{ARM}",\n'
            f'         intel: "{INTEL}"\n') in cask


def test_rendered_cask_downloads_the_release_dmg_for_each_arch():
    """`arch` names the asset suffix: the url is the tag's dmg for the Mac's
    CPU, the same names the desktop build uploads."""
    cask = _render()
    assert '  arch arm: "arm64", intel: "x64"\n' in cask
    url = ('  url "https://github.com/meellm/MeManga/releases/download/'
           'v#{version}/MeManga-macos-#{arch}.dmg"\n')
    assert url in cask
    workflow = WORKFLOW.read_text(encoding="utf-8")
    for arch in ("arm64", "x64"):
        assert f"asset_name: MeManga-macos-{arch}.dmg" in workflow
    assert '  app "MeManga.app"\n' in cask
    assert '  homepage "https://github.com/meellm/MeManga"\n' in cask
    assert '  name "MeManga"\n' in cask


def test_rendered_cask_requires_each_arch_floor():
    """macOS 14 (Sonoma) on Apple silicon and 13.5 (Ventura) on Intel, the
    LSMinimumSystemVersion of each build. depends_on names major releases
    only, so Intel is :ventura; the app's own Info.plist holds 13.5.
    Current Homebrew takes a bare symbol as the minimum; the old
    ">= :name" string is flagged."""
    cask = _render()
    assert ("  on_arm do\n"
            "    depends_on macos: :sonoma\n"
            "  end\n"
            "  on_intel do\n"
            "    depends_on macos: :ventura\n"
            "  end\n") in cask
    assert ">=" not in cask


def test_rendered_cask_follows_homebrew_stanza_order():
    order = _stanzas(_render())
    expected = ["cask", "arch", "version", "sha256", "on_arm", "on_intel", "url",
                "name", "desc", "homepage", "app", "zap", "caveats"]
    positions = [order.index(word) for word in expected]
    assert positions == sorted(positions), dict(zip(expected, positions))


def test_rendered_cask_desc_follows_homebrew_rules():
    (desc,) = re.findall(r'^  desc "([^"]+)"$', _render(), re.MULTILINE)
    assert not re.match(r"(?i)(a|an|the)\s", desc)
    assert "memanga" not in desc.lower()
    assert not desc.endswith(".")
    assert len(desc) <= 80


def test_rendered_cask_zaps_only_memanga_files():
    """`brew uninstall --zap` removes the settings and library folders
    (the macOS one and the older ~/.config one) and the window state, never
    the shared Playwright browser cache."""
    cask = _render()
    zap = cask.split("  zap trash: [\n", 1)[1].split("  ]\n", 1)[0]
    paths = re.findall(r'"([^"]+)"', zap)
    assert paths == [
        "~/.config/memanga",
        "~/Library/Application Support/memanga",
        "~/Library/Saved Application State/com.memanga.MeManga.savedState",
    ]
    assert "ms-playwright" not in cask


def test_rendered_cask_explains_the_unsigned_first_launch():
    """Homebrew no longer removes the quarantine flag, so an app Apple has
    not notarized is blocked once; the caveat gives Apple's Open Anyway
    route. One template serves both signing modes, so it must hold for a
    notarized release too: the route is an "if", tied to releases Apple has
    not notarized."""
    cask = _render()
    caveats = " ".join(cask.split("  caveats <<~EOS\n", 1)[1].split("  EOS\n", 1)[0].split())
    assert caveats == (
        "If macOS blocks the first launch of MeManga, close the warning, open "
        "System Settings > Privacy & Security and click \"Open Anyway\" next to "
        "the message about MeManga. This happens with releases that Apple has "
        "not notarized; later launches open normally.")
    # Never a flat claim about every release: a notarized one has a
    # Developer ID signature, and every one is signed at least ad hoc.
    for claim in ("not signed", "is not notarized", "MeManga is not",
                  "macOS blocks its first launch"):
        assert claim not in caveats, claim
    assert "System Settings > Privacy & Security" in caveats
    assert '"Open Anyway"' in caveats
    assert "xattr" not in cask and "quarantine" not in cask


@pytest.mark.parametrize("version, expected", [
    ("v0.6.0", "0.6.0"), ("0.6.0", "0.6.0"), ("v1.0.0-rc.1", "1.0.0-rc.1"),
])
def test_version_takes_the_tag_or_the_bare_version(version, expected):
    assert f'  version "{expected}"\n' in _render(version=version)


@pytest.mark.parametrize("version", ["", "v", "1.2", "latest", 'v1.2.3"; system "x', "vv1.2.3"])
def test_version_must_be_a_release_version(version):
    with pytest.raises(render_cask.CaskError, match="not a release version"):
        _render(version=version)


def test_sums_accept_binary_mode_and_upper_case():
    sums = SUMS.replace(f"{ARM}  MeManga", f"{ARM.upper()} *MeManga")
    assert f'arm:   "{ARM}"' in _render(sums=sums)


@pytest.mark.parametrize("sums, message", [
    (SUMS.replace(f"{INTEL}  MeManga-macos-x64.dmg\n", ""), "no entry for MeManga-macos-x64.dmg"),
    (SUMS + f"{ARM}  MeManga-macos-arm64.dmg\n", "lists MeManga-macos-arm64.dmg 2 times"),
    (SUMS.replace(ARM, "a" * 63), "malformed SHA256"),
    (SUMS + "not a sums line\n", "is not 'hash  name'"),
    ("", "no entry for MeManga-macos-arm64.dmg"),
], ids=["missing", "duplicate", "short-hash", "garbage", "empty"])
def test_sums_must_name_each_dmg_once(sums, message):
    with pytest.raises(render_cask.CaskError, match=re.escape(message)):
        _render(sums=sums)


def test_template_holds_each_placeholder_once():
    template = TEMPLATE.read_text(encoding="utf-8")
    for placeholder in ("@VERSION@", "@SHA256_ARM64@", "@SHA256_X64@"):
        assert template.count(placeholder) == 1, placeholder
    broken = template.replace("@SHA256_X64@", "@SHA256_X64@ @SHA256_X64@")
    with pytest.raises(render_cask.CaskError, match="exactly once"):
        render_cask.render(broken, "1.2.3", SUMS)
    with pytest.raises(render_cask.CaskError, match="left unfilled: @NEW@"):
        render_cask.render(template + "# @NEW@\n", "1.2.3", SUMS)


def test_cli_writes_the_cask(tmp_path, capsys):
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(SUMS, encoding="utf-8")
    out = tmp_path / "memanga.rb"
    assert render_cask.main(["--version", "v1.2.3", "--sums", str(sums),
                             "--out", str(out)]) == 0
    assert out.read_bytes() == _render().encode("utf-8")
    assert b"\r" not in out.read_bytes()
    assert f"wrote {out}" in capsys.readouterr().out


def test_cli_fails_without_writing(tmp_path, capsys):
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(SUMS.replace("MeManga-macos-arm64.dmg", "MeManga-macos-arm64.zip"),
                    encoding="utf-8")
    out = tmp_path / "memanga.rb"
    assert render_cask.main(["--version", "v1.2.3", "--sums", str(sums),
                             "--out", str(out)]) == 1
    assert not out.exists()
    assert "no entry for MeManga-macos-arm64.dmg" in capsys.readouterr().err


def test_template_is_ascii_with_unix_newlines():
    raw = TEMPLATE.read_bytes()
    assert raw.isascii() and b"\r" not in raw and raw.endswith(b"end\n")


# ── The optional tap push (release job) ─────────────────────────────────

PUSH_TAP = HOMEBREW / "push_tap.sh"
needs_git_bash = pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("bash") or not shutil.which("git"),
    reason="the release job runs the push in bash with git on Linux")


def test_push_script_is_strict_ascii_bash():
    raw = PUSH_TAP.read_bytes()
    assert raw.isascii() and b"\r" not in raw
    text = raw.decode()
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "\nset -euo pipefail\n" in text
    if sys.platform != "win32":
        assert os.access(PUSH_TAP, os.X_OK)
    # The credential goes in a header for this run, never into a URL or
    # the clone's configuration, and is masked in the log.
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "@github.com" not in code
    assert 'echo "::add-mask::$auth"' in code
    assert '"http.https://github.com/.extraheader=AUTHORIZATION: basic $auth"' in code
    assert "git config" not in code


def _git(*args, cwd=None):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=tests",
                           "-c", "init.defaultBranch=main", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def tap(tmp_path):
    """A local bare tap repository that https://github.com/<tap> resolves to."""
    remote = tmp_path / "remote" / "meellm" / "homebrew-memanga.git"
    remote.parent.mkdir(parents=True)
    _git("init", "--bare", "--quiet", str(remote))
    _git("symbolic-ref", "HEAD", "refs/heads/main", cwd=remote)
    seed = tmp_path / "seed"
    _git("init", "--quiet", str(seed))
    (seed / "README.md").write_text("tap\n", encoding="utf-8")
    _git("add", "README.md", cwd=seed)
    _git("commit", "--quiet", "-m", "init", cwd=seed)
    _git("push", "--quiet", str(remote), "HEAD:refs/heads/main", cwd=seed)
    env = dict(os.environ,
               HOMEBREW_TAP_TOKEN="not-a-real-credential",
               GIT_CONFIG_COUNT="1",
               GIT_CONFIG_KEY_0=f"url.{(tmp_path / 'remote').as_uri()}/.insteadOf",
               GIT_CONFIG_VALUE_0="https://github.com/")
    return remote, env


def _push(cask, version, env):
    return subprocess.run(["bash", str(PUSH_TAP), str(cask), version],
                          env=env, capture_output=True, text=True)


@needs_git_bash
def test_push_commits_the_cask_once(tmp_path, tap):
    remote, env = tap
    cask = tmp_path / "memanga.rb"
    cask.write_text(render_cask.render(TEMPLATE.read_text(encoding="utf-8"), "v1.2.3", SUMS),
                    encoding="utf-8")
    result = _push(cask, "1.2.3", env)
    assert result.returncode == 0, result.stderr
    assert "not-a-real-credential" not in result.stdout + result.stderr
    assert _git("show", "main:Casks/memanga.rb", cwd=remote) == cask.read_text(encoding="utf-8")
    log = _git("log", "-1", "--format=%an|%s", "main", cwd=remote).strip()
    assert log == "github-actions[bot]|memanga 1.2.3"
    # The same cask again: nothing to push.
    again = _push(cask, "1.2.3", env)
    assert again.returncode == 0, again.stderr
    assert "nothing to push" in again.stdout
    assert _git("rev-list", "--count", "main", cwd=remote).strip() == "2"


@needs_git_bash
def test_push_needs_the_credential_and_the_matching_version(tmp_path, tap):
    remote, env = tap
    cask = tmp_path / "memanga.rb"
    cask.write_text(render_cask.render(TEMPLATE.read_text(encoding="utf-8"), "v1.2.3", SUMS),
                    encoding="utf-8")
    without = {k: v for k, v in env.items() if k != "HOMEBREW_TAP_TOKEN"}
    result = _push(cask, "1.2.3", without)
    assert result.returncode == 1 and "HOMEBREW_TAP_TOKEN is not set" in result.stderr
    result = _push(cask, "1.2.4", env)
    assert result.returncode == 1 and "not for version 1.2.4" in result.stderr
    assert _git("rev-list", "--count", "main", cwd=remote).strip() == "1"
