"""Collect PySide6.QtQml with only the QML modules MeManga uses.

PyInstaller's own hook bundles every QML module of the Qt installation,
including ones that are not available under the LGPL, and Qt's QML
debugging plugins, one of which loads Quick 3D. This one applies
packaging/qml_filter.py before the collected plugins are scanned for the
libraries they need. Both specs list packaging/hooks in their hookspath,
so it replaces the stock hook of the same name; otherwise it mirrors that
hook (PyInstaller 6.22) line for line.
"""

import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies, pyside6_library_info

_spec = importlib.util.spec_from_file_location(
    "memanga_qml_filter", Path(__file__).resolve().parent.parent / "qml_filter.py")
_filter = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_filter)

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
binaries = _filter.filter_plugin_pairs(binaries)
qml_binaries, qml_datas = pyside6_library_info.collect_qtqml_files()
binaries += _filter.filter_hook_pairs(qml_binaries)
datas += _filter.filter_hook_pairs(qml_datas)
