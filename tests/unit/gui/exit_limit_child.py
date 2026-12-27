"""Child process of test_exit_limit.py (not a test module).

Usage: python -m tests.unit.gui.exit_limit_child KIND [ARGUMENT]

- "stuck CODE": a pool thread that never ends, then the exit with CODE;
- "stuck-silent CODE": the same in a program without standard output, whose
  error stream cannot be flushed;
- "free": nothing is left running;
- "goes-on": the ``SystemExit`` is caught and the program works on for longer
  than the limit, then ends with a code of its own;
- "late-job FOLDER": a counted job that outlasts the shutdown's wait and
  then changes the state in FOLDER.

A hard end prints "hard end" first.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from memanga.gui import exit_limit

SHORT_S = 0.2
real_exit = os._exit


def told_exit(code: int) -> None:
    os.write(2, b"hard end\n")
    real_exit(code)


class Broken:
    def flush(self) -> None:
        raise OSError("the stream is gone")


def stuck(code: int) -> None:
    ThreadPoolExecutor(1, thread_name_prefix="stuck").submit(threading.Event().wait)
    exit_limit.EXIT_GRACE_S = SHORT_S
    exit_limit.limit_exit(code)


def goes_on() -> None:
    exit_limit.EXIT_GRACE_S = SHORT_S
    try:
        exit_limit.limit_exit(0)
        sys.exit(0)
    except SystemExit:
        threading.Event().wait(SHORT_S * 4)
        print("worked on")
        sys.exit(5)


def late_job(folder: str) -> None:
    from PySide6.QtCore import QCoreApplication

    from memanga.config import Config
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core import controller as controller_mod
    from memanga.gui.workers import BackgroundWorker
    from memanga.state import State

    app = QCoreApplication([])
    state, events = State(folder), EventBus()
    worker = BackgroundWorker(events)
    controller = controller_mod.AppController(config=Config(folder), state=state, events=events, worker=worker,
                                              network=None, trackers=None, toasts=None)
    started, shut_down = threading.Event(), threading.Event()

    def job() -> None:
        started.set()
        shut_down.wait()
        threading.Event().wait(SHORT_S * 4)
        state.mark_chapter_read("Late", "7")

    worker.submit_task(job)
    started.wait()
    controller_mod.SHUTDOWN_WAIT_S = SHORT_S
    controller.shutdown()
    shut_down.set()
    controller.wait_for_jobs()
    app.shutdown()
    exit_limit.EXIT_GRACE_S = SHORT_S
    exit_limit.limit_exit(0)


def main(kind: str, *arguments: str) -> None:
    os._exit = told_exit
    logging.basicConfig(level=logging.INFO)
    if kind == "stuck":
        print("printed before the end")
        stuck(int(arguments[0]))
        sys.exit(int(arguments[0]))
    if kind == "stuck-silent":
        logging.disable()
        sys.stdout, sys.stderr = None, Broken()
        stuck(int(arguments[0]))
        sys.exit(int(arguments[0]))
    if kind == "free":
        exit_limit.limit_exit(3)
        sys.exit(3)
    if kind == "goes-on":
        goes_on()
    if kind == "late-job":
        late_job(*arguments)


if __name__ == "__main__":
    main(*sys.argv[1:])
