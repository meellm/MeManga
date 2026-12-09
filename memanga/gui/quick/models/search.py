"""The Search page's result rows: one per result, in the popularity order
of their sources (the widget Search page's ``_on_result``), inserted one
at a time while the sources answer.
"""

from __future__ import annotations

from PySide6.QtQml import QmlElement, QmlUncreatable

from ....search import source_rank
from ..core.covers import hue_for, letter_for
from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

UNKNOWN_TITLE = "Unknown"


def row_key(source: str, url: str) -> str:
    """A result's key: its source and URL."""
    return f"{source}\n{url}"


def meta_text(count: int | None) -> str:
    """The row's chapter count: "" until a count above 0 is known."""
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        return ""
    return "1 chapter" if count == 1 else f"{count} chapters"


def _letter(title: str) -> int:
    letter = letter_for(title)
    return ord(letter) if letter else 0


def build_row(result: dict, *, in_library: bool, count: int | None = None) -> tuple:
    """One row of :class:`SearchModel` (``ROLES`` order)."""
    title = str(result.get("title") or "") or UNKNOWN_TITLE
    source = str(result.get("source") or "")
    url = str(result.get("url") or "")
    meta = meta_text(count)
    name = f"{title}, {source}"
    if meta:
        name += f", {meta}"
    if in_library:
        name += ", in your library"
    add_name = f"Add {title} from {source or 'unknown source'} to the library"
    return (row_key(source, url), title, source, meta, str(result.get("cover_url") or ""),
            hue_for(title), _letter(title), bool(in_library), url, name, add_name)


def insert_index(sources: list[str], source: str) -> int:
    """Where a result of ``source`` goes among rows of ``sources``: before
    the first row whose source ranks later, else at the end."""
    rank = source_rank(source)
    for index, existing in enumerate(sources):
        if source_rank(existing) > rank:
            return index
    return len(sources)


# QmlElement must be the outer decorator: it registers what the inner one
# set up.
@QmlElement
@QmlUncreatable("SearchModel is provided by App.search")
class SearchModel(RoleListModel):
    """The results of the search shown, keyed by source and URL."""

    ROLES = ("key", "title", "source", "meta", "coverUrl", "hue", "letter",
             "inLibrary", "url", "a11yName", "addName")
    KEY = 0

    def add(self, row: tuple) -> bool:
        """Insert ``row`` at its source's place; False when its key is
        shown already (a source answering twice)."""
        if self.row_of(row[0]) >= 0:
            return False
        sources = [existing[2] for existing in self._rows]
        self.insert_row(insert_index(sources, row[2]), row)
        return True

    def clear(self) -> None:
        self.set_rows([])
