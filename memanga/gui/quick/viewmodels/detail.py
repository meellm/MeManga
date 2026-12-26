"""The series page (``App.detail``): the series ``Nav.mangaKey`` names,
followed while the page is shown.

Texts and numbers come from ``detail_facts``. Every per-series write
(status, mode, Kindle, reader layout) goes through
``core.entries.write_entry``: a failed save changes nothing and says so.
The mode's rules and texts are the widget series page's
(``tracker_detail``, ``tracker_texts``). Events that name another series
are ignored; the ones about this series, arriving together, cause one
refresh 300 ms after the first. Events that arrive while another page is
shown only mark the page stale.

"N on this device" says what a look at the series' folders found (size,
formats, the recorded chapters not found), done on a worker when the page
is shown and when a chapter of the series is saved or removed.
"""

from __future__ import annotations

import logging
import weakref
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ....email_settings import kindle_scope, manga_sends_to_kindle
from ....emailer import kindle_format_error
from ... import tracker_texts
from ...tracker_detail import is_auto, progress_facts
from ..core import device_files, settings_kindle, strings
from ..core.entries import write_entry
from ..core.guard import guarded
from ..core.reload import GONE_TEXT, handled_by_reload
from ..reader import artifact
from . import detail_facts, library_home
from .chapters import ChaptersViewModel
from .library import OFFLINE_TOAST

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "detail"
REFRESH_MS = 300
REFRESH_EVENTS = ("check_complete", "check_complete_silent", "download_complete",
                  "chapter_read", "chapter_removed", "library_updated",
                  "kindle_resend_done", "sources_health_updated", "check_error",
                  # The facts and the hint say whether chapters read online.
                  "network_online", "network_offline", "read_online_changed")
NOTHING_TO_READ = "Nothing downloaded yet. Download a chapter to start reading."
CHECKING = "Checking for updates..."
MODE_CHOICES = ({"value": "auto", "label": "Auto"}, {"value": "manual", "label": "Manual"})
PRIMARY_RESTORED = "Primary source restored."
NOT_EMAILED = ("There is no {}, so downloads are saved, not emailed. "
               "Set it in Settings → Kindle & email.")


def _empty(key: str) -> dict:
    """The values shown without a series."""
    return {"key": key, "found": False, "title": "", "author": "", "coverUrl": "",
            "readLabel": detail_facts.READ_START, "status": "", "statusPills": [],
            "progress": detail_facts.progress(0, 0, 0), "facts": [],
            "sources": detail_facts.sources({}, lambda _domain: {}, datetime.now()),
            "mode": "", "modeHint": "", "kindle": {"available": False, "on": False, "note": ""},
            "layout": "", "checking": False}


def stored_layout(manga: dict, config: Any) -> str:
    """The series' reader layout, with the widget page's (and the
    reader's) fallbacks: the global layout, then the older two-page
    switch."""
    for value in (manga.get("reader_mode"), config.get("gui.reader_view_mode")):
        if value in strings.LAYOUTS:
            return value
    return "double" if config.get("gui.reader_dual_page", False) else "continuous"


def kindle_state(manga: dict, config: Any, *, no_password: bool = False) -> dict:
    """Whether Kindle delivery is set up, whether this series takes part
    in it, and what that means for its downloads. ``no_password``: a look
    found no app password to send with."""
    available = config.delivery_mode == "email" and bool(config.email_enabled)
    on = available and manga_sends_to_kindle(manga, kindle_scope(config))
    missing = "" if has_sender(config) else "address to send from"
    if not missing and no_password:
        missing = "usable app password"
    return {"available": available, "on": on,
            "note": kindle_note(on, config.output_format, missing)}


def has_sender(config: Any) -> bool:
    return bool(str(config.get("email.sender_email") or "").strip())


def kindle_note(on: bool, output_format: str, missing: str) -> str:
    if not on:
        return "Downloads are saved, not emailed."
    if missing:
        return NOT_EMAILED.format(missing)
    return (kindle_format_error(output_format)
            or f"Each download is emailed as {output_format.upper()}.")


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "DetailViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("DetailViewModel is provided by App")
class DetailViewModel(QObject):
    """The shown series' values. Reads the controller's config and state
    at each refresh (they can be replaced) and never caches them."""

    changed = Signal()

    def __init__(self, controller: Any = None, nav: Any = None,
                 parent: QObject | None = None, dialogs: Any = None,
                 read_online: Any = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._read_online = read_online
        self._subscriptions: list[tuple[str, Callable]] = []
        self._key = ""
        self._stale = False
        self._closed = False
        # The key the page last returned from because it was missing.
        self._left = ""
        # A check asked from this page for this series is running.
        self._checking = False
        self._now: Callable[[], datetime] = datetime.now
        # (key, OnDevice or None): the last look at the series' folders,
        # and the number of the look whose answer is awaited.
        self._device: tuple[str, Any] = ("", None)
        self._device_serial = 0
        tasks = getattr(controller, "tasks", None)
        self._password_look = tasks.scope() if tasks is not None else None
        self._no_password = False
        self._values = _empty("")
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_MS)
        self._refresh_timer.timeout.connect(self._on_refresh_timeout)
        self._auto_check = None
        # The Trackers card's flow, told which series is shown.
        self._links: Callable[[], Any] | None = None
        self._chapters = ChaptersViewModel(controller, nav, self, dialogs, read_online)
        if controller is not None:
            special = {"check_complete": self._on_check_complete,
                       "check_error": self._on_check_error,
                       "download_complete": self._on_files_changed,
                       "chapter_removed": self._on_files_changed}
            for event in REFRESH_EVENTS:
                self._subscribe(event, special.get(event, self._on_event))
            auto_check = getattr(controller, "auto_check", None)
            if auto_check is not None and hasattr(auto_check, "changed"):
                auto_check.changed.connect(self._on_auto_check)
                self._auto_check = auto_check
        if nav is not None:
            nav.register(PAGE, self._activate, self._deactivate)
            if nav.page == PAGE:
                self._key = str(nav.mangaKey or "")
                self.refresh()
                self._follow_chapters()
                self._look_on_device()
                self._look_for_password()

    # ── what QML reads ──────────────────────────────────────────────

    key = Property(str, _value("key"), notify=changed)
    found = Property(bool, _value("found"), notify=changed)
    title = Property(str, _value("title"), notify=changed)
    author = Property(str, _value("author"), notify=changed)
    coverUrl = Property(str, _value("coverUrl"), notify=changed)
    readLabel = Property(str, _value("readLabel"), notify=changed)
    status = Property(str, _value("status"), notify=changed)
    # One map per status: key, label, tone, selected.
    statusPills = Property("QVariantList", _value("statusPills"), notify=changed)
    # read, total, countText, percentText, readFraction, newFraction, a11y.
    progress = Property("QVariantMap", _value("progress"), notify=changed)
    # Three maps: value, label.
    facts = Property("QVariantList", _value("facts"), notify=changed)
    # primary, primaryHealth, primaryTone, hasPrimary, backup, backupLine,
    # hasBackup.
    sources = Property("QVariantMap", _value("sources"), notify=changed)
    mode = Property(str, _value("mode"), notify=changed)
    modeHint = Property(str, _value("modeHint"), notify=changed)
    # available, on.
    kindle = Property("QVariantMap", _value("kindle"), notify=changed)
    layout = Property(str, _value("layout"), notify=changed)
    checking = Property(bool, _value("checking"), notify=changed)

    def _get_layout_choices(self) -> list:
        return [{"value": key, "label": label} for key, label in detail_facts.LAYOUT_LABELS]

    def _get_mode_choices(self) -> list:
        return [dict(choice) for choice in MODE_CHOICES]

    layoutChoices = Property("QVariantList", _get_layout_choices, constant=True)
    modeChoices = Property("QVariantList", _get_mode_choices, constant=True)

    def _get_chapters(self) -> ChaptersViewModel:
        return self._chapters

    # The chapter list of the shown series.
    chapters = Property(ChaptersViewModel, _get_chapters, constant=True)

    # ── actions ─────────────────────────────────────────────────────

    @Slot()
    @guarded
    def read(self) -> None:
        """The reader at the reading position when that chapter is on
        disk or reads online (a series not started: the first downloaded
        chapter, else the first unread one read online)."""
        manga = self._entry()
        if manga is None:
            return
        state = self._controller.state
        chapter = (state.get_reading_progress(manga["title"]) or {}).get("last_chapter")
        page, chapter = library_home.resume_target(
            manga, state, "" if chapter is None else str(chapter), self._read_online)
        if page == "reader" and self._nav is not None:
            self._nav.openReader(manga["title"], chapter)
        else:
            self._controller.toast(NOTHING_TO_READ, "info")

    @Slot(str)
    @guarded
    def setStatus(self, status: str) -> None:
        """Set the reading status (one of ``STATUS_ORDER``)."""
        manga = self._entry()
        if manga is None or status not in strings.STATUS_ORDER:
            return
        if status == strings.status_key(manga.get("status")):
            return
        controller = self._controller
        error = write_entry(controller.config, manga["title"], {"status": status})
        if error is not None:
            controller.toast(f"The status was not changed ({type(error).__name__}).", "error")
            self.refresh(force=True)
            return
        controller.events.publish("library_updated", {"title": manga["title"],
                                                      "action": "status"})
        controller.toast(f"Status: {strings.status_label(status)}", "info")
        self.refresh()

    @Slot(str)
    @guarded
    def setMode(self, mode: str) -> None:
        """Auto or Manual, as the widget series page sets it: switching to
        Auto first records where automatic downloads start."""
        manga = self._entry()
        if manga is None:
            return
        new = "manual" if str(mode or "").strip().lower() == "manual" else "auto"
        if new == ("auto" if is_auto(manga) else "manual"):
            return
        controller = self._controller
        state = controller.state
        title = manga["title"]
        if new == "auto" and progress_facts(manga, state).baseline:
            try:
                state.library.ensure_download_baseline(title)
            except Exception as error:
                self._not_changed(tracker_texts.mode_not_changed(type(error).__name__))
                return
        error = write_entry(controller.config, title, {"mode": new})
        if error is not None:
            self._not_changed(tracker_texts.mode_not_changed(type(error).__name__))
            return
        controller.toast(tracker_texts.mode_toast(progress_facts(self._entry() or manga, state)),
                         "info")
        self.refresh(force=True)

    @Slot(bool)
    @guarded
    def setKindle(self, on: bool) -> None:
        """Send this series' downloads to Kindle, or stop; only while
        Kindle delivery is set up."""
        manga = self._entry()
        if manga is None:
            return
        controller = self._controller
        if not kindle_state(manga, controller.config)["available"]:
            return
        on = bool(on)
        error = write_entry(controller.config, manga["title"], {"send_to_kindle": on})
        if error is not None:
            self._not_changed(f"Kindle delivery was not changed ({type(error).__name__}).")
            return
        if on:
            controller.toast("Kindle delivery enabled", "info")
        else:
            controller.toast("Kindle delivery disabled", "warning")
        self.refresh(force=True)

    @Slot(str)
    @guarded
    def setLayout(self, key: str) -> None:
        """The reader layout of this series (one of ``strings.LAYOUTS``)."""
        manga = self._entry()
        if manga is None or key not in strings.LAYOUTS:
            return
        controller = self._controller
        error = write_entry(controller.config, manga["title"], {"reader_mode": key})
        if error is not None:
            self._not_changed(f"The reader layout was not changed ({type(error).__name__}).")
            return
        controller.toast(f"Reader layout: {detail_facts.LAYOUT_NAMES[key]}", "info")
        self.refresh(force=True)

    @Slot()
    @guarded
    def makePrimary(self) -> None:
        """"Make primary": the backup source becomes the primary one, with
        Undo (the swap is its own inverse)."""
        controller = self._controller
        swap = getattr(controller, "primary_swap", None)
        if swap is None or self._entry() is None:
            return
        key = self._key
        done, text = swap.swap(key)
        undo = getattr(controller, "undo", None)
        if not done or undo is None:
            controller.toast(text, "success" if done else "error")
            self.refresh(force=not done)
            return

        def restore() -> tuple[str, str]:
            back, said = swap.swap(key)
            if not self._closed:
                self.refresh(force=not back)
            return (PRIMARY_RESTORED, "success") if back else (said, "error")

        undo.offer(text, "success", restore=restore)
        self.refresh()

    @Slot()
    @guarded
    def openKindleSettings(self) -> None:
        if self._nav is not None:
            self._nav.openSettings("kindle")

    @Slot()
    @guarded
    def checkNow(self) -> None:
        """Check this series for new chapters; an Auto series then shows
        the downloads. Offline: a warning and nothing else."""
        if self._checking:
            return
        manga = self._entry()
        if manga is None:
            return
        controller = self._controller
        network = getattr(controller, "network", None)
        if network is not None and not network.is_online:
            controller.toast(OFFLINE_TOAST, "warning")
            return
        controller.worker.check_updates([manga], controller.state, controller.config,
                                        force=True)
        self._checking = True
        controller.toast(CHECKING, "info")
        self.refresh()
        if is_auto(manga) and self._nav is not None:
            self._nav.go("downloads")

    @Slot()
    @guarded
    def refresh(self, force: bool = False) -> None:
        """Read every value again; ``changed`` only when one changed (or
        ``force``). A series that is gone while the page is shown returns
        to the library, once."""
        self._stale = False
        self._refresh_timer.stop()
        values = self._compute()
        if force or values != self._values:
            self._values = values
            self.changed.emit()
        if not values["found"] and self._chapters.series:
            self._chapters.set_series("")
        if (not values["found"] and self._key and self._controller is not None
                and self._nav is not None and self._nav.page == PAGE
                and self._left != self._key):
            self._left = self._key
            self._nav.back()

    def reload(self) -> None:
        """The library was replaced in place: the shown series is read
        again. One that is gone is forgotten; a current page returns to
        the library, saying so once."""
        if self._closed or self._controller is None or not self._key:
            return
        if self._entry() is not None:
            self.refresh(force=True)
            self._chapters.refresh()
            # The folders are looked at again on the page (at the next
            # visit when another page is shown).
            if self._nav is None or self._nav.page == PAGE:
                self._look_on_device()
                self._look_for_password()
            return
        current = self._nav is not None and self._nav.page == PAGE
        self._key = self._left = ""
        self._chapters.set_series("")
        self._watch_links("")
        self.refresh(force=True)
        if current:
            self._nav.go("library")
            self._controller.toast(GONE_TEXT, "info")

    def set_tracker_links(self, links: Any) -> None:
        """The Trackers card's flow (held weakly): it is told the shown
        series on activate and reload, and "" when the page is left."""
        self._links = weakref.ref(links) if links is not None else None
        self._watch_links(self._key if self._nav is not None and self._nav.page == PAGE
                          else "")

    def close(self) -> None:
        """Stop following the bus, the auto-check and the page changes."""
        self._closed = True
        self._device_serial += 1  # an answer still on its way is dropped
        if self._password_look is not None:
            self._password_look.reset()
        self._refresh_timer.stop()
        self._chapters.close()
        controller = self._controller
        if controller is not None:
            for event, handler in self._subscriptions:
                controller.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        if self._auto_check is not None:
            try:
                self._auto_check.changed.disconnect(self._on_auto_check)
            except (RuntimeError, TypeError):
                pass
            self._auto_check = None
        if self._nav is not None:
            self._nav.register(PAGE, None, None)

    # ── internals ───────────────────────────────────────────────────

    def _subscribe(self, event: str, handler: Callable) -> None:
        self._subscriptions.append((event, handler))
        self._controller.events.subscribe(event, handler)

    def _entry(self) -> dict | None:
        """The config entry of the shown series."""
        if self._controller is None or not self._key:
            return None
        manga_list = self._controller.config.get("manga", []) or []
        return next((m for m in manga_list
                     if isinstance(m, dict) and m.get("title") == self._key), None)

    def _not_changed(self, text: str) -> None:
        """A write failed: say so, and announce the saved values again so
        controls that showed the new value go back."""
        self._controller.toast(text, "error")
        self.refresh(force=True)

    def _can_swap(self, manga: dict) -> bool:
        swap = getattr(self._controller, "primary_swap", None)
        return swap is not None and bool(swap.available) and swap.can_swap(manga)

    def _reads_online(self) -> bool:
        """Reading online is on and the network is up."""
        seam = self._read_online
        network = getattr(self._controller, "network", None)
        return (seam is not None and bool(seam.enabled())
                and (network is None or bool(network.is_online)))

    def _next_due(self) -> datetime | None:
        auto_check = getattr(self._controller, "auto_check", None)
        if auto_check is None:
            return None
        return auto_check.next_due()

    def _compute(self) -> dict:
        manga = self._entry()
        if manga is None:
            return _empty(self._key)
        controller = self._controller
        state = controller.state
        title = str(manga.get("title") or "")
        read = int(state.get_read_count(title))
        total = int(state.get_available_chapter_count(title))
        new = int(state.get_new_chapters(title))
        status = strings.status_key(manga.get("status"))
        now = self._now()
        reading = (state.get_reading_progress(title) or {}).get("last_chapter")
        downloaded = len(state.get_downloaded_chapters(title) or [])
        on_device = self._device[1] if self._device[0] == self._key else None
        facts = detail_facts.facts(
            read=read, total=total,
            latest=detail_facts.latest_listed(state.get_available_chapters(title)),
            downloaded=downloaded, device=device_files.label(on_device, downloaded),
            last_check=state.get("last_check"), next_due=self._next_due(), now=now,
            online=self._reads_online())
        config = controller.config
        return {"key": self._key, "found": True, "title": title,
                "author": str(manga.get("author") or ""),
                "coverUrl": str(manga.get("cover_url") or ""),
                "readLabel": detail_facts.read_label(reading), "status": status,
                "statusPills": detail_facts.status_pills(status),
                "progress": detail_facts.progress(read, total, new), "facts": facts,
                "sources": detail_facts.sources(manga, state.get_source_health, now,
                                                self._can_swap(manga)),
                "mode": "auto" if is_auto(manga) else "manual",
                "modeHint": (tracker_texts.mode_hint(progress_facts(manga, state))
                             if is_auto(manga)
                             else detail_facts.manual_hint(self._reads_online())),
                "kindle": kindle_state(manga, config, no_password=self._no_password),
                "layout": stored_layout(manga, config),
                "checking": self._checking}

    def _about_this_series(self, data: Any) -> bool:
        """Whether an event's payload may concern the shown series: one
        that names another series is not."""
        if not isinstance(data, dict):
            return True
        results = data.get("results")
        if isinstance(results, list):
            return any(isinstance(r, dict) and isinstance(r.get("manga"), dict)
                       and r["manga"].get("title") == self._key for r in results)
        title = data.get("title")
        return not (isinstance(title, str) and title and title != self._key)

    def _activate(self, _params=None) -> None:
        key = str(self._nav.mangaKey or "") if self._nav is not None else self._key
        if key != self._key:
            self._key = key
            self._left = ""
            self._checking = False
        self.refresh()
        self._follow_chapters()
        self._watch_links(self._key)
        self._look_on_device()
        self._look_for_password()

    @guarded
    def _look_on_device(self) -> None:
        """Look at the shown series' folders on a worker (they may be on a
        slow drive). Until the first answer for this series the label is
        empty; an answer for another series or an older look is dropped."""
        self._device_serial += 1
        serial, key = self._device_serial, self._key
        if self._device[0] != key:
            self._device = (key, None)
        controller = self._controller
        tasks = getattr(controller, "tasks", None)
        download_dir = getattr(getattr(controller, "config", None), "download_dir", None)
        if self._closed or tasks is None or not download_dir or self._entry() is None:
            return
        root = Path(download_dir)
        tasks.run(lambda: device_files.look(artifact.series_dirs(root, key)),
                  lambda found: self._on_device(serial, key, found),
                  lambda _error: self._on_device(serial, key, None))

    def _on_device(self, serial: int, key: str, found: Any) -> None:
        """The answer of the latest look; the page is computed again only
        when it differs from the one held."""
        if (self._closed or serial != self._device_serial or key != self._key
                or self._device == (key, found)):
            return
        self._device = (key, found)
        try:
            self.refresh()
        except Exception:
            logger.exception("Series page refresh failed")

    @guarded
    def _look_for_password(self) -> None:
        """Ask on a worker whether there is an app password to send with
        (the keyring can be slow), without opening a keyring dialog. The
        last answer stays until the next one that knows."""
        look = self._password_look
        if look is None or self._closed or self._entry() is None:
            return
        look.reset()
        config = self._controller.config
        if config.email_enabled and has_sender(config):
            look.run(lambda: settings_kindle.silent_state(config), self._on_password)

    @guarded
    def _on_password(self, state: str) -> None:
        if state != "unread" and self._no_password != (state == "none"):
            self._no_password = not self._no_password
            self.refresh()

    @guarded
    def _watch_links(self, key: str) -> None:
        links = self._links() if self._links is not None else None
        if links is not None:
            links.watch(key if self._values["found"] else "")

    @guarded
    def _follow_chapters(self) -> None:
        """The chapter list shows the series the page shows, read again."""
        self._chapters.set_series(self._key if self._values["found"] else "")

    def _deactivate(self) -> None:
        self._watch_links("")
        # A look still on its way is dropped: the next visit looks again.
        self._device_serial += 1
        # The values stay: the page may still be drawn during the change.
        if self._refresh_timer.isActive():
            self._refresh_timer.stop()
            self._stale = True

    def _on_event(self, data=None) -> None:
        if handled_by_reload(self._controller, self, data):
            return
        if self._about_this_series(data):
            self._schedule()

    def _on_files_changed(self, data=None) -> None:
        """A chapter of this series was saved or removed: its folders are
        looked at again (at the next visit when another page is shown)."""
        if handled_by_reload(self._controller, self, data):
            return
        if self._about_this_series(data):
            if self._nav is None or self._nav.page == PAGE:
                self._look_on_device()
            self._schedule()

    def _on_check_complete(self, data=None) -> None:
        if (self._checking and not (isinstance(data, dict)
                                    and data.get("request_id") is not None)
                and self._about_this_series(data)):
            self._checking = False
        if self._about_this_series(data):
            self._schedule()

    def _on_check_error(self, data=None) -> None:
        if self._checking and not (isinstance(data, dict)
                                   and data.get("request_id") is not None):
            # A failed check ends it, whichever series it names.
            self._checking = False
            self._schedule()
        elif self._about_this_series(data):
            self._schedule()

    def _on_auto_check(self) -> None:
        self._schedule()

    def _schedule(self) -> None:
        if self._nav is not None and self._nav.page != PAGE:
            self._stale = True
        elif not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _on_refresh_timeout(self) -> None:
        try:
            self.refresh()
        except Exception:
            logger.exception("Series page refresh failed")
