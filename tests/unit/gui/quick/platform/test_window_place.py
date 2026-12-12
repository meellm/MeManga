"""Where the window opens (S97): the stored place over the screens there
are now, and what the keeper stores. Fake settings, a fake timer and a
fake window with plain signals; no engine and no window."""

from __future__ import annotations

import logging
import re

import pytest
from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QWindow

from memanga.gui.quick import launch
from memanga.gui.quick.platform import window_place as wp
from memanga.gui.quick.platform.window_place import PlaceKeeper, WindowPlace, place

SCREEN = (0, 0, 1920, 1040)
LEFT_SCREEN = (-1280, 0, 1280, 984)
MINIMUM, DEFAULT = (900, 600), (1100, 750)

_V = QWindow.Visibility


def _place(stored, *screens, maximized=False, title_bar=0):
    return place(stored, maximized, screens or (SCREEN,), MINIMUM, DEFAULT, title_bar)


# ── the place to open at ────────────────────────────────────────────

@pytest.mark.parametrize("stored", [
    "", "garbage", "1,2,3", "1,2,3,4,5", "10,10,,700", "10,10,1000.5,700", "10,10,0,700",
    "10,10,1000,-700", None, ["10", "10", "1000", "700"],
])
def test_without_a_readable_place_the_default_is_centred(stored):
    assert _place(stored, SCREEN, LEFT_SCREEN) == (410, 145, 1100, 750, False)


def test_a_stored_place_is_kept():
    assert _place("300,120,1000,700") == (300, 120, 1000, 700, False)


def test_the_maximised_state_goes_with_the_normal_place():
    assert _place("300,120,1000,700", maximized=True) == (300, 120, 1000, 700, True)
    assert _place("", maximized=True)[4] is True


def test_a_place_on_a_screen_left_of_the_primary_one_is_kept():
    assert _place("-1200,50,1000,700", SCREEN, LEFT_SCREEN) == (-1200, 50, 1000, 700, False)


def test_a_place_on_a_removed_screen_moves_onto_the_nearest():
    assert _place("-1200,50,1000,700") == (0, 50, 1000, 700, False)
    assert _place("5000,50,1000,700", LEFT_SCREEN, SCREEN) == (920, 50, 1000, 700, False)
    assert _place(f"{10 ** 30},50,1000,700") == (920, 50, 1000, 700, False)


@pytest.mark.parametrize("y, expected", [(-1, 0), (-300, 0), (1000, 1000), (1001, 340)])
def test_the_top_of_the_window_must_be_on_a_screen(y, expected):
    assert _place(f"300,{y},1000,700") == (300, expected, 1000, 700, False)


# The middle third of a 900 wide window starts 300 from its left edge.
@pytest.mark.parametrize("x, expected", [(1500, 1500), (1501, 1020), (-480, -480), (-481, 0)])
def test_a_part_of_the_top_s_middle_is_enough(x, expected):
    assert _place(f"{x},50,900,700") == (expected, 50, 900, 700, False)


def test_a_window_larger_than_its_screen_is_made_to_fit():
    assert _place("100,100,3000,1500") == (0, 0, 1920, 1040, False)
    assert _place("-1270,20,1900,900", SCREEN, LEFT_SCREEN) == (-1280, 20, 1280, 900, False)


def test_a_size_below_the_minimum_is_raised():
    assert _place("300,120,200,100") == (300, 120, 900, 600, False)


def test_on_a_screen_below_the_minimum_the_minimum_wins():
    small = (0, 0, 800, 500)
    assert _place("", small) == (0, 0, 900, 600, False)
    assert _place("30,30,900,600", small) == (0, 0, 900, 600, False)


def test_a_window_placed_here_leaves_room_for_the_system_title_bar():
    low = (0, 0, 1366, 728)
    assert _place("", low, title_bar=40) == (133, 40, 1100, 688, False)
    assert _place("", title_bar=40) == (410, 145, 1100, 750, False)
    # The user's own place is as it was.
    assert _place("300,31,1000,697", low, title_bar=40) == (300, 31, 1000, 697, False)


def test_without_a_screen_the_default_size_is_used():
    assert place("300,120,1000,700", True, (), MINIMUM, DEFAULT) == (0, 0, 1100, 750, True)


def test_the_sizes_are_those_of_the_qml_metrics():
    text = (launch.qml_dir() / "MeManga" / "Theme" / "Metrics.qml").read_text(encoding="utf-8")
    sizes = dict(re.findall(r"property int (window\w+): (\d+)", text))
    assert wp.DEFAULT_SIZE == (int(sizes["windowWidth"]), int(sizes["windowHeight"]))
    assert wp.MINIMUM_SIZE == (int(sizes["windowMinWidth"]), int(sizes["windowMinHeight"]))


@pytest.mark.parametrize("flag, maximized", [
    (None, False), ("false", False), ("true", True), (True, True), (1, True)])
def test_the_window_place_reads_the_settings_once(qapp, qsettings, flag, maximized):
    qsettings.setValue(wp.RECT_KEY, "300,120,1000,700")
    if flag is not None:
        qsettings.setValue(wp.MAXIMIZED_KEY, flag)
    made = WindowPlace(qsettings, screens=[SCREEN])
    qsettings.setValue(wp.RECT_KEY, "0,0,900,600")
    assert (made.x, made.y, made.width, made.height, made.maximized) == (
        300, 120, 1000, 700, maximized)


def test_the_screens_are_the_system_s_unless_given(qapp, qsettings):
    areas = wp.available_areas()
    primary = qapp.primaryScreen().availableGeometry()
    assert areas[0] == (primary.x(), primary.y(), primary.width(), primary.height())
    assert len(areas) == len(qapp.screens())
    assert WindowPlace(qsettings).width >= MINIMUM[0]


MAC_AREA = (0, 38, 1920, 1102)


@pytest.mark.parametrize("rect, screens, fills", [
    (SCREEN, [SCREEN], True),
    ((-8, -8, 1936, 1056), [SCREEN], True),
    # macOS: the full-screen content area over the available one.
    ((0, 38, 1920, 1205), [MAC_AREA], True),
    ((2, 0, 1918, 1040), [SCREEN], True),
    ((0, 2, 1920, 1038), [SCREEN], True),
    ((0, 0, 1918, 1040), [SCREEN], True),
    ((0, 0, 1920, 1038), [SCREEN], True),
    ((3, 0, 1917, 1040), [SCREEN], False),
    ((0, 3, 1920, 1037), [SCREEN], False),
    ((0, 0, 1917, 1040), [SCREEN], False),
    ((0, 0, 1920, 1037), [SCREEN], False),
    ((300, 120, 1000, 700), [SCREEN], False),
    ((0, 0, 960, 1040), [SCREEN], False),  # a snapped half
    # Each screen is judged on its own.
    ((-1280, 0, 1280, 984), [SCREEN, LEFT_SCREEN], True),
    ((-1280, 0, 1280, 984), [SCREEN], False),
    ((-1280, 0, 3200, 1040), [SCREEN, LEFT_SCREEN], True),
    (SCREEN, [], False),
])
def test_a_rectangle_that_covers_a_screen_s_area_fills_it(rect, screens, fills):
    assert wp.fills_a_screen(rect, screens) is fills


def test_the_facade_shows_the_place():
    from memanga.gui.quick.facade import App

    assert App.staticMetaObject.indexOfProperty("windowPlace") >= 0


# ── what is stored ──────────────────────────────────────────────────

class Settings:
    """The QSettings calls the keeper makes, over a dict."""

    def __init__(self, **values):
        self.values = {f"window/{name}": value for name, value in values.items()}
        self.writes = 0
        self.answer = QSettings.Status.NoError

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 (QSettings' name)
        self.values[key] = value
        self.writes += 1

    def sync(self):
        pass

    def status(self):
        return self.answer

    @property
    def stored(self):
        return self.values.get(wp.RECT_KEY), self.values.get(wp.MAXIMIZED_KEY)


class Timer(QObject):
    timeout = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.active = False

    def setSingleShot(self, single):  # noqa: N802 (QTimer's names)
        self.single = single

    def setInterval(self, ms):  # noqa: N802
        self.ms = ms

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def fire(self):
        assert self.active, "the timer is not running"
        self.active = False
        self.timeout.emit()


class Window(QObject):
    """The geometry and visibility of a QWindow."""

    xChanged = Signal(int)
    yChanged = Signal(int)
    widthChanged = Signal(int)
    heightChanged = Signal(int)
    visibilityChanged = Signal(object)

    def __init__(self, rect=(300, 120, 1000, 700), visibility=_V.Windowed):
        super().__init__()
        self.rect = rect
        self.state = visibility

    def x(self):
        return self.rect[0]

    def y(self):
        return self.rect[1]

    def width(self):
        return self.rect[2]

    def height(self):
        return self.rect[3]

    def visibility(self):
        return self.state

    def move(self, *rect):
        before, self.rect = self.rect, rect
        signals = (self.xChanged, self.yChanged, self.widthChanged, self.heightChanged)
        for old, new, signal in zip(before, rect, signals):
            if old != new:
                signal.emit(new)

    def show_as(self, visibility):
        self.state = visibility
        self.visibilityChanged.emit(visibility)


def _keeper(settings, window, **kwargs):
    # The screens are given: the system's differ between test machines.
    kwargs.setdefault("screens", lambda: [SCREEN])
    made = PlaceKeeper(settings, timer=Timer, **kwargs)
    made.watch(window)
    return made, made._timer


@pytest.fixture
def kept(qapp):
    settings, window = Settings(rect="300,120,1000,700", maximized="false"), Window()
    keeper, timer = _keeper(settings, window)
    return settings, window, keeper, timer


def test_a_change_is_stored_once_the_window_rests(kept):
    settings, window, _keeper_, timer = kept
    assert (timer.single, timer.ms) == (True, 500)
    window.move(310, 130, 1000, 700)
    window.move(320, 140, 1200, 800)
    assert settings.writes == 0
    timer.fire()
    assert settings.stored == ("320,140,1200,800", False)


def test_the_maximised_rectangle_never_becomes_the_normal_one(kept):
    settings, window, _keeper_, timer = kept
    window.move(0, 0, 1920, 1009)  # Windows: before the state changes
    window.show_as(_V.Maximized)
    timer.fire()
    assert settings.stored == ("300,120,1000,700", True)
    window.move(0, 0, 1920, 1010)
    assert not timer.active
    window.move(300, 120, 1000, 700)  # back, again before the state
    window.show_as(_V.Windowed)
    timer.fire()
    assert settings.stored == ("300,120,1000,700", False)


def _mac_keeper():
    settings = Settings(rect="300,120,1000,700", maximized="false")
    window = Window()
    keeper, timer = _keeper(settings, window, screens=lambda: [MAC_AREA])
    window.move(200, 120, 1000, 700)
    timer.fire()
    assert settings.stored == ("200,120,1000,700", False)
    return settings, window, keeper, timer


def test_the_full_screen_rectangle_reported_before_the_state_is_not_stored(qapp):
    settings, window, keeper, timer = _mac_keeper()
    writes = settings.writes
    # macOS: the full-screen rectangle, the state still windowed, for
    # longer than the settle time.
    window.move(0, 38, 1920, 1205)
    timer.fire()
    assert settings.writes == writes
    assert settings.stored == ("200,120,1000,700", False)
    window.show_as(_V.FullScreen)
    assert not timer.active
    keeper.flush()
    assert settings.writes == writes
    assert settings.stored == ("200,120,1000,700", False)


def test_back_from_full_screen_the_normal_place_holds_and_a_move_is_stored(qapp):
    settings, window, _keeper_, timer = _mac_keeper()
    window.move(0, 38, 1920, 1205)
    timer.fire()
    window.show_as(_V.FullScreen)
    window.show_as(_V.Windowed)
    window.move(200, 120, 1000, 700)
    writes = settings.writes
    timer.fire()
    assert settings.writes == writes
    window.move(300, 150, 1000, 700)
    timer.fire()
    assert settings.stored == ("300,150,1000,700", False)


def test_a_window_stretched_over_the_whole_area_keeps_the_last_smaller_size(kept):
    settings, window, keeper, timer = kept
    window.move(0, 0, 1920, 1040)
    timer.fire()
    keeper.flush()
    assert settings.writes == 0
    assert settings.stored == ("300,120,1000,700", "false")


def test_screens_that_cannot_be_read_store_the_rectangle_and_log_once(qapp, caplog):
    def broken():
        raise RuntimeError("no screens")

    settings = Settings(rect="300,120,1000,700", maximized="false")
    window = Window()
    _keeper_, timer = _keeper(settings, window, screens=broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        window.move(310, 130, 1000, 700)
        timer.fire()
        window.move(0, 0, 1920, 1040)
        timer.fire()
    assert settings.stored == ("0,0,1920,1040", False)
    assert [record.getMessage() for record in caplog.records] == [
        "The screens could not be read for the window's place"]


@pytest.mark.parametrize("visibility", [_V.FullScreen, _V.Minimized, _V.Hidden])
@pytest.mark.parametrize("maximized", [False, True])
def test_fullscreen_minimised_and_hidden_change_nothing(qapp, visibility, maximized):
    settings = Settings(rect="300,120,1000,700", maximized=maximized)
    window = Window(visibility=_V.Maximized if maximized else _V.Windowed)
    keeper, timer = _keeper(settings, window)
    window.show_as(visibility)
    window.move(0, 0, 1920, 1080)
    assert not timer.active
    keeper.flush()
    assert settings.writes == 0
    assert settings.stored == ("300,120,1000,700", maximized)


def test_the_end_stores_a_change_that_has_not_settled(kept):
    settings, window, keeper, timer = kept
    window.move(310, 130, 1000, 700)
    window.show_as(_V.Hidden)
    window.rect = (0, 0, 1, 1)  # never read again
    keeper.flush()
    assert settings.stored == ("310,130,1000,700", False)
    assert not timer.active
    window.move(5, 5, 1000, 700)
    window.show_as(_V.Maximized)
    assert not timer.active


def test_the_end_stores_the_maximised_state_at_once(kept):
    settings, window, keeper, _timer = kept
    window.move(0, 0, 1920, 1009)
    window.show_as(_V.Maximized)
    keeper.flush()
    assert settings.stored == ("300,120,1000,700", True)


def test_a_window_left_where_it_opened_stores_nothing(qapp):
    settings = Settings()
    keeper, _timer = _keeper(settings, Window())
    keeper.flush()
    assert settings.writes == 0


def test_maximised_before_any_normal_place_stores_the_state_only(qapp):
    settings = Settings()
    window = Window()
    keeper, _timer = _keeper(settings, window)
    window.show_as(_V.Maximized)
    keeper.flush()
    assert settings.stored == (None, True)


def test_the_chrome_s_rectangle_is_stored_and_rounding_does_not_move_it(qapp):
    settings = Settings(rect="200,100,1100,750", maximized=False)
    window = Window((200, 100, 1100, 750))
    keeper, timer = _keeper(
        settings, window, asked_rect=lambda r: (r[0] + 8, r[1] + 31, r[2] - 16, r[3] - 39))
    window.move(192, 69, 1116, 789)  # the client area took the frame
    timer.fire()
    window.move(193, 68, 1118, 788)
    timer.fire()
    assert settings.writes == 0
    window.move(195, 69, 1116, 789)
    timer.fire()
    assert settings.stored == ("203,100,1100,750", False)
    keeper.flush()


def test_a_failed_write_is_logged_once_and_tried_again(kept, caplog):
    settings, window, keeper, timer = kept
    settings.answer = QSettings.Status.AccessError
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        window.move(310, 130, 1000, 700)
        timer.fire()
        window.move(320, 130, 1000, 700)
        timer.fire()
    assert len(caplog.records) == 1
    settings.answer = QSettings.Status.NoError
    writes = settings.writes
    keeper.flush()
    assert settings.writes > writes


def test_what_is_stored_opens_the_next_window(qapp, qsettings):
    window = Window()
    keeper, timer = _keeper(qsettings, window)
    window.move(250, 90, 1300, 800)
    window.show_as(_V.Maximized)
    window.show_as(_V.Windowed)
    timer.fire()
    window.show_as(_V.Maximized)
    keeper.flush()
    made = WindowPlace(qsettings, screens=[SCREEN])
    assert (made.x, made.y, made.width, made.height, made.maximized) == (250, 90, 1300, 800, True)
