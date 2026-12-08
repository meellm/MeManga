"""The QML-facing root of the Python side: the ``App`` singleton of the
``MeManga.Backend`` module.

QML reaches every service through ``App``. Importing this module registers
``App`` and the types its properties expose.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject
from PySide6.QtQml import QmlElement, QmlSingleton

from . import runtime
from .core.appearance import Appearance
from .core.dialogs import Dialogs
from .core.nav import Nav
from .core.toasts import Toasts
from .platform.chrome import WindowChrome
from .viewmodels.shell import ShellViewModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1


@QmlElement
@QmlSingleton
class App(QObject):
    """One per QML engine, bound to the services installed when the engine
    first uses it. The service objects stay owned by ``runtime.Services``."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._services = runtime.services()

    def _get_appearance(self) -> Appearance:
        return self._services.appearance

    def _get_chrome(self) -> WindowChrome:
        return self._services.chrome

    def _get_toasts(self) -> Toasts:
        return self._services.toasts

    def _get_dialogs(self) -> Dialogs:
        return self._services.dialogs

    def _get_nav(self) -> Nav:
        return self._services.nav

    def _get_shell(self) -> ShellViewModel:
        return self._services.shell

    def _get_version(self) -> str:
        return self._services.version

    def _get_window_title(self) -> str:
        return f"MeManga v{self._services.version}"

    appearance = Property(Appearance, _get_appearance, constant=True)
    chrome = Property(WindowChrome, _get_chrome, constant=True)
    toasts = Property(Toasts, _get_toasts, constant=True)
    dialogs = Property(Dialogs, _get_dialogs, constant=True)
    nav = Property(Nav, _get_nav, constant=True)
    shell = Property(ShellViewModel, _get_shell, constant=True)
    version = Property(str, _get_version, constant=True)
    windowTitle = Property(str, _get_window_title, constant=True)
