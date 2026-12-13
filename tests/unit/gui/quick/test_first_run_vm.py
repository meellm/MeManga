"""The first run (S43: FR04, FR05, FR06; the widget's
``tests/unit/gui/test_first_run.py``): the notices one after another, a
dialog of the user's first, the download folder, the browser question
with skip, install, failure, retry, cancel and quit, a late probe, saves
that fail, and the lifetime."""

from __future__ import annotations

import gc
import logging
import weakref
from types import SimpleNamespace

import pytest

from memanga.config import Config
from memanga.gui.quick.core import browser_install as install
from memanga.gui.quick.core import first_run as steps
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.core.download_location import CONFIRMED_KEY
from memanga.gui.quick.platform.pickers import FakePickers
from memanga.gui.quick.viewmodels.browser_install import BrowserInstallViewModel
from memanga.gui.quick.viewmodels.first_run import ASK_KIND, FOLDER_KIND, FirstRunViewModel

from .test_browser_install_vm import MISSING_PROBE, OK_PROBE, Probe, Stream


class Seen:
    """Counts the reloads (a bound method: the registry holds it weakly)."""

    def __init__(self):
        self.reloads = 0

    def reload(self):
        self.reloads += 1


@pytest.fixture
def first_run(controller):
    made = []

    def build(probe=MISSING_PROBE, stream=None, answers=(), confirmed=True):
        if confirmed:
            controller.config.set(CONFIRMED_KEY, True)
        dialogs = Dialogs()
        probe = Probe(probe)
        installer = BrowserInstallViewModel(controller, dialogs, stream=stream or Stream(),
                                            probe=probe)
        pickers = FakePickers(answers)
        closed = []
        vm = FirstRunViewModel(controller, dialogs, installer, pickers,
                               close_window=lambda: closed.append(True))
        made.extend([vm, installer])
        return SimpleNamespace(vm=vm, dialogs=dialogs, installer=installer, probe=probe,
                               pickers=pickers, closed=closed, stream=stream)

    yield build
    for obj in made:
        obj.close()


def _go(controller, run):
    run.vm.start()
    controller.events.poll()


def _saved(controller):
    return Config(controller.config.config_dir)


def _ask(run):
    vm = run.vm
    return (run.dialogs.kind, vm.property("askTitle"), vm.property("askPrimary"),
            vm.property("askDetails"))


# 3
def test_the_notices_come_one_after_the_other(controller, first_run, monkeypatch):
    controller.state.recovery_notice = "The state was restored from a backup."
    monkeypatch.setattr(type(controller.config), "validation_notice",
                        property(lambda self: "Some settings are not valid."))
    run = first_run(probe=OK_PROBE)
    dialogs = run.dialogs

    _go(controller, run)
    assert (dialogs.kind, dialogs.depth, dialogs.confirmTitle) == ("confirm", 1, "MeManga")
    assert dialogs.confirmMessage == "The state was restored from a backup."
    assert (dialogs.confirmLabel, dialogs.cancelLabel) == ("OK", "")

    dialogs.accept(dialogs.serial)
    assert (dialogs.depth, dialogs.confirmMessage) == (1, "Some settings are not valid.")

    dialogs.reject(dialogs.serial)  # Esc closes a notice too
    controller.events.poll()
    assert dialogs.depth == 0
    run.vm.start()  # once only
    assert dialogs.depth == 0


# 4
def test_a_dialog_of_the_user_holds_the_next_step(qtbot, controller, first_run):
    run = first_run(confirmed=False)
    dialogs = run.dialogs
    users = dialogs.confirm("Remove series?", "", "Remove")

    _go(controller, run)
    assert (dialogs.depth, dialogs.serial) == (1, users)

    dialogs.reject(users)
    qtbot.waitUntil(lambda: dialogs.kind == FOLDER_KIND, timeout=2000)
    assert dialogs.depth == 1


# 5
def test_an_unusable_folder_keeps_the_dialog_with_the_reason(controller, first_run,
                                                             tmp_path):
    run = first_run(confirmed=False)
    a_file = tmp_path / "file.txt"
    a_file.write_text("x", encoding="utf-8")
    before = controller.config.get("delivery.download_dir")
    focus = []
    run.vm.folderFocusRequested.connect(lambda: focus.append(1))

    _go(controller, run)
    assert run.dialogs.kind == FOLDER_KIND
    assert run.vm.property("folderText") == str(controller.config.download_dir)
    run.vm.setFolderText(str(a_file))
    run.vm.useFolder()

    assert run.dialogs.kind == FOLDER_KIND
    assert "not a directory" in run.vm.property("folderProblem")
    assert focus == [1]
    assert controller.config.get("delivery.download_dir") == before
    assert not controller.config.get(CONFIRMED_KEY)


def test_a_good_folder_is_saved_and_shown_everywhere(controller, first_run, tmp_path):
    seen = Seen()
    controller.on_reload(seen.reload)
    run = first_run(confirmed=False)
    chosen = tmp_path / "Manga"

    _go(controller, run)
    run.vm.setFolderText(f"  {chosen}  ")
    run.vm.useFolder()

    assert run.dialogs.kind == ASK_KIND
    saved = _saved(controller)
    assert saved.get("delivery.download_dir") == str(chosen)
    assert saved.get(CONFIRMED_KEY) is True
    assert seen.reloads == 1
    assert not chosen.exists()


def test_closing_keeps_the_folder_and_is_not_asked_again(controller, first_run):
    seen = Seen()
    controller.on_reload(seen.reload)
    before = controller.config.get("delivery.download_dir")
    run = first_run(confirmed=False, probe=OK_PROBE)

    _go(controller, run)
    run.dialogs.reject(run.dialogs.serial)

    saved = _saved(controller)
    assert saved.get(CONFIRMED_KEY) is True
    assert saved.get("delivery.download_dir") == before
    assert seen.reloads == 0
    again = first_run(confirmed=False, probe=OK_PROBE)
    _go(controller, again)
    assert again.dialogs.depth == 0


# 6
def test_browse_fills_the_field_and_clears_the_problem(controller, first_run, tmp_path):
    run = first_run(confirmed=False, answers=[str(tmp_path), ""])
    _go(controller, run)
    start = run.vm.property("folderText")
    run.vm.setFolderText("")
    run.vm.useFolder()
    assert run.vm.property("folderProblem")
    run.vm.setFolderText(start)

    run.vm.browseFolder()
    assert run.vm.property("folderText") == str(tmp_path)
    assert run.vm.property("folderProblem") == ""
    assert run.pickers.calls == [("folder", steps.PICKER_TITLE, start, "")]

    run.vm.browseFolder()  # cancelled: nothing changes
    assert run.vm.property("folderText") == str(tmp_path)
    assert run.dialogs.kind == FOLDER_KIND


# 7
def test_found_components_ask_nothing_and_forget_a_skip(controller, first_run):
    controller.config.set(install.SKIP_KEY, True)
    run = first_run(probe=OK_PROBE)

    _go(controller, run)

    assert run.dialogs.depth == 0
    assert not controller.config.get(install.SKIP_KEY)
    assert run.probe.calls == 1


def test_an_unknown_answer_asks_nothing(controller, first_run):
    run = first_run(probe=None)
    _go(controller, run)
    assert run.dialogs.depth == 0


# 8
def test_skip_is_remembered_and_said(controller, first_run):
    run = first_run()

    _go(controller, run)
    assert _ask(run) == (ASK_KIND, steps.BROWSER_TITLE, steps.DOWNLOAD_NOW, "")
    assert run.vm.property("askText") == steps.BROWSER_PROMPT_TEXT
    run.vm.skipBrowsers()

    assert run.dialogs.depth == 0
    assert _saved(controller).get(install.SKIP_KEY) is True
    assert controller.toasts.shown == [(steps.SKIPPED_TOAST, "info")]
    again = first_run()
    _go(controller, again)
    assert again.dialogs.depth == 0


def test_quitting_during_the_folder_question_asks_it_again(controller, first_run):
    # The close flow closes every dialog once the app is closing: that is
    # no answer, and nothing more is asked meanwhile.
    run = first_run(confirmed=False, probe=OK_PROBE)
    _go(controller, run)
    assert run.dialogs.kind == FOLDER_KIND
    controller.closing = True
    run.dialogs.close_all()
    assert not _saved(controller).get(CONFIRMED_KEY)
    assert run.dialogs.depth == 0
    controller.closing = False
    again = first_run(confirmed=False, probe=OK_PROBE)
    _go(controller, again)
    assert again.dialogs.kind == FOLDER_KIND


def test_quitting_during_the_browser_question_skips_nothing(controller, first_run):
    run = first_run()
    _go(controller, run)
    assert run.dialogs.kind == ASK_KIND
    controller.closing = True
    run.dialogs.close_all()
    assert controller.config.get(install.SKIP_KEY) is not True
    assert controller.toasts.shown == [] and run.dialogs.depth == 0


def test_closing_the_question_is_a_skip(controller, first_run):
    run = first_run()
    _go(controller, run)
    run.dialogs.reject(run.dialogs.serial)
    assert controller.config.get(install.SKIP_KEY) is True
    assert run.closed == []


# 9
def test_an_install_that_succeeds(controller, first_run):
    run = first_run(stream=Stream(lines=["91 MiB [=====] 100%"]))
    _go(controller, run)

    run.vm.installBrowsers()
    assert run.dialogs.kind == "browserInstall"
    controller.events.poll()
    run.installer.close_dialog()

    assert run.dialogs.depth == 0
    assert not controller.config.get(install.SKIP_KEY)
    assert (install.INSTALLED_TOAST, "success") in controller.toasts.shown


def test_a_failed_install_asks_again_with_the_reason_and_can_be_retried(controller,
                                                                        first_run):
    error = "[pip] exit 1: no space left on device\nTraceback"
    stream = Stream(result=(False, error))
    run = first_run(stream=stream)
    _go(controller, run)

    run.vm.installBrowsers()
    controller.events.poll()
    run.installer.close_dialog()
    assert _ask(run) == (ASK_KIND, steps.FAILED_TITLE, steps.TRY_AGAIN, error)
    assert run.vm.property("askText") == steps.FAILED_TEXT
    assert run.vm.property("askDetailsShown") is False
    run.vm.toggleAskDetails()
    assert run.vm.property("askDetailsShown") is True

    stream.result = (True, "")
    run.vm.installBrowsers()
    controller.events.poll()
    run.installer.close_dialog()
    assert run.dialogs.depth == 0
    assert stream.calls == 2


def test_a_failed_install_can_be_skipped(controller, first_run):
    run = first_run(stream=Stream(result=(False, "x" * 3000)))
    _go(controller, run)
    run.vm.installBrowsers()
    controller.events.poll()
    run.installer.close_dialog()
    assert len(run.vm.property("askDetails")) == steps.DETAIL_CHARS

    run.vm.skipBrowsers()
    assert run.dialogs.depth == 0
    assert controller.config.get(install.SKIP_KEY) is True


def test_a_cancelled_install_asks_again_without_a_failure(controller, first_run):
    run = first_run(stream=Stream(lines=["Downloading Firefox"]))
    _go(controller, run)
    controller.worker.inline = False

    run.vm.installBrowsers()
    run.installer.cancel()
    controller.worker.jobs_submitted.pop()()
    controller.events.poll()
    run.installer.close_dialog()

    assert _ask(run) == (ASK_KIND, steps.BROWSER_TITLE, steps.DOWNLOAD_NOW, "")


def test_offline_the_question_comes_back(controller, first_run):
    run = first_run()
    _go(controller, run)
    controller.network.is_online = False

    run.vm.installBrowsers()

    assert controller.toasts.shown == [(install.OFFLINE, "warning")]
    assert _ask(run) == (ASK_KIND, steps.BROWSER_TITLE, steps.DOWNLOAD_NOW, "")


# 10
def test_quit_closes_the_window_once(controller, first_run):
    run = first_run()
    _go(controller, run)

    run.vm.quitApp()
    run.vm.quitApp()

    assert run.closed == [True]
    assert run.dialogs.depth == 0
    assert not controller.config.get(install.SKIP_KEY)


def test_the_answers_do_nothing_without_their_dialog(controller, first_run):
    run = first_run(confirmed=False)
    run.vm.installBrowsers()
    run.vm.quitApp()
    run.vm.useFolder()
    run.vm.browseFolder()
    assert (run.dialogs.depth, run.closed, run.pickers.calls) == (0, [], [])


# 11
def test_a_probe_that_answers_late_still_asks(controller, first_run):
    controller.worker.inline = False
    run = first_run(confirmed=False)

    run.vm.start()
    probe_job = controller.worker.jobs_submitted.pop()
    assert run.dialogs.kind == FOLDER_KIND
    run.dialogs.reject(run.dialogs.serial)
    assert run.dialogs.depth == 0

    probe_job()
    controller.events.poll()
    assert run.dialogs.kind == ASK_KIND


def test_a_probe_that_answers_during_the_folder_question_waits_for_it(controller,
                                                                      first_run):
    run = first_run(confirmed=False)
    _go(controller, run)
    assert run.dialogs.kind == FOLDER_KIND and run.installer.checks() is not None

    run.dialogs.reject(run.dialogs.serial)
    assert run.dialogs.kind == ASK_KIND


# 12
def test_a_save_that_raises_does_not_stop_the_sequence(controller, first_run,
                                                       monkeypatch, caplog):
    def refuse():
        raise OSError("disk full")

    run = first_run(confirmed=False)
    monkeypatch.setattr(controller.config, "save", refuse)
    caplog.set_level(logging.ERROR, logger="memanga.gui.quick")

    _go(controller, run)
    run.dialogs.reject(run.dialogs.serial)
    assert run.dialogs.kind == ASK_KIND
    run.vm.skipBrowsers()

    assert run.dialogs.depth == 0
    assert controller.toasts.shown == [(steps.SKIPPED_TOAST, "info")]
    assert sum("Could not save" in r.getMessage() for r in caplog.records) == 2


# 13
def test_close_stops_the_sequence(controller, first_run):
    controller.worker.inline = False
    run = first_run()
    run.vm.start()
    probe_job = controller.worker.jobs_submitted.pop()

    run.vm.close()
    probe_job()
    controller.events.poll()

    assert run.dialogs.depth == 0


def test_a_question_closed_after_close_records_nothing(controller, first_run):
    run = first_run()
    _go(controller, run)
    assert run.dialogs.kind == ASK_KIND

    run.vm.close()
    run.dialogs.close_all()

    assert not controller.config.get(install.SKIP_KEY)
    assert controller.toasts.shown == []


def test_without_services_nothing_is_asked(qapp):
    dialogs = Dialogs()
    vm = FirstRunViewModel(None, dialogs)
    vm.start()
    vm.useFolder()
    vm.skipBrowsers()
    assert dialogs.depth == 0
    vm.close()


def test_the_view_model_goes_with_its_last_reference(controller):
    controller.config.set(CONFIRMED_KEY, False)
    dialogs = Dialogs()
    installer = BrowserInstallViewModel(controller, dialogs, stream=Stream(),
                                        probe=Probe(MISSING_PROBE))
    vm = FirstRunViewModel(controller, dialogs, installer, FakePickers())
    vm.start()
    controller.events.poll()
    dialogs.close_all()  # the folder question: the browser question follows
    assert dialogs.kind == ASK_KIND
    vm.close()
    dialogs.close_all()
    ref = weakref.ref(vm)
    del vm
    gc.collect()
    assert ref() is None
    installer.close()
