"""The desktop app's ``runtime.log``: one file per session in the config
folder, on every launch and every system.

A start without a terminal has no usable standard streams: none at all in
the Windows windowed build, the null device when macOS or a Linux desktop
starts the app. They are pointed at the log, so what the app, Qt and child
processes write there is kept. A start whose streams go somewhere (a
terminal, a pipe, the journal) keeps them, and the log gets the log
records as well.

:data:`session` is the process's one log, set up through
:func:`memanga.gui._ensure_runtime_log`. Standard library only, and no
import of Qt: the packaged app calls this before anything else.
"""

from __future__ import annotations

import logging
import os
import stat
import sys
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

LOG_NAME = "runtime.log"
# Previous sessions' runtime.log files kept next to the current one.
BACKUPS = 3


def _has_descriptor(stream) -> bool:
    if stream is None:
        return False
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return False
    return isinstance(fd, int) and fd >= 0


def _is_null_device(fd: int) -> bool:
    """Whether ``fd`` is the null device. POSIX only: Windows gives a
    windowed app no streams instead."""
    if os.name != "posix":
        return False
    try:
        mine, null = os.fstat(fd), os.stat(os.devnull)
    except OSError:
        return False
    return stat.S_ISCHR(mine.st_mode) and mine.st_rdev == null.st_rdev


def is_usable(stream) -> bool:
    """Whether something written to ``stream`` can be read by someone."""
    return _has_descriptor(stream) and not _is_null_device(stream.fileno())


def _reserve_std_fds() -> None:
    """Open the null device on any closed descriptor 0, 1 or 2.

    Files opened later (the config directory lock, runtime.log) then get
    descriptors above 2, so pointing the standard handles at the log or
    the null device cannot close them. Issue #226: with descriptor 0
    free, the lock landed on it and the stdin repair dropped the lock, so
    a second launch rotated this session's runtime.log.
    """
    for fd in (0, 1, 2):
        try:
            os.fstat(fd)
            continue
        except OSError:
            pass
        try:
            null = os.open(os.devnull, os.O_RDWR)
        except OSError:
            return
        if null != fd:
            try:
                os.dup2(null, fd)
            except OSError:
                pass
            os.close(null)
        else:
            os.set_inheritable(fd, True)


def _point_std_streams(log, out: bool, err: bool) -> None:
    """Point ``sys.stdout`` (``out``) and/or ``sys.stderr`` (``err``) at
    ``log``.

    Also point the process's OS-level standard handles at the log.
    Playwright's Node driver is a child process: on Windows a windowed
    build leaves the real stdout/stderr handles invalid, and a child that
    inherits those handles — rather than reading ``sys.stderr.fileno()``
    — gets broken ones and the driver fails to start. ``dup2`` makes the
    inherited descriptors valid too.
    """
    if out:
        sys.stdout = log
    if err:
        sys.stderr = log
    try:
        _fd = log.fileno()
        if out:
            os.dup2(_fd, 1)
        if err:
            os.dup2(_fd, 2)
    except (OSError, ValueError, AttributeError):
        pass


def _same_dir(a, b) -> bool:
    return (os.path.normcase(os.path.realpath(a))
            == os.path.normcase(os.path.realpath(b)))


class RuntimeLog:
    """One session's ``runtime.log``: ``file`` (None until it is open), its
    config directory ``dir``, and ``lock``, the lock on that directory
    taken for it. The lock is held until exit (launch_gui() joins it) or
    until launch_gui() switches directories."""

    def __init__(self) -> None:
        self.file = None
        self.dir: Path | None = None
        self.lock = None
        # The log's own handler, when the streams are not the log.
        self.handler: logging.StreamHandler | None = None
        self._repaired: bool | None = None
        self._started = False

    def start(self, config_dir) -> None:
        """Give this session its log, once; a later call changes nothing.

        Streams nobody can read are pointed at the log. When stderr is not
        the log after that, the log records go to both. Without a log file
        (a read-only folder) there is one warning and the app starts. Call
        it after the logging setup, which replaces MeManga's handlers.
        """
        if self._started:
            return
        self._started = True
        config_dir = Path(config_dir)
        self.repair_std_streams(lambda: config_dir)
        if self.file is not None and sys.stderr is self.file:
            return
        if self.file is None:
            try:
                self.open(config_dir)
            except OSError as error:
                logger.warning("No %s in %s: %s", LOG_NAME, config_dir, error)
                return
            self._follow_folder()
        from ..output import add_log_stream
        self.handler = add_log_stream(self.file)

    def repair_std_streams(self, config_dir: Callable[[], Path]) -> bool:
        """Guarantee standard streams backed by a real file descriptor that
        somebody can read.

        A PyInstaller ``console=False`` (windowed) build starts with
        ``sys.stdout`` / ``sys.stderr`` / ``sys.stdin`` set to ``None`` on
        Windows, because there is no attached console. Two things break as
        a direct result:

          1. Any code that treats the stream as a file object — e.g.
             ``sys.stdout.flush()`` in the update-check worker — raises
             ``AttributeError: 'NoneType' object has no attribute 'flush'``.

          2. Playwright launches its Node driver as a child process and
             wires the child's stderr to ``sys.stderr.fileno()``. With
             ``sys.stderr`` set to ``None`` it instead lets the child
             inherit the parent's stderr handle, which does not exist in a
             windowed process.

        macOS (Finder, ``open``) and Linux desktops start an app with the
        null device there: valid, and everything written to it is lost.

        Pointing those streams at ``runtime.log`` in ``config_dir()``
        (asked only when it is needed) restores a valid file descriptor and
        leaves a diagnostic trail for bug reports — log records and
        tracebacks then land in the file instead of vanishing, which is
        what makes a frozen Playwright failure diagnosable at all.

        Returns ``True`` when streams had to be repaired, ``False`` when
        they were already usable (a terminal), so the caller can apply the
        other windowed-only workarounds. The work is done once.
        """
        if self._repaired is not None:
            return self._repaired
        need_out = not is_usable(sys.stdout)
        need_err = not is_usable(sys.stderr)
        # The null device is a fine stdin: it is what the repair gives.
        need_in = not _has_descriptor(sys.stdin)
        self._repaired = need_out or need_err or need_in
        if not self._repaired:
            return False

        # Before opening anything: the repairs below dup2 onto descriptors
        # 0-2, which would silently close a config directory lock opened on
        # a free one of them.
        _reserve_std_fds()

        if need_out or need_err:
            log = None
            try:
                log = self.open(config_dir())
            except OSError:
                # No writable config dir — fall back to the null device.
                # It still provides a valid fd, which is all the Playwright
                # driver needs; the output is simply discarded.
                try:
                    log = open(os.devnull, "w", encoding="utf-8")
                except OSError:
                    log = None
            if log is not None:
                _point_std_streams(log, need_out, need_err)
                if log is self.file:
                    self._follow_folder()

        if need_in:
            try:
                _devnull_in = open(os.devnull, "r", encoding="utf-8")
                sys.stdin = _devnull_in
                try:
                    os.dup2(_devnull_in.fileno(), 0)
                except (OSError, ValueError, AttributeError):
                    pass
            except OSError:
                pass

        return True

    def _follow_folder(self) -> None:
        """Issue #226: launch_gui() moves the log along if it switches
        config directories."""
        from . import set_runtime_log_mover
        set_runtime_log_mover(self.move)

    def open(self, config_dir: Path):
        """Open this session's ``runtime.log``, keeping earlier sessions.

        Issue #226: earlier logs rotate to ``runtime.log.1`` (newest) up to
        ``runtime.log.3`` instead of being truncated, so a failure from the
        session before a restart is still there for a bug report. Each file
        holds one session, so the set stays bounded.

        Only the instance holding the config directory lock rotates. A
        second launch while one is running (it stops at the "already
        running" dialog) appends to the running instance's log instead of
        moving or truncating it, as does a launch that could not take the
        lock at all and any launch whose rotation failed because the file is
        still open elsewhere (Windows). Every launch opens the file for
        appending, so the running session and a refused second launch never
        write over each other.
        """
        from ..output import rotate_log_file
        from ..process_lock import ConfigDirBusy, ConfigDirLock, ConfigDirLockError

        config_dir.mkdir(parents=True, exist_ok=True)
        path = config_dir / LOG_NAME
        lock = ConfigDirLock(config_dir)
        try:
            lock.acquire()
        except (ConfigDirBusy, ConfigDirLockError):
            # Another instance may be writing this log: it holds the lock, or
            # no lock could be taken to rule that out (launch_gui() reports
            # the latter).
            lock = None
        else:
            # Moves the earlier session's file aside. Where that fails (the
            # file is open elsewhere on Windows) this session continues it.
            rotate_log_file(path, BACKUPS)
        try:
            # For appending, also when the file is new: a second launch
            # appends to this file while the session runs, and a writer
            # with a position of its own would write over those lines.
            log = open(path, "a", encoding="utf-8", buffering=1)
        except OSError:
            if lock is not None:
                lock.release()
            raise
        self.file, self.dir = log, config_dir
        if lock is not None:
            self.lock = lock
        return log

    def move(self, new_dir: Path) -> None:
        """Continue this session's ``runtime.log`` in ``new_dir``.

        Called by launch_gui() with the config folder it locked. That is
        the folder this entry opened the log in, unless another process
        moved the legacy folder to the platform folder in between (issue
        #249). Then the log is reopened in ``new_dir`` (rotating that
        folder's earlier sessions under its lock, which this process now
        holds), the standard streams and the log handler that write to it
        are pointed at it, and the lock on the old, recreated folder is let
        go rather than held for the session.

        The old file object is flushed but not closed: code that kept a
        reference to the old stream must not start failing.

        If the new log cannot be opened, the old one stays in use and keeps
        its lock for the session; without it, another launch on the old
        folder would rotate the file this process is still writing.
        """
        if self.file is None or _same_dir(self.dir, new_dir):
            return
        old_file, old_lock = self.file, self.lock
        try:
            new_file = self.open(Path(new_dir))
        except OSError:
            logger.warning("Could not move runtime.log to %s", new_dir)
            return
        if self.lock is old_lock:
            self.lock = None  # no lock was taken on new_dir
        out, err = sys.stdout is old_file, sys.stderr is old_file
        try:
            old_file.flush()
        except (OSError, ValueError):
            pass
        _point_std_streams(new_file, out, err)
        if self.handler is not None:
            self.handler.setStream(new_file)
        logger.info("Config folder moved; runtime.log continues in %s", new_dir)
        # Only now is the old file no longer the active log.
        if old_lock is not None:
            old_lock.release()


session = RuntimeLog()
