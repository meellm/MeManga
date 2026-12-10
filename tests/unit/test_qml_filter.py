"""The rule for Qt's own QML files in the desktop bundle
(packaging/qml_filter.py) and the collection hook that applies it.

The module is loaded from its file, as the specs and the hook do; no Qt
and no PyInstaller is needed.
"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FILTER_PY = REPO_ROOT / "packaging" / "qml_filter.py"
HOOK_PY = REPO_ROOT / "packaging" / "hooks" / "hook-PySide6.QtQml.py"
SPECS = (REPO_ROOT / "packaging" / "memanga-release.spec",
         REPO_ROOT / "packaging" / "memanga-dev.spec")
CHROME_SELECT = REPO_ROOT / "memanga" / "gui" / "quick" / "platform" / "chrome_select.py"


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
    # The QtQml plugins (qmltooling) are filtered before anything is added.
    plugins = source.index("binaries = _filter.filter_plugin_pairs(binaries)")
    assert source.index("= add_qt6_dependencies(__file__)") < plugins
    assert plugins < source.index("binaries += _filter.filter_hook_pairs(qml_binaries)")


@pytest.mark.parametrize("name", ["Qt6QmlCompiler.dll", "libQt6Grpc.so.6", "Qt6Mqtt.dll",
                                  "libQt6Coap.so.6", "PySide6/Qt/lib/libQt6QmlCompiler.so.6"])
def test_modules_without_an_lgpl_option_are_forbidden(name):
    assert qf.forbidden_libraries([name]) == [name.replace("\\", "/").rsplit("/", 1)[-1]]


@pytest.mark.parametrize("name", ["Qt6Qml.dll", "Qt6QmlMeta.dll", "Qt6QmlModels.dll",
                                  "Qt6QmlWorkerScript.dll", "libQt6Qml.so.6",
                                  "libQt6QmlModels.so.6", "QtQml.abi3.so"])
def test_the_qml_libraries_the_interface_needs_are_not_forbidden(name):
    assert qf.forbidden_libraries([name]) == []


def _qmldirs(modules, root="PySide6/Qt/qml", sep="/"):
    return [f"{root}/{module}/qmldir".replace("/", sep) for module in modules]


@pytest.mark.parametrize("root", ROOTS)
@pytest.mark.parametrize("sep", ["/", "\\"])
def test_required_modules_present_under_either_root(root, sep):
    names = _qmldirs(qf.REQUIRED_QML_MODULES, root, sep) + [
        f"{root}/QtQuick/libqtquick2plugin.so".replace("/", sep),
        "PySide6/Qt/lib/libQt6Quick.so.6"]
    assert qf.required_missing(names) == []


def test_required_modules_missing_are_named_in_order():
    assert qf.REQUIRED_QML_MODULES == (
        "QtQml", "QtQml/Models", "QtQml/WorkerScript", "QtQuick", "QtQuick/Window",
        "QtQuick/Layouts", "QtQuick/Templates")
    without = [m for m in qf.REQUIRED_QML_MODULES if m != "QtQuick/Templates"]
    assert qf.required_missing(_qmldirs(without)) == ["QtQuick/Templates"]
    assert qf.required_missing([]) == list(qf.REQUIRED_QML_MODULES)
    # A module counts by its qmldir only, not by other files in its folder
    # or a qmldir outside Qt's QML folder.
    assert qf.required_missing(
        ["PySide6/Qt/qml/QtQuick/Templates/libqtquicktemplates2plugin.so",
         "memanga/gui/qml/QtQuick/Templates/qmldir"]
        + _qmldirs(without)) == ["QtQuick/Templates"]


@pytest.mark.parametrize("dest", [
    "PySide6/Qt/plugins/qmltooling/libqmldbg_server.so",
    "PySide6\\plugins\\qmltooling\\qmldbg_tcp.dll",
    "PySide6/plugins/qmltooling/qmldbg_profiler.dll",
])
def test_qml_debugging_plugins_are_dropped(dest):
    assert qf.keep_plugin(dest) is False
    assert qf.filter_toc([(dest, "/src/x", "BINARY")]) == []


def test_filter_plugin_pairs_drops_the_qml_debugging_plugin_folder():
    # add_qt6_dependencies(): a plugin goes to its plugin type's folder; the
    # QtQml module's plugin type is qmltooling, whose Quick 3D profiler loads
    # Quick 3D.
    pairs = [
        ("/qt/plugins/qmltooling/libqmldbg_quick3dprofiler.so", "PySide6/Qt/plugins/qmltooling"),
        ("/qt/plugins/platforms/libqxcb.so", "PySide6/Qt/plugins/platforms"),
        ("C:\\qt\\plugins\\qmltooling\\qmldbg_tcp.dll", "PySide6\\plugins\\qmltooling"),
        ("/qt/translations/qtdeclarative_de.qm", "PySide6/Qt/translations"),
        ("/qt/plugins/qmltoolingx/lib.so", "PySide6/Qt/plugins/qmltoolingx"),
    ]
    before = list(pairs)
    assert qf.filter_plugin_pairs(pairs) == [pairs[1], pairs[3], pairs[4]]
    assert pairs == before


@pytest.mark.parametrize("dest", [
    "PySide6/Qt/plugins/platforms/libqxcb.so",
    "PySide6/Qt/plugins/platforms/libqoffscreen.so",
    "PySide6/Qt/plugins/scenegraph/libqsgd3d12backend.so",
    "PySide6\\plugins\\imageformats\\qjpeg.dll",
    "PySide6/Qt/plugins/qmltoolingx/lib.so",
    "PySide6/Qt/lib/qmltooling.so",
    "memanga/gui/qml/qmltooling/Main.qml",
])
def test_other_plugins_and_paths_are_kept(dest):
    assert qf.keep_plugin(dest) is True
    entry = (dest, "/src/x", "BINARY")
    assert qf.filter_toc([entry]) == [entry]


# Excluded in both specs although the interface now uses Qt Quick: modules
# outside the LGPL, or ones the app never imports.
STILL_EXCLUDED = ("PySide6.QtQuickControls2", "PySide6.QtQuick3D", "PySide6.QtCharts",
                  "PySide6.QtGraphs", "PySide6.QtDataVisualization", "PySide6.QtHttpServer",
                  "PySide6.QtNetworkAuth", "PySide6.QtQuickWidgets")
NOW_BUNDLED = ("PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork", "PySide6.QtOpenGL")


def _excludes(text):
    block = text.split("excludes=[", 1)[1].split("]", 1)[0]
    return set(re.findall(r'"([^"]+)"', block))


@pytest.mark.parametrize("spec", SPECS, ids=lambda p: p.name)
def test_both_specs_use_the_hook_and_the_gates(spec):
    text = spec.read_text(encoding="utf-8")
    compile(text, str(spec), "exec")
    assert 'hookspath=[os.path.join(project_root, "packaging", "hooks")]' in text
    assert '"packaging", "qml_filter.py"' in text
    excludes = _excludes(text)
    assert not excludes & set(NOW_BUNDLED)
    assert set(STILL_EXCLUDED) <= excludes
    for name in ('"PySide6.QtQml"', '"PySide6.QtQuick"', '"memanga.gui.quick.launch"'):
        assert name in text.split("\nhidden_imports += [", 1)[1].split("]", 1)[0], name
    for folder in ('os.path.join(project_root, "memanga", "gui", "qml")',
                   'os.path.join(project_root, "memanga", "gui", "assets", "fonts")',
                   'os.path.join("memanga", "gui", "qml")',
                   'os.path.join("memanga", "gui", "assets", "fonts")'):
        assert folder in text, folder
    # Both lists filtered, then both gates, fatal, after Analysis.
    analysis = text.index("a = Analysis(")
    steps = ["a.binaries = _qml_filter.filter_toc(a.binaries)",
             "a.datas = _qml_filter.filter_toc(a.datas)",
             "_qml_filter.forbidden_libraries(_collected)",
             "raise SystemExit(\"Qt libraries that must not ship: \"",
             "_qml_filter.required_missing(_collected)",
             "raise SystemExit(\"Qt QML modules the interface needs are not collected: \""]
    positions = [text.index(step) for step in steps]
    assert analysis < positions[0] and positions == sorted(positions)
    assert "_collected = [e[0] for toc in (a.binaries, a.datas) for e in toc]" in text
    assert text.index("_qml_filter.filter_toc") < text.index("pyz = PYZ(")


def test_release_spec_gates_before_the_notices_are_written():
    text = SPECS[0].read_text(encoding="utf-8")
    gpl = text.index("a.datas = [e for e in a.datas if not _notices.gpl_only(e[0])]")
    gates = text.index("_qml_filter.required_missing(_collected)")
    assert gpl < text.index("a.binaries = _qml_filter.filter_toc(a.binaries)") < gates
    assert gates < text.index("_notices.write_bundle_notices(")


# The window chrome backends are imported by name, so each spec lists the
# build platform's one (and only that one) under its platform condition.

def _backends():
    """``chrome_select.BACKENDS`` as {platform key: module}, read from the
    file (no Qt)."""
    tree = ast.parse(CHROME_SELECT.read_text(encoding="utf-8"))
    for node in tree.body:
        if (isinstance(node, ast.Assign)
                and [getattr(t, "id", "") for t in node.targets] == ["BACKENDS"]):
            return {key: path.partition(":")[0]
                    for key, path in ast.literal_eval(node.value).items()}
    raise AssertionError("BACKENDS not found")


def _strings(nodes):
    return {node.value for stmt in nodes for node in ast.walk(stmt)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)}


def _chrome_branches(text):
    """{platform key: strings added in its branch} of the spec's
    ``if sys.platform == "win32" / elif "darwin" / else`` block that
    adds a chrome backend."""
    for node in ast.parse(text).body:
        if not (isinstance(node, ast.If) and "chrome_" in ast.unparse(node)):
            continue
        branches = {}
        while True:
            assert ast.unparse(node.test).startswith("sys.platform == ")
            branches[ast.literal_eval(node.test.comparators[0])] = _strings(node.body)
            if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
                node = node.orelse[0]
                continue
            branches["linux"] = _strings(node.orelse)
            return branches
    raise AssertionError("no platform block adds a window chrome backend")


@pytest.mark.parametrize("spec", SPECS, ids=lambda p: p.name)
def test_both_specs_hold_the_window_chrome_backend_of_their_platform(spec):
    text = spec.read_text(encoding="utf-8")
    backends = _backends()
    assert set(backends) == {"linux", "win32", "darwin"}
    branches = _chrome_branches(text)
    assert set(branches) == set(backends)
    for key, module in backends.items():
        assert module in branches[key], (key, module)
        assert not any(other in branches[key] for other in backends.values()
                       if other != module), key
    # Nowhere else: each module is named once in the spec.
    for module in backends.values():
        assert text.count(f'"{module}"') == 1, module
