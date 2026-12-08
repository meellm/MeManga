"""The self-test deadline: phases are printed, a stopped run never
expires, an expired one names its phase and ends with exit code 1."""

from __future__ import annotations

import threading

from memanga.gui.quick.core.deadline import Deadline, fault_stream


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_phases_are_printed_with_the_time_so_far():
    said, clock = [], Clock()
    deadline = Deadline(60, said.append, exit=lambda code: None, backstop=False, clock=clock)
    deadline.start()
    clock.now = 101.25
    deadline.enter("fonts")
    deadline.stop()
    assert said == ["phase fonts (at 1.2 s)"]
    assert deadline.phase == "fonts"
    assert deadline.expired is False


def test_an_expired_run_names_its_phase_and_exits_with_one():
    said, codes = [], []
    deadline = Deadline(30, said.append, exit=codes.append, backstop=False)
    deadline.enter("engine")
    deadline.expire()
    assert codes == [1]
    assert deadline.expired is True
    assert said[-1] == ("FAIL: no result after 30 s; stuck in phase 'engine'. "
                        "The stacks of every thread follow.")


def test_the_watcher_expires_on_its_own():
    said, ended = [], threading.Event()
    codes = []

    def exit(code):
        codes.append(code)
        ended.set()

    deadline = Deadline(0.05, said.append, exit=exit, backstop=False)
    deadline.start()
    deadline.enter("first frame")
    assert ended.wait(10)
    assert codes == [1]
    assert "stuck in phase 'first frame'" in said[-1]


def test_a_stopped_run_never_expires():
    codes = []
    deadline = Deadline(0.05, lambda text: None, exit=codes.append, backstop=False)
    deadline.start()
    deadline.stop()
    deadline._thread.join(10)
    assert not deadline._thread.is_alive()
    assert codes == [] and deadline.expired is False


def test_the_exit_runs_even_when_printing_fails():
    codes = []

    def say(text):
        raise OSError("closed stream")

    deadline = Deadline(1, say, exit=codes.append, backstop=False)
    try:
        deadline.expire()
    except OSError:
        pass
    assert codes == [1]


def test_fault_stream_skips_streams_without_a_descriptor(monkeypatch):
    import sys

    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", None)
    assert fault_stream() is None
