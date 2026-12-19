"""The bundled fonts: every file the launcher loads is present, is a
TrueType font, is listed in the README and carries the OFL 1.1 licence."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
FONTS = ROOT / "memanga" / "gui" / "assets" / "fonts"
LAUNCH = ROOT / "memanga" / "gui" / "quick" / "launch.py"

FONT_FILES = (
    "Geist-Regular.ttf",
    "Geist-Medium.ttf",
    "Geist-SemiBold.ttf",
    "Geist-Bold.ttf",
    "GeistMono-Regular.ttf",
    "GeistMono-Medium.ttf",
    "InstrumentSerif-Regular.ttf",
)
LICENCES = ("OFL-Geist.txt", "OFL-InstrumentSerif.txt")


def _launcher_font_files():
    # launch.py imports QtQuick, which these tests never load: read the
    # literal from its source.
    tree = ast.parse(LAUNCH.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "FONT_FILES" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("launch.py defines no FONT_FILES")


def test_all_font_files_are_present():
    assert _launcher_font_files() == FONT_FILES
    for name in FONT_FILES:
        assert (FONTS / name).is_file(), name


def test_font_files_are_truetype():
    for name in FONT_FILES:
        with open(FONTS / name, "rb") as f:
            assert f.read(4) == b"\x00\x01\x00\x00", name


def test_licence_texts_are_ofl_1_1():
    for name in LICENCES:
        text = (FONTS / name).read_text(encoding="utf-8")
        assert "SIL OPEN FONT LICENSE" in text, name
        assert "Version 1.1" in text, name


def test_readme_lists_every_font_file():
    listed = {line.split()[0] for line in
              (FONTS / "README.txt").read_text(encoding="utf-8").splitlines() if line.strip()}
    assert set(FONT_FILES) <= listed
