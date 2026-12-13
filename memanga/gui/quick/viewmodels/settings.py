"""The Settings page's draft (``App.settings``; the widget page's ``_save``,
``_reset_to_defaults`` and ``reload_from_config``): one draft of every
registered setting for all tabs, kept across tabs and pages until it is
saved or discarded; a save that refuses a field opens its tab and asks for
its field; effects after a save; a reset after a question.

The rail lists a tab once its content is registered (``register_tab``).
Over the application's registry (no ``fields`` given) the tabs that are
built register themselves at start; a draft over other fields registers
its tabs itself.

Lifetime: effects and notices given as bound methods are kept as weak
calls, the dialog stack holds only a weak call back, and close() removes
the page hooks, so no reference cycle leads back to the view-model.
"""

from __future__ import annotations

import copy
import inspect
import logging
from typing import Any, Callable, Iterable

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from ..core import settings_fields, settings_trackers
from ..core.errors import summarize_error
from ..core.guard import guarded
from ..core.weak import WeakCall
from .settings_advanced import AdvancedSettings
from .settings_about import AboutSettings
from .settings_data import DataSettings
from .settings_general import GeneralSettings
from .settings_kindle import KindleSettings
from .settings_reader import ReaderSettings

QML_IMPORT_NAME = "MeManga.Backend"
QML_IMPORT_MAJOR_VERSION = 1

logger = logging.getLogger("memanga.gui.quick")

PAGE = "settings"
TABS = (("general", "General"), ("reader", "Reader"), ("kindle", "Kindle & email"),
        ("trackers", "Trackers"), ("advanced", "Advanced"), ("about", "About"))
UNSAVED = "Unsaved changes"
SAVED = "All changes saved"
LONG_MS = 10_000
REFUSED = "Settings were not saved. {}"
SAVE_FAILED = "The settings could not be saved: {}"
SAVED_TOAST = "Settings saved"
SAVED_WITH = "Settings saved."
DISCARDED = "Changes discarded"
RESET_TITLE = "Reset settings to defaults?"
RESET_MESSAGE = ("Every setting on these tabs goes back to its default. Your library, your "
                 "download folder, your accounts and your blocked groups are kept.")
RESET_LABEL = "Reset"
RESET_DONE = "Settings reset to defaults"
RESET_HOSTS = ("Settings reset to defaults.\nYour connection-check hosts were cleared; the "
               "built-in hosts are used after a restart.")
RESET_FAILED = "The settings could not be reset: {}"
# Drafted like any other value but never published: ``values`` carries
# only "<key>_set" (whether text is typed), the tabs read it by secret().
SECRETS = ("app_password",)


def _weak(call: Callable) -> Callable:
    """A bound method kept without keeping its object."""
    return WeakCall(call) if inspect.ismethod(call) else call


def _value(name: str) -> Callable[[Any], Any]:
    def get(self: "SettingsViewModel") -> Any:
        return self._values[name]
    return get


@QmlElement
@QmlUncreatable("SettingsViewModel is provided by App")
class SettingsViewModel(QObject):
    """The draft, the tabs and the footer's values."""

    changed = Signal()
    # Only when a tab is built: the rail is not rebuilt for every change.
    tabsChanged = Signal()
    dirtyChanged = Signal(bool)
    # The key whose field should take the focus (a refused save).
    fieldFocusRequested = Signal(str)

    def __init__(self, controller: Any = None, nav: Any = None, dialogs: Any = None, *,
                 pickers: Any = None, appearance: Any = None, app_settings: Any = None,
                 general: dict | None = None, mail: dict | None = None,
                 advanced: dict | None = None, data: dict | None = None,
                 about: dict | None = None,
                 fields: dict | None = None,
                 effects: Iterable[tuple[Iterable[str], Callable]] = (),
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._nav = nav
        self._dialogs = dialogs
        self._fields = settings_fields.FIELDS if fields is None else fields
        # Fields a tab binds for this page only (``bind_field``).
        self._bound: dict[str, settings_fields.Field] = {}
        self._effects: list[tuple[frozenset, Callable, bool]] = []
        self._notices: list[Callable] = []
        self._resets: list[Callable] = []
        self._built: list[str] = []
        self._closed = False
        self._tab = ""
        self._saved: dict = {}
        self._draft: dict = {}
        self._errors: dict = {}
        self._dirty = False
        self._read_new()
        for keys, call in effects:
            self.add_effect(keys, call)
        self._values = self._compute()
        # The tabs' own view-models are children.
        # ``app_settings``: where the General tab reads and clears a
        # recorded window chrome failure. ``general``: the system and its
        # window system (``platform``, ``session``) the title bar's
        # default depends on (tests replace them).
        self._general = GeneralSettings(self, controller, pickers, app_settings=app_settings,
                                        **(general or {}), parent=self)
        self._reader = ReaderSettings(self, controller, appearance, parent=self)
        # ``mail``: the Kindle tab's mail functions (tests replace them).
        self._kindle = KindleSettings(self, controller, **(mail or {}), parent=self)
        # ``advanced``: the shell, the scraper row, the daily check and the
        # scheduler functions of the Advanced tab.
        self._advanced = AdvancedSettings(self, controller, **(advanced or {}), parent=self)
        # ``data``: the installer and the online pages of the Data section.
        self._data = DataSettings(self, controller, pickers, dialogs, **(data or {}),
                                  parent=self)
        # ``about``: the About tab's readers, clipboard and timers (tests
        # replace them); it shares the installer's probe.
        self._about = AboutSettings(self, controller, (data or {}).get("browser_install"),
                                    **(about or {}), parent=self)
        if fields is None:
            self._general.attach()
            self._reader.attach()
            self._kindle.attach()
            self._advanced.attach()
            self._data.attach()
            self._about.attach()
            self._attach_trackers()
        if nav is not None:
            nav.register(PAGE, self.activate, self.deactivate)

    # ── what QML reads ──────────────────────────────────────────────

    tabs = Property("QVariantList", _value("tabs"), notify=tabsChanged)
    tab = Property(str, _value("tab"), notify=changed)
    hasFooter = Property(bool, _value("hasFooter"), notify=changed)
    values = Property("QVariantMap", _value("values"), notify=changed)
    errors = Property("QVariantMap", _value("errors"), notify=changed)
    dirty = Property(bool, _value("dirty"), notify=changed)
    saveText = Property(str, _value("saveText"), notify=changed)
    saveTone = Property(str, _value("saveTone"), notify=changed)

    def _get_general(self) -> GeneralSettings:
        return self._general

    general = Property(GeneralSettings, _get_general, constant=True)

    def _get_reader(self) -> ReaderSettings:
        return self._reader

    reader = Property(ReaderSettings, _get_reader, constant=True)

    def _get_kindle(self) -> KindleSettings:
        return self._kindle

    kindle = Property(KindleSettings, _get_kindle, constant=True)

    def _get_advanced(self) -> AdvancedSettings:
        return self._advanced

    advanced = Property(AdvancedSettings, _get_advanced, constant=True)

    def _get_data(self) -> DataSettings:
        return self._data

    data = Property(DataSettings, _get_data, constant=True)

    def _get_about(self) -> AboutSettings:
        return self._about

    about = Property(AboutSettings, _get_about, constant=True)

    # ── actions ─────────────────────────────────────────────────────

    @Slot(str)
    @guarded
    def setTab(self, value: str) -> None:
        """Show a built tab."""
        value = str(value)
        if value not in self._built:
            return
        if self._nav is not None:
            self._nav.openSettings(value)
        if self._tab != value:
            self._tab = value
            self._publish()

    @Slot(str, "QVariant")
    @guarded
    def set(self, key: str, value: Any) -> None:
        """Change one setting in the draft."""
        key = str(key)
        field = self._fields.get(key)
        if field is None or key not in self._draft:
            return
        if field.kind == "choice" and value not in field.choices:
            return
        value = self._typed_while_editing(field, value)
        if self._draft[key] == value:
            return
        self._draft = {**self._draft, key: value}
        self._errors.pop(key, None)
        self._publish()

    @Slot(result=bool)
    @guarded
    def save(self) -> bool:
        """Write the draft; False when nothing was written. The saved
        values are read again first, so a key nobody edited here never
        writes back an older value."""
        if not self._merged():
            return False
        if not self._dirty:
            return True
        controller = self._controller
        fields = self._live_fields()
        refused = settings_fields.check(self._draft, fields, self._saved)
        if refused:
            self._errors = dict(refused)
            key = next(iter(refused))
            self.setTab(fields[key].tab)
            self._publish()
            self.fieldFocusRequested.emit(key)
            self._toast(REFUSED.format(refused[key]), "error")
            return False
        values, notes = settings_fields.prepare(self._draft, fields)
        before = self._saved
        edited = {key for key in fields
                  if key in self._draft and not self._same(key, self._draft[key])}
        try:
            settings_fields.write(controller.config, values, fields)
        except Exception as error:
            logger.exception("The settings could not be saved")
            self._toast(SAVE_FAILED.format(summarize_error(error)), "error")
            return False
        self._saved = settings_fields.load(controller.config, fields)
        self._draft = dict(self._saved)
        self._errors = {}
        self._publish()
        changed = {key for key in self._saved if before.get(key) != self._saved[key]}
        self._run_effects(changed, edited)
        extra = notes + self._notice_texts()
        if extra:
            self._toast(" ".join([SAVED_WITH, *extra]), "warning", LONG_MS)
        else:
            self._toast(SAVED_TOAST, "success")
        return True

    @Slot()
    @guarded
    def discard(self) -> None:
        """Back to the saved values."""
        if not self._dirty:
            return
        self._draft = dict(self._saved)
        self._errors = {}
        self._publish()
        self._toast(DISCARDED, "info")

    @Slot()
    @guarded
    def resetToDefaults(self) -> None:
        """Ask, then put every setting back to its default."""
        if self._controller is None:
            return
        if self._dialogs is None:
            self._reset()
            return
        self._dialogs.confirm(RESET_TITLE, RESET_MESSAGE, RESET_LABEL, danger=True,
                              on_confirm=WeakCall(self._reset))

    # ── what the tabs call ──────────────────────────────────────────

    def register_tab(self, value: str) -> None:
        """List tab ``value`` (its content exists); its fields join the
        draft with their saved values."""
        if value not in dict(TABS) or value in self._built:
            return
        self._built.append(value)
        self._read_new()
        self._publish()
        self.tabsChanged.emit()

    def save_keys(self, keys: Iterable[str]) -> bool:
        """Check and write only ``keys`` of the draft (with their effects);
        every other draft value and error stays as it is. False, with the
        keys' errors set, when a check or the write refuses them."""
        controller = self._controller
        wanted = {str(key) for key in keys}
        fields = {key: field for key, field in self._live_fields().items() if key in wanted}
        if controller is None or not fields:
            return False
        try:
            self._merge_saved()
        except Exception as error:
            reason = SAVE_FAILED.format(summarize_error(error))
            self._errors = {**self._errors, **{key: reason for key in fields}}
            self._publish()
            return False
        draft = {key: self._draft[key] for key in fields if key in self._draft}
        refused = settings_fields.check(draft, fields, self._saved)
        if refused:
            self._errors = {**self._errors, **refused}
            self._publish()
            return False
        values, _notes = settings_fields.prepare(draft, fields)
        edited = {key for key in draft if not self._same(key, draft[key])}
        try:
            settings_fields.write(controller.config, values, fields)
        except Exception as error:
            logger.exception("The settings could not be saved")
            reason = SAVE_FAILED.format(summarize_error(error))
            self._errors = {**self._errors, **{key: reason for key in fields}}
            self._publish()
            return False
        loaded = settings_fields.load(controller.config, fields)
        changed = {key for key, value in loaded.items() if self._saved.get(key) != value}
        self._saved = {**self._saved, **loaded}
        self._draft = {**self._draft, **loaded}
        self._errors = {key: reason for key, reason in self._errors.items()
                        if key not in fields}
        self._publish()
        self._run_effects(changed, edited)
        return True

    def add_effect(self, keys: Iterable[str], call: Callable[[dict], Any], *,
                   edited: bool = False) -> None:
        """``call(values)`` after a save that changed one of ``keys`` (and
        after a reset). With ``edited``: after a save in which the user
        changed one of ``keys`` in the draft instead, whatever is read
        back (a value shown from more than the config)."""
        self._effects.append((frozenset(keys), _weak(call), bool(edited)))

    def add_notice(self, call: Callable[[Any], str]) -> None:
        """``call(config)`` -> "" or a sentence for the save toast."""
        self._notices.append(_weak(call))

    def add_reset(self, call: Callable[[], Any]) -> None:
        """``call()`` after a reset, before the draft is read again (a
        value kept outside the config goes back to its default)."""
        self._resets.append(_weak(call))

    def bind_field(self, field: settings_fields.Field) -> None:
        """Use ``field`` in place of the registered field of the same key
        on this page only (a value whose reading or writing needs what
        only its tab knows). Bind before the tab is registered."""
        self._bound[field.key] = field

    def draft(self) -> dict:
        """The drafted values (a copy)."""
        return dict(self._draft)

    def saved(self) -> dict:
        """The saved values (a copy)."""
        return dict(self._saved)

    def secret(self, key: str) -> str:
        """The drafted text of a secret field (not in ``values``)."""
        return str(self._draft.get(key) or "") if key in SECRETS else ""

    def reload_from_config(self) -> None:
        """Read the saved values again; the keys the user changed keep
        their draft value."""
        self._merge_saved()
        self._publish()

    # ── the page ────────────────────────────────────────────────────

    def activate(self, params: Any = None) -> None:
        """The page or a tab is shown: the saved values again (a failed
        read is logged and the page still opens), then the tab."""
        try:
            self._merge_saved()
        except Exception:
            pass  # logged; the draft stays as it was
        tab = params.get("settingsTab", "") if isinstance(params, dict) else ""
        self._tab = tab if tab in self._built else (self._built[0] if self._built else "")
        self._publish()

    def deactivate(self) -> None:
        """Nothing is dropped: the draft and its errors stay."""

    def reload(self) -> None:
        """The config was replaced in place: the saved values again; what
        the user changed keeps its draft value."""
        if not self._closed:
            self.reload_from_config()
            self._about.reload()

    def close(self) -> None:
        """Stop following the page; a tab's running work is dropped."""
        self._closed = True
        self._kindle.close()
        self._advanced.close()
        self._data.close()
        self._about.close()
        if self._nav is not None:
            self._nav.register(PAGE, None, None)
            self._nav = None

    # ── internals ───────────────────────────────────────────────────

    def _attach_trackers(self) -> None:
        """The Trackers tab's fields (its panel reads ``App.trackers``):
        turning automatic sending on sends what waited; a reset turns it
        on again."""
        settings_trackers.register()
        self.register_tab(settings_trackers.TAB)
        self.add_effect((settings_trackers.AUTO_SYNC,), self._auto_sync_saved)
        self.add_reset(self._reset_trackers)

    def _auto_sync_saved(self, values: dict) -> None:
        settings_trackers.drain_after_save(self._controller, values)

    def _reset_trackers(self) -> None:
        if self._controller is not None:
            settings_trackers.reset(self._controller.config)

    def _live_fields(self) -> dict:
        """The fields of the built tabs."""
        built = set(self._built)
        return {key: self._bound.get(key, field) for key, field in self._fields.items()
                if field.tab in built}

    def _merge_saved(self) -> None:
        """Read the saved values again: another page may have written a
        key a field owns (the reader's "Use as default", the first-run
        folder). A key edited here and changed elsewhere keeps the edit,
        which wins on Save (Discard shows the other value); an edit equal
        to the value saved elsewhere is no longer an edit; a value that
        only arrives here runs no effect (its writer applied it). A key
        whose draft value is replaced loses its error. A read that fails
        is logged and raised, and nothing changes."""
        if self._controller is None:
            return
        try:
            saved = settings_fields.load(self._controller.config, self._live_fields())
        except Exception:
            logger.exception("The saved settings could not be read again")
            raise
        draft = {key: (self._draft[key] if key in self._draft
                       and not self._same(key, self._draft[key]) else value)
                 for key, value in saved.items()}
        self._errors = {key: reason for key, reason in self._errors.items()
                        if key not in draft or key not in self._draft
                        or draft[key] == self._draft[key]}
        self._saved, self._draft = saved, draft

    def _merged(self) -> bool:
        """:meth:`_merge_saved` before a save, shown; False (with the save
        failure's toast) when the saved values cannot be read."""
        try:
            self._merge_saved()
        except Exception as error:
            self._toast(SAVE_FAILED.format(summarize_error(error)), "error")
            return False
        self._publish()
        return True

    def _read_new(self) -> None:
        if self._controller is None:
            return
        fields = {key: field for key, field in self._live_fields().items()
                  if key not in self._saved}
        if not fields:
            return
        loaded = settings_fields.load(self._controller.config, fields)
        self._saved = {**self._saved, **loaded}
        self._draft = {**self._draft, **loaded}

    @staticmethod
    def _typed_while_editing(field: settings_fields.Field, value: Any) -> Any:
        # Text of a number field stays text while it is typed; it is read
        # when saved.
        if field.kind != "int":
            return settings_fields.typed(field, value)
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value

    def _same(self, key: str, value: Any) -> bool:
        """Whether the draft's ``value`` is the saved one (typed text of a
        number counts as that number)."""
        saved = self._saved.get(key)
        field = self._fields.get(key)
        if field is not None and field.kind == "int" and isinstance(value, str):
            try:
                return int(value.strip()) == saved
            except ValueError:
                return False
        return value == saved

    def _run_effects(self, changed: set, edited: set = frozenset()) -> None:
        values = dict(self._saved)
        for keys, call, by_edit in list(self._effects):
            if keys & (edited if by_edit else changed):
                try:
                    call(values)
                except Exception:
                    logger.exception("A setting could not be applied")

    def _notice_texts(self) -> list[str]:
        texts = []
        for call in list(self._notices):
            try:
                text = call(self._controller.config)
            except Exception:
                logger.exception("A settings notice failed")
                continue
            if text:
                texts.append(str(text))
        return texts

    def _reset(self) -> None:
        controller = self._controller
        try:
            had_hosts = settings_fields.reset(controller.config)
        except Exception as error:
            logger.exception("The settings could not be reset")
            self._toast(RESET_FAILED.format(summarize_error(error)), "error")
            return
        for call in list(self._resets):
            try:
                call()
            except Exception:
                logger.exception("A setting could not be reset")
        self._saved = settings_fields.load(controller.config, self._live_fields())
        self._draft = dict(self._saved)
        self._errors = {}
        self._publish()
        every = set().union(*(keys for keys, _call, _edited in self._effects))
        self._run_effects(every, every)
        if had_hosts:
            self._toast(RESET_HOSTS, "success", LONG_MS)
        else:
            self._toast(RESET_DONE, "success")

    def _toast(self, text: str, kind: str, duration: int | None = None) -> None:
        controller = self._controller
        if controller is None:
            return
        if duration is None:
            controller.toast(text, kind)
        else:
            controller.toast(text, kind, duration=duration)

    def _publish(self) -> None:
        values = self._compute()
        if values != self._values:
            dirty_before = self._values["dirty"]
            self._values = values
            self.changed.emit()
            if values["dirty"] != dirty_before:
                self.dirtyChanged.emit(values["dirty"])

    def _published(self) -> dict:
        values = copy.deepcopy(self._draft)
        for key in SECRETS:
            if key in values:
                values[f"{key}_set"] = bool(values.pop(key))
        return values

    def _compute(self) -> dict:
        self._dirty = any(not self._same(key, self._draft.get(key)) for key in self._saved)
        tab = self._tab if self._tab in self._built else (self._built[0] if self._built else "")
        has_fields = any(field.tab == tab for field in self._fields.values())
        labels = dict(TABS)
        return {
            "tabs": [{"value": value, "label": labels[value]}
                     for value, _label in TABS if value in self._built],
            "tab": tab,
            "hasFooter": bool(tab) and has_fields,
            "values": self._published(),
            "errors": dict(self._errors),
            "dirty": self._dirty,
            "saveText": UNSAVED if self._dirty else SAVED,
            "saveTone": "amber" if self._dirty else "accent",
        }
