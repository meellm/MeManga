"""#285: a release's GitHub notes are its CHANGELOG.md section, and a tag
without one fails before anything is published."""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "release_notes.py"
REPO = "https://github.com/meellm/MeManga"
# A Markdown link definition, `[name]: url`.
LINK = re.compile(r"^\[([^\]]+)\]: (\S+)$", re.M)

CHANGELOG = """\
# Changelog

Intro text.

## [Unreleased]

### Added
- Something not released yet.

## [1.2.0] - 2026-02-01

### Added
- #10 A new feature.

### Fixed
- #11 A fix.

## [1.1.0] - 2026-01-01

## [1.0.0] - 2025-12-01

### Added
- The first release.

## Earlier versions

See the git tags.
"""


@pytest.fixture(scope="module")
def notes():
    name = "memanga_release_notes"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def changelog(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CHANGELOG, encoding="utf-8")
    return path


def test_section_is_the_body_up_to_the_next_version(notes):
    body = notes.section(CHANGELOG, "1.2.0")
    assert body == ("### Added\n- #10 A new feature.\n\n"
                    "### Fixed\n- #11 A fix.")


def test_last_section_stops_at_a_heading_without_version(notes):
    assert notes.section(CHANGELOG, "1.0.0") == "### Added\n- The first release."


def test_missing_section_is_none_and_an_empty_one_is_empty(notes):
    assert notes.section(CHANGELOG, "9.9.9") is None
    assert notes.section(CHANGELOG, "1.1.0") == ""


def test_version_must_match_exactly(notes):
    assert notes.section(CHANGELOG, "1.2") is None


def test_release_notes_of_a_tag(notes, changelog):
    body, problem = notes.release_notes("v1.2.0", changelog)
    assert problem is None
    assert body.startswith("### Added\n- #10 A new feature.")


@pytest.mark.parametrize("tag,fragment", [
    ("1.2.0", "is not v<version>"),
    ("vnext", "is not v<version>"),
    ("v9.9.9", "no '## [9.9.9]' section"),
    ("v1.1.0", "section of CHANGELOG.md is empty"),
])
def test_release_notes_problems(notes, changelog, tag, fragment):
    body, problem = notes.release_notes(tag, changelog)
    assert body is None
    assert fragment in problem


def test_prerelease_tag_uses_its_own_section(notes, tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text("## [2.0.0rc1] - 2026-03-01\n\n- Candidate.\n", encoding="utf-8")
    assert notes.release_notes("v2.0.0rc1", path) == ("- Candidate.", None)


def test_cli_writes_the_notes(notes, changelog, tmp_path, capsys):
    out = tmp_path / "notes.md"
    assert notes.main(["v1.0.0", "--changelog", str(changelog),
                       "--output", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == "### Added\n- The first release.\n"


def test_cli_fails_without_a_section(notes, changelog, capsys):
    assert notes.main(["v3.0.0", "--changelog", str(changelog)]) == 1
    assert "no '## [3.0.0]' section" in capsys.readouterr().err


# ── The release text (#320) ─────────────────────────────────────────────

LICENSES_LINE = (
    "Third-party licenses: [license texts]"
    "(https://github.com/meellm/MeManga/tree/v1.2.3/packaging/licenses)"
    " · [third-party licenses]"
    "(https://meellm.github.io/MeManga/guide/install#third-party-licenses)")


def test_licenses_line_links_the_texts_at_the_tag(notes):
    assert notes.licenses_line("v1.2.3") == LICENSES_LINE
    with pytest.raises(ValueError, match="not v<version>"):
        notes.licenses_line("1.2.3")


def test_licenses_link_targets_exist_in_the_tree(notes):
    # The texts folder at the tag is this tree's, and the docs anchor is a
    # heading of the install guide.
    assert (ROOT / "packaging" / "licenses").is_dir()
    assert any((ROOT / "packaging" / "licenses").iterdir())
    guide = (ROOT / "docs" / "guide" / "install.md").read_text(encoding="utf-8")
    assert "\n## Third-party licenses\n" in guide
    assert notes.THIRD_PARTY_DOCS.endswith("/guide/install#third-party-licenses")


def test_release_body_is_the_announcement_and_the_licenses_line(notes, tmp_path):
    announcement = tmp_path / "v1.2.3.md"
    announcement.write_text("\nMeManga 1.2.3 is out.\n\n[Documentation](x)\n\n",
                            encoding="utf-8")
    body, problem = notes.release_body("v1.2.3", announcement)
    assert problem is None
    assert body == f"MeManga 1.2.3 is out.\n\n[Documentation](x)\n\n{LICENSES_LINE}"


def test_release_body_keeps_an_announcement_that_links_the_texts(notes, tmp_path):
    announcement = tmp_path / "v1.2.3.md"
    text = ("Out now. [Licenses](https://github.com/meellm/MeManga/tree/v1.2.3/"
            "packaging/licenses)")
    announcement.write_text(text + "\n", encoding="utf-8")
    assert notes.release_body("v1.2.3", announcement) == (text, None)


@pytest.mark.parametrize("tag, content, fragment", [
    ("v1.2.3", "  \n\n", "is empty"),
    ("1.2.3", "Out now.", "not v<version>"),
    ("v1.2.3", None, "cannot read"),
])
def test_release_body_problems(notes, tmp_path, tag, content, fragment):
    announcement = tmp_path / "v1.2.3.md"
    if content is not None:
        announcement.write_text(content, encoding="utf-8")
    body, problem = notes.release_body(tag, announcement)
    assert body is None and fragment in problem


def test_cli_writes_the_release_text(notes, tmp_path):
    announcement = tmp_path / "v1.2.3.md"
    announcement.write_text("Out now.\n", encoding="utf-8")
    out = tmp_path / "body.md"
    assert notes.main(["v1.2.3", "--announcement", str(announcement),
                       "--output", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == f"Out now.\n\n{LICENSES_LINE}\n"


MISSING_LINE = ("Not available in this release: `MeManga-linux-amd64.snap`, "
                "`MeManga-linux-arm64.snap`.")


def test_release_body_names_the_missing_optional_downloads(notes, tmp_path):
    announcement = tmp_path / "v1.2.3.md"
    announcement.write_text("Out now.\n", encoding="utf-8")
    missing = ["MeManga-linux-amd64.snap", "MeManga-linux-arm64.snap"]
    body, problem = notes.release_body("v1.2.3", announcement, missing)
    assert problem is None
    assert body == f"Out now.\n\n{LICENSES_LINE}\n\n{MISSING_LINE}"
    # Also after an announcement that links the texts itself.
    text = ("Out now. [Licenses](https://github.com/meellm/MeManga/tree/v1.2.3/"
            "packaging/licenses)")
    announcement.write_text(text + "\n", encoding="utf-8")
    assert notes.release_body("v1.2.3", announcement, missing[1:]) == (
        f"{text}\n\nNot available in this release: `MeManga-linux-arm64.snap`.", None)


def test_cli_adds_the_missing_downloads_line(notes, tmp_path):
    announcement = tmp_path / "v1.2.3.md"
    announcement.write_text("Out now.\n", encoding="utf-8")
    out = tmp_path / "body.md"
    missing = tmp_path / "missing.txt"
    # As packaging/release_assets.py writes it: one name per line.
    missing.write_text("MeManga-linux-amd64.snap\nMeManga-linux-arm64.snap\n",
                       encoding="utf-8")
    assert notes.main(["v1.2.3", "--announcement", str(announcement),
                       "--missing-assets", str(missing), "--output", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == (
        f"Out now.\n\n{LICENSES_LINE}\n\n{MISSING_LINE}\n")
    # Nothing missing: an empty file adds nothing.
    missing.write_text("", encoding="utf-8")
    assert notes.main(["v1.2.3", "--announcement", str(announcement),
                       "--missing-assets", str(missing), "--output", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == f"Out now.\n\n{LICENSES_LINE}\n"


def test_cli_missing_assets_problems(notes, tmp_path, capsys):
    announcement = tmp_path / "v1.2.3.md"
    announcement.write_text("Out now.\n", encoding="utf-8")
    assert notes.main(["v1.2.3", "--missing-assets", str(tmp_path / "m.txt")]) == 1
    assert "--missing-assets needs --announcement" in capsys.readouterr().err
    assert notes.main(["v1.2.3", "--announcement", str(announcement),
                       "--missing-assets", str(tmp_path / "none.txt")]) == 1
    assert "cannot read" in capsys.readouterr().err


def test_repository_announcements_give_a_release_text(notes):
    folder = ROOT / ".github" / "release-announcements"
    announcements = sorted(folder.glob("v*.md"))
    assert announcements
    for path in announcements:
        body, problem = notes.release_body(path.stem, path)
        assert problem is None, (path.name, problem)
        assert f"/tree/{path.stem}/packaging/licenses" in body


def test_repository_changelog_versions_have_notes(notes):
    # Every released version in CHANGELOG.md gives release notes.
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    versions = [m.group(1) for line in text.splitlines()
                if (m := notes.SECTION.match(line)) and m.group(1)
                and m.group(1) != "Unreleased"]
    assert versions
    for version in versions:
        body, problem = notes.release_notes(f"v{version}", ROOT / "CHANGELOG.md")
        assert problem is None, problem
        assert "\n## " not in body
        # The link definitions at the end of the file are not notes.
        assert not LINK.search(body), version


def test_repository_changelog_links_every_section(notes):
    # #276: [Unreleased] compares the latest tag with main, each release
    # the tag before it, and the oldest links its own release.
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    sections = [m.group(1) for line in text.splitlines()
                if (m := notes.SECTION.match(line)) and m.group(1)]
    assert sections[0] == "Unreleased"
    released = sections[1:]
    expected = {"Unreleased": f"{REPO}/compare/v{released[0]}...main",
                released[-1]: f"{REPO}/releases/tag/v{released[-1]}"}
    for newer, older in zip(released, released[1:]):
        expected[newer] = f"{REPO}/compare/v{older}...v{newer}"
    links = dict(LINK.findall(text))
    assert {name: links.get(name) for name in expected} == expected
