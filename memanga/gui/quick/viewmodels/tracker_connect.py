"""Connect and disconnect a tracker account, as steps of the tracker
dialog (``App.trackers.connectFlow``; the widget's ``TrackerConnectDialog``
and ``TrackerDisconnectDialog``).

A connect starts on ``setup`` when no usable client ID is saved (or the
tab holds an unsaved one), on ``blocked`` when the saved redirect address
is not a loopback address, else on ``intro``. AniList signs in by a pasted
token; MyAnimeList by the loopback listener, or by a pasted address. The
service's results come through the controller's request router.

Secrets: a pasted token or address is handed to the service in the same
call and kept nowhere; the MyAnimeList sign-in address is kept only while
its request is open, never in a property, a log record or a toast.

Lifetime: a child of the tracker view-model, held weakly; the router
holds the result handler weakly.
"""

from __future__ import annotations

import weakref
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ... import tracker_texts as TT
from ..core import settings_trackers
from ..core.guard import guarded

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

SETUP_TEXT = "To connect, {} needs a client ID. You register it once."
INTRO_TEXT = "{} is not connected yet. Connect your account to sync your reading progress."
WAITING_TEXT = "Waiting for you to sign in in your browser…"
WAITING_LABEL = "Waiting…"
SAVE_AND_CONTINUE = "Save and continue"
OPEN_PAGE = "Open sign-in page"
COPIED = "Copied"
FIELD_LABELS = {"anilist": "Token or address", "mal": "Redirected address"}
PASTE_HINTS = {"anilist": TT.ANILIST_PASTE_HINT, "mal": TT.MAL_PASTE_HINT}
# The steps of this flow, in the dialog's ``App.trackers.step``.
STEPS = ("setup", "intro", "waiting", "paste", "checking", "confirm", "saving", "connected",
         "disconnect", "removing", "disconnected", "blocked")
CONNECT, DISCONNECT = "connect", "disconnect"
# Where a connect started from a series' Trackers card goes on to.
THEN = ("link", "manage")
CONTINUE = "Continue"
BEFORE_SIGN_IN = ("setup", "intro", "blocked")


def _redirect_problem(config: Any) -> bool:
    from ....trackers.model import redirect_uri_problem

    return redirect_uri_problem(redirect_uri(config)) is not None


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: Any) -> Any:
        return self._values[name]
    return get


def redirect_uri(config: Any) -> str:
    """The saved MyAnimeList redirect address, or the default one."""
    from ....trackers.model import DEFAULT_MAL_REDIRECT_URI

    return settings_trackers.saved_text(config, "trackers.mal.redirect_uri") \
        or DEFAULT_MAL_REDIRECT_URI


@QmlElement
@QmlUncreatable("TrackerConnectFlow is provided by App.trackers")
class TrackerConnectFlow(QObject):
    """The connect and disconnect steps of one tracker at a time."""

    changed = Signal()

    def __init__(self, owner: Any, controller: Any, settings: Any = None, *,
                 open_url: Callable[[str], Any], clipboard: Callable[[], Any],
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._owner = weakref.ref(owner)
        self._controller = controller
        self._settings = weakref.ref(settings) if settings is not None else None
        self._open_url = open_url
        self._clipboard = clipboard
        self._reset("")
        self._values = self._compute()

    # ── what QML reads ──────────────────────────────────────────────

    text = Property(str, _value("text"), notify=changed)
    paragraphs = Property("QVariantList", _value("paragraphs"), notify=changed)
    howTo = Property("QVariantList", _value("howTo"), notify=changed)
    problem = Property(str, _value("problem"), notify=changed)
    primaryLabel = Property(str, _value("primaryLabel"), notify=changed)
    fieldLabel = Property(str, _value("fieldLabel"), notify=changed)
    fieldHint = Property(str, _value("fieldHint"), notify=changed)
    fieldPattern = Property(str, _value("fieldPattern"), notify=changed)
    fieldText = Property(str, _value("fieldText"), notify=changed)
    copyShown = Property(bool, _value("copyShown"), notify=changed)
    pasteInsteadShown = Property(bool, _value("pasteInsteadShown"), notify=changed)
    openShown = Property(bool, _value("openShown"), notify=changed)
    forgetShown = Property(bool, _value("forgetShown"), notify=changed)
    forgetLabel = Property(str, _value("forgetLabel"), notify=changed)
    forget = Property(bool, _value("forget"), notify=changed)
    # On a MyAnimeList paste step after its sign-in ended: the primary
    # starts a new sign-in instead of taking the field's text.
    restart = Property(bool, _value("restart"), notify=changed)
    # Opened from a series' Trackers card: "Continue" on ``connected``
    # leads back to linking; "Link by id or address instead" is offered
    # before the sign-in (a link needs no connection).
    continueLabel = Property(str, _value("continueLabel"), notify=changed)
    linkInsteadShown = Property(bool, _value("linkInsteadShown"), notify=changed)

    # ── what the view-model calls ───────────────────────────────────

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def step(self) -> str:
        return self._step

    @property
    def connecting(self) -> bool:
        """A sign-in request of this flow is open."""
        return self._rid is not None and self._kind == CONNECT

    def begin(self, provider: str, then: str = "") -> None:
        """Start a connect: ``blocked``, ``setup`` or ``intro``. ``then``
        ("link" or "manage") goes on to the series' link steps after."""
        self._reset(provider, CONNECT)
        self._then = then if then in THEN else ""
        config = self._controller.config
        if provider == "mal" and _redirect_problem(config):
            self._go("blocked")
        elif self._needs_setup():
            self._field_text = self._draft_id()
            self._go("setup")
        else:
            self._go("intro")

    def begin_setup(self, provider: str) -> None:
        """"How to get a client ID": the ``setup`` step whatever is saved."""
        self._reset(provider, CONNECT)
        self._field_text = self._draft_id()
        self._go("setup")

    def begin_disconnect(self, provider: str) -> None:
        """Ask before a disconnect; the links of the provider are counted."""
        from ....trackers.model import manga_bindings

        self._reset(provider, DISCONNECT)
        config, state = self._controller.config, self._controller.state
        self._links = sum(1 for entry in config.get("manga", []) or []
                          if isinstance(entry, dict) and provider in manga_bindings(entry))
        block = state.trackers.get_account(provider) or {}
        name = (block.get("account") or {}).get("name")
        self._name = name if isinstance(name, str) else None
        self._go("disconnect")

    def close(self) -> None:
        """The view-model closes: as a closed dialog."""
        self.closed()

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def saveClientId(self, text: str) -> None:
        """``setup``: save this tracker's client ID alone, then go on."""
        settings = self._settings() if self._settings is not None else None
        if self._step != "setup" or settings is None:
            return
        key = settings_trackers.CLIENT_IDS[self._provider]
        typed = str(text or "").strip()
        if not typed:
            self._problem = settings_trackers.id_problem(self._provider, "")
            self._publish()
            return
        settings.set(key, typed)
        if not settings.save_keys([key]):
            self._field_text = typed
            self._problem = str(settings.errors.get(key) or "")
            self._publish()
            return
        self._problem = ""
        if self._provider == "mal" and _redirect_problem(self._controller.config):
            self._go("blocked")
        else:
            self._go("intro")

    @Slot()
    @guarded
    def start(self) -> None:
        """The primary pill: AniList opens its sign-in page and asks for
        the token; MyAnimeList starts the sign-in (or opens its page
        again while it waits)."""
        if self._provider == "anilist":
            url = self._anilist_url()
            if url:
                self._open_url(url)
            self._problem = ""
            self._go("paste")
            return
        if self._rid is None:
            self._problem = ""
            self._restart = False
            self._follow(self._service().begin_mal(listen=not self._paste_mode))
            self._publish()
        elif self._url:
            self._open_url(self._url)

    @Slot()
    @guarded
    def pasteInstead(self) -> None:
        """MyAnimeList: paste the address instead of waiting for it."""
        if self._provider != "mal" or self._kind != CONNECT:
            return
        self._paste_mode = True
        self._problem = ""
        if self._rid is None:
            self._follow(self._service().begin_mal(listen=False))
        else:
            self._service().stop_listening(self._rid)
        self._go("paste")

    @Slot()
    @guarded
    def openPage(self) -> None:
        url = self._anilist_url() if self._provider == "anilist" else self._url
        if url:
            self._open_url(url)

    @Slot()
    @guarded
    def copyAddress(self) -> None:
        url = self._anilist_url() if self._provider == "anilist" else self._url
        if url:
            self._clipboard().setText(url)
            self._toast(COPIED, "info")

    @Slot(str)
    @guarded
    def submit(self, text: str) -> None:
        """The pasted token or address: handed over, kept nowhere."""
        if not text or self._step != "paste":
            return
        if self._provider == "anilist":
            if self._rid is not None:
                return
            self._problem = ""
            self._follow(self._service().connect_anilist(text))
        elif self._rid is None or not self._paste_mode \
                or not self._service().paste_mal(self._rid, text):
            del text
            return
        del text
        self._problem = ""
        self._go("checking")

    @Slot()
    @guarded
    def switchAccount(self) -> None:
        if self._step == "confirm" and self._rid is not None:
            self._service().confirm(self._rid)

    @Slot(bool)
    @guarded
    def setForget(self, value: bool) -> None:
        if self._forget != bool(value):
            self._forget = bool(value)
            self._publish()

    @Slot()
    @guarded
    def disconnect(self) -> None:
        if self._step != "disconnect" or self._rid is not None:
            return
        self._problem = ""
        self._follow(self._service().disconnect(self._provider, self._forget))
        self._publish()

    @Slot()
    @guarded
    def done(self) -> None:
        owner = self._owner()
        if owner is None:
            return
        if self._then and self._step == "connected":
            owner.continue_after_connect()
        else:
            owner.close_dialog()

    def closed(self) -> None:
        """The dialog closed: an open request is dropped and cancelled;
        one whose save had started is told by the view-model later."""
        self._url = None
        rid, self._rid = self._rid, None
        if rid is not None:
            self._requests().drop(rid)
            service = self._service()
            if service is not None and service.cancel(rid) is False:
                owner = self._owner()
                if owner is not None:
                    owner.save_pending(self._provider)
        self._step = ""
        # The published values describe no step any more ("Continue" goes).
        self._publish()
        self._changed_request()

    # ── results ─────────────────────────────────────────────────────

    def _on_result(self, result: Any) -> None:
        if result.request != self._rid:
            return
        step, data = result.step, dict(result.data or {})
        if step == "started":
            self._url = data.get("url") or None
            self._minutes = data.get("minutes")
            self._go("waiting" if data.get("listening") else "paste")
            if self._url:
                # The listener, when asked for, is already bound.
                self._open_url(self._url)
        elif step in ("checking", "confirm"):
            self._data = data if step == "confirm" else self._data
            self._go(step)
        elif step == "saving":
            self._go("removing" if self._kind == DISCONNECT else "saving")
        elif step in ("connected", "disconnected"):
            self._end()
            self._data = data
            self._go(step)
            self._toast(TT.changed_toast(self._provider, step), "success")
        elif step == "failed":
            self._end()
            self._url = None
            self._problem = TT.failure_text(result.code, self._provider, data) or ""
            if self._kind == DISCONNECT:
                self._go("disconnect")
            elif self._provider == "anilist":
                self._go("paste")
            else:
                if result.code in ("port_in_use", "no_listener"):
                    self._paste_mode = True
                # The ended sign-in cannot take a paste: a new one starts
                # from the primary.
                self._restart = self._paste_mode
                self._go("paste" if self._paste_mode else "intro")

    # ── internals ───────────────────────────────────────────────────

    def _reset(self, provider: str, kind: str = "") -> None:
        self._provider = provider
        self._kind = kind
        self._step = ""
        self._rid: int | None = None
        self._url: str | None = None
        self._paste_mode = False
        self._restart = False
        self._minutes: Any = None
        self._data: dict = {}
        self._problem = ""
        self._links = 0
        self._name: str | None = None
        self._forget = False
        self._field_text = ""
        self._then = ""

    def _service(self) -> Any:
        return getattr(self._controller, "trackers", None)

    def _requests(self) -> Any:
        return self._controller.tracker_requests

    def _follow(self, rid: int) -> None:
        self._rid = rid
        self._requests().follow(rid, self._on_result)
        self._changed_request()

    def _end(self) -> None:
        if self._rid is not None:
            self._requests().drop(self._rid)
        self._rid = None
        self._changed_request()

    def _changed_request(self) -> None:
        owner = self._owner()
        if owner is not None:
            owner.refresh()

    def _go(self, step: str) -> None:
        self._step = step
        self._publish()
        owner = self._owner()
        if owner is not None:
            owner.set_step(step)

    def _draft_id(self) -> str:
        """The tab's text for this client ID (saved or not yet)."""
        settings = self._settings() if self._settings is not None else None
        key = settings_trackers.CLIENT_IDS[self._provider]
        if settings is not None:
            value = settings.draft().get(key)
            if isinstance(value, str):
                return value.strip()
        return settings_trackers.usable_id(self._controller.config, self._provider)

    def _needs_setup(self) -> bool:
        usable = settings_trackers.usable_id(self._controller.config, self._provider)
        return not usable or self._draft_id() != usable

    def _anilist_url(self) -> str | None:
        from ....trackers import auth

        try:
            return auth.anilist_authorize_url(
                settings_trackers.usable_id(self._controller.config, "anilist"))
        except ValueError:
            return None

    def _toast(self, text: str, kind: str) -> None:
        toast = getattr(self._controller, "toast", None)
        if toast is not None:
            toast(text, kind)

    def _publish(self) -> None:
        values = self._compute()
        if values != self._values:
            self._values = values
            self.changed.emit()

    def _compute(self) -> dict:
        p, step = self._provider, self._step
        name = TT.label(p) if p else ""
        values = {"paragraphs": [], "howTo": [], "problem": self._problem, "primaryLabel": "",
                  "fieldLabel": "", "fieldHint": "", "fieldPattern": "", "fieldText": "",
                  "copyShown": False, "pasteInsteadShown": False, "openShown": False,
                  "forgetShown": False, "forgetLabel": "", "forget": self._forget,
                  "restart": False,
                  "continueLabel": CONTINUE if self._then and step == "connected" else "",
                  "linkInsteadShown": self._then == "link" and step in BEFORE_SIGN_IN}
        mal = p == "mal"
        if step == "setup":
            from ....trackers.auth import registration_steps

            redirect = redirect_uri(self._controller.config) if mal else ""
            values.update(
                paragraphs=[SETUP_TEXT.format(name)],
                howTo=TT.how_to_lines(registration_steps(p, redirect)).split("\n"),
                fieldLabel=f"{name} client ID", fieldHint=TT.ID_HINTS[p],
                fieldPattern=TT.ID_PATTERNS[p], fieldText=self._field_text,
                primaryLabel=SAVE_AND_CONTINUE, copyShown=mal)
        elif step == "intro":
            values.update(paragraphs=[INTRO_TEXT.format(name), TT.connect_intro(p)],
                          primaryLabel=f"Connect {name}", copyShown=not mal,
                          pasteInsteadShown=mal)
        elif step == "waiting":
            values.update(paragraphs=[WAITING_TEXT, TT.waiting_text(self._minutes)],
                          primaryLabel=WAITING_LABEL, copyShown=True, pasteInsteadShown=mal)
        elif step == "paste":
            restart = mal and self._restart and self._rid is None
            values.update(paragraphs=[TT.MAL_START_AGAIN if restart else PASTE_HINTS[p]],
                          fieldLabel=FIELD_LABELS[p],
                          primaryLabel=OPEN_PAGE if restart else "Connect",
                          openShown=not restart, copyShown=not restart, restart=restart)
        elif step == "checking":
            values.update(paragraphs=[TT.checking_text(p)])
        elif step == "confirm":
            values.update(paragraphs=[TT.switch_question(p, self._data)])
        elif step == "saving":
            values.update(paragraphs=[TT.SAVING_TEXT])
        elif step == "connected":
            values.update(paragraphs=TT.connected_lines(p, self._data))
        elif step == "disconnect":
            values.update(paragraphs=[TT.disconnect_question(p, self._name)],
                          forgetShown=self._links > 0,
                          forgetLabel=TT.forget_links_label(self._links))
        elif step == "removing":
            values.update(paragraphs=[TT.REMOVING_TEXT])
        elif step == "disconnected":
            values.update(paragraphs=TT.disconnected_lines(p, self._data))
        elif step == "blocked":
            values.update(paragraphs=[TT.BAD_REDIRECT])
        values["text"] = " ".join(values["paragraphs"])
        return values
