"""Closing the window: the close flow
over a fake controller, the real dialog stack and fake timers, and the
controller's close helpers. Ported from
`tests/unit/gui/test_app_close_downloads.py` and the close cases of the
reader-settings and state-save tests that go through `_close_window`."""

from __future__ import annotations

import importlib
import logging
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from memanga.config import Config
from memanga.gui.quick.core import close as close_mod
from memanga.gui.quick.core.close import (
    ALLOWED, ASKING_DOWNLOADS, ASKING_DRAFT, ASKING_SETTINGS, ASKING_STATE, DRAFT_TEXT, IDLE,
    SAVING, SAVING_TEXT, WAIT_KIND, WAITING, CloseFlow, last_save_text, settings_text, state_text)
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.workers import close_downloads_text, closing_wait_text
from memanga.state import State

NO_WORK = {"running": 0, "waiting": 0, "held": 0, "paused": False, "listing": 0,
           "stopped": False}
SAVED = ["download work", "save settings", "save position", "save state", "stop downloads",
         "close dialogs", "settled?"]


class FakeTimer(QObject):
    """A QTimer stand-in (the flow's child, as the real one): ``fire()``
    sends ``timeout`` as the real timer would."""

    timeout = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ms = -1
        self._single = False
        self._active = False

    def setSingleShot(self, single):
        self._single = bool(single)

    def isSingleShot(self):
        return self._single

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


def _next(answers):
    """The next answer; the last one repeats."""
    return answers.pop(0) if len(answers) > 1 else answers[0]


class Saver:
    """A config or a state: ``flush_pending`` records ``name`` and answers
    from ``answers`` (an exception is raised), once ``held`` is set."""

    def __init__(self, calls, name, path):
        self.calls = calls
        self.name = name
        self.answers = [True]
        self.load_error = None
        self.held = None
        self.config_path = self.state_path = path

    def flush_pending(self, timeout):
        self.calls.append(self.name)
        assert self.held is None or self.held.wait(timeout)
        answer = _next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeController:
    """What the flow uses of the controller, recorded in ``calls``."""

    def __init__(self):
        self.calls = []
        self.config = Saver(self.calls, "save settings", "settings.yaml")
        self.state = Saver(self.calls, "save state", "state.json")
        self.counts = dict(NO_WORK)
        self.jobs = [(0, 0)]
        self.settled = [True]
        self.closing = False
        self.worker = SimpleNamespace(stop_downloads=self._stop)

    def _stop(self):
        self.calls.append("stop downloads")

    def download_work(self):
        self.calls.append("download work")
        return dict(self.counts)

    def owned_settled(self):
        self.calls.append("settled?")
        return _next(self.settled)

    def owned_jobs(self):
        return _next(self.jobs)


class RecordingDialogs(Dialogs):
    """The real stack; ``close_all`` and ``open`` are recorded too."""

    def __init__(self, calls):
        super().__init__()
        self.calls = calls

    def close_all(self):
        self.calls.append("close dialogs")
        super().close_all()

    def open(self, kind, on_close=None):
        self.calls.append("open " + kind)
        return super().open(kind, on_close)


@pytest.fixture
def made(qapp):
    controller = FakeController()
    dialogs = RecordingDialogs(controller.calls)
    timers = []

    def make(parent):
        timer = FakeTimer(parent)
        timers.append(timer)
        return timer

    flow = CloseFlow(controller, dialogs,
                     save_reading_position=lambda: controller.calls.append("save position"),
                     close_window=lambda: controller.calls.append("close window"),
                     settings_draft_dirty=lambda: found.dirty,
                     open_settings=lambda: controller.calls.append("open settings"),
                     timers=make)
    tick, closer = timers
    found = SimpleNamespace(flow=flow, controller=controller, dialogs=dialogs,
                            calls=controller.calls, tick=tick, closer=closer, dirty=False)
    return found


def _state(made):
    return made.flow.property("state")


def _answer(made, close):
    """Answers the question on top: its closing button, or the keeping one."""
    dialogs = made.dialogs
    assert dialogs.kind == "confirm"
    (dialogs.accept if close else dialogs.reject)(dialogs.serial)


def _question(made):
    d = made.dialogs
    return (d.confirmTitle, d.confirmMessage, d.cancelLabel, d.confirmLabel, d.confirmDanger,
            d.confirmIsDefault)


# 1, 11
def test_nothing_running_closes_on_the_first_request(made):
    assert (made.tick.interval(), made.tick.isSingleShot()) == (100, False)
    assert (made.closer.interval(), made.closer.isSingleShot()) == (0, True)
    assert made.flow.request() is True
    assert _state(made) == ALLOWED
    assert made.calls == SAVED
    assert made.controller.closing is True
    assert made.dialogs.depth == 0
    # The answer closes the window: it is not closed a second time.
    assert not made.closer.isActive() and not made.tick.isActive()
    assert made.flow.request() is True
    assert made.calls == SAVED


def test_after_a_question_the_window_is_closed_again_once(made):
    made.controller.counts["running"] = 1
    assert made.flow.request() is False
    _answer(made, close=True)
    # Once the handler that answered returned.
    assert made.closer.isActive() and "close window" not in made.calls
    made.closer.fire()
    assert made.calls.count("close window") == 1
    assert made.flow.request() is True
    assert made.calls.count("close window") == 1


# 2
@pytest.mark.parametrize("counts", [
    {"running": 2},
    {"waiting": 3},
    {"listing": 1},
    {"running": 1, "waiting": 4, "held": 2, "paused": True},
])
def test_download_work_is_asked_about_with_its_counts(made, counts):
    made.controller.counts.update(counts)
    assert made.flow.request() is False
    assert _state(made) == ASKING_DOWNLOADS
    expected = close_downloads_text(dict(NO_WORK, **counts))
    assert _question(made) == ("MeManga", expected, "Keep downloading", "Stop and close",
                               True, False)
    assert made.calls == ["download work"]
    _answer(made, close=True)
    assert _state(made) == ALLOWED
    assert made.calls == SAVED


def test_a_stopped_worker_is_not_asked_about(made):
    made.controller.counts.update(running=2, waiting=1, stopped=True)
    made.flow.request()
    assert _state(made) == ALLOWED
    assert made.calls == SAVED


def test_the_texts_name_both_waiting_and_held(made):
    text = close_downloads_text(dict(NO_WORK, running=1, waiting=4, held=2, paused=True))
    assert text.startswith("1 chapter is downloading and 4 are waiting. 2 of the "
                           "waiting ones are held because a source asked to wait. "
                           "Downloads are paused.")


# 3
def test_keep_downloading_leaves_everything_as_it_was(made):
    made.controller.counts["running"] = 1
    made.flow.request()
    _answer(made, close=False)
    assert _state(made) == IDLE
    assert made.calls == ["download work"]
    assert made.controller.closing is False
    assert not made.closer.isActive() and not made.tick.isActive()


# The question follows the queue while it is open.
def test_the_downloads_question_shows_the_counts_there_are_now(made):
    made.controller.counts.update(running=1, waiting=2)
    made.flow.request()
    serial = made.dialogs.serial
    changes = []
    made.dialogs.changed.connect(lambda: changes.append(1))
    made.tick.fire()
    assert changes == []
    made.controller.counts.update(waiting=0)
    made.tick.fire()
    assert changes == [1]
    assert made.dialogs.confirmMessage == close_downloads_text(dict(NO_WORK, running=1))
    assert (made.dialogs.serial, _state(made)) == (serial, ASKING_DOWNLOADS)


def test_the_question_goes_and_the_close_goes_on_when_the_downloads_end(made):
    made.controller.counts["running"] = 1
    assert made.flow.request() is False
    made.controller.counts["running"] = 0
    made.calls.clear()
    made.tick.fire()
    assert (_state(made), made.dialogs.depth) == (ALLOWED, 0)
    assert made.calls == SAVED
    assert not made.tick.isActive()
    made.closer.fire()
    assert made.calls[-1] == "close window"


def test_the_next_question_comes_after_the_withdrawn_one(made):
    made.controller.counts["running"] = 1
    made.controller.config.answers = [False]
    made.flow.request()
    made.controller.counts["running"] = 0
    made.tick.fire()
    assert (_state(made), made.dialogs.depth) == (ASKING_SETTINGS, 1)
    assert made.dialogs.confirmMessage == settings_text("settings.yaml")
    assert not made.tick.isActive()


def test_a_failed_read_leaves_the_question_to_the_user(made, caplog):
    def broken():
        raise RuntimeError("boom")

    made.controller.counts["running"] = 1
    made.flow.request()
    made.controller.download_work = broken
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        made.tick.fire()
    assert (_state(made), made.dialogs.depth) == (ASKING_DOWNLOADS, 1)
    assert not made.tick.isActive()
    _answer(made, close=False)
    assert _state(made) == IDLE


# Changes on the Settings page that are not saved.
def test_a_settings_draft_is_asked_about_first_and_keeping_opens_it(made):
    made.dirty = True
    made.controller.counts["running"] = 1
    assert made.flow.request() is False
    assert _state(made) == ASKING_DRAFT
    assert _question(made) == ("MeManga", DRAFT_TEXT, "Keep MeManga open",
                               "Close without saving", True, False)
    assert made.calls == []
    _answer(made, close=False)
    assert _state(made) == IDLE
    assert made.calls == ["open settings"]
    assert made.controller.closing is False


def test_closing_without_the_draft_goes_on_to_the_downloads(made):
    made.dirty = True
    made.controller.counts["running"] = 1
    made.flow.request()
    _answer(made, close=True)
    assert _state(made) == ASKING_DOWNLOADS
    _answer(made, close=True)
    assert _state(made) == ALLOWED
    assert made.calls == SAVED
    assert made.flow.state_left_unsaved is False


# What a report of a close can be read from.
def test_each_step_is_logged(made, caplog):
    controller = made.controller
    made.dirty = True
    controller.counts.update(running=1, waiting=2)
    controller.config.answers = [False]
    controller.state.answers = [False]
    controller.settled = [False, True]
    controller.jobs = [(2, 1)]
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        made.flow.request()
        _answer(made, close=False)
        made.flow.request()
        made.flow.request()
        for _ in range(4):
            _answer(made, close=True)
        made.tick.fire()
    draft = "Close: asking about unsaved settings"
    assert [r.getMessage() for r in caplog.records] == [
        "Close requested (idle)", draft, "Close: kept open",
        "Close requested (idle)", draft, "Close requested (asking_draft)",
        "Close: asking about downloads (1 running, 2 waiting, 0 listing)",
        "Close: asking, the settings could not be saved",
        "Close: asking, the library state could not be saved",
        "Close: waiting for 3", "Close: allowed"]


def test_a_close_that_asks_nothing_says_so_in_the_log(made, caplog):
    made.controller.counts.update(running=1, stopped=True)
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        made.flow.request()
    assert [r.getMessage() for r in caplog.records] == [
        "Close requested (idle)", "Close: no download work (worker stopped: True)",
        "Close: allowed"]


# 4
def test_settings_that_cannot_be_saved_keep_it_open_and_a_new_close_retries(made):
    made.controller.config.answers = [False, True]
    made.flow.request()
    assert _state(made) == ASKING_SETTINGS
    assert _question(made) == ("MeManga", settings_text("settings.yaml"), "Keep MeManga open",
                               "Close without saving", True, False)
    assert "settings.yaml" in made.dialogs.confirmMessage
    _answer(made, close=False)
    assert _state(made) == IDLE
    assert made.calls == ["download work", "save settings"]
    made.flow.request()
    assert _state(made) == ALLOWED
    assert made.calls == ["download work", "save settings"] + SAVED


def test_close_without_saving_the_settings_goes_on_without_asking_again(made):
    made.controller.config.answers = [False]
    made.flow.request()
    _answer(made, close=True)
    assert _state(made) == ALLOWED
    assert made.calls == SAVED
    assert made.flow.state_left_unsaved is False


# 5
def test_a_state_that_cannot_be_saved_asks_and_only_closing_marks_it(made):
    made.controller.state.answers = [False]
    made.flow.request()
    assert _state(made) == ASKING_STATE
    assert _question(made) == ("MeManga", state_text("state.json"), "Keep MeManga open",
                               "Close without saving", True, False)
    _answer(made, close=False)
    assert (_state(made), made.flow.state_left_unsaved) == (IDLE, False)
    assert "stop downloads" not in made.calls
    made.flow.request()
    assert _state(made) == ASKING_STATE
    _answer(made, close=True)
    assert (_state(made), made.flow.state_left_unsaved) == (ALLOWED, True)


def test_a_state_that_did_not_load_is_neither_saved_nor_asked_about(made):
    made.controller.state.load_error = "unreadable"
    made.controller.state.answers = [False]
    made.flow.request()
    assert _state(made) == ALLOWED
    assert "save state" not in made.calls


# 6
def test_the_reading_position_is_saved_between_the_two_saves_once(made):
    made.controller.config.answers = [False]
    made.controller.state.answers = [False]
    made.flow.request()
    assert "save position" not in made.calls
    _answer(made, close=True)
    assert made.calls == ["download work", "save settings", "save position", "save state"]
    _answer(made, close=True)
    assert made.calls.count("save position") == 1


# 7
def test_a_request_while_the_flow_runs_changes_nothing(made):
    made.dirty = True
    made.controller.counts["running"] = 1
    made.controller.config.answers = [False]
    made.controller.state.answers = [False]
    made.controller.settled = [False]
    made.flow.request()
    for expected in (ASKING_DRAFT, ASKING_DOWNLOADS, ASKING_SETTINGS, ASKING_STATE):
        assert _state(made) == expected
        before, serial, depth = list(made.calls), made.dialogs.serial, made.dialogs.depth
        assert made.flow.request() is False
        assert (made.calls, made.dialogs.serial, made.dialogs.depth) == (before, serial, depth)
        _answer(made, close=True)
    assert _state(made) == WAITING
    before = list(made.calls)
    assert made.flow.request() is False
    assert made.calls == before and made.dialogs.kind == WAIT_KIND


# 8, 9
def test_the_wait_follows_the_work_and_ends_with_it(made):
    controller = made.controller
    controller.settled = [False, False, True]
    controller.jobs = [(2, 1), (1, 0)]
    made.flow.request()
    assert _state(made) == WAITING
    assert made.calls.index("close dialogs") < made.calls.index("open " + WAIT_KIND)
    assert made.dialogs.kind == WAIT_KIND
    assert made.flow.property("waitText") == closing_wait_text(2, 1)
    assert made.tick.isActive() and not made.closer.isActive()
    made.tick.fire()
    assert made.flow.property("waitText") == closing_wait_text(1, 0)
    assert made.dialogs.kind == WAIT_KIND
    made.tick.fire()
    assert (_state(made), made.dialogs.depth) == (ALLOWED, 0)
    assert not made.tick.isActive() and made.closer.isActive()
    made.closer.fire()
    assert made.calls[-1] == "close window"


def test_no_wait_is_shown_when_the_work_has_ended(made):
    made.flow.request()
    assert "open " + WAIT_KIND not in made.calls
    assert not made.tick.isActive()


def test_a_wait_closed_from_elsewhere_still_ends(made):
    made.controller.settled = [False, True]
    made.flow.request()
    made.dialogs.close_all()
    made.tick.fire()
    assert _state(made) == ALLOWED and made.dialogs.depth == 0


def test_the_question_stacks_on_an_open_dialog_which_closes_before_the_wait(made):
    closed = []
    made.dialogs.open("edit", on_close=lambda: closed.append("edit"))
    made.controller.counts["waiting"] = 2
    made.flow.request()
    assert (made.dialogs.depth, made.dialogs.kind) == (2, "confirm")
    _answer(made, close=True)
    assert closed == ["edit"]
    assert made.dialogs.depth == 0


# 10
def test_a_step_that_raises_is_logged_and_the_close_goes_on(made, caplog):
    def broken():
        raise RuntimeError("boom")

    controller = made.controller
    controller.download_work = broken
    controller.owned_settled = broken
    controller.worker.stop_downloads = broken
    made.flow._save_reading_position = broken
    made.flow._close_window = broken
    made.dirty = True  # a question, so the window is closed again after it
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert made.flow.request() is False
        _answer(made, close=True)
        made.closer.fire()
    assert _state(made) == ALLOWED
    failed = [r.getMessage() for r in caplog.records]
    for what in ("reading the downloads", "saving the reading position",
                 "stopping the downloads", "waiting for the work", "closing the window"):
        assert f"Closing: {what} failed" in failed


SAVES = [("config", ASKING_SETTINGS), ("state", ASKING_STATE)]


@pytest.fixture
def slow(made, monkeypatch):
    """Both saves held until ``slow(name)`` lets one end."""
    monkeypatch.setattr(close_mod, "SAVE_SHOWN_AFTER_S", 0)
    savers = {"config": made.controller.config, "state": made.controller.state}
    for saver in savers.values():
        saver.held = threading.Event()

    def end(name):
        savers[name].held.set()
        _tick_until(made, lambda: made.calls.count("save state")
                    if name == "config" else _state(made) != SAVING)

    yield end
    for saver in savers.values():
        saver.held.set()


def _tick_until(made, done):
    """Ticks after each save that ended, until ``done()`` or a question."""
    for _ in SAVES:
        if done() or made.dialogs.kind == "confirm":
            return
        for thread in threading.enumerate():
            if thread.name == "memanga-close-save":
                thread.join(10)
        made.tick.fire()


def test_slow_saves_are_waited_for_in_one_dialog_and_ask_nothing(made, slow):
    made.dialogs.open("edit")
    assert made.flow.request() is False
    serial = made.dialogs.serial
    assert (_state(made), made.dialogs.kind, made.flow.property("waitText")) == (
        SAVING, WAIT_KIND, SAVING_TEXT)
    made.tick.fire()
    assert made.flow.request() is False
    assert made.calls.count("save settings") == 1 and "save state" not in made.calls
    slow("config")
    assert (_state(made), made.dialogs.serial) == (SAVING, serial)
    assert made.controller.closing is False
    slow("state")
    assert (_state(made), made.dialogs.depth) == (ALLOWED, 0)
    assert made.flow.state_left_unsaved is False
    assert made.calls.count("open " + WAIT_KIND) == 1
    made.closer.fire()
    assert made.calls[-1] == "close window"


@pytest.mark.parametrize("answer", [False, OSError("disk")])
@pytest.mark.parametrize("name, asking", SAVES)
def test_a_slow_save_that_fails_in_the_end_asks(made, slow, name, asking, answer):
    getattr(made.controller, name).answers = [answer]
    made.flow.request()
    slow("config")
    if name == "state":
        slow("state")
    assert (_state(made), made.dialogs.depth, made.dialogs.cancelLabel) == (
        asking, 1, "Keep MeManga open")
    _answer(made, close=False)
    assert (_state(made), made.dialogs.depth, made.controller.closing) == (IDLE, 0, False)
    assert "stop downloads" not in made.calls and not made.tick.isActive()
    before = made.calls.count("save settings")
    made.flow.request()
    _tick_until(made, lambda: False)
    assert made.calls.count("save settings") == before + 1
    _answer(made, close=True)
    slow("state")
    assert _state(made) == ALLOWED
    assert made.flow.state_left_unsaved is (name == "state")


@pytest.mark.parametrize("name, asking", SAVES)
def test_a_save_that_raises_or_cannot_start_asks(made, monkeypatch, name, asking):
    getattr(made.controller, name).answers = [OSError("disk")]
    made.flow.request()
    assert _state(made) == asking
    _answer(made, close=False)
    real = close_mod._Save.start
    what = {"config": "saving the settings", "state": "saving the state"}[name]
    getattr(made.controller, name).answers = [True]

    def start(save):
        if save._what == what:
            raise RuntimeError("can't start new thread")
        real(save)

    monkeypatch.setattr(close_mod._Save, "start", start)
    made.flow.request()
    assert _state(made) == asking


def test_a_dialog_opened_over_the_wait_stays_when_a_save_fails(made, slow):
    made.controller.config.answers = [False]
    made.flow.request()
    made.dialogs.open("edit")
    slow("config")
    assert (_state(made), made.dialogs.depth) == (ASKING_SETTINGS, 2)
    _answer(made, close=False)
    assert (made.dialogs.kind, made.dialogs.depth) == ("edit", 1)


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("name, asking", SAVES)
def test_the_real_files_on_a_slow_disk(made, config, state, monkeypatch, name, asking, fails):
    monkeypatch.setattr(close_mod, "SAVE_SHOWN_AFTER_S", 0)
    assert config.flush_pending() and state.flush_pending()
    module = importlib.import_module(f"memanga.{name}")
    real, disk = module.atomic_write_text, threading.Event()

    def write(*args, **kwargs):
        assert disk.wait(10)
        if fails:
            raise OSError("No space left on device")
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "atomic_write_text", write)
    made.controller.config, made.controller.state = config, state
    config.set("gui.theme", "changed")
    config.save_later()
    state.mark_chapter_read("M", "1")
    made.flow.request()
    for _ in range(3):
        made.tick.fire()
    assert _state(made) == SAVING
    disk.set()
    _tick_until(made, lambda: _state(made) == ALLOWED)
    assert _state(made) == (asking if fails else ALLOWED)
    if fails:
        _answer(made, close=False)
        assert made.controller.closing is False and state.is_chapter_read("M", "1")
        monkeypatch.setattr(module, "atomic_write_text", real)
        made.flow.request()
        _tick_until(made, lambda: _state(made) == ALLOWED)
    assert Config(config_dir=config.config_dir).get("gui.theme") == "changed"
    assert State(config_dir=state.config_dir).is_chapter_read("M", "1")


def _flow_with(made, *stop_work):
    calls = made.calls
    return CloseFlow(made.controller, made.dialogs,
                     save_reading_position=lambda: calls.append("save position"),
                     close_window=lambda: calls.append("close window"),
                     stop_work=stop_work, timers=lambda parent: FakeTimer(parent))


def test_the_online_chapters_stop_before_the_work_is_waited_for(made):
    flow = _flow_with(made, lambda: made.calls.append("stop online"),
                      lambda: made.calls.append("stop more"))
    made.controller.settled = [False, True]
    assert flow.request() is False
    calls = made.calls
    assert calls.index("stop downloads") < calls.index("stop online") < calls.index(
        "stop more") < calls.index("settled?")
    assert calls.count("stop online") == 1


def test_a_stop_that_raises_does_not_stop_the_close(made, caplog):
    def broken():
        raise RuntimeError("boom")

    flow = _flow_with(made, broken, lambda: made.calls.append("stop more"))
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert flow.request() is True
    assert flow.property("state") == ALLOWED
    assert "stop more" in made.calls and "settled?" in made.calls
    assert "Closing: stopping the online chapters failed" in [
        r.getMessage() for r in caplog.records]


def test_a_question_that_cannot_be_asked_goes_on(made, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("no dialogs")

    made.controller.counts["running"] = 1
    monkeypatch.setattr(made.dialogs, "confirm", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert made.flow.request() is True
    assert _state(made) == ALLOWED
    assert not made.tick.isActive()
    assert "Closing: asking failed" in [r.getMessage() for r in caplog.records]


def test_a_tick_after_the_wait_stops_its_timer(made):
    made.tick.start()
    made.tick.fire()
    assert not made.tick.isActive() and _state(made) == IDLE


# The final message (shown by the launcher)
def test_the_last_save_texts():
    chosen = last_save_text("state.json", left_unsaved=True, remove_after_read=True,
                            trash_name="Trash", late=0)
    assert chosen == ("Your latest library and reading changes could not be saved to "
                      "state.json. MeManga closes now, as you chose; those changes may be lost.")
    plain = last_save_text("state.json", left_unsaved=False, remove_after_read=False,
                           trash_name="Trash", late=0)
    assert plain == ("The last changes could not be saved to state.json. MeManga closes now; "
                     "the library and reading changes made before closing were saved, but not "
                     "those made while closing.")
    removal = last_save_text("state.json", left_unsaved=False, remove_after_read=True,
                             trash_name="Recycle Bin", late=2)
    assert "moved to the Recycle Bin while closing" in removal
    assert removal.endswith(" 2 chapters finished downloading while closing; their files "
                            "are saved, but that could not be recorded, so MeManga may "
                            "download them again.")
    one = last_save_text("state.json", left_unsaved=False, remove_after_read=False,
                         trash_name="Trash", late=1)
    assert one.endswith(" 1 chapter finished downloading while closing; its file is "
                        "saved, but that could not be recorded, so MeManga may "
                        "download it again.")


def test_the_module_texts_and_labels():
    assert (close_mod.KEEP_DOWNLOADING_LABEL, close_mod.STOP_AND_CLOSE_LABEL,
            close_mod.KEEP_OPEN_LABEL, close_mod.CLOSE_UNSAVED_LABEL) == (
        "Keep downloading", "Stop and close", "Keep MeManga open", "Close without saving")
    assert state_text("s.json").startswith(
        "MeManga could not finish saving your latest library and reading changes to s.json:")
    assert settings_text("c.yaml").startswith(
        "MeManga could not finish saving your latest settings to c.yaml.")


# ── the controller's close helpers ─────────────────────────────────

def test_download_work_counts_after_the_published_events(controller, event_bus):
    worker = controller.worker
    worker.counts["listing"] = 1

    def listed(_data=None):
        worker.counts.update(listing=0, waiting=3)

    event_bus.subscribe("listed", listed)
    event_bus.publish("listed", {})
    assert controller.download_work() == dict(NO_WORK, waiting=3)


def test_download_work_keeps_a_listing_added_while_handling(controller, event_bus):
    worker = controller.worker
    rounds = []

    def added(_data=None):
        rounds.append(1)
        worker.counts["listing"] = 1

    event_bus.subscribe("added", added)
    event_bus.publish("added", {})
    assert controller.download_work()["listing"] == 1
    assert rounds == [1]


def test_owned_settled_needs_no_job_and_an_empty_queue(controller, event_bus):
    worker = controller.worker
    worker.jobs = [(1, 0), (0, 2), (0, 0)]
    assert controller.owned_jobs() == (1, 0)
    assert controller.owned_settled() is False
    assert controller.owned_settled() is True
    handled = []
    event_bus.subscribe("late", lambda _data=None: handled.append(1))
    event_bus.publish("late", {})
    assert controller.owned_settled() is True and handled == [1]


def test_a_failed_last_save_is_recorded(controller, state, monkeypatch, caplog):
    assert controller.last_save_failed is False
    monkeypatch.setattr(state, "flush_pending", lambda _timeout=None: False)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        controller.shutdown()
    assert controller.last_save_failed is True


def test_a_good_last_save_is_not_a_failure(controller):
    controller.shutdown()
    assert controller.last_save_failed is False
