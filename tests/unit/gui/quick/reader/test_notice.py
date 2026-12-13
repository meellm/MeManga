"""The reader's short notice: its text, its time, a newer notice
replacing it, and its timer's slot (a fake timer the test fires)."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

from memanga.gui.quick.reader import notice as notice_module
from memanga.gui.quick.reader.notice import NOTICE_MS, Notice


class FakeTimer(QObject):
    """Records start / stop and the interval; ``fire`` runs the slot."""

    timeout = Signal()

    def __init__(self):
        super().__init__()
        self.active = False
        self.interval = None
        self.single = None
        self.starts = 0

    def setSingleShot(self, single):  # noqa: N802 (QTimer's name)
        self.single = single

    def setInterval(self, ms):  # noqa: N802 (QTimer's name)
        self.interval = ms

    def start(self):
        self.active = True
        self.starts += 1

    def stop(self):
        self.active = False

    def fire(self):
        self.active = False
        self.timeout.emit()


def _notice(qapp):
    timer = FakeTimer()
    notice = Notice(timer=timer)
    seen = []
    notice.changed.connect(lambda: seen.append(notice.text))
    return notice, timer, seen


# 4
def test_a_notice_shows_for_its_time_and_is_replaced(qapp):
    notice, timer, seen = _notice(qapp)
    assert NOTICE_MS == 2000 and timer.single is True
    assert notice.text == ""
    notice.show("Right to left")
    assert (notice.text, timer.interval, timer.active) == ("Right to left", 2000, True)
    notice.show("Saved as default")
    assert notice.text == "Saved as default" and timer.starts == 2
    notice.show("Reset to default", 5000)
    assert timer.interval == 5000
    timer.fire()
    assert notice.text == ""
    assert seen == ["Right to left", "Saved as default", "Reset to default", ""]


def test_hide_stops_the_time(qapp):
    notice, timer, seen = _notice(qapp)
    notice.show("Left to right")
    notice.hide()
    assert notice.text == "" and timer.active is False
    notice.hide()
    assert seen == ["Left to right", ""]


def test_an_error_in_the_timers_slot_is_logged(qapp, monkeypatch, caplog):
    notice, timer, _seen = _notice(qapp)

    def broken():
        raise RuntimeError("no notice")

    monkeypatch.setattr(notice, "hide", broken)
    with caplog.at_level(logging.ERROR, logger=notice_module.__name__):
        timer.fire()
    assert any("could not be hidden" in r.getMessage() for r in caplog.records)
