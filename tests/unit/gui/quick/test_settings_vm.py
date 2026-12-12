"""The settings draft (``App.settings``, S27: ST01, ST02, ST03) over test
fields on test tabs, the real ``Nav`` and a fake config: one draft for all
tabs, saving with effects and notes, refused fields, discard, reset after
a question, reload, the tabs and the shell's dot. Ports the save, reset and
reload tests of ``pages/test_pages.py::TestSettingsPage`` that do not
concern one tab's fields."""

from __future__ import annotations

import weakref
from types import SimpleNamespace

import pytest

from memanga.gui.quick.core.settings_fields import Field

from .test_settings_fields import Config


def _folder_problem(value, draft):
    return "" if str(value).strip() else "Choose a download folder."


def _trim(value, draft):
    text = str(value)
    return text.strip(), "Spaces around the folder were removed." if text != text.strip() else ""


FIELDS = {
    "download_dir": Field("download_dir", "general", "delivery.download_dir", "str",
                          default="~/Manga", problem=_folder_problem, normalise=_trim),
    "workers": Field("workers", "general", "gui.max_concurrent_downloads", "int", default=2,
                     low=1, high=8),
    "prefetch": Field("prefetch", "reader", "reader.prefetch", "bool", default=True),
    "smtp_port": Field("smtp_port", "kindle", "email.smtp_port", "int", default=587, low=1,
                       high=65535),
    "format": Field("format", "general", "delivery.output_format", "choice", default="pdf",
                    choices=("pdf", "epub", "cbz")),
}


class Dialogs:
    def __init__(self):
        self.asked = []

    def confirm(self, title, message, confirm_label, **kw):
        self.asked.append(SimpleNamespace(title=title, message=message, label=confirm_label,
                                          **kw))
        return len(self.asked)


@pytest.fixture
def made(qapp):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    config = Config()
    toasts = []
    controller = SimpleNamespace(
        config=config,
        toast=lambda text, kind="info", duration=None: toasts.append((text, kind, duration)))
    nav = Nav()
    dialogs = Dialogs()
    vm = SettingsViewModel(controller, nav, dialogs, fields=dict(FIELDS))
    for tab in ("general", "reader", "kindle"):
        vm.register_tab(tab)
    found = SimpleNamespace(vm=vm, config=config, toasts=toasts, nav=nav, dialogs=dialogs)
    yield found
    vm.close()


# 11
def test_the_draft_starts_clean(made):
    assert made.vm.values == {"download_dir": "~/Manga", "workers": 2, "prefetch": True,
                              "smtp_port": 587, "format": "pdf"}
    assert (made.vm.dirty, made.vm.saveText, made.vm.saveTone) == (
        False, "All changes saved", "accent")
    assert made.vm.errors == {}


# 12
def test_a_change_makes_it_dirty_and_changing_back_makes_it_clean(made):
    dirty = []
    made.vm.dirtyChanged.connect(dirty.append)
    made.vm.set("workers", 4)
    assert (made.vm.dirty, made.vm.saveText, made.vm.saveTone) == (
        True, "Unsaved changes", "amber")
    made.vm.set("workers", "2")  # typed text of the saved number
    assert made.vm.dirty is False
    made.vm.set("format", "docx")  # not a choice
    assert made.vm.dirty is False
    assert dirty == [True, False]


# 13
def test_an_unknown_key_is_ignored(made):
    changes = []
    made.vm.changed.connect(lambda: changes.append(1))
    made.vm.set("nonsense", 3)
    assert changes == [] and made.vm.dirty is False


# 14
def test_the_draft_survives_another_tab_and_another_page(made):
    made.nav.go("settings")
    made.vm.set("download_dir", "~/Comics")
    made.vm.setTab("reader")
    assert made.vm.tab == "reader" and made.nav.settingsTab == "reader"
    made.nav.go("library")
    made.nav.go("settings")
    assert made.vm.values["download_dir"] == "~/Comics"
    assert made.vm.dirty is True


# 15
def test_save_writes_runs_the_effects_of_changed_keys_only_and_toasts(made):
    ran = []
    made.vm.add_effect(["workers"], lambda values: ran.append(("workers", values["workers"])))
    made.vm.add_effect(["prefetch"], lambda values: ran.append(("prefetch",)))
    made.vm.set("workers", "5")
    assert made.vm.save() is True
    assert made.config.get("gui.max_concurrent_downloads") == 5
    assert made.config.saves == 1
    assert ran == [("workers", 5)]
    assert made.vm.values["workers"] == 5
    assert made.vm.dirty is False
    assert made.toasts == [("Settings saved", "success", None)]


# 16
def test_save_when_clean_does_nothing(made):
    assert made.vm.save() is True
    assert made.config.saves == 0 and made.toasts == []


# 17
def test_a_refused_field_stops_the_save_opens_its_tab_and_asks_for_focus(made):
    made.nav.go("settings")
    made.vm.setTab("reader")
    asked = []
    made.vm.fieldFocusRequested.connect(asked.append)
    made.vm.set("download_dir", "   ")
    made.vm.set("smtp_port", "port")
    assert made.vm.save() is False
    assert made.config.saves == 0
    assert made.vm.errors == {"download_dir": "Choose a download folder.",
                              "smtp_port": "Enter a whole number."}
    assert made.vm.tab == "general" and made.nav.settingsTab == "general"
    assert asked == ["download_dir"]
    assert made.toasts == [("Settings were not saved. Choose a download folder.", "error",
                            None)]
    assert made.vm.dirty is True


# 18
def test_changing_a_refused_field_clears_its_reason(made):
    made.vm.set("download_dir", "")
    made.vm.set("smtp_port", "x")
    made.vm.save()
    made.vm.set("download_dir", "~/Comics")
    assert made.vm.errors == {"smtp_port": "Enter a whole number."}


# 19
def test_notes_and_notices_make_a_long_warning_toast(made):
    made.vm.add_notice(lambda config: "Kindle delivery needs an e-mail address.")
    made.vm.add_notice(lambda config: "")
    made.vm.set("download_dir", " ~/Comics ")
    assert made.vm.save() is True
    assert made.config.get("delivery.download_dir") == "~/Comics"
    assert made.vm.values["download_dir"] == "~/Comics"
    assert made.toasts == [("Settings saved. Spaces around the folder were removed. "
                            "Kindle delivery needs an e-mail address.", "warning", 10_000)]


# 20
def test_a_failing_save_says_so_and_stays_dirty(made):
    made.config.fail = True
    made.vm.set("workers", 6)
    assert made.vm.save() is False
    assert made.toasts == [("The settings could not be saved: disk full", "error", None)]
    assert made.vm.dirty is True
    assert made.config.get("gui.max_concurrent_downloads") == 2


# 21
def test_a_failing_effect_is_logged_and_the_others_run(made, caplog):
    ran = []

    def broken(values):
        raise RuntimeError("no network monitor")

    made.vm.add_effect(["workers"], broken)
    made.vm.add_effect(["workers"], lambda values: ran.append(values["workers"]))
    made.vm.set("workers", 3)
    assert made.vm.save() is True
    assert ran == [3]
    assert "could not be applied" in caplog.text


# 22
def test_discard_returns_to_the_saved_values_and_toasts(made):
    made.vm.set("workers", 7)
    made.vm.set("smtp_port", "x")
    made.vm.save()
    made.toasts.clear()
    made.vm.discard()
    assert made.vm.values["workers"] == 2 and made.vm.values["smtp_port"] == 587
    assert made.vm.errors == {} and made.vm.dirty is False
    assert made.toasts == [("Changes discarded", "info", None)]
    made.vm.discard()
    assert len(made.toasts) == 1


# 23
def test_reset_asks_first(made):
    ran = []
    made.vm.add_effect(["prefetch"], lambda values: ran.append("prefetch"))
    made.vm.add_effect(["workers"], lambda values: ran.append("workers"))
    made.config.set("gui.max_concurrent_downloads", 6)
    made.vm.reload_from_config()
    made.vm.resetToDefaults()
    (asked,) = made.dialogs.asked
    assert (asked.title, asked.label, asked.danger) == (
        "Reset settings to defaults?", "Reset", True)
    assert asked.message.startswith("Every setting on these tabs goes back to its default.")
    assert "your download folder" in asked.message
    assert made.vm.values["workers"] == 6  # nothing yet
    asked.on_confirm()
    assert made.vm.values["workers"] == 2
    assert ran == ["prefetch", "workers"]
    assert made.toasts == [("Settings reset to defaults", "success", None)]


def test_a_reset_that_cleared_the_probe_hosts_says_so(made):
    made.config.set("gui.network_check_hosts", ["1.1.1.1"])
    made.vm.resetToDefaults()
    made.dialogs.asked[0].on_confirm()
    assert made.toasts == [("Settings reset to defaults.\nYour connection-check hosts were "
                            "cleared; the built-in hosts are used after a restart.", "success",
                            10_000)]


def test_a_rejected_or_failing_reset_changes_nothing(made):
    made.config.set("gui.max_concurrent_downloads", 6)
    made.vm.reload_from_config()
    made.vm.resetToDefaults()
    assert made.config.get("gui.max_concurrent_downloads") == 6
    made.config.fail = True
    made.dialogs.asked[0].on_confirm()
    assert made.config.get("gui.max_concurrent_downloads") == 6
    assert made.toasts == [("The settings could not be reset: disk full", "error", None)]


# 24
def test_tabs_list_only_built_tabs_in_order(qapp):
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    vm = SettingsViewModel(None, Nav(), None, fields=dict(FIELDS))
    try:
        assert vm.tabs == [] and vm.tab == ""
        vm.register_tab("about")
        vm.register_tab("general")
        vm.register_tab("nonsense")
        vm.register_tab("general")
        assert vm.tabs == [{"value": "general", "label": "General"},
                           {"value": "about", "label": "About"}]
    finally:
        vm.close()


def test_an_unbuilt_tab_falls_back_to_the_first(made):
    made.nav.openSettings("trackers")
    assert made.vm.tab == "general"
    made.vm.setTab("trackers")
    assert made.vm.tab == "general"
    made.nav.openSettings("kindle")
    assert made.vm.tab == "kindle"


# 25
def test_the_footer_belongs_to_tabs_with_fields(made):
    made.vm.register_tab("about")
    made.nav.openSettings("about")
    assert made.vm.hasFooter is False
    made.vm.setTab("reader")
    assert made.vm.hasFooter is True


# 26
def test_reload_keeps_the_users_changes_and_takes_the_rest(made):
    made.vm.set("workers", 7)
    made.config.set("gui.max_concurrent_downloads", 4)
    made.config.set("reader.prefetch", False)
    made.vm.reload_from_config()
    assert made.vm.values["workers"] == 7
    assert made.vm.values["prefetch"] is False
    assert made.vm.dirty is True
    made.vm.set("workers", 4)
    assert made.vm.dirty is False


# A value saved by another page (the reader's "Use as default", the first
# run's folder) after the draft was read.

def _effects(made):
    ran = []
    made.vm.add_effect(["prefetch"], lambda values: ran.append("prefetch"))
    made.vm.add_effect(["workers"], lambda values: ran.append("workers"))
    return ran


@pytest.mark.parametrize("shown", [True, False])
def test_an_unrelated_save_keeps_a_value_saved_elsewhere(made, shown):
    ran = _effects(made)
    made.config.set("reader.prefetch", False)  # saved by another page
    if shown:
        made.vm.activate()
        assert made.vm.values["prefetch"] is False and made.vm.dirty is False
    made.vm.set("workers", 3)
    assert made.vm.save() is True
    assert made.config.get("reader.prefetch") is False
    assert made.config.get("gui.max_concurrent_downloads") == 3
    assert ran == ["workers"]  # its writer applied the other value already


def test_showing_the_page_keeps_the_edits_and_takes_the_rest(made):
    made.vm.set("download_dir", "~/Comics")
    made.config.set("reader.prefetch", False)
    made.vm.activate()
    assert made.vm.dirty is True
    assert made.vm.values["download_dir"] == "~/Comics"
    assert made.vm.values["prefetch"] is False
    assert made.vm.save() is True
    assert made.config.get("delivery.download_dir") == "~/Comics"
    assert made.config.get("reader.prefetch") is False


def test_an_edit_wins_over_a_value_saved_elsewhere_and_discard_shows_that_value(made):
    made.vm.set("workers", 5)
    made.config.set("gui.max_concurrent_downloads", 6)
    assert made.vm.save() is True
    assert made.config.get("gui.max_concurrent_downloads") == 5
    made.vm.set("workers", 7)
    made.config.set("gui.max_concurrent_downloads", 6)
    made.vm.activate()
    assert made.vm.values["workers"] == 7 and made.vm.dirty is True
    made.vm.discard()
    assert made.vm.values["workers"] == 6


def test_an_edit_equal_to_the_value_saved_elsewhere_is_no_longer_an_edit(made):
    made.vm.set("workers", 4)
    made.config.set("gui.max_concurrent_downloads", 4)
    made.vm.activate()
    assert made.vm.dirty is False
    assert made.vm.save() is True and made.config.saves == 0


def test_saving_some_keys_never_writes_back_an_older_value(made):
    made.config.set("gui.max_concurrent_downloads", 6)
    made.config.set("reader.prefetch", False)
    assert made.vm.save_keys(["workers"]) is True
    assert made.config.get("gui.max_concurrent_downloads") == 6
    assert made.config.get("reader.prefetch") is False
    assert made.vm.values["workers"] == 6 and made.vm.values["prefetch"] is False


def test_a_value_saved_elsewhere_drops_the_error_of_the_value_it_replaces(made):
    made.config.fail = True
    assert made.vm.save_keys(["workers"]) is False
    assert made.vm.errors == {"workers": "The settings could not be saved: disk full"}
    made.config.fail = False
    made.config.set("gui.max_concurrent_downloads", 6)
    made.vm.activate()
    assert made.vm.values["workers"] == 6 and made.vm.errors == {}


def test_saved_values_that_cannot_be_read_stop_the_save(made, monkeypatch, caplog):
    made.vm.set("workers", 3)

    def broken(key, default=None):
        raise RuntimeError("config gone")

    monkeypatch.setattr(made.config, "get", broken)
    made.vm.activate()  # the page still opens
    assert made.vm.values["workers"] == 3 and made.vm.dirty is True
    assert made.vm.save() is False
    assert made.config.saves == 0 and made.config.sets == []
    (toast,) = made.toasts
    assert toast[0].startswith("The settings could not be saved: ") and toast[1] == "error"
    assert made.vm.save_keys(["workers"]) is False
    assert made.vm.errors["workers"].startswith("The settings could not be saved: ")
    assert made.config.sets == []
    assert "could not be read again" in caplog.text


def test_showing_the_page_without_an_outside_change_only_shows_the_tab(made):
    changes = []
    made.vm.changed.connect(lambda: changes.append(made.vm.tab))
    made.vm.activate()
    assert changes == []
    made.vm.activate({"settingsTab": "reader"})
    assert changes == ["reader"]


# 27
def test_the_shell_follows_dirty(made):
    from memanga.gui.quick.viewmodels.shell import ShellViewModel

    shell = ShellViewModel(None)
    made.vm.dirtyChanged.connect(shell.set_settings_dirty)
    made.vm.set("workers", 3)
    assert shell.settingsDirty is True
    made.vm.discard()
    assert shell.settingsDirty is False


# 28
def test_a_closed_view_model_goes_with_its_last_reference(qapp):
    """No reference cycle keeps it: it is deleted when the owner drops it,
    not later by the cycle collector inside some other object's event."""
    import gc

    from memanga.gui.quick.core.dialogs import Dialogs as RealDialogs
    from memanga.gui.quick.core.nav import Nav
    from memanga.gui.quick.viewmodels.settings import SettingsViewModel

    class Tab:
        def apply(self, values):
            pass

    controller = SimpleNamespace(config=Config(),
                                 toast=lambda text, kind="info", duration=None: None)
    nav = Nav()
    dialogs = RealDialogs()
    tab = Tab()
    gc.disable()
    try:
        vm = SettingsViewModel(controller, nav, dialogs, fields=dict(FIELDS))
        vm.register_tab("general")
        vm.add_effect(["workers"], vm.discard)  # a bound method of its own
        vm.add_effect(["workers"], tab.apply)
        vm.set("workers", 3)
        vm.resetToDefaults()  # the question stays open on the dialog stack
        nav.go("settings")
        vm.close()
        gone = weakref.ref(vm)
        del vm
        assert gone() is None
    finally:
        gc.enable()
        dialogs.close_all()
