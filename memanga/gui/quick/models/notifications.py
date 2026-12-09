"""The Notifications page's rows: newest first, each saying whether it
starts a day of the shown list.

The rows are replaced as a whole list (``RoleListModel.set_rows``): an
equal list changes nothing, the same rows with new values change in
place, anything else resets the model.
"""

from __future__ import annotations

from PySide6.QtQml import QmlElement, QmlUncreatable

from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

ROLES = ("rowKey", "kind", "titleText", "message", "glyph", "markText", "tone", "timeText",
         "dayText", "startsDay", "unread", "hasDetails", "a11yName")


@QmlElement
@QmlUncreatable("NotificationsModel is provided by App.notifications")
class NotificationsModel(RoleListModel):
    """Notification rows keyed by ``rowKey``."""

    ROLES = ROLES
    KEY = 0
