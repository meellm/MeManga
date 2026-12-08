"""Static checks over the QML tree: every module's qmldir is complete, the
imports stay inside the allowed set, files stay small and the package data
ships every QML and font file."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
GUI = ROOT / "memanga" / "gui"
QML = GUI / "qml"
MODULES = QML / "MeManga"
FONTS = GUI / "assets" / "fonts"

ALLOWED_IMPORTS = {"QtQuick", "QtQuick.Layouts", "QtQuick.Templates", "QtQuick.Window"}
FORBIDDEN_IMPORTS = ("QtQuick.Controls", "QtQuick.Dialogs")
MAX_LINES = 300

_IMPORT = re.compile(r"^\s*import\s+([A-Za-z_][\w.]*)", re.M)


def _qml_files():
    return sorted(QML.rglob("*.qml"))


def _module_folders():
    return sorted({p.parent for p in MODULES.rglob("*.qml")})


@pytest.mark.parametrize("folder", _module_folders(), ids=lambda p: p.relative_to(QML).as_posix())
def test_every_qml_module_lists_all_its_files(folder):
    qmldir = folder / "qmldir"
    assert qmldir.is_file(), f"{folder.relative_to(QML)} has no qmldir"
    lines = [line.split() for line in qmldir.read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    assert lines[0][0] == "module"
    assert lines[0][1] == ".".join(folder.relative_to(QML).parts)
    listed = [token for words in lines[1:] for token in words if token.endswith(".qml")]
    on_disk = sorted(p.name for p in folder.glob("*.qml"))
    assert sorted(listed) == on_disk, "every .qml file listed exactly once"


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_qml_imports_stay_inside_the_allowed_set(path):
    for module in _IMPORT.findall(path.read_text(encoding="utf-8")):
        if module == "MeManga" or module.startswith("MeManga."):
            continue
        assert module in ALLOWED_IMPORTS, (
            f"{path.relative_to(QML)} imports {module}; the interface uses its own "
            f"controls ({', '.join(FORBIDDEN_IMPORTS)} are never imported)")


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_no_qml_file_is_longer_than_300_lines(path):
    lines = path.read_text(encoding="utf-8").count("\n")
    assert lines <= MAX_LINES, f"{path.relative_to(QML)} has {lines} lines; split it"


def _package_data_patterns():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    block = re.search(r'^\[tool\.setuptools\.package-data\]\n"memanga\.gui" = \[(.*?)\]',
                      text, re.M | re.S)
    assert block, "no package-data list for memanga.gui"
    return re.findall(r'"([^"]+)"', block.group(1))


def _glob_regex(pattern: str) -> re.Pattern:
    # setuptools globs: `**/` is any number of folders, `*` stays in one.
    out = ""
    for part in re.split(r"(\*\*/|\*)", pattern):
        if part == "**/":
            out += r"(?:[^/]+/)*"
        elif part == "*":
            out += r"[^/]*"
        else:
            out += re.escape(part)
    return re.compile(out + r"\Z")


def test_glob_regex_follows_setuptools_globs():
    assert _glob_regex("qml/**/*.qml").match("qml/MeManga/Theme/Theme.qml")
    assert _glob_regex("qml/*.qml").match("qml/Main.qml")
    assert not _glob_regex("qml/*.qml").match("qml/MeManga/Shell/AppWindow.qml")
    assert not _glob_regex("assets/fonts/*.ttf").match("assets/fonts/x.otf")


def test_package_data_covers_every_qml_and_font_file():
    patterns = [_glob_regex(p) for p in _package_data_patterns()]
    files = [p for folder in (QML, FONTS) for p in folder.rglob("*") if p.is_file()]
    assert files
    for path in files:
        relative = path.relative_to(GUI).as_posix()
        if "__pycache__" in relative:
            continue
        assert any(p.match(relative) for p in patterns), f"{relative} is not package data"


# `property color onAccent: ...` is read as a handler for `accent`'s change
# signal: the property is never set. Names like that are never declared.
_HANDLER_LIKE_PROPERTY = re.compile(r"\bproperty\s+[\w.<>]+\s+on[A-Z]\w*")


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_no_property_is_named_like_a_signal_handler(path):
    found = _HANDLER_LIKE_PROPERTY.findall(path.read_text(encoding="utf-8"))
    assert not found, f"{path.relative_to(QML)} declares {found}"


def test_handler_like_property_check_matches_the_bad_shape():
    assert _HANDLER_LIKE_PROPERTY.search("readonly property color onAccent: x")
    assert not _HANDLER_LIKE_PROPERTY.search("property color accentInk: x")
    assert not _HANDLER_LIKE_PROPERTY.search("property bool online: x")
