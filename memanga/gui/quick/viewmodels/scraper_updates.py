"""Scraper updates on the Sources page (``App.scraperUpdates``): the
card's status line and buttons, and the "Scrapers updated" summary with
its "Include in search" switches. The work is the seam's
(``seams/scraper_updates.py``: the scrapers arrive with a newer MeManga
release; "Update now" opens its page); the switches are the page's
switches (``SourcesViewModel.set_on``).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable, Iterable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import source_list
from ..core.errors import network_failure, summarize_error
from ..core.guard import guarded
from . import detail_facts

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

DIALOG = "scrapers"
CHECKING = "Checking for scraper updates…"
NEVER = "Never checked"
OFFLINE = "You're offline. Scraper updates can be checked when you're back online."
UP_TO_DATE = "Scrapers are up to date"
IN_LIBRARY = "In your library"
CHECK_FAILED = "Scraper updates could not be checked: {summary}"
CHECK_NO_NETWORK = ("Scraper updates could not be checked. Check your connection and try "
                    "again.")
UPDATE_FAILED = "The update failed: {summary}. Nothing was changed."
PAGE_OPEN = "The download page for MeManga {version} is open. The new scrapers arrive with it."


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _parts(*parts: tuple[int, str, str]) -> str:
    """"3 new sources"; a part with 0 is left out."""
    return ", ".join(_count(n, one, many) for n, one, many in parts if n)


def status_values(status: dict, summary: dict | None, now: datetime) -> tuple[str, str]:
    """(text, tone) of the card's status line."""
    state = status.get("state")
    when = detail_facts.relative(status.get("checked_at"), now)
    version = str(status.get("version") or "")
    added = int(status.get("added") or 0)
    if state == "checking":
        return CHECKING, "ink2"
    if state == "available":
        return f"MeManga {version} has newer scrapers", "amber"
    if state == "done":
        text = f"Updated to {version}"
        parts = _parts((added, "new source", "new sources"))
        return (f"{text}{detail_facts.SEP}{parts}" if parts else text), "ink2"
    if state == "uptodate":
        return (f"Up to date{detail_facts.SEP}checked {when}" if when else "Up to date"), "ink2"
    return (f"Last checked {when}" if when else NEVER), "ink2"


def _catalog() -> list:
    from ....scrapers.catalog import source_catalog

    return source_catalog()


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "ScraperUpdatesViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("ScraperUpdatesViewModel is provided by App")
class ScraperUpdatesViewModel(QObject):
    """The card and the summary dialog."""

    changed = Signal()

    def __init__(self, controller: Any = None, seam: Any = None, dialogs: Any = None,
                 sources: Any = None, parent: QObject | None = None, *,
                 catalog: Callable[[], Iterable[Any]] | None = None,
                 now: Callable[[], datetime] | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._seam = seam
        self._dialogs = dialogs
        self._sources = sources
        self._catalog_of = catalog if catalog is not None else _catalog
        self._entries: dict[str, Any] | None = None
        self._now = now if now is not None else datetime.now
        self._closed = False
        self._values = self._compute()
        tick = getattr(sources, "minuteTick", None)
        if tick is not None:
            tick.connect(self.refresh)

    # ── what QML reads ──────────────────────────────────────────────

    statusText = Property(str, _value("statusText"), notify=changed)
    statusTone = Property(str, _value("statusTone"), notify=changed)
    canCheck = Property(bool, _value("canCheck"), notify=changed)
    canUpdate = Property(bool, _value("canUpdate"), notify=changed)
    canShowChanges = Property(bool, _value("canShowChanges"), notify=changed)
    busy = Property(bool, _value("busy"), notify=changed)
    summaryText = Property(str, _value("summaryText"), notify=changed)
    fixedLabel = Property(str, _value("fixedLabel"), notify=changed)
    addedLabel = Property(str, _value("addedLabel"), notify=changed)
    fixed = Property("QVariantList", _value("fixed"), notify=changed)
    added = Property("QVariantList", _value("added"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def check(self) -> None:
        """Ask whether newer scrapers exist."""
        controller = self._controller
        if not self._values["canCheck"] or self._seam is None:
            return
        if controller is not None and controller.closing:
            return
        network = getattr(controller, "network", None)
        if network is not None and not network.is_online:
            self._toast(OFFLINE, "warning")
            return
        try:
            self._seam.check(self._checked)
        except Exception as error:
            self._check_failed(error)
        self.refresh()

    @Slot()
    @guarded
    def update(self) -> None:
        """Open the download page of the newer release."""
        if not self._values["canUpdate"] or self._seam is None:
            return
        try:
            self._seam.apply(self._applied)
        except Exception as error:
            logger.warning("The scraper update failed", exc_info=error)
            self._toast(UPDATE_FAILED.format(summary=summarize_error(error)), "error")
        self.refresh()

    @Slot()
    @guarded
    def showChanges(self) -> None:
        """Show what the last update changed."""
        if self._values["canShowChanges"] and self._dialogs is not None:
            self._dialogs.open(DIALOG)

    @Slot(str, bool)
    @guarded
    def setIncluded(self, domain: str, on: bool) -> None:
        """Include a new source in search, or switch it off again."""
        controller = self._controller
        domain = str(domain)
        if controller is None or domain not in {a["domain"] for a in self._values["added"]}:
            return
        # The page's switch for the same source, when the page knows it.
        set_on = getattr(self._sources, "set_on", None)
        done = set_on(domain, bool(on)) if set_on is not None else None
        if done is not None:
            if done:
                self.refresh()
            else:
                # The switch goes back to the saved value.
                self._values = self._compute()
                self.changed.emit()
            return
        info = self._catalog_entries().get(domain)
        domains = [domain, *(getattr(info, "aliases", ()) or ())]
        error = source_list.set_excluded(controller.config, domains, not on)
        if error is not None:
            self._toast(f"Could not save: {summarize_error(error)}", "error")
            # The switch goes back to the saved value.
            self._values = self._compute()
            self.changed.emit()
            return
        self.refresh()
        if self._sources is not None:
            self._sources.reload()

    def refresh(self) -> None:
        """Read the seam, the selection and the clock again."""
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def reload(self) -> None:
        """The library was replaced in place: its own values again (the
        sources page reloads itself)."""
        if not self._closed:
            self.refresh()

    def close(self) -> None:
        """Stop the seam's pending step; answers after this are dropped."""
        self._closed = True
        tick = getattr(self._sources, "minuteTick", None)
        if tick is not None:
            try:
                tick.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        if self._seam is not None:
            self._seam.close()

    # ── answers ─────────────────────────────────────────────────────

    def _checked(self, status: dict) -> None:
        if self._closed:
            return
        try:
            self.refresh()
            if status.get("error"):
                self._check_failed(status.get("exception") or status["error"])
            elif status.get("state") == "uptodate":
                self._toast(UP_TO_DATE, "info")
        except Exception:
            logger.exception("The answer of the scraper update check was lost")

    def _check_failed(self, error: Any) -> None:
        """One log record and one toast per failed check: a lost
        connection says so plainly; the network, the code host or its
        answer (an ``OSError``, a bad answer, or only the text of one) in
        one line; anything else keeps its traceback."""
        if network_failure(error):
            logger.warning("Scraper updates could not be checked: %s", summarize_error(error))
            self._toast(CHECK_NO_NETWORK, "warning")
            return
        if isinstance(error, (OSError, ValueError, str)):
            logger.warning("Scraper updates could not be checked: %s", summarize_error(error))
        else:
            logger.warning("Scraper updates could not be checked", exc_info=error)
        self._toast(CHECK_FAILED.format(summary=summarize_error(error)), "error")

    def _applied(self, status: dict) -> None:
        if self._closed:
            return
        try:
            self.refresh()
            if status.get("opened"):
                self._toast(PAGE_OPEN.format(version=status.get("version") or ""), "info")
        except Exception:
            logger.exception("The end of the scraper update was lost")

    # ── internals ───────────────────────────────────────────────────

    def _toast(self, text: str, kind: str) -> None:
        if self._controller is not None:
            self._controller.toast(text, kind)

    def _catalog_entries(self) -> dict[str, Any]:
        if self._entries is None:
            try:
                self._entries = {str(info.domain): info for info in self._catalog_of()}
            except Exception:
                logger.exception("The scraper catalogue could not be read")
                self._entries = {}
        return self._entries

    def _names(self, domain: str) -> set[str]:
        info = self._catalog_entries().get(domain)
        return {domain, *(getattr(info, "aliases", ()) or ())}

    def _included(self, domain: str) -> bool:
        config = getattr(self._controller, "config", None)
        if config is None:
            return False
        if config.get("sources.disabled") is None:
            return bool(getattr(self._catalog_entries().get(domain), "default_enabled", True))
        return not (self._names(domain) & source_list.disabled(config))

    def _compute(self) -> dict:
        seam = self._seam
        status = seam.status() if seam is not None else {"state": "idle", "checked_at": None}
        summary = seam.last_summary() if seam is not None else None
        has_summary = summary is not None
        state = status.get("state")
        text, tone = status_values(status, summary, self._now())
        config = getattr(self._controller, "config", None)
        library = set(source_list.library_sources(config)) if config is not None else set()
        summary = summary or {"updated": 0, "fixed": [], "added": []}
        fixed = [{"domain": d, "note": IN_LIBRARY if self._names(d) & library else ""}
                 for d in summary.get("fixed") or []]
        added = [{"domain": a.get("domain", ""), "language": a.get("language", ""),
                  "on": self._included(a.get("domain", ""))}
                 for a in summary.get("added") or []]
        version = str(summary.get("version") or "")
        return {
            "statusText": text, "statusTone": tone,
            "canCheck": seam is not None and state in ("idle", "done", "uptodate", "available"),
            "canUpdate": state == "available",
            "canShowChanges": state == "done" and has_summary and bool(added),
            "busy": state == "checking",
            "summaryText": (f"MeManga {version} added {_count(len(added), 'source', 'sources')}."
                            if version else ""),
            "fixedLabel": f"Fixed{detail_facts.SEP}{len(fixed)}",
            "addedLabel": f"New sources{detail_facts.SEP}{len(added)}",
            "fixed": fixed, "added": added,
        }
