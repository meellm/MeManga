"""The window buttons of MeManga's own title bar (S45) at 1100 x 750: in
custom mode three 44 x 54 buttons flush with the right edge, 22 px after
"Add manga"; each calls its window action; maximise shows restore while
the window is maximised; Tab never reaches them. The window chrome is a
stand-in with settable states that records the actions asked of it."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Slot

from memanga.gui.quick.platform.chrome import WindowChrome

from .test_library_shelf import _activate, _click, _key, _laid_out, _scene


class FakeChrome(WindowChrome):
    """Custom (or native) mode with the Linux insets; ``maximized`` and
    ``fullscreen`` are set by the test; the actions are recorded in
    ``calls`` and moves and resizes answer True. ``system``: the bar is
    the system's caption (Windows): not frameless, the maximise button's
    hover and press set by the test (``set_max``), and each ``setBar`` is
    recorded in ``bars``."""

    def __init__(self, custom=True, system=False):
        super().__init__()
        self.custom = custom
        self.system = system
        self.is_maximized = False
        self.is_fullscreen = False
        self.max_hovered = False
        self.max_pressed = False
        self.calls = []
        self.bars = []

    def set_states(self, maximized=False, fullscreen=False):
        self.is_maximized, self.is_fullscreen = maximized, fullscreen
        self.changed.emit()

    def set_max(self, hovered=False, pressed=False):
        self.max_hovered, self.max_pressed = hovered, pressed
        self.changed.emit()

    def _store_bar(self, height, exclusions, max_button):
        self.bars.append((height, [list(box) for box in exclusions], list(max_button)))

    def _bar(self, inset):
        return inset if self.custom and not self.is_fullscreen else 0

    def _get_mode(self):
        return "custom" if self.custom else "native"

    def _get_frameless(self):
        return self.custom and not self.system

    def _get_system_caption(self):
        return self.custom and self.system

    def _get_max_hovered(self):
        return self.max_hovered

    def _get_max_pressed(self):
        return self.max_pressed

    def _get_right_inset(self):
        return self._bar(134)

    def _get_reader_right_inset(self):
        return self._bar(132)

    def _get_show_window_buttons(self):
        return self.custom and not self.is_fullscreen

    def _get_maximized(self):
        return self.is_maximized

    def _get_fullscreen(self):
        return self.is_fullscreen

    @Slot()
    def minimize(self):
        self.calls.append("minimize")

    @Slot()
    def toggleMaximize(self):  # noqa: N802 (the slot's name)
        self.calls.append("toggleMaximize")

    @Slot()
    def close(self):
        self.calls.append("close")

    @Slot(result=bool)
    def startMove(self):  # noqa: N802
        self.calls.append("move")
        return True

    @Slot(int, result=bool)
    def startResize(self, edges):  # noqa: N802
        self.calls.append(("resize", int(edges)))
        return True


@pytest.fixture
def custom(quick_services):
    """The stand-in chrome in custom mode, before the window is made."""
    quick_services.chrome = FakeChrome(custom=True)
    return quick_services.chrome


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


BUTTONS = ("windowMinimize", "windowMaximize", "windowClose")


# S45 9
def test_custom_mode_puts_three_buttons_at_the_right_edge(custom, quick_window, find,
                                                          assert_quiet):
    from PySide6.QtCore import Qt

    window = quick_window.window
    _laid_out(quick_window)
    width = window.width()
    assert window.flags() & Qt.WindowType.FramelessWindowHint
    row = find(window, "windowButtons")
    assert row.property("visible") is True
    boxes = [_box(find(window, name)) for name in BUTTONS]
    assert boxes == [pytest.approx((width - 132 + 44 * i, 0, 44, 54), abs=1) for i in range(3)]
    if width == 1100:
        assert [box[0] for box in boxes] == pytest.approx([968, 1012, 1056], abs=1)
    add = find(window, "addButton")
    assert _scene(add).x() + add.property("width") == pytest.approx(width - 132 - 22, abs=1)
    assert [find(window, name).property("kind") for name in BUTTONS] == [
        "minimize", "maximize", "close"]
    assert find(window, "windowEdge").property("visible") is True
    assert find(window, "resizeBorders").property("visible") is True
    assert_quiet(quick_window)


# S45 10
def test_each_button_calls_its_action_and_maximise_shows_restore(qtbot, custom, quick_window,
                                                                 find, named_items,
                                                                 assert_quiet):
    window = quick_window.window
    _activate(qtbot, quick_window)
    for name, call in zip(BUTTONS, ("minimize", "toggleMaximize", "close"), strict=True):
        _click(quick_window, find(window, name))
        assert custom.calls[-1] == call, name
    assert custom.calls == ["minimize", "toggleMaximize", "close"]
    maximize = find(window, "windowMaximize")
    custom.set_states(maximized=True)
    qtbot.waitUntil(lambda: maximize.property("kind") == "restore", timeout=2000)
    (glyph,) = named_items(maximize, "windowButtonGlyph")
    assert glyph.property("name") == "window-restore"
    assert maximize.property("label") == "Restore"
    custom.set_states(maximized=False)
    qtbot.waitUntil(lambda: maximize.property("kind") == "maximize", timeout=2000)
    assert maximize.property("label") == "Maximise"
    assert [find(window, name).property("label") for name in BUTTONS] == [
        "Minimise", "Maximise", "Close"]
    assert_quiet(quick_window)


# S45 14
def test_tab_never_reaches_the_window_buttons(qtbot, custom, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    window = quick_window.window
    _activate(qtbot, quick_window)
    for name in BUTTONS:
        button = find(window, name)
        assert button.property("activeFocusOnTab") is False
    seen = []
    for _ in range(30):
        _key(quick_window, Qt.Key.Key_Tab)
        item = window.activeFocusItem()
        seen.append(item.objectName() if item is not None else "")
    assert not any(name.startswith("window") for name in seen), seen
    assert "addButton" in seen
    assert_quiet(quick_window)
