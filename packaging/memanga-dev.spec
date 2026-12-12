# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec — MeManga DEV build (one-file).

Used by `python build.py`. Produces a single MeManga-Dev[.exe] at
the repo root. Includes:
  - The GUI entry point (memanga/gui/__main__.py)
  - All scrapers + scraper templates as hidden imports
  - SSL certs from certifi
  - playwright-stealth JS payloads
  - The playwright driver data tree so the first-launch
    `playwright install firefox chromium` works without a separate
    pip install of playwright on the user's machine
  - The Qt Quick interface: its QML files, its fonts with their licence
    texts, and the Qt QML modules listed in packaging/qml_filter.py

This build keeps `console=True` so any traceback prints to a
terminal — useful during development.
"""

import os
import sys
from pathlib import Path

import certifi
import playwright_stealth
from PyInstaller.utils.hooks import collect_data_files


block_cipher = None

# Resolve project root: SPECPATH is the dir CONTAINING the spec
# (`packaging/`), so one `..` lands at the repo root. Old version
# did `os.path.dirname(SPECPATH) + ".."` which walked two levels up
# and looked for `memanga/scrapers/` next to the repo instead of
# inside it.
project_root = os.path.abspath(os.path.join(SPECPATH, ".."))
certifi_dir = os.path.dirname(certifi.where())
stealth_path = os.path.dirname(playwright_stealth.__file__)

# Every scraper module is registered dynamically by SCRAPERS dict, so
# PyInstaller's static-import detection misses most of them. List them
# all explicitly.
scrapers_dir = os.path.join(project_root, "memanga", "scrapers")
hidden_imports = [
    "memanga.scrapers." + Path(f).stem
    for f in os.listdir(scrapers_dir)
    if f.endswith(".py") and not f.startswith("__")
]
templates_dir = os.path.join(scrapers_dir, "templates")
if os.path.isdir(templates_dir):
    hidden_imports += [
        "memanga.scrapers.templates." + Path(f).stem
        for f in os.listdir(templates_dir)
        if f.endswith(".py") and not f.startswith("__")
    ]

# Stdlib / 3rd-party imports PyInstaller is bad at finding on its own.
hidden_imports += [
    "PIL",
    "img2pdf",
    "pikepdf",
    "cloudscraper",
    "keyring",
    "keyring.backends",
    # See memanga-release.spec for the full rationale — keyring's
    # Windows backend is loaded dynamically and PyInstaller misses it.
    "keyring.backends.Windows",
    "pywin32_ctypes",
    "pywin32_ctypes.pywintypes",
    "pywin32_ctypes.win32cred",
    "yaml",
    "bs4",
    "playwright",
    "playwright.sync_api",
    # The version the diagnostics show: the bundle has no dist-info.
    "playwright._repo_version",
    "playwright_stealth",
    "certifi",
    "PySide6",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
    # Reader: whole-page PDF rendering (issue #382). Imported lazily.
    "PySide6.QtPdf",
    # The Qt Quick interface (the window and --verify-qml).
    # Imported lazily.
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "memanga.gui.quick.launch",
]

# The window chrome backend is imported by name (chrome_select.BACKENDS),
# so the analysis does not find it. Only this platform's: the others
# import bindings of their own platform.
if sys.platform == "win32":
    hidden_imports += ["memanga.gui.quick.platform.chrome_windows"]
elif sys.platform == "darwin":
    hidden_imports += ["memanga.gui.quick.platform.chrome_macos"]
else:
    hidden_imports += ["memanga.gui.quick.platform.chrome_linux"]

datas = [
    (certifi_dir, "certifi"),
    (stealth_path, "playwright_stealth"),
    # Bundle the app icon assets so the runtime QIcon loader can find
    # them inside the frozen binary (sys._MEIPASS staging dir).
    (
        os.path.join(project_root, "memanga", "gui", "assets", "icon"),
        os.path.join("memanga", "gui", "assets", "icon"),
    ),
    # The Qt Quick interface: its QML files, and its fonts with their
    # licence texts (the whole folder, so the OFL texts travel with them).
    (
        os.path.join(project_root, "memanga", "gui", "qml"),
        os.path.join("memanga", "gui", "qml"),
    ),
    (
        os.path.join(project_root, "memanga", "gui", "assets", "fonts"),
        os.path.join("memanga", "gui", "assets", "fonts"),
    ),
]
# Playwright's driver tree (node binary + cli.js) — needed at runtime
# for `playwright install firefox chromium` on first launch.
datas += collect_data_files("playwright", include_py_files=False)

# Which build this is: build_info.json at the bundle root, as in the
# release spec (written into PyInstaller's work folder).
import importlib.util as _ilu

_version_resource_spec = _ilu.spec_from_file_location(
    "memanga_version_resource", os.path.join(project_root, "packaging", "version_resource.py"))
_version_resource = _ilu.module_from_spec(_version_resource_spec)
_version_resource_spec.loader.exec_module(_version_resource)
datas.append((str(_version_resource.write_build_info(workpath)), "."))


a = Analysis(
    [os.path.join(project_root, "memanga", "gui", "__main__.py")],
    pathex=[project_root],
    binaries=[],
    datas=datas,
    hiddenimports=hidden_imports,
    # This hook replaces PyInstaller's own for PySide6.QtQml and collects
    # only the QML modules listed in packaging/qml_filter.py.
    hookspath=[os.path.join(project_root, "packaging", "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Same exclude list as the release spec — see
        # packaging/memanga-release.spec for the full rationale.
        # We strip every Qt6 module we don't import so the binary
        # doesn't ship 80-100 MB of unused Qt6WebEngine /
        # Qt6Multimedia / Qt6Quick3D DLLs.
        "matplotlib", "numpy", "scipy", "pandas",
        "tkinter.test", "unittest", "test", "customtkinter",
        "ebooklib", "fitz", "pymupdf",
        "PySide6.Qt3DAnimation", "PySide6.Qt3DCore",
        "PySide6.Qt3DExtras", "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic", "PySide6.Qt3DRender",
        "PySide6.QtBluetooth", "PySide6.QtCharts",
        "PySide6.QtConcurrent", "PySide6.QtDataVisualization",
        "PySide6.QtDesigner", "PySide6.QtGraphs",
        "PySide6.QtHelp", "PySide6.QtHttpServer",
        "PySide6.QtLocation", "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtNetworkAuth", "PySide6.QtNfc",
        "PySide6.QtOpenGLWidgets",
        "PySide6.QtPdfWidgets",
        "PySide6.QtPositioning", "PySide6.QtPrintSupport",
        "PySide6.QtQuick3D", "PySide6.QtQuickControls2",
        "PySide6.QtQuickWidgets", "PySide6.QtRemoteObjects",
        "PySide6.QtScxml", "PySide6.QtSensors",
        "PySide6.QtSerialBus", "PySide6.QtSerialPort",
        "PySide6.QtSpatialAudio", "PySide6.QtSql",
        "PySide6.QtStateMachine", "PySide6.QtTest",
        "PySide6.QtTextToSpeech", "PySide6.QtUiTools",
        "PySide6.QtWebChannel", "PySide6.QtWebEngine",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineQuick",
        "PySide6.QtWebEngineWidgets", "PySide6.QtWebSockets",
        "PySide6.QtWebView", "PySide6.QtXml",
    ],
    cipher=block_cipher,
    noarchive=False,
)

# The Qt Quick interface: keep only the QML modules
# packaging/qml_filter.py allows, drop Qt's QML debugging plugins, and stop
# the build when a forbidden Qt library is still collected or a QML module
# the interface needs is missing. No warning-only path.
_qml_filter_spec = _ilu.spec_from_file_location(
    "memanga_qml_filter", os.path.join(project_root, "packaging", "qml_filter.py"))
_qml_filter = _ilu.module_from_spec(_qml_filter_spec)
_qml_filter_spec.loader.exec_module(_qml_filter)
a.binaries = _qml_filter.filter_toc(a.binaries)
a.datas = _qml_filter.filter_toc(a.datas)
_collected = [e[0] for toc in (a.binaries, a.datas) for e in toc]
_forbidden = _qml_filter.forbidden_libraries(_collected)
if _forbidden:
    raise SystemExit("Qt libraries that must not ship: " + ", ".join(_forbidden)
                     + "; drop the module that needs them in packaging/qml_filter.py")
_missing = _qml_filter.required_missing(_collected)
if _missing:
    raise SystemExit("Qt QML modules the interface needs are not collected: "
                     + ", ".join(_missing))

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# --- One-file build ---------------------------------------------------
# Single EXE with binaries + datas embedded. No COLLECT step, no dist
# folder of loose files. Output: dist/MeManga-Dev[.exe], which
# build.py then moves to repo root.
import sys as _sys
if _sys.platform == "darwin":
    _icon = os.path.join(project_root, "packaging", "icon.icns")
else:
    _icon = os.path.join(project_root, "packaging", "icon.ico")

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="MeManga-Dev",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,   # keep terminal so dev builds surface tracebacks
    icon=_icon,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
