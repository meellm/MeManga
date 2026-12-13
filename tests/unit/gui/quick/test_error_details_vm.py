"""The error details view-model (``App.errorDetails``, S26: NT03): masked
text and summary, the notice of a partial error, Copy / Copied, and one
dialog however often it is shown. Ports the dialog tests of
``components/test_error_details.py`` (the summary helpers are covered in
``test_errors.py``).

The copy timer is a FakeTimer: the test fires it, nothing waits on real
time."""

from __future__ import annotations

import weakref
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from memanga.gui.quick.core.dialogs import Dialogs


class FakeTimer(QObject):
    timeout = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ms = 0
        self._single = False
        self._active = False

    def setSingleShot(self, single):
        self._single = bool(single)

    def setInterval(self, ms):
        self._ms = int(ms)

    def interval(self):
        return self._ms

    def start(self):
        self._active = True

    def stop(self):
        self._active = False

    def isActive(self):
        return self._active

    def fire(self):
        assert self._active, "the timer is not running"
        if self._single:
            self._active = False
        self.timeout.emit()


class Clipboard:
    def __init__(self):
        self.texts = []

    def setText(self, text):
        self.texts.append(text)


def _made(dialogs=None):
    from memanga.gui.quick.viewmodels.error_details import ErrorDetailsViewModel

    clipboard = Clipboard()
    vm = ErrorDetailsViewModel(dialogs if dialogs is not None else Dialogs(),
                               clipboard=clipboard, timers=FakeTimer)
    return vm, clipboard


# 21
def test_text_and_summary_are_masked(qapp):
    home = str(Path.home())
    vm, _clipboard = _made()
    vm.show(f"OSError: {home}/MeManga/state.json is locked; ask reader@example.com",
            summary=f"Saving failed for reader@example.com in {home}/MeManga")
    assert home not in vm.text and home not in vm.summary
    assert "reader@" not in vm.text and "reader@" not in vm.summary
    assert "~/MeManga/state.json is locked" in vm.text
    assert "***@example.com" in vm.text
    assert (vm.title, vm.notice, vm.textName) == ("Error details", "", "Full error details")
    vm.close()


def test_only_an_error_is_titled_error_details(qapp):
    from memanga.gui.quick.viewmodels.error_details import title_for

    assert title_for("error") == "Error details"
    assert [title_for(kind) for kind in ("download", "system", "check", "", None)] == [
        "Details"] * 5
    vm, _clipboard = _made()
    vm.show("Saved as CBZ", title=title_for("download"))
    assert vm.title == "Details"
    vm.show("Traceback", title=title_for("error"))
    assert vm.title == "Error details"
    vm.close()


# 22
def test_incomplete_details_carry_the_notice(qapp):
    vm, _clipboard = _made()
    vm.show("first part", complete=False, total_chars=250_000)
    assert vm.notice == ("Only the first part of this error is shown: it was 250,000 "
                         "characters long and the rest was not kept.")
    assert vm.textName == "Partial error details"
    vm.show("first part", complete=False)
    assert vm.notice != "" and "250,000" not in vm.notice
    vm.show("first part", complete=False, total_chars=9, notice="Shortened by the site.")
    assert vm.notice == "Shortened by the site."
    vm.show("whole")
    assert (vm.notice, vm.textName) == ("", "Full error details")
    vm.close()


# 23
def test_copy_puts_the_masked_text_on_the_clipboard_and_says_copied_for_a_while(qapp):
    home = str(Path.home())
    vm, clipboard = _made()
    said = []
    vm.announced.connect(said.append)
    vm.show(f"failed in {home}/MeManga")
    assert vm.copyLabel == "Copy details"
    vm.copy()
    assert clipboard.texts == ["failed in ~/MeManga"]
    assert vm.copyLabel == "Copied"
    assert said == ["Copied"]
    timer = vm._copied_timer
    assert timer.interval() == 1500
    vm.copy()  # restarts the timer
    timer.fire()
    assert vm.copyLabel == "Copy details"
    vm.close()


# 24
def test_show_again_replaces_the_content_without_a_second_dialog(qapp):
    dialogs = Dialogs()
    vm, _clipboard = _made(dialogs)
    vm.show("first error", summary="one")
    assert (dialogs.kind, dialogs.depth) == ("errorDetails", 1)
    vm.copy()
    vm.show("second error", summary="two")
    assert (dialogs.kind, dialogs.depth) == ("errorDetails", 1)
    assert (vm.text, vm.summary, vm.copyLabel) == ("second error", "two", "Copy details")
    dialogs.reject(dialogs.serial)
    assert dialogs.depth == 0
    assert not vm._copied_timer.isActive()
    vm.show("third error")
    assert (dialogs.kind, dialogs.depth) == ("errorDetails", 1)
    dialogs.close_all()
    vm.close()


def test_closing_the_dialog_stops_the_copied_label(qapp):
    dialogs = Dialogs()
    vm, _clipboard = _made(dialogs)
    vm.show("an error")
    vm.copy()
    dialogs.accept(dialogs.serial)
    assert vm.copyLabel == "Copy details"
    assert not vm._copied_timer.isActive()
    vm.close()


def test_a_dropped_view_model_goes_with_its_last_reference(qapp):
    """The open dialog holds only a weak call back: dropping the view-model
    frees it at once, and closing the dialog afterwards does nothing."""
    import gc

    dialogs = Dialogs()
    gc.disable()
    try:
        vm, _clipboard = _made(dialogs)
        vm.show("an error")
        vm.copy()
        vm.close()
        gone = weakref.ref(vm)
        del vm
        assert gone() is None
        dialogs.close_all()
    finally:
        gc.enable()
