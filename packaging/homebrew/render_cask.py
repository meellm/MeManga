#!/usr/bin/env python3
"""Render the MeManga Homebrew cask for a release (issue #320).

`packaging/homebrew/memanga.rb.in` holds the cask with three placeholders:
the version and the SHA256 of each macOS disk image. This fills them from
the release tag and the release's `SHA256SUMS` file (the `sha256sum`
output for every asset), so the cask always names the exact bytes that
were published:

    python packaging/homebrew/render_cask.py --version v1.2.3 \\
        --sums release/SHA256SUMS --out memanga.rb

The version may carry the tag's leading "v"; the cask's url adds it back.
Rendering fails, and writes nothing, when either disk image is missing
from the sums, listed twice, or has a malformed hash, and when anything
in the template is left unfilled.

Pure stdlib, so the unit tests render it on any system.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().with_name("memanga.rb.in")

# Placeholder -> the release asset whose SHA256 fills it.
DMG_ASSETS = {
    "@SHA256_ARM64@": "MeManga-macos-arm64.dmg",
    "@SHA256_X64@": "MeManga-macos-x64.dmg",
}
VERSION_PLACEHOLDER = "@VERSION@"

_VERSION = re.compile(r"\d+\.\d+\.\d+(?:[-.][0-9A-Za-z]+)*")
# `sha256sum` output: the hash, a space, then " " (text) or "*" (binary)
# before the file name.
_SUM_LINE = re.compile(r"([0-9a-fA-F]+) [ *](.+)")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_LEFTOVER = re.compile(r"@[A-Z0-9_]+@")


class CaskError(ValueError):
    """The inputs cannot produce a complete, correct cask."""


def normalize_version(value: str) -> str:
    """`v1.2.3` or `1.2.3` -> `1.2.3`; reject anything else."""
    version = value.strip()
    if version.startswith("v"):
        version = version[1:]
    if not _VERSION.fullmatch(version):
        raise CaskError(f"not a release version: {value!r}")
    return version


def read_sums(text: str) -> dict[str, str]:
    """The SHA256 of each macOS disk image in `sha256sum` output.

    Other assets are ignored. A disk image that is missing, listed twice,
    or whose hash is not 64 hex digits is an error."""
    found: dict[str, list[str]] = {name: [] for name in DMG_ASSETS.values()}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        match = _SUM_LINE.fullmatch(line)
        if not match:
            raise CaskError(f"SHA256SUMS line {number} is not 'hash  name': {raw!r}")
        digest, name = match.group(1).lower(), match.group(2).strip()
        name = name.removeprefix("./")
        if name in found:
            if not _HEX64.fullmatch(digest):
                raise CaskError(f"SHA256SUMS line {number}: {name} has a malformed SHA256")
            found[name].append(digest)
    sums = {}
    for name, digests in found.items():
        if not digests:
            raise CaskError(f"SHA256SUMS has no entry for {name}")
        if len(digests) > 1:
            raise CaskError(f"SHA256SUMS lists {name} {len(digests)} times")
        sums[name] = digests[0]
    return sums


def render(template: str, version: str, sums_text: str) -> str:
    """The cask text for `version` with the disk image hashes from
    `sums_text`."""
    values = {VERSION_PLACEHOLDER: normalize_version(version)}
    sums = read_sums(sums_text)
    for placeholder, asset in DMG_ASSETS.items():
        values[placeholder] = sums[asset]
    for placeholder in values:
        if template.count(placeholder) != 1:
            raise CaskError(f"template must hold {placeholder} exactly once")
    cask = template
    for placeholder, value in values.items():
        cask = cask.replace(placeholder, value)
    leftover = sorted(set(_LEFTOVER.findall(cask)))
    if leftover:
        raise CaskError(f"template placeholders left unfilled: {', '.join(leftover)}")
    return cask


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--version", required=True,
                        help="release version or tag, e.g. v1.2.3")
    parser.add_argument("--sums", required=True, type=Path,
                        help="the release's SHA256SUMS file")
    parser.add_argument("--out", required=True, type=Path,
                        help="where to write the rendered cask")
    parser.add_argument("--template", type=Path, default=TEMPLATE,
                        help="cask template (default: memanga.rb.in next to this script)")
    args = parser.parse_args(argv)
    try:
        cask = render(args.template.read_text(encoding="utf-8"), args.version,
                      args.sums.read_text(encoding="utf-8"))
    except CaskError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    args.out.write_text(cask, encoding="utf-8", newline="\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
