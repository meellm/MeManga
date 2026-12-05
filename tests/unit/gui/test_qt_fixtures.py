"""The shared Qt fixtures: a GUI test starts without the widgets earlier
tests left for the garbage collector, and a main window a test is done
with is deleted, not only closed, so windows do not pile up; a delayed
callback of a deleted window is not called."""

from __future__ import annotations

import gc
import weakref


def _window_names(app):
    return {w.objectName() for w in app.topLevelWidgets()}


def test_qapp_frees_widgets_left_in_a_reference_cycle(qapp_session, request):
    from PySide6.QtWidgets import QWidget

    gc.collect()
    gc.disable()  # only the fixture may collect the cycle below
    try:
        widget = QWidget()
        widget.setObjectName("left-in-a-cycle")
        widget.cycle = widget
        alive = weakref.ref(widget)
        del widget
        # Only the cyclic collector can free it: still a window.
        assert alive() is not None
        assert "left-in-a-cycle" in _window_names(qapp_session)

        request.getfixturevalue("qapp")

        assert alive() is None
        assert "left-in-a-cycle" not in _window_names(qapp_session)
    finally:
        gc.enable()


def test_a_retired_window_is_deleted_although_still_referenced(qapp, retire_window):
    import shiboken6
    from PySide6.QtWidgets import QLabel, QMainWindow

    class Window(QMainWindow):
        """The parts of the main window its teardown uses."""
        def __init__(self):
            super().__init__()
            self.worker = type("W", (), {"shutdown": lambda self: None})()
            self.config = type("C", (), {"flush_pending": lambda self: True})()
            self._pages = {}

    before = len(qapp.allWidgets())
    window = Window()
    window.setObjectName("still-referenced")
    child = QLabel("child", window)
    held = [window]  # whatever keeps a real window: not the collector's to free

    window.close()
    gc.collect()
    # Closing and collecting destroy nothing.
    assert shiboken6.isValid(window)
    assert "still-referenced" in _window_names(qapp)

    assert retire_window(window) is True

    assert not shiboken6.isValid(window) and not shiboken6.isValid(child)
    assert "still-referenced" not in _window_names(qapp)
    assert len(qapp.allWidgets()) == before
    assert held == [window]  # still referenced, and gone all the same


def test_closed_main_windows_do_not_accumulate(theme, retire_window):
    import shiboken6
    from PySide6.QtWidgets import QApplication
    from memanga.gui.app import MeMangaApp

    app = QApplication.instance()
    before = (len(app.allWidgets()), len(app.topLevelWidgets()))
    for _ in range(3):
        window = MeMangaApp()
        assert len(app.allWidgets()) > before[0]
        assert retire_window(window) is True
        assert not shiboken6.isValid(window)
        assert (len(app.allWidgets()), len(app.topLevelWidgets())) == before


def test_the_sync_bar_resets_after_its_delay_and_never_on_a_deleted_window(
        theme, qtbot, retire_window):
    from memanga.gui.app import MeMangaApp

    window = MeMangaApp()
    sidebar = window._sidebar
    sidebar._on_check_done({})
    assert sidebar._sync_progress.value() == 100
    # On a live window the bar still goes back to empty.
    qtbot.wait(2500)
    assert sidebar._sync_progress.value() == 0

    sidebar._on_check_done({})
    assert sidebar._sync_progress.value() == 100
    assert retire_window(window) is True
    # The window is gone before the delay ends: the reset is not called.
    with qtbot.capture_exceptions() as raised:
        qtbot.wait(2500)
    assert raised == []
