"""The Sources page (``App.sources``): the count line, the sources the
library uses with their health, rechecking or excluding them, and the grid
of every supported source with its filter, language choice and switches
(the widget page's ``_on_recheck_health``, ``_show_active_more``,
``_render_supported`` and ``_on_toggle``).

Health refreshes change rows in place. Events while another page is shown
only mark the page stale; showing it reads everything again. While it is
shown the "checked" texts age once a minute. The probes run in the worker
(``ping_sources``); a recheck ends with ``sources_health_updated`` or after
BUSY_MS.

Lifetime: the timers are children of the view-model and call its methods
through Qt, and nothing the view-model keeps holds a closure over it, so
no reference cycle leads back to it. It goes as soon as its owner lets it
go (after close()), never later from the cycle collector in the middle of
another object's event.
"""

from __future__ import annotations

import functools
import logging
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ...counts import plural
from ..core import source_list
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.reload import handled_by_reload
from ..models.sources import ActiveSourcesModel, SupportedSourcesModel
from ..seams.languages import Languages
from . import detail_facts, sources_grid

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "sources"
REFRESH_MS = 250
MINUTE_MS = 60_000
BUSY_MS = 30_000
FILTER_MS = 150
REFRESH_EVENTS = ("sources_health_updated", "library_updated", "check_complete")
EMPTY_TEXT = "No active sources yet. Add a manga to get started."
OFFLINE = "You're offline. Health checks resume when you're back online."
NO_ACTIVE = "No active sources to check"
DOTS = {"ok": "accent", "warning": "amber", "error": "red"}
TONES = {"ok": "ink2", "warning": "amber", "error": "red"}


def _catalog() -> list:
    from ....scrapers.catalog import source_catalog

    return source_catalog()


def health_values(health: dict, now: datetime) -> tuple[str, str, str, str, str]:
    """(dot tone, health text with the response time, its tone, the error
    detail, the checked text) of a source's health record."""
    health = health if isinstance(health, dict) else {}
    status = health.get("status")
    words, _tone = detail_facts.health_text(health)
    if status not in DOTS:
        return "ink3", words, "ink3", "", ""
    latency = health.get("latency_ms")
    if status != "error" and isinstance(latency, (int, float)) and not isinstance(latency, bool):
        words += f"{detail_facts.SEP}{int(latency):,} ms"
    detail = str(health.get("last_error_msg") or "") if status != "ok" else ""
    return DOTS[status], words, TONES[status], detail, detail_facts.checked_text(health, now)


def _logged(fn: Callable[[Any], None]) -> Callable[[Any], None]:
    """A timer's slot that never raises."""
    @functools.wraps(fn)
    def run(self: Any) -> None:
        try:
            fn(self)
        except Exception:
            logger.exception("The Sources page could not refresh")
    return run


class _Catalog:
    """The scrapers' catalogue, read once and kept (shared with the
    languages without a reference to the view-model)."""

    def __init__(self, read: Callable[[], list]) -> None:
        self._read = read
        self._kept: list | None = None

    def __call__(self) -> list:
        if self._kept is None:
            self._kept = list(self._read())
        return self._kept


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "SourcesViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("SourcesViewModel is provided by App")
class SourcesViewModel(QObject):
    """The page's values and its rows."""

    changed = Signal()
    # Once a minute while the page is shown, and when it is shown: times
    # shown elsewhere on the page age with it.
    minuteTick = Signal()

    def __init__(self, controller: Any = None, nav: Any = None, parent: QObject | None = None,
                 *, catalog: Callable[[], list] | None = None,
                 now: Callable[[], datetime] | None = None,
                 languages: Any = None,
                 timers: Callable[[QObject], Any] | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._catalog_list = _Catalog(catalog if catalog is not None else _catalog)
        self._now = now if now is not None else datetime.now
        self._model = ActiveSourcesModel(self)
        self._supported = SupportedSourcesModel(self)
        self._languages = (languages if languages is not None
                           else Languages(catalog=self._catalog_list))
        # The catalogue's entries (None until the page is first shown) and
        # the grid's filter.
        self._entries: list[dict] | None = None
        self._adult_checked = False
        self._query = ""
        self._language = sources_grid.ALL
        self._show_adult = False
        self._grid = sources_grid.grid_values([], [], "", sources_grid.ALL, False)
        self._busy: set[str] = set()
        self._rechecking = False
        self._stale = True
        self._count_stale = True
        self._count_line = ""
        self._subscriptions: list[tuple[str, Callable]] = []
        make = timers if timers is not None else QTimer
        self._refresh_timer = self._timer(make, REFRESH_MS, True, self._refresh_due)
        self._minute_timer = self._timer(make, MINUTE_MS, False, self._minute_due)
        self._busy_timer = self._timer(make, BUSY_MS, True, self._busy_due)
        self._filter_timer = self._timer(make, FILTER_MS, True, self._filter_due)
        self._values = self._compute()
        if controller is not None:
            handlers = {"sources_health_updated": self._on_health,
                        "library_updated": self._on_library,
                        "check_complete": self._on_event}
            for event in REFRESH_EVENTS:
                self._subscriptions.append((event, handlers[event]))
                controller.events.subscribe(event, handlers[event])
        if nav is not None:
            nav.register(PAGE, self._activate, self._deactivate)
            if getattr(nav, "page", "") == PAGE:
                self._activate()

    def _timer(self, make: Callable[[QObject], Any], ms: int, single: bool,
               slot: Callable[[], None]) -> Any:
        # A child of the view-model, connected to its bound method: Qt
        # drops the connection with the view-model, and no closure keeps
        # the view-model alive.
        timer = make(self)
        timer.setSingleShot(single)
        timer.setInterval(ms)
        timer.timeout.connect(slot)
        return timer

    @_logged
    def _refresh_due(self) -> None:
        self.refresh()

    @_logged
    def _minute_due(self) -> None:
        self._tick()

    @_logged
    def _busy_due(self) -> None:
        self._busy_over()

    @_logged
    def _filter_due(self) -> None:
        self._apply()

    # ── what QML reads ──────────────────────────────────────────────

    def _get_active(self) -> ActiveSourcesModel:
        return self._model

    active = Property(ActiveSourcesModel, _get_active, constant=True)
    countLine = Property(str, _value("countLine"), notify=changed)
    activeEmpty = Property(bool, _value("activeEmpty"), notify=changed)
    activeEmptyText = Property(str, _value("activeEmptyText"), notify=changed)
    rechecking = Property(bool, _value("rechecking"), notify=changed)

    def _get_supported(self) -> SupportedSourcesModel:
        return self._supported

    supported = Property(SupportedSourcesModel, _get_supported, constant=True)
    query = Property(str, _value("query"), notify=changed)
    language = Property(str, _value("language"), notify=changed)
    languageLabel = Property(str, _value("languageLabel"), notify=changed)
    languageChoices = Property("QVariantList", _value("languageChoices"), notify=changed)
    showAdult = Property(bool, _value("showAdult"), notify=changed)
    adultCount = Property(int, _value("adultCount"), notify=changed)
    adultLink = Property(str, _value("adultLink"), notify=changed)
    shownText = Property(str, _value("shownText"), notify=changed)
    supportedEmptyText = Property(str, _value("supportedEmptyText"), notify=changed)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def recheckAll(self) -> None:
        """Probe every active source once."""
        if self._rechecking:
            return
        domains = self._domains_to_probe(list(self._active_domains()), say_none=True)
        if not domains:
            return
        self._controller.toast(f"Checking {plural(len(domains), 'source')}…", "info")
        self._rechecking = True
        self._probe(domains)

    @Slot(str)
    @guarded
    def recheck(self, domain: str) -> None:
        """Probe one active source."""
        domain = str(domain)
        if domain in self._busy or domain not in self._active_domains():
            return
        domains = self._domains_to_probe([domain], say_none=False)
        if domains:
            self._probe(domains)

    @Slot(str, bool)
    @guarded
    def setExcluded(self, domain: str, excluded: bool) -> None:
        """Exclude an active source from search, or include it again: its
        scraper's switch in the grid, so both places agree."""
        domain = str(domain)
        controller = self._controller
        if controller is None or domain not in self._active_domains():
            return
        entry = self._entry_owning(domain)
        if entry is not None and entry["searchable"]:
            if self.set_on(entry["domain"], not excluded):
                controller.toast(f"{domain} is excluded from search" if excluded
                                 else f"{domain} is included in search again", "info")
            return
        error = source_list.set_excluded(controller.config, [domain], bool(excluded))
        if error is not None:
            controller.toast(f"Could not save: {summarize_error(error)}", "error")
            return
        self.reload()
        controller.toast(f"{domain} is excluded from search" if excluded
                         else f"{domain} is included in search again", "info")

    @Slot(str)
    @guarded
    def setQuery(self, text: str) -> None:
        """Filter the grid by domain, 150 ms after the last change."""
        self._query = str(text)
        self._announce()
        self._filter_timer.start()

    @Slot()
    @guarded
    def clearQuery(self) -> None:
        """Empty the filter at once."""
        self._query = ""
        self._apply()

    @Slot(str)
    @guarded
    def setLanguage(self, value: str) -> None:
        """Show one language ("all", a language code or "unknown")."""
        value = str(value)
        if value in {c["value"] for c in self._grid["languageChoices"]}:
            self._language = value
            self._apply()

    @Slot()
    @guarded
    def toggleAdult(self) -> None:
        """Show the adult sources after the others, or hide them again."""
        self._show_adult = not self._show_adult
        self._apply()

    @Slot(str, bool)
    @guarded
    def setOn(self, domain: str, on: bool) -> None:
        """A tile's switch: include its source in search, or not."""
        self.set_on(str(domain), bool(on))

    def set_on(self, domain: str, on: bool) -> bool | None:
        """Switch every domain of the scraper ``domain`` on or off and save.
        True when saved, False when the save failed (said in a toast; the
        switch shows the saved value), None when the grid has no such
        source a search can use."""
        controller = self._controller
        entry = next((e for e in self._entries or () if e["domain"] == domain), None)
        if controller is None or entry is None or not entry["searchable"]:
            return None
        error = source_list.set_excluded(controller.config, entry["domains"], not on)
        if error is not None:
            controller.toast(f"Could not save: {summarize_error(error)}", "error")
            self._supported.set_on(domain, entry["on"])
            return False
        self.reload()
        return True

    def refresh(self) -> None:
        """Read the rows again, and the selection (count line, grid) when
        it may have changed since it was read."""
        self._refresh_timer.stop()
        self._stale = False
        if self._count_stale:
            self._read_selection()
        self._model.sync(self._rows())
        self._apply()

    def reload(self) -> None:
        """Read the count line and the rows again (after a change of the
        scrapers or the selection elsewhere, or the whole library)."""
        if self._controller is not None and not self._subscriptions:
            return  # closed
        self._count_stale = True
        self.refresh()

    def close(self) -> None:
        """Stop following the bus and the page; no timer fires after this."""
        for timer in (self._refresh_timer, self._minute_timer, self._busy_timer,
                      self._filter_timer):
            timer.stop()
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        if self._nav is not None:
            self._nav.register(PAGE, None, None)
            self._nav = None

    # ── the page and the bus ────────────────────────────────────────

    def _current(self) -> bool:
        return self._nav is None or getattr(self._nav, "page", "") == PAGE

    def _activate(self, _params: Any = None) -> None:
        self._minute_timer.start()
        self.reload()
        self.minuteTick.emit()

    def _tick(self) -> None:
        self.refresh()
        self.minuteTick.emit()

    def _deactivate(self) -> None:
        self._minute_timer.stop()
        self._refresh_timer.stop()

    def _on_event(self, _data: Any = None) -> None:
        self._schedule()

    def _on_library(self, data: Any = None) -> None:
        if handled_by_reload(self._controller, self, data):
            return
        self._count_stale = True
        self._schedule()

    def _on_health(self, data: Any = None) -> None:
        self._end_busy()
        if isinstance(data, dict) and data.get("offline"):
            self._controller.toast(OFFLINE, "warning")
        self._schedule()

    def _schedule(self) -> None:
        if not self._current():
            self._stale = True
            return
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _busy_over(self) -> None:
        self._end_busy()
        self.refresh()

    def _end_busy(self) -> None:
        self._busy_timer.stop()
        self._busy.clear()
        self._rechecking = False
        self._announce()

    # ── internals ───────────────────────────────────────────────────

    def _active_domains(self) -> dict[str, list[str]]:
        controller = self._controller
        if controller is None:
            return {}
        return source_list.library_sources(controller.config)

    def _domains_to_probe(self, domains: list[str], *, say_none: bool) -> list[str]:
        controller = self._controller
        if controller is None or controller.closing:
            return []
        network = getattr(controller, "network", None)
        if network is not None and not network.is_online:
            controller.toast(OFFLINE, "warning")
            return []
        if not domains and say_none:
            controller.toast(NO_ACTIVE, "warning")
        return domains

    def _probe(self, domains: list[str]) -> None:
        controller = self._controller
        self._busy.update(domains)
        self._busy_timer.start()
        self.refresh()
        controller.worker.ping_sources(list(domains), controller.state)

    def _read_selection(self) -> None:
        """The count line and the grid's entries, from the kept catalogue.
        The first time, adult sources are switched off once."""
        self._count_stale = False
        controller = self._controller
        if controller is None:
            self._count_line = ""
            return
        catalog = self._catalog_list()
        config = controller.config
        if not self._adult_checked:
            self._adult_checked = True
            source_list.adult_off_once(config, source_list.entries(catalog, config, None, ()))
        self._count_line = source_list.count_line(config, catalog)
        self._entries = source_list.entries(catalog, config, self._languages,
                                            self._active_domains())

    def _entry_owning(self, domain: str) -> dict | None:
        name = source_list.host(domain)
        return next((e for e in self._entries or ()
                     if any(source_list.host(d) == name for d in e["domains"])), None)

    def _apply(self) -> None:
        """Show the entries the filter lets through, and the texts around."""
        self._filter_timer.stop()
        entries = self._entries or []
        choices = sources_grid.language_choices(entries, self._show_adult)
        if self._language not in {c["value"] for c in choices}:
            self._language = sources_grid.ALL
        rows = sources_grid.shown(entries, self._query, self._language, self._show_adult)
        self._supported.set_rows([sources_grid.tile(e) for e in rows])
        self._grid = sources_grid.grid_values(entries, rows, self._query, self._language,
                                              self._show_adult)
        self._announce()

    def _rows(self) -> list[tuple]:
        controller = self._controller
        if controller is None:
            return []
        health_all = controller.state.get_all_source_health() or {}
        excluded = source_list.disabled(controller.config)
        now = self._now()
        rows = []
        for domain, titles in self._active_domains().items():
            dot, text, tone, detail, checked = health_values(health_all.get(domain) or {}, now)
            rows.append((domain, f"{len(titles)} manga", dot, text, tone, detail, checked,
                         domain in excluded, domain in self._busy))
        return rows

    def _compute(self) -> dict:
        return {"countLine": self._count_line, "activeEmpty": self._model.count == 0,
                "activeEmptyText": EMPTY_TEXT, "rechecking": self._rechecking,
                "query": self._query, "language": self._language,
                "showAdult": self._show_adult, **self._grid}

    def _announce(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()
