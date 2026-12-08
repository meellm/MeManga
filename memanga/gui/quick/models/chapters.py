"""The series page's chapter rows. Rows are built by
``viewmodels.chapter_rows``; this model only holds them."""

from __future__ import annotations

from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

ROLES = ("key", "title", "kind", "mark", "strong", "subLine", "subTone", "subTip", "date",
         "canOpen", "action", "busyText", "send", "a11yName")


# QmlElement must be the outer decorator: it registers what the inner one
# set up.
@QmlElement
@QmlUncreatable("ChapterListModel is provided by App.detail.chapters")
class ChapterListModel(RoleListModel):
    """One row per shown chapter, keyed by the chapter number as stored."""

    ROLES = ROLES
    KEY = 0
