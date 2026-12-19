"""A deadline for a self-test that must end on its own.

Past the deadline the phase the test was in and the stacks of every
thread are printed, and the process ends with exit code 1. A watcher
thread does that; it needs the interpreter lock, which Qt calls release
while they wait. When the main thread holds the lock anyway, the backstop
(``faulthandler``, which needs no lock) dumps the stacks and ends the
process a little later.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time
from typing import Callable, TextIO

# Seconds the backstop waits after the deadline for the watcher.
BACKSTOP_S = 15.0


def fault_stream() -> TextIO | None:
    """A stream faulthandler can write to (it needs a file descriptor):
    standard error, else standard output, else None (a windowed program
    started without standard handles)."""
    for stream in (sys.stderr, sys.stdout):
        try:
            if stream is not None and stream.fileno() >= 0:
                return stream
        except (AttributeError, OSError, ValueError):
            continue
    return None


class Deadline:
    """Watches a run of named phases; see the module docstring.

    ``say`` prints one line; ``exit`` ends the process (``os._exit`` by
    default: the main thread may be blocked, so nothing waits for it).
    ``backstop`` arms faulthandler's own timer as well; it is process-wide,
    so leave it off where something else uses that timer (a test runner).
    """

    def __init__(self, seconds: float, say: Callable[[str], None], *,
                 exit: Callable[[int], object] = os._exit, backstop: bool = True,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.seconds = float(seconds)
        self._say = say
        self._exit = exit
        self._backstop = backstop
        self._armed = False
        self._clock = clock
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = 0.0
        self.phase = "start"
        self.expired = False

    def start(self) -> None:
        self._started = self._clock()
        self._thread = threading.Thread(target=self._watch, name="memanga-verify-deadline",
                                        daemon=True)
        self._thread.start()
        stream = fault_stream() if self._backstop else None
        if stream is not None:
            try:
                faulthandler.dump_traceback_later(self.seconds + BACKSTOP_S, exit=True,
                                                  file=stream)
                self._armed = True
            except (RuntimeError, ValueError, OSError):
                pass

    def enter(self, phase: str) -> None:
        """The run moved on to ``phase``: say so, with the time so far."""
        with self._lock:
            self.phase = phase
        self._say(f"phase {phase} (at {self._clock() - self._started:.1f} s)")

    def stop(self) -> None:
        """The run ended: nothing happens at the deadline any more."""
        self._done.set()
        if self._armed:
            faulthandler.cancel_dump_traceback_later()
            self._armed = False

    def _watch(self) -> None:
        if not self._done.wait(self.seconds):
            self.expire()

    def expire(self) -> None:
        """The deadline passed: report, dump the stacks and end."""
        with self._lock:
            phase = self.phase
        self.expired = True
        try:
            self._say(f"FAIL: no result after {self.seconds:.0f} s; stuck in phase "
                      f"'{phase}'. The stacks of every thread follow.")
            stream = fault_stream()
            if stream is not None:
                stream.flush()
                faulthandler.dump_traceback(file=stream, all_threads=True)
                stream.flush()
        finally:
            self._exit(1)
