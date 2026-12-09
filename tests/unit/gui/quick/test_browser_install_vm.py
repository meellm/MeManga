"""The browser installer's view model: offline, the dialog and the stream,
the lines, the three ends, cancel, the probe, and close."""

from __future__ import annotations

import gc
import weakref

import pytest

from memanga.gui.quick.core import browser_install as install
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.viewmodels.browser_install import KIND, BrowserInstallViewModel


class Stream:
    """The installer: sends ``lines``, then returns ``result``; records each
    call; stops between lines once ``cancelled()`` says so."""

    def __init__(self, lines=(), result=(True, "")):
        self.lines = list(lines)
        self.result = result
        self.calls = 0

    def __call__(self, *, on_line, cancelled):
        self.calls += 1
        for line in self.lines:
            if cancelled():
                return False, "cancelled by user"
            on_line(line)
        if cancelled():
            return False, "cancelled by user"
        return self.result


class Probe:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    def __call__(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


OK_PROBE = {"browsers": {"status": "ok", "installed": {"firefox": True, "chromium": True}}}
MISSING_PROBE = {"browsers": {"status": "ok", "installed": {"firefox": False, "chromium": True}}}


@pytest.fixture
def make(controller):
    made = []

    def build(stream=None, probe=None):
        dialogs = Dialogs()
        vm = BrowserInstallViewModel(controller, dialogs, stream=stream or Stream(),
                                     probe=probe or Probe(OK_PROBE))
        made.append(vm)
        return vm, dialogs

    yield build
    for vm in made:
        vm.close()


def _toasts(controller):
    return list(controller.toasts.shown)


# 3
def test_open_offline_only_toasts(controller, make):
    stream = Stream()
    vm, dialogs = make(stream)
    controller.network.is_online = False

    vm.open()

    assert _toasts(controller) == [(install.OFFLINE, "warning")]
    assert stream.calls == 0 and dialogs.depth == 0
    assert vm.property("phase") == "idle"


# 4
def test_open_starts_the_stream_and_opens_the_dialog(controller, make):
    controller.worker.inline = False
    stream = Stream()
    vm, dialogs = make(stream)

    vm.open()

    assert (dialogs.kind, dialogs.depth) == (KIND, 1)
    assert vm.property("phase") == "running" and vm.property("running") is True
    assert vm.property("stepText") == install.STARTING
    assert vm.property("percent") == -1
    assert vm.property("closeLabel") == "Cancel"
    assert len(controller.worker.jobs_submitted) == 1
    # Shown again while it runs, without a second install.
    dialogs.reject(dialogs.serial)
    assert dialogs.depth == 0
    vm.open()
    assert (dialogs.kind, dialogs.depth) == (KIND, 1)
    assert len(controller.worker.jobs_submitted) == 1
    vm.open()
    assert dialogs.depth == 1


# 5
def test_lines_update_step_percent_and_log(controller, make):
    controller.worker.inline = False
    stream = Stream(lines=["Downloading Firefox 131.0 (playwright build v1463)\n",
                           "|■■■■      | 40% of 80 MiB\r\n", "\n",
                           "Downloading Chromium 130.0\n", "91 MiB [=====] 100% 0.0s\n"])
    vm, _dialogs = make(stream)
    vm.open()
    controller.worker.jobs_submitted.pop()()
    events = controller.events

    events.poll()

    assert vm.property("log").splitlines() == [
        "Downloading Firefox 131.0 (playwright build v1463)", "|■■■■      | 40% of 80 MiB",
        "Downloading Chromium 130.0", "91 MiB [=====] 100% 0.0s"]
    assert vm.property("phase") == "done"
    assert vm.property("percent") == 100


def test_each_line_moves_the_step_and_the_bar(controller, make):
    controller.worker.inline = False
    vm, _dialogs = make(Stream())
    vm.open()
    run = vm._run
    send = controller.events.publish

    send(install.LINE_EVENT, {"run": run, "line": "Downloading Chromium 130.0"})
    controller.events.poll()
    assert (vm.property("stepText"), vm.property("percent")) == ("Downloading Chromium…", -1)
    send(install.LINE_EVENT, {"run": run, "line": "| 37% of 80 MiB"})
    controller.events.poll()
    assert (vm.property("stepText"), vm.property("percent")) == ("Downloading Chromium…", 37)
    send(install.LINE_EVENT, {"run": run - 1, "line": "an older run"})
    controller.events.poll()
    assert "an older run" not in vm.property("log")


def test_the_log_keeps_the_last_500_lines(controller, make):
    controller.worker.inline = False
    stream = Stream(lines=[f"line {n}" for n in range(1, 701)])
    vm, _dialogs = make(stream)
    vm.open()
    controller.worker.jobs_submitted.pop()()
    # The bus hands out a batch per poll: poll until it is empty.
    while controller.events.poll() == controller.events.POLL_CAP:
        pass

    lines = vm.property("log").splitlines()
    assert len(lines) == install.LOG_LINES
    assert (lines[0], lines[-1]) == ("line 201", "line 700")


# 6
def test_success_marks_installed_clears_the_skip_flag_and_toasts(controller, make):
    controller.config.set(install.SKIP_KEY, True)
    vm, dialogs = make(Stream(lines=["91 MiB [=====] 100%"]))
    assert vm.property("installed") is None
    assert vm.property("statusText") == install.UNKNOWN_TEXT

    vm.open()
    controller.events.poll()

    assert vm.property("phase") == "done"
    assert vm.property("stepText") == install.DONE
    assert vm.property("installed") is True
    assert vm.property("statusText") == install.INSTALLED_TEXT
    assert vm.property("closeLabel") == "Close"
    assert controller.config.get(install.SKIP_KEY) is False
    assert _toasts(controller) == [(install.INSTALLED_TOAST, "success")]
    # The dialog stays until it is closed.
    assert dialogs.depth == 1
    vm.close_dialog()
    assert dialogs.depth == 0


def test_a_failed_save_of_the_skip_flag_is_logged(controller, make, monkeypatch, caplog):
    controller.config.set(install.SKIP_KEY, True)

    def refuse():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", refuse)
    vm, _dialogs = make(Stream())
    vm.open()
    controller.events.poll()

    assert vm.property("phase") == "done"
    assert any("could not be saved" in r.getMessage() for r in caplog.records)


# 7
def test_a_failure_shows_the_error_opens_the_log_and_notifies(controller, make):
    error = "[pip] exit 1: no space left on device\nTraceback (most recent call last)"
    vm, _dialogs = make(Stream(lines=["Downloading Firefox"], result=(False, error)))

    vm.open()
    controller.events.poll()

    assert vm.property("phase") == "failed"
    assert vm.property("stepText") == install.FAILED
    assert vm.property("errorText") == "[pip] exit 1: no space left on device"
    assert vm.property("logShown") is True
    assert vm.property("log").splitlines()[-2:] == error.splitlines()
    assert vm.property("installed") is None
    assert vm.property("closeLabel") == "Close"
    notes = controller.state.get_notifications()
    assert any(note["message"].startswith(install.FAILED_NOTICE) for note in notes)


def test_an_installer_that_raises_fails_the_same_way(controller, make):
    def broken(*, on_line, cancelled):
        raise RuntimeError("no driver")

    vm, _dialogs = make(broken)
    vm.open()
    controller.events.poll()

    assert vm.property("phase") == "failed"
    assert vm.property("errorText") == "RuntimeError: no driver"


# 8
def test_cancel_sets_the_flag_and_ends_as_cancelled(controller, make):
    controller.worker.inline = False
    stream = Stream(lines=["Downloading Firefox", "| 10%"])
    vm, _dialogs = make(stream)
    vm.open()

    vm.cancel()

    assert vm.property("phase") == "cancelling"
    assert vm.property("closeLabel") == "Cancelling…"
    controller.worker.jobs_submitted.pop()()
    controller.events.poll()
    assert vm.property("phase") == "cancelled"
    assert vm.property("stepText") == install.CANCELLED
    assert vm.property("log") == ""
    assert _toasts(controller) == []
    # Nothing to cancel any more.
    vm.cancel()
    assert vm.property("phase") == "cancelled"


# 9
def test_the_dialog_cannot_be_closed_while_running(controller, make):
    controller.worker.inline = False
    vm, dialogs = make(Stream())
    vm.open()

    vm.close_dialog()
    assert dialogs.depth == 1
    vm.cancel()
    vm.close_dialog()
    assert dialogs.depth == 1

    controller.worker.jobs_submitted.pop()()
    controller.events.poll()
    vm.close_dialog()
    assert dialogs.depth == 0


# 10
@pytest.mark.parametrize("probe, installed, text", [
    (Probe(OK_PROBE), True, install.INSTALLED_TEXT),
    (Probe(MISSING_PROBE), False, install.MISSING_TEXT),
    (Probe(error=RuntimeError("driver")), None, install.UNKNOWN_TEXT),
])
def test_probe_once_sets_the_status_once(controller, make, probe, installed, text):
    vm, _dialogs = make(probe=probe)

    vm.probe_once()
    controller.events.poll()
    vm.probe_once()
    controller.events.poll()

    assert probe.calls == 1
    assert vm.property("installed") is installed
    assert vm.property("statusText") == text


def test_the_probe_keeps_its_whole_result_and_says_when_it_is_in(controller, make):
    """The About tab shares the probe: its whole result, or an empty one
    when it failed."""
    vm, _dialogs = make(probe=Probe(OK_PROBE))
    seen = []
    vm.probed.connect(lambda: seen.append(vm.checks()))
    assert vm.checks() is None

    vm.probe_once()
    controller.events.poll()

    assert seen == [OK_PROBE] and vm.checks() == OK_PROBE
    failed, _dialogs = make(probe=Probe(error=RuntimeError("driver gone")))
    failed.probed.connect(lambda: seen.append(failed.checks()))
    failed.probe_once()
    controller.events.poll()
    assert seen[-1] == {} and failed.checks() == {}


def test_an_install_that_ended_wins_over_a_late_probe(controller, make):
    controller.worker.inline = False
    vm, _dialogs = make(Stream(), Probe(MISSING_PROBE))
    vm.probe_once()
    probe_job = controller.worker.jobs_submitted.pop()
    vm.open()
    controller.worker.jobs_submitted.pop()()
    controller.events.poll()
    assert vm.property("installed") is True

    probe_job()
    controller.events.poll()

    assert vm.property("installed") is True


# 11
def test_close_cancels_a_running_install_and_drops_late_lines(controller, make):
    controller.worker.inline = False
    seen = []

    def stream(*, on_line, cancelled):
        on_line("Downloading Firefox")
        seen.append(cancelled())
        return False, "cancelled by user"

    vm, _dialogs = make(stream)
    vm.open()
    job = controller.worker.jobs_submitted.pop()

    vm.close()
    job()
    controller.events.poll()

    assert seen == [True]
    assert vm.property("log") == ""
    assert vm.property("phase") == "running"
    assert _toasts(controller) == []


def test_without_a_controller_nothing_runs(qapp):
    vm = BrowserInstallViewModel(None, Dialogs(), stream=Stream(), probe=Probe(OK_PROBE))
    vm.open()
    vm.probe_once()
    assert vm.property("phase") == "idle" and vm.property("installed") is None
    vm.close()


def test_the_view_model_goes_with_its_last_reference(controller):
    dialogs = Dialogs()
    vm = BrowserInstallViewModel(controller, dialogs, stream=Stream(), probe=Probe(OK_PROBE))
    vm.open()
    controller.events.poll()
    vm.close_dialog()
    vm.close()
    ref = weakref.ref(vm)
    del vm
    gc.collect()
    assert ref() is None


# S43: how the run ended, for the first-run question.
def test_outcome_failure_and_dialog_closed(controller, make):
    error = "[pip] exit 1: no space left on device\nTraceback"
    stream = Stream(result=(False, error))
    vm, dialogs = make(stream)
    closed = []
    vm.dialogClosed.connect(lambda: closed.append(vm.outcome()))
    assert (vm.outcome(), vm.failure(), vm.is_installed()) == ("", "", None)

    vm.open()
    controller.events.poll()
    assert (vm.outcome(), vm.failure()) == ("failed", error)
    vm.close_dialog()
    assert closed == ["failed"] and dialogs.depth == 0

    stream.result = (True, "")
    vm.open()
    assert vm.outcome() == "" and vm.failure() == ""
    controller.events.poll()
    vm.close_dialog()
    assert closed == ["failed", "done"]
    assert vm.is_installed() is True


def test_outcome_after_a_cancel(controller, make):
    controller.worker.inline = False
    vm, _dialogs = make(Stream(lines=["Downloading Firefox"]))
    vm.open()
    vm.cancel()
    controller.worker.jobs_submitted.pop()()
    controller.events.poll()
    assert (vm.outcome(), vm.failure()) == ("cancelled", "")


# S43 D10: found later, the skipped question is forgotten.
@pytest.mark.parametrize("probe, skipped", [
    (Probe(OK_PROBE), False),
    (Probe(MISSING_PROBE), True),
    (Probe(error=RuntimeError("driver")), True),
])
def test_a_probe_that_finds_the_components_forgets_the_skip(controller, make, probe,
                                                            skipped):
    from memanga.config import Config

    controller.config.set(install.SKIP_KEY, True)
    controller.config.save()
    vm, _dialogs = make(probe=probe)

    vm.probe_once()
    controller.events.poll()

    assert bool(controller.config.get(install.SKIP_KEY)) is skipped
    assert bool(Config(controller.config.config_dir).get(install.SKIP_KEY)) is skipped
