"""Static checks over the QML tree: every module's qmldir is complete, the
imports stay inside the allowed set, files stay small and the package data
ships every QML and font file."""

from __future__ import annotations

import importlib.util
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
    """Folders with a qmldir: each is one module."""
    return sorted(p.parent for p in MODULES.rglob("qmldir"))


def _module_of(path: Path) -> Path | None:
    """The nearest folder above ``path`` (inside MeManga) with a qmldir."""
    for folder in path.parents:
        if folder == MODULES.parent:
            return None
        if (folder / "qmldir").is_file():
            return folder
    return None


@pytest.mark.parametrize("path", sorted(MODULES.rglob("*.qml")),
                         ids=lambda p: p.relative_to(QML).as_posix())
def test_every_qml_file_belongs_to_a_module(path):
    assert _module_of(path) is not None, f"{path.relative_to(QML)} is in no module"


def test_no_cast_to_a_type_made_of_a_qml_file():
    """``item as SourceTile`` is null for a real SourceTile once another
    engine of the process has loaded that file. Read such an item through a
    ``var`` property; casts to Qt's and Python's types are safe."""
    files = _qml_files()
    inline = {name for path in files
              for name in re.findall(r"^\s*component (\w+)\s*:", path.read_text("utf-8"), re.M)}
    ours = "|".join(sorted({path.stem for path in files} | inline))
    cast = re.compile(rf"\b(?:as|instanceof) (?:{ours})\b")
    found = [f"{path.relative_to(QML)}: {line.strip()}" for path in files
             for line in path.read_text(encoding="utf-8").splitlines()
             if cast.search(line.split("//")[0])
             and not line.startswith("import ")]
    assert found == []


@pytest.mark.parametrize("folder", _module_folders(), ids=lambda p: p.relative_to(QML).as_posix())
def test_every_qml_module_lists_all_its_files(folder):
    """A module lists every QML file whose nearest module it is, by its path
    from the module folder (files in sub-folders without a qmldir too)."""
    qmldir = folder / "qmldir"
    lines = [line.split() for line in qmldir.read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    assert lines[0][0] == "module"
    assert lines[0][1] == ".".join(folder.relative_to(QML).parts)
    listed = [token for words in lines[1:] for token in words if token.endswith(".qml")]
    on_disk = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.qml")
                     if _module_of(p) == folder)
    assert sorted(listed) == on_disk, "every .qml file listed exactly once"


def test_module_folders_cover_the_known_modules():
    names = {folder.relative_to(MODULES).as_posix() for folder in _module_folders()}
    assert {"Controls", "Dialogs", "Pages", "Reader", "Shell", "Theme"} <= names


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_qml_imports_stay_inside_the_allowed_set(path):
    for module in _IMPORT.findall(path.read_text(encoding="utf-8")):
        if module == "MeManga" or module.startswith("MeManga."):
            continue
        assert module in ALLOWED_IMPORTS, (
            f"{path.relative_to(QML)} imports {module}; the interface uses its own "
            f"controls ({', '.join(FORBIDDEN_IMPORTS)} are never imported)")


def _bundled_qml_modules() -> set[str]:
    """The Qt QML module folders the desktop apps bundle, from
    packaging/qml_filter.py (loaded by path, as the specs load it)."""
    path = ROOT / "packaging" / "qml_filter.py"
    spec = importlib.util.spec_from_file_location("qml_filter_for_tree_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return set(module.ALLOWED_QML_MODULES)


_QT_IMPORT = re.compile(r"^\s*import\s+(Qt[\w.]*)(?:\s+[\d.]+)?(?:\s+as\s+\w+)?\s*;?\s*$",
                        re.M)


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_qt_imports_are_bundled_modules(path):
    # A Qt module the desktop apps do not bundle would load from source
    # and fail in every download.
    bundled = _bundled_qml_modules()
    for module in _QT_IMPORT.findall(path.read_text(encoding="utf-8")):
        folder = module.replace(".", "/")
        assert folder in bundled, (
            f"{path.relative_to(QML)} imports {module}, which the desktop apps do not "
            "bundle. Add it to ALLOWED_QML_MODULES in packaging/qml_filter.py only "
            "after checking it against the Qt licensing page (LGPL modules only), "
            "and run the desktop build")


def test_qt_import_pattern_strips_versions_and_aliases():
    text = ("import QtQuick\nimport QtQuick.Templates as T\nimport QtQuick.Layouts 1.15\n"
            "import MeManga.Theme\nimport \"Helpers.js\" as H\n")
    assert _QT_IMPORT.findall(text) == ["QtQuick", "QtQuick.Templates", "QtQuick.Layouts"]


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


# A menu is opened only through Menu.openAt(), which sizes it from its rows
# before a row is made current.
_POPUP_CALL = re.compile(r"\.popup\(")
MENU_QML = MODULES / "Controls" / "Menu.qml"


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_menus_are_opened_through_open_at(path):
    if path == MENU_QML:
        return
    found = _POPUP_CALL.findall(path.read_text(encoding="utf-8"))
    assert not found, f"{path.relative_to(QML)} calls popup(); use Menu.openAt()"


def test_menu_opens_through_one_function():
    text = MENU_QML.read_text(encoding="utf-8")
    assert len(_POPUP_CALL.findall(text)) == 1
    assert "function openAt(anchor, x, y, index)" in text
