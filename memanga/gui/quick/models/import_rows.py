"""The rows of an import from the trackers (``App.trackerImport.rows``):
one row per plan row the filter lets through, in the chosen order.

Which rows show is worked out only by ``set_filter``, ``set_sort`` and a
new session: an edit redraws its rows (``refresh``) but never adds,
removes or moves one, so a row that is ticked stays where it is.

The texts are ``tracker_import_texts``; no row key or id is put in a
sentence.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_import_texts as IT
from ...tracker_texts import label
from ..core import import_filter as F
from .base import RoleListModel

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

FINDING = "Finding…"
NO_SOURCE_FOUND = "No source found"


def _no_finding(_key: str) -> bool:
    return False


def new_series(view: Any) -> bool:
    """The row adds a series of its own (no link, no choice left)."""
    return (bool(view.can_source) and view.match not in F.NO_BOX
            and view.select_issue not in ("unresolved", "link_needed"))


def _total(view: Any) -> Any:
    """The chapter count of the followed list, when it knows one."""
    for provider, _status, _repeating, _progress, total, _updated in view.lists:
        if provider == view.follow:
            return total
    return view.lists[0][4] if view.lists else None


def meta_text(view: Any) -> str:
    """Under the title: "{status} · chapter {n} of {total}" for a new
    series, else what Import does with the row."""
    if not new_series(view):
        return IT.result_text(view)
    status = IT.local_status_words(view.status) or IT.local_status_words("plan")
    if view.dropped:
        status = f"{status} (dropped on {label(view.follow)})"
    if not view.progress:
        return status
    total = _total(view)
    text = f"{status} · chapter {view.progress}"
    return f"{text} of {total}" if total else text


def source_cell(view: Any, finding: bool) -> tuple[str, str]:
    """The source cell's text and tone."""
    if view.match == "skipped":
        return "", "ink3"
    if IT.keeps_series(view):
        return IT.KEPT, "ink3"
    if view.source_host:
        return view.source_host, "ink2"
    if not view.can_source:
        return "", "ink3"
    if finding:
        return FINDING, "ink3"
    return NO_SOURCE_FOUND, "amber"


def sentence(view: Any) -> str:
    """Every cell's sentence, for assistive technology."""
    return ". ".join(IT.cell_sentence(column, view).rstrip(".") for column in range(6)) + "."


@QmlElement
@QmlUncreatable("ImportRowsModel is provided by App.trackerImport")
class ImportRowsModel(RoleListModel):
    """The shown rows of the session's plan."""

    ROLES = ("rowKey", "name", "meta", "metaTone", "sourceText", "sourceTone", "hasBox",
             "ticked", "dimmed", "autoShown", "autoOn", "needsChoice", "hueTitle",
             "sentence")
    KEY = 0

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._session: Any = None
        self._finding: Callable[[str], bool] = _no_finding
        self._filter = ("", "all", "any")
        self._sort = 0
        self._shown: list[str] = []

    # ── what the view-model calls ───────────────────────────────────

    def set_session(self, session: Any, finding: Callable[[str], bool] | None = None) -> None:
        """Show ``session``'s rows, every one, in list order."""
        self._session = session
        self._finding = finding if finding is not None else _no_finding
        self._filter = ("", "all", "any")
        self._sort = 0
        self._recompute()

    def clear(self) -> None:
        self._session = None
        self._finding = _no_finding
        self._shown = []
        self.set_rows([])

    def set_filter(self, text: str = "", show: str = "all", status: str = "any") -> None:
        """Work out once, from the rows as they are now, which show."""
        if show not in F.SHOWS or status not in F.STATUSES:
            raise ValueError("unknown filter")
        self._filter = (str(text or "").strip(), show, status)
        self._recompute()

    def set_sort(self, choice: int) -> None:
        self._sort = int(choice) if 0 <= int(choice) < len(IT.SORT_CHOICES) else 0
        self._recompute()

    def refresh(self, keys: Iterable[str]) -> None:
        """Draw ``keys`` again where they are shown; none is added, removed
        or moved."""
        session = self._session
        if session is None:
            return
        for key in keys:
            if self.row_of(key) >= 0:
                self.set_row(key, self._row(session.view(key)))

    def refresh_all(self) -> None:
        self.refresh(list(self._shown))

    def shown_keys(self) -> list[str]:
        return list(self._shown)

    def key_at(self, row: int) -> str:
        return self._shown[row] if 0 <= row < len(self._shown) else ""

    def views(self) -> list[Any]:
        """Every row of the plan, in plan order."""
        session = self._session
        return [session.view(key) for key in session.keys()] if session is not None else []

    def hidden(self) -> dict[str, int]:
        """What the filter hides (``import_filter.hidden_counts``)."""
        if self._session is None:
            return {"rows": 0, "selected": 0, "auto_download": 0, "needs_choice": 0}
        return F.hidden_counts(self.views(), self._shown)

    def total(self) -> int:
        return self._session.size if self._session is not None else 0

    @property
    def filter_state(self) -> tuple[str, str, str]:
        """The text, Show and Status the shown rows were worked out with."""
        return self._filter

    @property
    def sort_choice(self) -> int:
        return self._sort

    # ── internals ───────────────────────────────────────────────────

    def _recompute(self) -> None:
        views = self.views()
        text, show, status = self._filter
        allowed = set(F.shown_keys(views, text, show, status))
        shown = [view for view in F.ordered(views, self._sort) if view.key in allowed]
        self._shown = [view.key for view in shown]
        self.set_rows([self._row(view) for view in shown])

    def _row(self, view: Any) -> tuple:
        has_box = view.match not in F.NO_BOX
        source, tone = source_cell(view, self._finding(view.key))
        needs = F.needs_choice(view)
        return (
            view.key,
            IT.title_text(view),
            meta_text(view),
            "amber" if needs else "ink3",
            source,
            tone,
            has_box,
            bool(view.select),
            not has_box,
            view.auto in F.AUTO_BOX,
            view.auto == "on",
            needs,
            view.title or (view.titles[0] if view.titles else ""),
            sentence(view),
        )
