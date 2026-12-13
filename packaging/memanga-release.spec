# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec — MeManga RELEASE build (GUI-only).

Used by `python build_app.py`, which moves the result under the
`release/` subdir for shipping to end users (e.g. via the GitHub
release page). The dedicated subdir dodges the case-insensitive
filesystem collision between a `MeManga` output and the lowercase
`memanga/` source package on macOS / Windows.

Layout (issue #381):
  - One folder on every platform, so nothing is unpacked when the app
    starts. The LGPL components (Qt, PySide6, Shiboken6, img2pdf) stay
    separate files a user can replace; their Python parts are collected
    as .py source.
  - Windows / Linux: `MeManga/` with the MeManga[.exe] launcher and its
    `_internal/` files.
  - macOS: the same folder as `MeManga.app`, with the native code in
    Contents/Frameworks and the data in Contents/Resources.
    packaging/macos_app.py writes its Info.plist, and the release
    workflow signs and notarizes it.
  - No UPX anywhere: it would rewrite the bundled LGPL libraries, and
    packed Mach-O binaries invalidate their code signature.

Differences from the dev spec:
  - console=False → no terminal window pops behind the app
  - Same bundled deps as dev (cert chain, playwright driver,
    scrapers).

The Qt Quick interface is bundled too: its QML files, its fonts with
their licence texts, and the Qt QML modules listed in
packaging/qml_filter.py.

Playwright Firefox itself is NOT bundled — it'd add ~200 MB. The
GUI's `_ensure_playwright_browser_installed()` hook downloads it on
first launch (~80 MB, one-time, behind a progress toast).
"""

import os
import sys
from pathlib import Path

import certifi
import playwright_stealth
from PyInstaller.utils.hooks import collect_data_files

_IS_WINDOWS = sys.platform == "win32"
_IS_MACOS = sys.platform == "darwin"


block_cipher = None

# SPECPATH is the dir containing the spec (`packaging/`), so one
# `..` lands at the repo root. Earlier version walked an extra
# level up via os.path.dirname(SPECPATH) and missed the source tree.
project_root = os.path.abspath(os.path.join(SPECPATH, ".."))
certifi_dir = os.path.dirname(certifi.where())
stealth_path = os.path.dirname(playwright_stealth.__file__)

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

hidden_imports += [
    "PIL",
    "img2pdf",
    "pikepdf",
    "cloudscraper",
    "keyring",
    "keyring.backends",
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

# Windows Credential Manager backend + its ctypes shim. PyInstaller
# would skip these because the imports are inside keyring's
# platform-detect branch (resolved at runtime, not import time).
# Without them, the frozen exe on Windows falls back to keyring's
# `Null` backend and `keyring.get_password` always returns None —
# no email password persists across launches. Declaring them outside
# the win32 guard produced loud "Hidden import not found" errors in
# the macOS / Linux build logs even though the bundle still worked.
if _IS_WINDOWS:
    hidden_imports += [
        "keyring.backends.Windows",
        "pywin32_ctypes",
        "pywin32_ctypes.pywintypes",
        "pywin32_ctypes.win32cred",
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
datas += collect_data_files("playwright", include_py_files=False)

# Which build this is: build_info.json (commit and build date) at the
# bundle root, shown by About as the "Build" row. Written into PyInstaller's
# work folder, never into the source tree; packaging/version_resource.py
# also renders the Windows version resource below.
import importlib.util as _ilu

_version_resource_spec = _ilu.spec_from_file_location(
    "memanga_version_resource", os.path.join(project_root, "packaging", "version_resource.py"))
_version_resource = _ilu.module_from_spec(_version_resource_spec)
_version_resource_spec.loader.exec_module(_version_resource)
_build_info = _version_resource.build_info()
datas.append((str(_version_resource.write_build_info(workpath, _build_info)), "."))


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
    # LGPL Python code is collected as plain .py files instead of bytecode
    # inside the executable's archive, so a user can replace it (issue #381).
    module_collection_mode={"img2pdf": "py", "PySide6": "py", "shiboken6": "py"},
    excludes=[
        # General data-science junk that gets transitively pulled in
        # by some sub-deps (e.g. lxml-via-pandas-by-mistake).
        "matplotlib", "numpy", "scipy", "pandas",
        # Stdlib test suites + the legacy CustomTkinter GUI framework
        # we no longer use.
        "tkinter.test", "unittest", "test", "customtkinter",
        # Tcl/Tk. The GUI is Qt; only img2pdf's own `--gui` command imports
        # tkinter, and PyInstaller would bundle all of Tcl/Tk for it.
        "tkinter", "_tkinter",
        # AGPL EPUB library; EPUB output is written with zipfile now,
        # so keep a stale build venv from bundling it.
        "ebooklib",
        # AGPL PDF renderer (PyMuPDF); the reader reads PDFs with pikepdf
        # and Qt PDF, so keep a build venv that has it from bundling it
        # (issue #382).
        "fitz", "pymupdf",
        # Interactive-console line editing. On Linux it links GNU Readline,
        # which is GPL-3.0-or-later, not LGPL (issue #381); a windowed app
        # never uses it.
        "readline",

        # ── PySide6 modules we don't import ────────────────────────
        # PyInstaller defaults to bundling every Qt6.dll PySide6 ships,
        # which on Windows adds 80-100 MB of unused code (Qt6WebEngine,
        # Qt6Multimedia, Qt6Quick3D, …). The interface uses QtCore /
        # QtGui / QtWidgets / QtSvg / QtPdf / QtQml / QtQuick (the Qml
        # and Quick modules load QtNetwork and QtOpenGL) — see the
        # `from PySide6.X import …` lines under memanga/.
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

# Third-party notices (issue #380). Every file Analysis collected is
# mapped back to the distribution, Python runtime or system package it came
# from, so the notices list what this binary actually contains; the
# PyInstaller bootloader is added explicitly because it is not a collected
# file. The file is written next to the binary; build_app.py moves it into
# release/ and the release workflow keeps it as a build record. It is not
# part of the app or the downloads. Generation fails if any bundled
# component, native libraries included, has no license text.
_notices_spec = _ilu.spec_from_file_location(
    "memanga_third_party_notices",
    os.path.join(project_root, "packaging", "third_party_notices.py"),
)
_notices = _ilu.module_from_spec(_notices_spec)
sys.modules[_notices_spec.name] = _notices
_notices_spec.loader.exec_module(_notices)

# Issue #381: PyInstaller's QtGui hook collects every input-context plugin,
# which drags in Qt Virtual Keyboard (GPL-3.0 or commercial only, not LGPL);
# MeManga never uses it. Drop it here, and anything else GPL_ONLY lists;
# write_bundle_notices() fails the build if one is still collected.
a.binaries = [e for e in a.binaries if not _notices.gpl_only(e[0])]
a.datas = [e for e in a.datas if not _notices.gpl_only(e[0])]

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

# Windows 10 and later always load the Universal CRT from the system, even
# when an app carries its own copy, and the api-ms-win names are API sets
# that the OS loader resolves. The bundled Qt needs Windows 10 1809 or later,
# so the copies PyInstaller finds on the build machine's PATH are never used.
# Only these exact top-level names are dropped: the Visual C++ runtime stays,
# and any other DLL without a license text still stops the build.
_UCRT_DLLS = {"ucrtbase.dll"} | {f"api-ms-win-{_name}.dll" for _name in (
    "core-console-l1-1-0", "core-datetime-l1-1-0", "core-debug-l1-1-0",
    "core-errorhandling-l1-1-0", "core-fibers-l1-1-0", "core-fibers-l1-1-1",
    "core-file-l1-1-0", "core-file-l1-2-0", "core-file-l2-1-0",
    "core-handle-l1-1-0", "core-heap-l1-1-0", "core-interlocked-l1-1-0",
    "core-kernel32-legacy-l1-1-1", "core-libraryloader-l1-1-0",
    "core-localization-l1-2-0", "core-memory-l1-1-0",
    "core-namedpipe-l1-1-0", "core-processenvironment-l1-1-0",
    "core-processthreads-l1-1-0", "core-processthreads-l1-1-1",
    "core-profile-l1-1-0", "core-rtlsupport-l1-1-0", "core-string-l1-1-0",
    "core-synch-l1-1-0", "core-synch-l1-2-0", "core-sysinfo-l1-1-0",
    "core-sysinfo-l1-2-0", "core-timezone-l1-1-0", "core-util-l1-1-0",
    "crt-conio-l1-1-0", "crt-convert-l1-1-0", "crt-environment-l1-1-0",
    "crt-filesystem-l1-1-0", "crt-heap-l1-1-0", "crt-locale-l1-1-0",
    "crt-math-l1-1-0", "crt-process-l1-1-0", "crt-runtime-l1-1-0",
    "crt-stdio-l1-1-0", "crt-string-l1-1-0", "crt-time-l1-1-0",
    "crt-utility-l1-1-0",
)}
if _IS_WINDOWS:
    a.binaries = [e for e in a.binaries if e[0].lower() not in _UCRT_DLLS]

from PySide6.QtCore import qVersion as _qt_version

_notices_label = {
    "win32": "Windows desktop app",
    "darwin": "macOS desktop app",
}.get(sys.platform, "Linux desktop app")
_notices_path = os.path.join(DISTPATH, _notices.FILENAME)
# A macOS framework Python brings its own Resources/Info.plist, which stays
# in the bundle for code signing. The Python section already covers it, so
# only this exact file is left out of what the notices classify.
_python_plist = (
    os.path.realpath(os.path.join(sys.base_prefix, "Resources", "Info.plist"))
    if sys.platform == "darwin" else None
)
try:
    _notices.write_bundle_notices(
        [src for toc in (a.scripts, a.pure, a.binaries, a.datas, a.zipfiles)
         for _, src, _ in toc
         if not (_python_plist and src and os.path.realpath(src) == _python_plist)],
        _notices_path,
        label=_notices_label,
        project_root=Path(project_root),
        generated_dirs=(workpath,),
        layout="app" if _IS_MACOS else "onedir",
        qt=_qt_version(),
    )
except _notices.NoticesError as exc:
    raise SystemExit(f"third-party notices: {exc}")

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Pick the right platform-specific icon file. PyInstaller wants .ico
# on Windows and .icns on macOS; on Linux the icon arg is ignored so
# we leave it set to .ico for the source-control simplicity and the
# runtime QIcon loader handles the actual window-decoration icon
# from the PNG set bundled in `datas` above.
import sys as _sys
if _sys.platform == "darwin":
    _icon = os.path.join(project_root, "packaging", "icon.icns")
else:
    _icon = os.path.join(project_root, "packaging", "icon.ico")

# Target CPU architecture for the macOS build. PyInstaller only honours
# `target_arch` on macOS ("x86_64", "arm64", or "universal2"); it is
# ignored on Windows / Linux. Left unset it follows the build host,
# which silently ships an Apple-Silicon-only binary whenever the runner
# happens to be arm64 - leaving Intel Mac users with nothing to run
# (issue #146). The release workflow pins it per-runner via the
# MEMANGA_TARGET_ARCH env var so Intel and Apple Silicon each get an
# explicit, verifiable slice. We deliberately do NOT default to
# universal2: one non-universal wheel in the PySide6 + Playwright stack
# would turn that into a fragile, silently-broken bundle.
_target_arch = None
if _sys.platform == "darwin":
    _target_arch = os.environ.get("MEMANGA_TARGET_ARCH") or None

# Developer ID signing for the macOS release (issue #163). Downloaded apps
# must be Developer ID signed with the hardened runtime and notarized or
# Gatekeeper reports them as "damaged". With an identity set PyInstaller
# signs every collected binary, the launcher and the bundle with
# `--options=runtime --timestamp`; the workflow signs the bundle once more
# after its Info.plist is written. The release workflow exports
# MEMANGA_CODESIGN_IDENTITY from its signing secrets when notarization is
# enabled. Left unset (local builds, Windows, Linux) both values stay None
# and PyInstaller falls back to its default ad-hoc signature on macOS.
_codesign_identity = None
_entitlements_file = None
if _sys.platform == "darwin":
    _codesign_identity = os.environ.get("MEMANGA_CODESIGN_IDENTITY") or None
    if _codesign_identity:
        _entitlements_file = (
            os.environ.get("MEMANGA_ENTITLEMENTS_FILE")
            or os.path.join("packaging", "macos-entitlements.plist")
        )
        if not os.path.isabs(_entitlements_file):
            _entitlements_file = os.path.join(project_root, _entitlements_file)

# The Windows version resource of MeManga.exe (Properties > Details), from
# the one version source: file and product version numbers, and the
# product version text with the commit. Other platforms have none.
_version_file = None
if _IS_WINDOWS:
    _version_file = str(_version_resource.write_resource(
        workpath, _version_resource.source_version(Path(project_root)),
        _build_info.get("commit"), _version_resource.copyright_line(Path(project_root))))

# The EXE holds only the bootloader and the Python archive, and COLLECT
# lays the libraries out next to it as separate files.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MeManga",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # No UPX (issue #381): it rewrites the bundled LGPL libraries, and
    # UPX-packed Mach-O binaries invalidate their code signature.
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    # No terminal — release exes shouldn't flash a black box at the
    # user when they double-click. Tracebacks still go to a log file
    # under %APPDATA%/memanga/error.log if anything crashes.
    console=False,
    icon=_icon,
    version=_version_file,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=_target_arch,
    codesign_identity=_codesign_identity,
    entitlements_file=_entitlements_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MeManga",
)

if _IS_MACOS:
    # The bundle takes its identifier and version from the one place that
    # owns them; packaging/macos_app.py then writes the full Info.plist.
    _macos_app_spec = _ilu.spec_from_file_location(
        "memanga_macos_app", os.path.join(project_root, "packaging", "macos_app.py"))
    _macos_app = _ilu.module_from_spec(_macos_app_spec)
    _macos_app_spec.loader.exec_module(_macos_app)
    app = BUNDLE(
        coll,
        name=f"{_macos_app.APP_NAME}.app",
        icon=_icon,
        bundle_identifier=_macos_app.BUNDLE_IDENTIFIER,
        version=_macos_app.source_version(),
    )
