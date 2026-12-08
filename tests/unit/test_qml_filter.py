"""The rule for Qt's own QML files in the desktop bundle
(packaging/qml_filter.py) and the collection hook that applies it.

The module is loaded from its file, as the specs and the hook do; no Qt
and no PyInstaller is needed.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FILTER_PY = REPO_ROOT / "packaging" / "qml_filter.py"
HOOK_PY = REPO_ROOT / "packaging" / "hooks" / "hook-PySide6.QtQml.py"
SPECS = (REPO_ROOT / "packaging" / "memanga-release.spec",
         REPO_ROOT / "packaging" / "memanga-dev.spec")


def _load():
    spec = importlib.util.spec_from_file_location("qml_filter_under_test", FILTER_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


qf = _load()

ROOTS = ("PySide6/Qt/qml", "PySide6/qml")


def _paths(rel):
    """``rel`` below both roots, with either separator."""
    for root in ROOTS:
        path = f"{root}/{rel}"
        yield path
        yield path.replace("/", "\\")


@pytest.mark.parametrize("path", [
    "PySide6/Qt/lib/libQt6Quick.so.6",
    "memanga/gui/qml/Main.qml",
    "memanga/gui/qml/MeManga/Controls/qmldir",
    "PySide6/QtQml.abi3.so",
    "PySide6/Qt/qmlx/QtCharts/qmldir",
])
def test_paths_outside_the_qml_tree_are_kept(path):
    assert qf.qml_relative(path) is None
    assert qf.keep(path) is True


ALLOWED = [
    "QtQuick/qmldir",
    "QtQuick/libqtquick2plugin.so",
    "QtQuick/Templates/qmldir",
    "QtQuick/Templates/sub/x.qml",
    "QtQuick/Layouts/qmldir",
    "QtQuick/Layouts/libqquicklayoutsplugin.so",
    "QtQuick/Window/qmldir",
    "QtQml/qmldir",
    "QtQml/Models/qmldir",
    "QtQml/WorkerScript/qmldir",
    "QtCore/qmldir",
    "QtCore/libqtqmlcoreplugin.so",
    "builtins.qmltypes",
    "jsroot.qmltypes",
]


@pytest.mark.parametrize("path", [p for rel in ALLOWED for p in _paths(rel)])
def test_allowed_modules_are_kept(path):
    assert qf.keep(path) is True


DROPPED = [
    "QtQuick/Controls/qmldir",
    "QtQuick/Controls/Basic/Button.qml",
    "QtQuick/Controls/impl/x",
    "QtQuick/Dialogs/qmldir",
    "QtQuick/VirtualKeyboard/qmldir",
    "QtQuick/Timeline/qmldir",
    "QtQuick3D/qmldir",
    "QtCharts/qmldir",
    "QtGraphs/qmldir",
    "QtDataVisualization/qmldir",
    "QtQuick/Particles/qmldir",
    "QtQuick/Effects/qmldir",
    "QtQuick/Shapes/qmldir",
    "QtQuick/Pdf/qmldir",
    "QtQuick/tooling/qmldir",
    "QtWebEngine/qmldir",
    "QtMultimedia/qmldir",
    "Qt5Compat/GraphicalEffects/qmldir",
    "QtTest/qmldir",
    "Qt/labs/platform/qmldir",
]


@pytest.mark.parametrize("path", [p for rel in DROPPED for p in _paths(rel)])
def test_other_modules_are_dropped(path):
    assert qf.keep(path) is False


@pytest.mark.parametrize("rel", ["QtQuick/NewThing/x", "QtQml/Base/x",
                                 "QtQml/StateMachine/qmldir", "QtQml/XmlListModel/qmldir"])
def test_sub_directories_of_qtquick_and_qtqml_are_not_inherited(rel):
    assert qf.keep(f"PySide6/Qt/qml/{rel}") is False


@pytest.mark.parametrize("rel", ["QtQuick/TemplatesX/qmldir", "QtQuickX/qmldir",
                                 "QtQuick/templates/qmldir", "QtCoreX/qmldir"])
def test_module_names_match_whole_components(rel):
    assert qf.keep(f"PySide6/Qt/qml/{rel}") is False


def test_directory_entries():
    assert qf.keep("PySide6/Qt/qml/QtQuick/Templates", is_dir=True) is True
    assert qf.keep("PySide6/Qt/qml/QtQuick/Templates/impl", is_dir=True) is True
    assert qf.keep("PySide6/qml/QtQuick", is_dir=True) is True
    assert qf.keep("PySide6/Qt/qml/QtQuick/Controls", is_dir=True) is False
    assert qf.keep("PySide6\\qml\\QtQuick\\Controls", is_dir=True) is False
    assert qf.keep("PySide6/Qt/qml", is_dir=True) is True
    assert qf.keep("PySide6/qml/", is_dir=True) is True
    assert qf.qml_relative("./PySide6/Qt/qml") == ""
    assert qf.qml_relative("PySide6/Qt/qml/QtQuick/Layouts") == "QtQuick/Layouts"


def test_filter_toc_keeps_order_and_does_not_modify_its_input():
    entries = [
        ("PySide6/Qt/qml/QtQuick/qmldir", "/src/QtQuick/qmldir", "DATA"),
        ("PySide6/Qt/qml/QtQuick/Controls/qmldir", "/src/QtQuick/Controls/qmldir", "DATA"),
        ("PySide6/Qt/lib/libQt6Quick.so.6", "/src/libQt6Quick.so.6", "BINARY"),
        ("PySide6/Qt/qml/QtQuick3D/libqquick3dplugin.so", "/src/x.so", "BINARY"),
        ("PySide6/Qt/qml/QtQuick/Templates/qmldir", "/src/T/qmldir", "DATA"),
    ]
    before = list(entries)
    kept = qf.filter_toc(entries)
    assert kept == [entries[0], entries[2], entries[4]]
    assert entries == before


def test_filter_hook_pairs_reads_the_destination_directory():
    # collect_qtqml_files(): a file goes to its module's directory; a
    # sub-directory without a qmldir goes to its own path.
    pairs = [
        ("/qt/qml/QtQuick/libqtquick2plugin.so", "PySide6/Qt/qml/QtQuick"),
        ("/qt/qml/QtQuick/Controls/libqtquickcontrols2plugin.so",
         "PySide6/Qt/qml/QtQuick/Controls"),
        ("/qt/qml/QtQuick/Templates/impl", "PySide6/Qt/qml/QtQuick/Templates/impl"),
        ("/qt/qml/builtins.qmltypes", "PySide6/Qt/qml"),
        ("C:\\qt\\qml\\QtCharts\\qmldir", "PySide6\\qml\\QtCharts"),
    ]
    assert qf.filter_hook_pairs(pairs) == [pairs[0], pairs[2], pairs[3]]


def test_forbidden_libraries_are_named():
    names = ["Qt6Quick3D.dll", "libQt6Quick3DRuntimeRender.so.6", "libQt6Charts.so.6",
             "Qt6VirtualKeyboard.dll", "QtGraphs", "libQt6ShaderTools.so.6",
             "Qt6WebEngineCore.dll", "PySide6/Qt/lib/libQt6Charts.so.6",
             "libQt6Quick.so.6"]
    assert qf.forbidden_libraries(names) == sorted({
        "Qt6Quick3D.dll", "libQt6Quick3DRuntimeRender.so.6", "libQt6Charts.so.6",
        "Qt6VirtualKeyboard.dll", "QtGraphs", "libQt6ShaderTools.so.6",
        "Qt6WebEngineCore.dll"})


@pytest.mark.parametrize("name", [
    "libQt6Quick.so.6", "Qt6QuickTemplates2.dll", "Qt6Qml.dll", "Qt6QmlModels.dll",
    "libQt6Network.so.6", "libQt6OpenGL.so.6", "Qt6Svg.dll", "charset_normalizer.pyd",
    "libgraphite2.so.3", "charts.dll", "libcharts.so",
])
def test_ordinary_libraries_are_not_reported(name):
    assert qf.forbidden_libraries([name]) == []


def test_hook_uses_the_filter_for_both_lists():
    source = HOOK_PY.read_text(encoding="utf-8")
    compile(source, str(HOOK_PY), "exec")
    assert "collect_qtqml_files()" in source
    assert "qml_filter.py" in source
    assert source.count("filter_hook_pairs(") == 2
    assert "binaries += _filter.filter_hook_pairs(qml_binaries)" in source
    assert "datas += _filter.filter_hook_pairs(qml_datas)" in source
    # The unfiltered lists are never added.
    assert not re.search(r"\+=\s*qml_(binaries|datas)\b", source)


def test_no_spec_uses_the_hook_yet():
    # Inverted when a spec switches to the filtered hook.
    for spec in SPECS:
        text = spec.read_text(encoding="utf-8")
        assert "packaging/hooks" not in text, spec.name
        assert "hookspath=[os.path" not in text, spec.name
        assert "hookspath=[]" in text, spec.name
