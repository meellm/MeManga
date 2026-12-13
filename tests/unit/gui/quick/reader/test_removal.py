"""Removing a chapter after reading it (the widget reader's
``_remove_after_read``, ``_finish_pending_removal``,
``_process_removal_queue`` and ``shutdown_page_loader``;
``test_reader_lazy_loading.py`` and ``test_app_state_flush.py``)."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from memanga.gui.quick.reader import removal
from memanga.gui.quick.reader.removal import Removals

TITLE = "T"


class Timer(QObject):
    """A repeating timer the test ticks itself (``tick()``)."""

    timeout = Signal()

    def __init__(self):
        super().__init__()
        self.active = False

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def isActive(self):  # noqa: N802 (QTimer's name)
        return self.active

    def tick(self):
        self.timeout.emit()


class Trash:
    """Moves into a folder of its own and says where."""

    def __init__(self, folder: Path, refuse: bool = False):
        self.folder = folder
        self.refuse = refuse
        self.moved: list[Path] = []

    def trash_name(self):
        return "Trash"

    def move_to_trash(self, path):
        if self.refuse:
            raise OSError("no trash")
        self.folder.mkdir(exist_ok=True)
        target = self.folder / Path(path).name
        Path(path).rename(target)
        self.moved.append(Path(path))
        return str(target)


class Files:
    """``wait_idle`` answers from ``answers`` (then True) and records."""

    def __init__(self, answers=(), clock=None, takes=0.0):
        self.answers = list(answers)
        self.calls: list[tuple[float, Path]] = []
        self._clock = clock
        self._takes = takes

    def wait_idle(self, timeout, path=None):
        self.calls.append((timeout, path))
        if self._clock is not None:
            self._clock[0] += self._takes
        return self.answers.pop(0) if self.answers else True


class State:
    def __init__(self, fail=False):
        self.removed: list[tuple[str, str]] = []
        self._fail = fail

    def remove_downloaded_chapter(self, title, chapter):
        if self._fail:
            raise RuntimeError("broken")
        self.removed.append((title, chapter))
        return True


class Recorder:
    def __init__(self):
        self.calls = []

    def publish(self, event, data=None):
        self.calls.append((event, data))

    def add(self, ntype, message, details=None):
        self.calls.append((ntype, message, details))


def _make(tmp_path, *, answers=(), refuse=False, setting=True, state=None, open_paths=(),
          clock=None, takes=0.0):
    events, notifier = Recorder(), Recorder()
    controller = SimpleNamespace(config=SimpleNamespace(reader_remove_after_read=setting),
                                 state=state or State(), events=events, notifier=notifier)
    trash = Trash(tmp_path / "trash", refuse=refuse)
    clock = clock if clock is not None else [100.0]
    files = Files(answers, clock, takes)
    timer = Timer()
    forgotten = []
    opened = set(open_paths)
    removals = Removals(controller, files, is_open=lambda path: path in opened,
                        forget=forgotten.append, trash=trash, timer=timer,
                        clock=lambda: clock[0])
    return SimpleNamespace(removals=removals, controller=controller, trash=trash, files=files,
                           timer=timer, forgotten=forgotten, opened=opened, clock=clock,
                           events=events, notifier=notifier)


def _chapter(tmp_path, chapter="3", folder=False):
    path = tmp_path / "downloads" / TITLE / f"{TITLE} - Chapter {chapter}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if folder:
        path.mkdir()
        (path / "001.png").write_bytes(b"x")
    else:
        path = path.with_suffix(".cbz")
        path.write_bytes(b"x")
    return path


def test_the_constants_are_the_widget_readers():
    assert removal.WAIT_S == 2.0 and removal.RETRY_MS == 250


# S59-1
def test_nothing_is_removed_while_the_chapter_is_open(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    assert r.removals.pending == (TITLE, "3", path)
    assert r.timer.active is False and r.trash.moved == [] and path.exists()


# S59-2 (test_next_chapter_removes_the_finished_one)
def test_leaving_removes_at_the_first_idle_tick(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    assert r.removals.pending is None and r.removals.queue == [(TITLE, "3", path)]
    assert r.timer.active is True and r.trash.moved == []  # leaving removes nothing
    r.timer.tick()
    assert r.trash.moved == [path] and not path.exists()
    assert r.controller.state.removed == [(TITLE, "3")]
    assert r.events.calls == [("chapter_removed", {"title": TITLE, "chapter": "3"})]
    # The message names the chapter and the trash; no details, so no
    # Details link on the row.
    assert r.notifier.calls == [("system", "Moved T Chapter 3 to the Trash after reading.",
                                 None)]
    assert r.forgotten == [path]
    assert r.timer.active is False and r.removals.queue == []


# S59-3 (test_removal_runs_exactly_once)
def test_removal_runs_exactly_once(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.timer.tick()
    r.removals.left()
    r.timer.tick()
    r.timer.tick()
    assert r.trash.moved == [path] and len(r.controller.state.removed) == 1
    assert len(r.events.calls) == 1


# S59-4 (test_removal_waits_for_a_running_decode,
# test_removal_past_the_deadline_is_kept_and_retried,
# test_next_waits_for_a_lane_render_then_removes_once,
# test_a_finished_pdf_is_removed_after_its_document_closes)
def test_removal_waits_for_a_running_decode(tmp_path):
    r = _make(tmp_path, answers=[False, False, True])
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.timer.tick()
    r.timer.tick()
    assert r.trash.moved == [] and path.exists() and r.timer.active is True
    r.timer.tick()
    assert r.trash.moved == [path] and r.timer.active is False
    assert r.files.calls == [(0, path)] * 3


# S59-5
def test_a_chapter_opened_again_keeps_its_file(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.removals.left(reopening=(TITLE, "3"))
    assert r.removals.pending == (TITLE, "3", path) and r.removals.queue == []
    r.timer.tick()
    assert r.trash.moved == []
    # Still queued but open again (the reader holds its file): pending.
    r.removals.left()
    r.opened.add(path)
    r.removals.pending = None
    r.timer.tick()
    assert r.removals.pending == (TITLE, "3", path) and r.removals.queue == []
    assert r.trash.moved == [] and r.timer.active is False
    r.opened.clear()
    r.removals.left()
    r.timer.tick()
    assert r.trash.moved == [path]


# S59-6
def test_a_refusing_trash_keeps_the_file_and_the_record(tmp_path):
    r = _make(tmp_path, refuse=True)
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.timer.tick()
    assert r.notifier.calls == [(
        "error", "Couldn't move T Chapter 3 to the Trash after reading, so it was kept: no trash",
        None)]
    assert r.controller.state.removed == [] and r.events.calls == [] and r.forgotten == []
    assert path.exists() and r.removals.queue == []


# S59-7
def test_a_file_already_gone_is_dropped_from_the_state(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path)
    path.unlink()
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.timer.tick()
    assert r.notifier.calls == [] and r.trash.moved == []
    assert r.controller.state.removed == [(TITLE, "3")]
    assert r.events.calls == [("chapter_removed", {"title": TITLE, "chapter": "3"})]


# S59-8
def test_the_setting_turned_off_removes_nothing(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.controller.config.reader_remove_after_read = False
    r.timer.tick()
    assert r.trash.moved == [] and path.exists() and r.removals.queue == []
    assert r.controller.state.removed == [] and r.notifier.calls == []


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_only_a_real_true_removes(tmp_path, value):
    r = _make(tmp_path, setting=value)
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.timer.tick()
    assert r.trash.moved == [] and path.exists()


# S59-9
def test_a_folder_chapter_is_moved_whole(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path, folder=True)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.timer.tick()
    assert r.trash.moved == [path] and not path.exists()
    assert (tmp_path / "trash" / path.name / "001.png").exists()


# S59-10 (test_close_waits_for_a_lane_render_then_removes,
# test_a_close_that_saves_the_state_removes_the_chapter_once)
def test_close_waits_then_removes(tmp_path):
    clock = [100.0]
    r = _make(tmp_path, clock=clock, takes=0.5)
    first, second = _chapter(tmp_path, "3"), _chapter(tmp_path, "4")
    r.removals.mark(TITLE, "3", first)
    r.removals.left()
    r.removals.mark(TITLE, "4", second)  # still pending: finish leaves it first
    r.removals.finish(saved=True)
    assert r.trash.moved == [first, second]
    assert [path for _timeout, path in r.files.calls] == [first, second]
    assert r.files.calls[0][0] == pytest.approx(2.0)
    assert r.files.calls[1][0] == pytest.approx(1.5)  # what is left of the deadline
    assert r.controller.state.removed == [(TITLE, "3"), (TITLE, "4")]
    assert r.removals.queue == [] and r.removals.pending is None
    assert r.timer.active is False


# S59-11
def test_close_with_a_file_in_use_keeps_it_and_says_so(tmp_path):
    r = _make(tmp_path, answers=[False])
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.finish(saved=True)
    assert r.notifier.calls == [(
        "error", "Couldn't move T Chapter 3 to the Trash after reading: the file was still in "
                 "use, so it was kept.", None)]
    assert path.exists() and r.removals.queue == [] and r.controller.state.removed == []


# S59-12
def test_close_without_a_saved_state_removes_nothing(tmp_path, caplog):
    r = _make(tmp_path)
    first, second = _chapter(tmp_path, "3"), _chapter(tmp_path, "4")
    r.removals.mark(TITLE, "3", first)
    r.removals.left()
    r.removals.mark(TITLE, "4", second)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        r.removals.finish(saved=False)
    assert r.trash.moved == [] and r.notifier.calls == [] and r.files.calls == []
    assert r.removals.pending is None and r.removals.queue == [] and r.timer.active is False
    assert "2 finished chapter(s) kept" in caplog.text
    assert first.exists() and second.exists()


# S59-13
def test_nothing_runs_after_close(tmp_path):
    r = _make(tmp_path)
    path = _chapter(tmp_path)
    r.removals.finish(saved=True)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    r.timer.tick()
    r.removals.finish(saved=True)
    assert r.removals.pending is None and r.removals.queue == []
    assert r.trash.moved == [] and r.timer.active is False


# S59-14
def test_a_failing_removal_never_raises(tmp_path, caplog):
    r = _make(tmp_path, state=State(fail=True))
    path = _chapter(tmp_path)
    r.removals.mark(TITLE, "3", path)
    r.removals.left()
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        r.timer.tick()
    assert "could not be removed after reading" in caplog.text
    assert r.removals.queue == [] and r.timer.active is False
