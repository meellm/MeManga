"""The native folder and file pickers behind one small interface.

Every call returns the chosen path, or "" when the user cancelled. Only
one picker is open at a time: a call made while another is open returns
"" at once (on Windows a picker runs a modal loop that stops the timers,
so nothing should wait on a second one). The dialog belongs to the QML
window through its window handle and is deleted after the call.

``FakePickers`` hands out answers for tests; no test opens a native
dialog.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable, Protocol

from PySide6.QtCore import QDir, Qt
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QDialog, QFileDialog

logger = logging.getLogger("memanga.gui.quick")


class Pickers(Protocol):
    def choose_folder(self, title: str, start: str = "") -> str: ...

    def open_file(self, title: str, start: str = "", filters: str = "") -> str: ...

    def save_file(self, title: str, start: str = "", filters: str = "") -> str: ...


def start_folder(start: str) -> str:
    """The folder a picker opens in: ``start`` when it is a folder, else
    its nearest existing parent; the home folder when ``start`` is empty
    or nothing of it exists."""
    home = str(Path.home())
    text = (start or "").strip()
    if not text:
        return home
    path = Path(os.path.expanduser(text)).absolute()
    for candidate in (path, *path.parents):
        if candidate.is_dir():
            return str(candidate)
    return home


def _save_start(start: str) -> str:
    # A file name to suggest is kept when its folder exists.
    text = (start or "").strip()
    if text:
        path = Path(os.path.expanduser(text)).absolute()
        if not path.is_dir() and path.parent.is_dir():
            return str(path)
    return start_folder(start)


class NativePickers:
    """``QFileDialog`` pickers attached to the window ``window_of()``
    returns. ``dialog_class`` replaces ``QFileDialog`` in tests."""

    def __init__(self, window_of: Callable[[], QWindow | None] | None = None, *,
                 dialog_class: Callable | None = None) -> None:
        self._window_of = window_of
        self._dialog_class = dialog_class if dialog_class is not None else QFileDialog
        self._open = False

    def choose_folder(self, title: str, start: str = "") -> str:
        return self._run("folder", title, start_folder(start))

    def open_file(self, title: str, start: str = "", filters: str = "") -> str:
        return self._run("open", title, start_folder(start), filters)

    def save_file(self, title: str, start: str = "", filters: str = "") -> str:
        return self._run("save", title, _save_start(start), filters)

    def _run(self, mode: str, title: str, start: str, filters: str = "") -> str:
        if self._open:
            return ""
        self._open = True
        dialog = None
        try:
            dialog = self._dialog_class(None, title, start)
            if mode == "folder":
                dialog.setFileMode(QFileDialog.FileMode.Directory)
                dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
            elif mode == "open":
                dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
            else:
                dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
                dialog.setFileMode(QFileDialog.FileMode.AnyFile)
            if filters and mode != "folder":
                dialog.setNameFilter(filters)
            self._attach(dialog)
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            if dialog.exec() != int(QDialog.DialogCode.Accepted):
                return ""
            files = dialog.selectedFiles()
            return QDir.toNativeSeparators(files[0]) if files else ""
        finally:
            if dialog is not None:
                dialog.deleteLater()
            self._open = False

    def _attach(self, dialog) -> None:
        """Make the dialog a transient of the QML window (a hint to the
        window manager that it is that window's dialog)."""
        try:
            window = self._window_of() if self._window_of is not None else None
        except Exception:
            logger.exception("The window for a picker could not be found")
            window = None
        if window is None:
            return
        dialog.winId()  # a native window, so that it has a handle
        handle = dialog.windowHandle()
        if handle is not None:
            handle.setTransientParent(window)


class FakePickers:
    """Answers handed out in order ("" when none is left); ``calls``
    records (kind, title, start, filters) of every call."""

    def __init__(self, answers=()) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, str, str]] = []

    def _answer(self, kind: str, title: str, start: str, filters: str) -> str:
        self.calls.append((kind, title, start, filters))
        return self.answers.pop(0) if self.answers else ""

    def choose_folder(self, title: str, start: str = "") -> str:
        return self._answer("folder", title, start, "")

    def open_file(self, title: str, start: str = "", filters: str = "") -> str:
        return self._answer("open", title, start, filters)

    def save_file(self, title: str, start: str = "", filters: str = "") -> str:
        return self._answer("save", title, start, filters)
