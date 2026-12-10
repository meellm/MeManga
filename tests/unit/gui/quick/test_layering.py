"""The Qt Quick interface's Python side keeps its layers: each part imports
only the Qt modules its layer allows, and only the GUI entry points import
it. The earlier widget interface is gone: nothing names its packages, and
only the start path and the file pickers use Qt Widgets."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
GUI = ROOT / "memanga" / "gui"
QUICK = GUI / "quick"

DECORATORS = {"QmlElement", "QmlUncreatable", "QmlSingleton", "QmlAnonymous"}
ANY = None  # every name of the module

# Layer -> PySide6 module -> allowed names (ANY or a set). A layer is the
# first path part under quick/ (a sub-package folder or a top-level file).
_ENGINE_FREE = {"QtCore": ANY, "QtQml": DECORATORS}
_PRESENTATION = {"QtCore": ANY, "QtGui": ANY, "QtQml": DECORATORS}
_PLATFORM = {"QtCore": ANY, "QtGui": ANY, "QtQml": ANY, "QtQuick": ANY, "QtSvg": ANY}
LAYERS = {
    "core": _ENGINE_FREE,
    "seams": _ENGINE_FREE,
    "reader": {**_ENGINE_FREE, "QtGui": ANY},
    "viewmodels": _PRESENTATION,
    "models": _PRESENTATION,
    "facade.py": _PRESENTATION,
    "runtime.py": {},
    "__init__.py": {},
    "providers": _PLATFORM,
    "platform": _PLATFORM,
    "launch.py": "any",
}
# Single files with their own rules instead of their layer's.
FILE_RULES = {
    # Image maths stays importable without QtQuick (engine-free tests).
    "providers/shadow_maths.py": {"QtCore": ANY, "QtGui": ANY},
    "providers/cover_maths.py": {"QtCore": ANY, "QtGui": ANY},
    "providers/icon_render.py": {"QtCore": ANY, "QtGui": ANY, "QtSvg": ANY},
    "providers/page_maths.py": {"QtCore": ANY, "QtGui": ANY},
    # The fullscreen bars' policy is plain values; its mixin needs a timer.
    "reader/fullscreen.py": {},
    "viewmodels/reader_fullscreen.py": {"QtCore": ANY},
    # Why sources failed is plain text work.
    "core/search_failures.py": {},
    # The reader's page geometry is pure maths on integer sizes.
    "reader/layout.py": {},
}
# Single files that may import more than their layer.
EXTRA = {
    "platform/pickers.py": {"QtWidgets": ANY},
    # PDF chapters are indexed and rendered with Qt PDF (imported lazily).
    "reader/page_files.py": {"QtPdf": ANY},
}

# The packages of the removed widget interface, under memanga.gui.
WIDGET_MODULES = ("app", "pages", "components", "theme", "focus")
BLOCKING = {"requests", "subprocess"}


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _package(path: Path) -> str:
    name = _module_name(path)
    return name if path.name == "__init__.py" else name.rpartition(".")[0]


def _imports(path: Path):
    """(absolute module, imported names or None) for every import in path."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, None
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = _package(path).split(".")
                base = base[: len(base) - (node.level - 1)]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            yield module, [alias.name for alias in node.names]


def _imported_modules(path: Path):
    """Every module path imports, with `from X import y` counted as X.y too."""
    for module, names in _imports(path):
        yield module
        for name in names or ():
            yield f"{module}.{name}"


def _quick_files():
    return sorted(QUICK.rglob("*.py"))


def _layer(path: Path) -> str:
    return path.relative_to(QUICK).parts[0]


@pytest.mark.parametrize("path", _quick_files(), ids=lambda p: p.relative_to(QUICK).as_posix())
def test_quick_modules_import_only_their_layers_qt(path):
    layer = _layer(path)
    assert layer in LAYERS, f"{layer} has no row in LAYERS"
    relative = path.relative_to(QUICK).as_posix()
    rules = FILE_RULES.get(relative, LAYERS[layer])
    if rules == "any":
        return
    rules = {**rules, **EXTRA.get(relative, {})}
    for module, names in _imports(path):
        parts = module.split(".")
        if parts[0] != "PySide6":
            continue
        if len(parts) == 1:  # from PySide6 import QtCore, ...
            qt_names = [(name, None) for name in names or ()]
        else:
            qt_names = [(parts[1], names)]
        for qt, imported in qt_names:
            assert qt in rules, f"{path.name} imports PySide6.{qt}, not allowed in {layer}"
            allowed = rules[qt]
            if allowed is ANY:
                continue
            assert imported is not None, f"{path.name}: import only {sorted(allowed)} from {qt}"
            assert set(imported) <= allowed, (
                f"{path.name} imports {sorted(set(imported) - allowed)} from {qt}"
            )


def _is_widget_module(module: str) -> bool:
    return any(module == f"memanga.gui.{name}" or module.startswith(f"memanga.gui.{name}.")
               for name in WIDGET_MODULES)


@pytest.mark.parametrize("path", _quick_files(), ids=lambda p: p.relative_to(QUICK).as_posix())
def test_quick_never_imports_the_widget_interface(path):
    used = [m for m in _imported_modules(path) if _is_widget_module(m)]
    assert not used, f"{path.name} imports the widget interface: {used}"


def test_widget_module_check_reads_relative_and_allowed_imports():
    assert _is_widget_module("memanga.gui.app")
    assert _is_widget_module("memanga.gui.pages.reader")
    # The reader modules' old names are no way around the rule.
    assert _is_widget_module("memanga.gui.pages.reader_layout")
    assert _is_widget_module("memanga.gui.pages.reader_pages.ChapterIndexer")
    assert not _is_widget_module("memanga.gui.workers")
    assert not _is_widget_module("memanga.gui.themes")


# The modules the Qt Quick interface uses from outside quick/ (besides the
# GUI entry points).
SHARED = ("_subprocess.py", "cache.py", "cover_fallback.py", "download_events.py", "events.py",
          "network_status.py", "tracker_detail.py", "tracker_import.py",
          "tracker_import_texts.py", "tracker_service.py", "tracker_texts.py", "trash.py",
          "workers.py")


def test_shared_modules_load_without_the_widget_interface():
    # A fresh interpreter: this one may have loaded the widgets already.
    names = [f"memanga.gui.{name[:-3]}" for name in SHARED]
    code = ("import sys\n"
            f"for name in {names!r}:\n"
            "    __import__(name)\n"
            "print(' '.join(sorted(m for m in sys.modules if m.startswith('memanga.gui.')"
            " or m == 'PySide6.QtWidgets')))\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    loaded = done.stdout.split()
    assert set(names) <= set(loaded)
    used = [m for m in loaded if _is_widget_module(m) or m == "PySide6.QtWidgets"]
    assert not used, f"loading the shared modules loads {used}"


def test_only_the_entry_points_import_quick():
    entry_points = {GUI / "__init__.py", GUI / "__main__.py"}
    for path in sorted(GUI.rglob("*.py")):
        if path.is_relative_to(QUICK) or path in entry_points:
            continue
        used = [m for m in _imported_modules(path)
                if m == "memanga.gui.quick" or m.startswith("memanga.gui.quick.")]
        assert not used, f"{path.relative_to(ROOT)} imports {used}"


def test_the_reader_view_model_stays_under_600_lines():
    lines = (QUICK / "viewmodels" / "reader.py").read_text(encoding="utf-8").splitlines()
    assert len(lines) < 600


def test_view_models_do_not_import_blocking_libraries():
    for folder in ("viewmodels", "models"):
        for path in sorted((QUICK / folder).rglob("*.py")):
            used = {m.split(".")[0] for m, _ in _imports(path)} & BLOCKING
            assert not used, f"{path.relative_to(ROOT)} imports {sorted(used)}"


# ── the removed widget interface ────────────────────────────────────

REMOVED = [GUI / "app.py", GUI / "focus.py", GUI / "pages", GUI / "components", GUI / "theme",
           GUI / "assets" / "icons"]
# A dotted path to one of the removed packages, in code or in a string
# (a monkeypatch target, a logger name).
_REMOVED_PATH = re.compile(r"\bmemanga\.gui\.(?:%s)\b" % "|".join(WIDGET_MODULES))
# This file names them to check for them.
_THIS = Path(__file__).resolve()
# The only modules that use Qt Widgets: the start path (the application and
# the messages before the window), the Qt Quick start and the file pickers.
QT_WIDGETS_USERS = {GUI / "__init__.py", QUICK / "launch.py", QUICK / "platform" / "pickers.py"}


def _python_files(*folders):
    for folder in folders:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.resolve() != _THIS:
                yield path


def test_the_widget_interface_is_gone():
    left = [p.relative_to(ROOT).as_posix() for p in REMOVED if p.exists()]
    assert not left, f"still there: {left}"


@pytest.mark.parametrize("folder", ["memanga", "tests", "scripts", "packaging"])
def test_nothing_imports_or_names_the_widget_interface(folder):
    found = []
    for path in _python_files(folder):
        imported = sorted({m for m in _imported_modules(path) if _is_widget_module(m)})
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        named = sorted({node.value for node in ast.walk(tree)
                        if isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and _REMOVED_PATH.search(node.value)})
        if imported or named:
            found.append((path.relative_to(ROOT).as_posix(), imported + named))
    assert not found, found


def test_the_removed_path_check_reads_strings_and_spares_like_names():
    assert _REMOVED_PATH.search("memanga.gui.theme.apply")
    assert _REMOVED_PATH.search("ERROR memanga.gui.app: Check failed")
    assert not _REMOVED_PATH.search("memanga.gui.appearance")
    assert not _REMOVED_PATH.search("memanga.gui.quick.core.appearance")


def test_only_the_start_path_and_the_pickers_import_qt_widgets():
    users = {path for path in _python_files("memanga")
             if any(m == "PySide6.QtWidgets" or m.startswith("PySide6.QtWidgets.")
                    for m in _imported_modules(path))}
    assert users == QT_WIDGETS_USERS


@pytest.mark.parametrize("folder", ["memanga", "tests", "packaging", ".github"])
def test_no_interface_switch_is_left(folder):
    # The variable that chose the widget interface.
    name = "MEMANGA" + "_UI"
    found = [path.relative_to(ROOT).as_posix() for path in sorted((ROOT / folder).rglob("*"))
             if path.is_file() and "__pycache__" not in path.parts
             and name.encode() in path.read_bytes()]
    assert not found, found
