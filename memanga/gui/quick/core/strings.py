"""The fixed vocabulary of the interface (series statuses, reader layouts)
and the texts and colour tones built from it, shared by the view-models.

Labels and order are the ones the widget interface uses; the tones are the
design's colour names (``Scheme.tone`` in QML).
"""

from __future__ import annotations

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

CONTEXT = "MeManga"

STATUS_ORDER = ("reading", "plan", "on-hold", "completed", "dropped")
# "paused" is the older spelling of "on-hold".
STATUS_ALIASES = {"paused": "on-hold"}
LAYOUTS = ("continuous", "single", "double")

# Source texts, marked for the translation extractor.
_STATUS_LABELS = {
    "reading": QT_TRANSLATE_NOOP("MeManga", "Reading"),
    "plan": QT_TRANSLATE_NOOP("MeManga", "Plan to read"),
    "on-hold": QT_TRANSLATE_NOOP("MeManga", "On hold"),
    "completed": QT_TRANSLATE_NOOP("MeManga", "Completed"),
    "dropped": QT_TRANSLATE_NOOP("MeManga", "Dropped"),
}

_STATUS_TONES = {
    "reading": "accent",
    "plan": "lilac",
    "on-hold": "amber",
    "completed": "teal",
    "dropped": "red",
}
_UNKNOWN_TONE = "ink3"


def status_key(value) -> str:
    """The status key for ``value``: lowercased, "reading" when empty,
    aliases resolved. Unknown keys are returned lowercased."""
    key = str(value or "reading").lower()
    return STATUS_ALIASES.get(key, key)


def status_label(value) -> str:
    """The text shown for a status; unknown keys are tidied."""
    key = status_key(value)
    source = _STATUS_LABELS.get(key)
    if source is None:
        return key.replace("-", " ").capitalize()
    return QCoreApplication.translate(CONTEXT, source)


def status_tone(value) -> str:
    """The colour tone of a status ("ink3" for unknown keys)."""
    return _STATUS_TONES.get(status_key(value), _UNKNOWN_TONE)
