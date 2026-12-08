"""Which of Qt's own QML files the desktop bundle may contain.

PyInstaller's stock hook for ``PySide6.QtQml`` collects every QML module of
the Qt installation, including modules that are not available under the
LGPL (Quick 3D, Charts, Virtual Keyboard and others) and many the
interface never imports. This module holds the rule that keeps only the
modules the interface needs:

- ``packaging/hooks/hook-PySide6.QtQml.py`` applies it to what the hook
  collects, and drops Qt's QML debugging plugins there, before PyInstaller
  scans the collected plugins for the libraries they load, so a dropped
  module or plugin never brings its libraries in;
- a spec applies it again to the analysed file lists afterwards
  (:func:`filter_toc`, which also drops Qt's QML debugging plugins) and
  refuses a bundle that still names a forbidden Qt library
  (:func:`forbidden_libraries`) or lacks a QML module the interface needs
  (:func:`required_missing`).

A module is added by adding one line to ``ALLOWED_QML_MODULES``. Paths
outside Qt's QML folder (the interface's own ``memanga/gui/qml`` among
them) are not this module's business and are always kept.

Standard library only: the hook and the specs load this file by path.
"""

from __future__ import annotations

from collections.abc import Iterable

# Where PyInstaller puts Qt's QML folder: ``PySide6/Qt/qml`` on Linux and
# macOS, ``PySide6/qml`` on Windows.
QML_ROOTS = ("PySide6/Qt/qml", "PySide6/qml")

# Module directory -> whether its sub-directories belong to it. QtQuick and
# QtQml are False: their sub-directories are separate modules (Controls,
# Dialogs, StateMachine, ...), allowed only when listed here.
ALLOWED_QML_MODULES = {
    "QtQml": False,
    "QtQml/Models": True,
    "QtQml/WorkerScript": True,
    "QtCore": True,
    "QtQuick": False,
    "QtQuick/Window": True,
    "QtQuick/Layouts": True,
    "QtQuick/Templates": True,
}

# The modules the interface cannot start without: QtQuick and what it
# imports, and the two modules the QML files import besides it.
REQUIRED_QML_MODULES = ("QtQml", "QtQml/Models", "QtQml/WorkerScript", "QtQuick",
                        "QtQuick/Window", "QtQuick/Layouts", "QtQuick/Templates")

# Qt libraries that must never be in the bundle. The Qt 6.8 licensing page
# lists the modules not available under the LGPL ("Modules available under
# GNU General Public License v3": Charts, CoAP, Data Visualization, Graphs,
# GRPC, HTTP Server, Lottie Animation, MQTT, Network Authorization, Qml
# Compiler, Quick 3D, Quick Timeline, Virtual Keyboard, Wayland
# Compositor); Shader Tools, Web Engine and Qt 3D are modules the app never
# uses. Matched against the start of the library name without "lib" and
# "Qt6" / "Qt".
FORBIDDEN_QT_LIBRARIES = (
    "quick3d", "charts", "datavisualization", "graphs", "virtualkeyboard", "quicktimeline",
    "shadertools", "lottie", "bodymovin", "httpserver", "networkauth", "waylandcompositor",
    "webengine", "3dcore", "3drender", "qmlcompiler", "grpc", "mqtt", "coap",
)

# Qt plugin folders a release build never loads: qmltooling holds the QML
# debugger and profiler services.
PLUGIN_ROOTS = ("PySide6/Qt/plugins", "PySide6/plugins")
DROPPED_PLUGIN_DIRS = ("qmltooling",)


def _normalise(path: str) -> str:
    path = str(path).replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.rstrip("/")


def qml_relative(dest: str) -> str | None:
    """The part of ``dest`` below Qt's QML folder ("" for the folder
    itself), or None when ``dest`` is not in it."""
    path = _normalise(dest)
    for root in QML_ROOTS:
        if path == root:
            return ""
        if path.startswith(root + "/"):
            return path[len(root) + 1:]
    return None


def keep_qml_dir(rel_dir: str) -> bool:
    """Whether the files of ``rel_dir`` (relative to the QML folder) may be
    bundled. Whole path components, case-sensitive."""
    rel_dir = _normalise(rel_dir)
    if rel_dir == "":
        return True  # builtins.qmltypes, jsroot.qmltypes
    parts = rel_dir.split("/")
    for module, with_children in ALLOWED_QML_MODULES.items():
        module_parts = module.split("/")
        if parts == module_parts:
            return True
        if with_children and parts[:len(module_parts)] == module_parts:
            return True
    return False


def keep(dest: str, *, is_dir: bool = False) -> bool:
    """Whether the bundle path ``dest`` may be bundled. ``is_dir``: ``dest``
    is a directory (else a file, judged by its directory)."""
    rel = qml_relative(dest)
    if rel is None:
        return True
    if is_dir:
        return keep_qml_dir(rel)
    if rel == "" or "/" not in rel:
        # The root itself or a file directly in it.
        return keep_qml_dir("")
    return keep_qml_dir(rel.rsplit("/", 1)[0])


def keep_plugin(dest: str) -> bool:
    """Whether the bundle path ``dest`` may be bundled as far as Qt's plugin
    folders go: False inside a folder of ``DROPPED_PLUGIN_DIRS``."""
    path = _normalise(dest)
    for root in PLUGIN_ROOTS:
        if path.startswith(root + "/"):
            return path[len(root) + 1:].split("/", 1)[0] not in DROPPED_PLUGIN_DIRS
    return True


def filter_toc(entries: Iterable[tuple]) -> list[tuple]:
    """PyInstaller TOC entries ``(dest_name, src, typecode)`` that may be
    bundled, in their order. The input is not modified."""
    return [entry for entry in entries if keep(entry[0]) and keep_plugin(entry[0])]


def filter_hook_pairs(pairs: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Hook entries ``(src, dest_dir)`` whose destination directory may be
    bundled, in their order."""
    return [pair for pair in pairs if keep(pair[1], is_dir=True)]


def filter_plugin_pairs(pairs: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Hook entries ``(src, dest_dir)`` outside the plugin folders of
    ``DROPPED_PLUGIN_DIRS``, in their order. PyInstaller scans what a hook
    returns for the libraries it loads, so a dropped plugin must go before
    that: :func:`filter_toc` drops the plugin afterwards but not what it
    brought in (the Quick 3D profiler among the QML debugging plugins
    brings Quick 3D)."""
    return [pair for pair in pairs if keep_plugin(pair[1])]


def _base_name(name: str) -> str:
    return _normalise(name).rsplit("/", 1)[-1]


def forbidden_libraries(names: Iterable[str]) -> list[str]:
    """The base names among ``names`` that are forbidden Qt libraries,
    sorted and unique."""
    found = set()
    for name in names:
        base = _base_name(name)
        lower = base.lower()
        if not lower.startswith(("qt6", "libqt6", "qt")):
            continue
        rest = lower[3:] if lower.startswith("lib") else lower
        rest = rest[3:] if rest.startswith("qt6") else rest[2:] if rest.startswith("qt") else rest
        if rest.startswith(FORBIDDEN_QT_LIBRARIES):
            found.add(base)
    return sorted(found)


def required_missing(dest_names: Iterable[str]) -> list[str]:
    """The modules of ``REQUIRED_QML_MODULES``, in that order, whose
    ``qmldir`` is not among the bundle paths ``dest_names`` (under either
    QML root, with either separator)."""
    present = set()
    for name in dest_names:
        rel = qml_relative(name)
        if rel is not None and rel.endswith("/qmldir"):
            present.add(rel[:-len("/qmldir")])
    return [module for module in REQUIRED_QML_MODULES if module not in present]
