"""The "Find it for me" half of the "Add manga" dialog
(``App.addManga.name``): the typed name, the series found for it (asked
of the ``add_by_name`` seam after a pause in typing), the one picked and
the sources picked for it.

A child of :class:`add_manga.AddMangaViewModel`, which reads the pick
when adding and follows ``changed`` for its own checks. Answers for an
older question are dropped, so a slow answer never replaces a newer one.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core.covers import hue_for, letter_for
from ..core.guard import guarded
from ..models.matches import MatchesModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

# Each lookup is a sweep over many sites: it waits for a longer pause and
# a name of three characters.
DEBOUNCE_MS = 600
MIN_QUERY = 3
IN_LIBRARY = "Already in your library"
# The states QML shows.
IDLE, SEARCHING, MATCHES, NONE, PICKING, PICKED = (
    "idle", "searching", "matches", "none", "picking", "picked")


def meta_text(chapters: int, sources: int) -> str:
    """A match's line; without a known chapter count only where it was found."""
    sources_text = "1 source" if sources == 1 else f"{sources} sources"
    if chapters <= 0:
        return f"Found on {sources_text}"
    chapters_text = "1 chapter" if chapters == 1 else f"{chapters} chapters"
    return f"{chapters_text} · found on {sources_text}"


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "AddByNameViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("AddByNameViewModel is provided by App.addManga")
class AddByNameViewModel(QObject):
    """The name, its matches and the pick. ``library`` returns the titles
    in the library (any case is compared)."""

    changed = Signal()

    def __init__(self, seam: Any, library: Callable[[], list[str]],
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._seam = seam
        self._library = library
        self._model = MatchesModel(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._ask)
        self._lookup: int | None = None
        self._asking = False
        self._pick_token: int | None = None
        self._picking = False
        self._values: dict = {}
        self.reset()

    # ── what QML reads ──────────────────────────────────────────────

    query = Property(str, _value("query"), notify=changed)
    state = Property(str, _value("state"), notify=changed)
    # The pick card: title, metaText, coverUrl, hue, letter, primary,
    # primaryReason, backup, backupReason, hasBackup.
    pick = Property("QVariantMap", _value("pick"), notify=changed)
    # Why nothing was found, when it is not that nothing matched ("" else).
    noneText = Property(str, _value("noneText"), notify=changed)

    def _get_matches(self) -> MatchesModel:
        return self._model

    matches = Property(MatchesModel, _get_matches, constant=True)

    @Slot(str)
    @guarded
    def setQuery(self, text: str) -> None:
        """The typed name: a lookup after a pause, none under three characters."""
        self._query = str(text or "")
        self._drop_pick()
        self._picked = self._sources = None
        if len(self._query.strip()) < MIN_QUERY:
            self._timer.stop()
            self._drop_lookup()
            self._matches = []
            self._model.set_rows([])
            self._state = IDLE
        else:
            # A lookup on its way keeps "searching" (no flicker while typing).
            self._state = SEARCHING if self._asking else self._rest_state()
            self._timer.start()
        self._announce()

    @Slot(int)
    @guarded
    def pickMatch(self, row: int) -> None:
        """Pick a match (never one already in the library) and ask for its
        sources."""
        row = int(row)
        if not 0 <= row < len(self._matches) or self._seam is None:
            return
        if self._model.get(row).get("inLibrary"):
            return
        self._drop_pick()
        self._picked = self._matches[row]
        self._sources = None
        self._state = PICKING
        self._picking = True
        self._announce()
        token = self._seam.pick_sources(dict(self._picked), self._on_pick)
        self._pick_token = token if self._picking else None

    @Slot()
    @guarded
    def clearPick(self) -> None:
        """Back to the matches."""
        self._drop_pick()
        self._picked = self._sources = None
        self._state = self._rest_state()
        self._announce()

    # ── for the dialog's view-model ─────────────────────────────────

    def reset(self) -> None:
        """A clean name: nothing typed, found or picked."""
        self._timer.stop()
        self._drop_lookup()
        self._drop_pick()
        self._query = ""
        self._state = IDLE
        self._matches: list[dict] = []
        self._picked: dict | None = None
        self._sources: dict | None = None
        self._model.set_rows([])
        self._announce()

    def picked(self) -> dict | None:
        """``{"title", "url", "host", "backup"}`` of a finished pick, else None."""
        if self._state != PICKED or self._picked is None or self._sources is None:
            return None
        backup = self._sources.get("backup") or {}
        return {"title": str(self._picked.get("title") or ""),
                "url": str(self._sources["primary"]["url"]),
                "host": str(self._sources["primary"].get("source") or ""),
                "backup": str(backup.get("url") or "")}

    def refresh_rows(self) -> None:
        """Mark the matches already in the library (after a library change)."""
        titles = {str(t).casefold() for t in self._library()}
        rows = []
        for match in self._matches:
            title = str(match.get("title") or "")
            in_library = title.casefold() in titles
            letter = letter_for(title)
            meta = IN_LIBRARY if in_library else meta_text(
                int(match.get("chapters") or 0), int(match.get("sources") or 0))
            rows.append((str(match.get("id") or title), title, meta, in_library,
                         str(match.get("cover_url") or ""), hue_for(title),
                         ord(letter) if letter else 0))
        self._model.set_rows(rows)

    def close(self) -> None:
        self._timer.stop()
        self._drop_lookup()
        self._drop_pick()

    # ── internals ───────────────────────────────────────────────────

    def _drop_lookup(self) -> None:
        if self._lookup is not None and self._seam is not None:
            self._seam.cancel(self._lookup)
        self._lookup = None
        self._asking = False

    def _drop_pick(self) -> None:
        if self._pick_token is not None and self._seam is not None:
            self._seam.cancel(self._pick_token)
        self._pick_token = None
        self._picking = False

    def _rest_state(self) -> str:
        return MATCHES if self._matches else IDLE

    def _ask(self) -> None:
        if self._seam is None:
            return
        self._drop_lookup()
        self._state = SEARCHING
        self._asking = True
        self._announce()
        token = self._seam.lookup(self._query.strip(), self._on_matches)
        self._lookup = token if self._asking else None  # else answered already

    def _on_matches(self, token: int, matches: Any) -> None:
        if not self._asking or (self._lookup is not None and token != self._lookup):
            return
        self._asking = False
        self._lookup = None
        self._matches = [m for m in (matches or []) if isinstance(m, dict)]
        self.refresh_rows()
        self._state = MATCHES if self._matches else NONE
        self._announce()

    def _on_pick(self, token: int, pick: Any) -> None:
        if not self._picking or (self._pick_token is not None and token != self._pick_token):
            return
        self._picking = False
        self._pick_token = None
        primary = pick.get("primary") if isinstance(pick, dict) else None
        if not isinstance(primary, dict) or not primary.get("url"):
            self._picked = None
            self._state = NONE
        else:
            self._sources = pick
            # The card's count is the one the primary listed.
            chapters = primary.get("chapters")
            if isinstance(chapters, int) and chapters > 0 and self._picked is not None:
                self._picked = {**self._picked, "chapters": chapters}
            self._state = PICKED
        self._announce()

    def _card(self) -> dict:
        match = self._picked or {}
        title = str(match.get("title") or "")
        letter = letter_for(title) if title else ""
        sources = self._sources or {}
        primary = sources.get("primary") or {}
        backup = sources.get("backup") or {}
        return {"title": title,
                "metaText": meta_text(int(match.get("chapters") or 0),
                                      int(match.get("sources") or 0)) if title else "",
                "coverUrl": str(match.get("cover_url") or ""),
                "hue": hue_for(title) if title else 0,
                "letter": ord(letter) if letter else 0,
                "primary": str(primary.get("source") or ""),
                "primaryReason": str(primary.get("reason") or ""),
                "backup": str(backup.get("source") or ""),
                "backupReason": str(backup.get("reason") or ""),
                "hasBackup": bool(backup.get("url"))}

    def _announce(self) -> None:
        problem = str(getattr(self._seam, "problem", "") or "") if self._state == NONE else ""
        values = {"query": self._query, "state": self._state, "pick": self._card(),
                  "noneText": problem}
        if values != self._values:
            self._values = values
            self.changed.emit()
