"""Main.qml loads into a window with the designed size, title and title
bar, and the bundled fonts resolve."""

from __future__ import annotations

import pytest


def test_main_qml_loads_without_warnings(quick_window):
    assert quick_window.warnings == []


def test_window_size_and_minimum(quick_window):
    window = quick_window.window
    assert (window.width(), window.height()) == (1100, 750)
    assert (window.minimumWidth(), window.minimumHeight()) == (900, 600)


# S97: the window opens at the stored size, inside any test screen. The
# place itself is not asserted: a test platform may ignore it.
@pytest.mark.parametrize("maximized", [False, True])
def test_the_window_opens_with_its_stored_size_and_state(qtbot, quick_services, request,
                                                         maximized):
    from PySide6.QtGui import QWindow

    from memanga.gui.quick.platform.window_place import (MAXIMIZED_KEY, RECT_KEY, PlaceKeeper,
                                                         WindowPlace)

    settings = quick_services.settings
    settings.setValue(RECT_KEY, "0,0,900,640")
    settings.setValue(MAXIMIZED_KEY, maximized)
    screen = (0, 0, 1920, 1040)
    place = quick_services.window_place = WindowPlace(settings, screens=[screen])
    made = request.getfixturevalue("quick_window")
    assert made.warnings == []
    # The same screen: a test platform's own may be smaller than the
    # window, which would then fill it and not be stored.
    keeper = PlaceKeeper(settings, screens=lambda: [screen], parent=place)
    keeper.watch(made.window)
    if maximized:
        qtbot.waitUntil(lambda: made.window.visibility() == QWindow.Visibility.Maximized,
                        timeout=2000)
    else:
        assert made.window.visibility() == QWindow.Visibility.Windowed
        assert (made.window.width(), made.window.height()) == (900, 640)
        # width() reads the platform window, which has the new size at
        # once; the keeper hears of it with the change signals, delivered
        # later from the event queue. Wait for those.
        with qtbot.waitSignals([made.window.widthChanged, made.window.heightChanged],
                               timeout=2000):
            made.window.resize(950, 660)
        assert (made.window.width(), made.window.height()) == (950, 660)
    keeper.flush()
    assert settings.value(RECT_KEY).endswith(",900,640" if maximized else ",950,660")


def test_window_title_carries_the_version(quick_window):
    assert quick_window.window.title() == "MeManga v9.9.9"


def test_title_bar_is_54_high_and_spans_the_window(quick_window, find):
    bar = find(quick_window.window, "titleBar")
    assert bar.property("y") == 0
    assert bar.property("height") == 54
    assert bar.property("width") == quick_window.window.width()
    host = find(quick_window.window, "pageHost")
    assert host.property("y") == 54
    assert host.property("height") == quick_window.window.height() - 54


def test_brand_is_the_serif_wordmark(quick_window, find):
    brand = find(quick_window.window, "brand")
    assert brand.property("text") == "MeManga"
    font = brand.property("font")
    assert font.family() == "Instrument Serif"
    assert font.pixelSize() == 24
    # QFont stores letter spacing in 1/64 px steps (-0.3 -> -19/64).
    assert abs(font.letterSpacing() - (-0.3)) <= 1 / 64


def test_native_chrome_reserves_no_inset(quick_window, find):
    assert find(quick_window.window, "brand").property("x") == 20


def test_fonts_are_registered(qapp):
    from PySide6.QtGui import QFont, QFontDatabase, QFontInfo

    from memanga.gui.quick import launch

    assert launch.load_fonts() == []
    families = QFontDatabase.families()
    for family in launch.FONT_FAMILIES:
        assert family in families, family
        assert QFontInfo(QFont(family)).family() == family


@pytest.mark.parametrize("weight", [400, 500, 600, 700])
def test_geist_weights_resolve_to_distinct_faces(qapp, weight):
    from PySide6.QtGui import QFont, QFontInfo

    from memanga.gui.quick import launch

    assert launch.load_fonts() == []
    font = QFont("Geist")
    font.setWeight(QFont.Weight(weight))
    assert QFontInfo(font).weight() == weight


def test_missing_qml_reports_no_root_object(quick_services, monkeypatch, tmp_path,
                                            dispose_engine):
    from memanga.gui.quick import launch

    empty = tmp_path / "no-qml"
    empty.mkdir()
    monkeypatch.setattr(launch, "qml_dir", lambda: empty)
    engine, warnings = launch.build_engine()
    dispose_engine(engine)
    assert engine.rootObjects() == []
    assert warnings
