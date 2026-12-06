#!/usr/bin/env python3
"""The GitHub release notes of a tag: its CHANGELOG.md section (#285).

  python scripts/release_notes.py v1.2.3 [--changelog CHANGELOG.md]
                                         [--output notes.md]

prints (or writes) the body of the `## [1.2.3]` section, without its
heading. It exits 1 when the tag is not v<version> or CHANGELOG.md has
no section for that version, or an empty one, so a release is not
published without its notes. The release workflow runs it before it
creates the release.

  python scripts/release_notes.py v1.2.3 --announcement \
      .github/release-announcements/v1.2.3.md --output body.md

writes the text of the GitHub release instead: the tag's short
announcement, then a line that links the third-party license texts at
that tag and the third-party licenses section of the documentation
(#320). The downloads no longer carry a notices file, so the release text
is where their licenses are reached from. An announcement that already
links the license texts at its tag is used as it is.

  ... --missing-assets missing.txt

adds a line naming the optional downloads this release does not have (the
file lists one per line, as packaging/release_assets.py writes it; an
empty file adds nothing).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = re.compile(r"v(\d[0-9A-Za-z.+-]*)")
# A version section, `## [1.2.3] - 2026-01-31`; any other `## ` heading
# ends the section before it too.
SECTION = re.compile(r"^## (?:\[([^\]]+)\])?")

REPOSITORY = "https://github.com/meellm/MeManga"
THIRD_PARTY_DOCS = "https://meellm.github.io/MeManga/guide/install#third-party-licenses"


def section(text: str, version: str) -> str | None:
    """The body of the `## [version]` section of `text`, stripped, or
    None when there is no such section."""
    body = None
    for line in text.splitlines():
        match = SECTION.match(line)
        if match:
            if body is not None:
                break
            if match.group(1) == version:
                body = []
            continue
        if body is not None:
            body.append(line)
    if body is None:
        return None
    return "\n".join(body).strip()


def release_notes(tag: str, changelog: Path) -> tuple[str | None, str | None]:
    """(notes, None) for `tag`, or (None, the problem)."""
    match = TAG.fullmatch(tag)
    if not match:
        return None, f"release tag {tag!r} is not v<version>"
    version = match.group(1)
    try:
        text = changelog.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"cannot read {changelog}: {exc}"
    notes = section(text, version)
    if notes is None:
        return None, f"{changelog.name} has no '## [{version}]' section"
    if not notes:
        return None, f"the '## [{version}]' section of {changelog.name} is empty"
    return notes, None


def licenses_line(tag: str) -> str:
    """The release text's link line to the third-party licenses of `tag`."""
    if not TAG.fullmatch(tag):
        raise ValueError(f"release tag {tag!r} is not v<version>")
    return (f"Third-party licenses: [license texts]({REPOSITORY}/tree/{tag}/packaging/licenses)"
            f" · [third-party licenses]({THIRD_PARTY_DOCS})")


def missing_assets_line(names) -> str:
    """The release text's line naming the downloads a release lacks."""
    return "Not available in this release: " + ", ".join(f"`{n}`" for n in names) + "."


def release_body(tag: str, announcement: Path,
                 missing=()) -> tuple[str | None, str | None]:
    """(the GitHub release text, None) for `tag`, or (None, the problem):
    the announcement with the licenses line after it, and the line naming
    the `missing` optional downloads when there are any."""
    try:
        line = licenses_line(tag)
    except ValueError as exc:
        return None, str(exc)
    try:
        text = announcement.read_text(encoding="utf-8").strip()
    except OSError as exc:
        return None, f"cannot read {announcement}: {exc}"
    if not text:
        return None, f"{announcement} is empty"
    if f"{REPOSITORY}/tree/{tag}/packaging/licenses" not in text:
        text = f"{text}\n\n{line}"
    if missing:
        text = f"{text}\n\n{missing_assets_line(missing)}"
    return text, None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the CHANGELOG.md section of a release tag.")
    parser.add_argument("tag", help="the release tag, v<version>")
    parser.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    parser.add_argument("--output", type=Path,
                        help="write the notes to this file instead of printing them")
    parser.add_argument("--announcement", type=Path,
                        help="give the release text instead: this announcement and "
                             "the third-party licenses line")
    parser.add_argument("--missing-assets", type=Path,
                        help="with --announcement: the optional downloads this "
                             "release lacks, one per line")
    args = parser.parse_args(argv)
    if args.missing_assets and not args.announcement:
        print("error: --missing-assets needs --announcement", file=sys.stderr)
        return 1
    if args.announcement:
        missing = []
        if args.missing_assets:
            try:
                missing = [line.strip() for line in
                           args.missing_assets.read_text(encoding="utf-8").splitlines()
                           if line.strip()]
            except OSError as exc:
                print(f"error: cannot read {args.missing_assets}: {exc}", file=sys.stderr)
                return 1
        notes, problem = release_body(args.tag, args.announcement, missing)
    else:
        notes, problem = release_notes(args.tag, args.changelog)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 1
    if args.output:
        args.output.write_text(notes + "\n", encoding="utf-8")
    else:
        print(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
