"""A limit on how long the process may take to end once its window closed.

Python waits at exit for every pool thread. A browser task, a search or a
cover that is still loading could hold the process for a minute after the
window closed, and Python cannot stop a thread.
"""

from __future__ import annotations

import atexit
import logging
import os
import sys
import threading

logger = logging.getLogger(__name__)

EXIT_GRACE_S = 2.0


def limit_exit(code: int) -> None:
    """Once Python starts to end, it has ``EXIT_GRACE_S``; then the process
    ends with ``code``.

    Call it when everything is saved and no job that may write is left:
    whatever still runs then is cut off. The time starts when the main
    thread is done, before Python waits for its threads, so a caller that
    catches the ``SystemExit`` and goes on is not ended. An interpreter
    without that hook waits for its threads as before.
    """
    getattr(threading, "_register_atexit", atexit.register)(_start, code)


def _start(code: int) -> None:
    threading.Thread(target=_end, args=(code,), name="memanga-exit-limit", daemon=True).start()


def _end(code: int) -> None:
    threading.Event().wait(EXIT_GRACE_S)
    try:
        logger.info("Ending without waiting longer for: %s", ", ".join(_still_running()))
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.flush()
    finally:
        os._exit(code)


def _still_running() -> list[str]:
    """The names of the threads Python waits for."""
    main = threading.main_thread()
    return sorted(thread.name for thread in threading.enumerate()
                  if not thread.daemon and thread is not main)
