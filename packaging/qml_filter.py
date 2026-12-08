"""Which of Qt's own QML files the desktop bundle may contain.

PyInstaller's stock hook for ``PySide6.QtQml`` collects every QML module of
the Qt installation, including modules that are not available under the
LGPL (Quick 3D, Charts, Virtual Keyboard and others) and many the
interface never imports. This module holds the rule that keeps only the
modules the interface needs:

- ``packaging/hooks/hook-PySide6.QtQml.py`` applies it to what the hook
  collects, before PyInstaller scans the collected plugins for the
  libraries they load, so a dropped module never brings its libraries in;
- a spec applies it again to the analysed file lists afterwards
  (:func:`filter_toc`) and refuses a bundle that still names a forbidden
  Qt library (:func:`forbidden_libraries`).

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

# Qt libraries that must never be in the bundle (no LGPL option, or far
# outside what the app uses). Matched against the start of the library
# name without "lib" and "Qt6" / "Qt".
FORBIDDEN_QT_LIBRARIES = (
    "quick3d", "charts", "datavisualization", "graphs", "virtualkeyboard", "quicktimeline",
    "shadertools", "lottie", "bodymovin", "httpserver", "networkauth", "waylandcompositor",
    "webengine", "3dcore", "3drender",
)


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


def filter_toc(entries: Iterable[tuple]) -> list[tuple]:
    """PyInstaller TOC entries ``(dest_name, src, typecode)`` that may be
    bundled, in their order. The input is not modified."""
    return [entry for entry in entries if keep(entry[0])]


def filter_hook_pairs(pairs: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Hook entries ``(src, dest_dir)`` whose destination directory may be
    bundled, in their order."""
    return [pair for pair in pairs if keep(pair[1], is_dir=True)]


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
