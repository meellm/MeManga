"""The Cover control and the cover image provider: the striped
placeholder, a cached cover, rounded corners, the image ids, the shadow and
the accessible name. Pixels are read from a window grab, with the cover on
an opaque magenta box so transparent corners show it."""

from __future__ import annotations

import pytest

URL = "https://covers.test/blue-lock.jpg"
MAGENTA = (255, 0, 255)
BASE = (32, 80, 160)  # the stored cover
CENTRE = (240, 192, 32)  # its centre block
# Pixels near the top-left corner (radius 12, arc centre at 12,12). A
# pixel's sampled centre must be clear of the arc: (3, 3) samples 3.5, 3.5,
# only 0.02 px outside it, where the colour is the rasteriser's edge
# coverage and differs between platforms.
OUTSIDE_CORNER = (1, 1)  # centre 2.85 px outside the arc
INSIDE_CORNER = (5, 5)  # centre 2.81 px inside the arc
# Image.status cannot be read from Python on every platform (PySide has no
# converter for the enum on Windows): a QML probe reads it.
READY_PROBE = """
import QtQuick
QtObject {
    property var target: null
    readonly property bool ready: target ? target.status === Image.Ready : false
}
"""

HOST = """
import QtQuick
import MeManga.Controls
Rectangle {
    color: "#ff00ff"
    width: 200
    height: 260
    Cover {
        objectName: "cover"
        x: 20
        y: 20
        %s
    }
}
"""


@pytest.fixture
def stored_cover(quick_services, tmp_path):
    """A 200x300 PNG in a real cover cache, installed before the engine
    is built (list it before ``quick_window``). Returns its key."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    from memanga.gui.cache import CoverCache
    from memanga.gui.events import EventBus

    cache = CoverCache(tmp_path / "config", EventBus())
    key = cache.key_for(URL)
    image = QImage(200, 300, QImage.Format.Format_RGB32)
    image.fill(QColor(*BASE))
    painter = QPainter(image)
    painter.fillRect(QRect(90, 140, 20, 20), QColor(*CENTRE))
    painter.end()
    assert image.save(str(cache.path_for_key(key)), "PNG")
    quick_services.cover_cache = cache
    return key


def _cover(make_item, named_items, props="", size="width: 120; height: 180"):
    host = make_item(HOST % (size + "\n" + props))
    (cover,) = named_items(host, "cover")
    return host, cover


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _wait_ready(qtbot, quick_window, snippet, image):
    probe = snippet(quick_window.engine, READY_PROBE)
    probe.setProperty("target", image)
    qtbot.waitUntil(lambda: probe.property("ready") is True, timeout=5000)


def _pixel(quick_window, item, x, y):
    """The window's colour at the item's logical pixel (x, y)."""
    from PySide6.QtCore import QPointF

    grab = quick_window.window.grabWindow()
    ratio = grab.devicePixelRatio()
    point = item.mapToScene(QPointF(x + 0.5, y + 0.5))
    color = grab.pixelColor(int(point.x() * ratio), int(point.y() * ratio))
    return color.red(), color.green(), color.blue()


def _close(actual, expected, tolerance=3):
    return all(abs(a - e) <= tolerance for a, e in zip(actual, expected))


def _bands(hue, dark):
    from memanga.gui.quick.providers import cover_maths

    band1, band2, _ink = cover_maths.stripe_colors(hue, dark)
    return band1.getRgb()[:3], band2.getRgb()[:3]


def _source(image) -> str:
    return image.property("source").toString()


# 1
def test_placeholder_has_bands_and_round_corners(qtbot, quick_window, make_item, named_items,
                                                 snippet, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items, "shadow: false")
    placeholder = _one(named_items, cover, "coverPlaceholder")
    _wait_ready(qtbot, quick_window, snippet, placeholder)
    assert cover.property("loaded") is False
    assert _close(_pixel(quick_window, cover, *OUTSIDE_CORNER), MAGENTA)
    colour = _pixel(quick_window, cover, 20, 20)
    assert any(_close(colour, band) for band in _bands(0, False)), colour
    assert_quiet(quick_window)


# 2
def test_the_theme_changes_the_placeholder(qtbot, quick_window, make_item, named_items,
                                           snippet, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items, "shadow: false")
    placeholder = _one(named_items, cover, "coverPlaceholder")
    _wait_ready(qtbot, quick_window, snippet, placeholder)
    light = _pixel(quick_window, cover, 60, 90)
    quick_window.services.appearance.setTheme("dark")
    assert "/0/1/0/" in _source(placeholder)
    qtbot.waitUntil(lambda: _pixel(quick_window, cover, 60, 90) != light, timeout=5000)
    dark = _pixel(quick_window, cover, 60, 90)
    assert any(_close(dark, band) for band in _bands(0, True)), dark
    assert_quiet(quick_window)


# 3
def test_a_cached_cover_is_shown_with_round_corners(qtbot, stored_cover, quick_window,
                                                    make_item, named_items, assert_quiet):
    _host, cover = _cover(make_item, named_items,
                          f'shadow: false; coverKey: "{stored_cover}"')
    qtbot.waitUntil(lambda: cover.property("loaded") is True, timeout=5000)
    assert _close(_pixel(quick_window, cover, 60, 90), CENTRE)
    assert _close(_pixel(quick_window, cover, 20, 30), BASE)
    assert _close(_pixel(quick_window, cover, *OUTSIDE_CORNER), MAGENTA)
    assert _close(_pixel(quick_window, cover, *INSIDE_CORNER), BASE)
    assert_quiet(quick_window)


# 4
def test_an_unknown_key_shows_the_placeholder(qtbot, stored_cover, quick_window, make_item,
                                              named_items, snippet, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items,
                          'shadow: false; coverKey: "' + "f" * 32 + '"')
    _wait_ready(qtbot, quick_window, snippet, _one(named_items, cover, "coverPlaceholder"))
    _wait_ready(qtbot, quick_window, snippet, _one(named_items, cover, "coverImage"))
    colour = _pixel(quick_window, cover, 20, 20)
    assert any(_close(colour, band) for band in _bands(0, False)), colour
    assert_quiet(quick_window)


# 5
def test_image_ids(quick_window, make_item, named_items, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items, "hue: 238; letter: 66",
                          size="width: 148; height: 222")
    placeholder = _one(named_items, cover, "coverPlaceholder")
    image = _one(named_items, cover, "coverImage")
    assert _source(placeholder) == "image://cover/p/238/0/66/148x222/12/100"
    assert _source(image) == ""
    cover.setProperty("coverKey", "0123456789abcdef0123456789abcdef")
    assert _source(image) == (
        "image://cover/u/0123456789abcdef0123456789abcdef/238/0/66/148x222/12/100")
    assert_quiet(quick_window)


def test_the_radius_never_exceeds_half_a_side(quick_window, make_item, named_items,
                                              assert_quiet):
    _host, cover = _cover(make_item, named_items, size="width: 10; height: 30")
    placeholder = _one(named_items, cover, "coverPlaceholder")
    assert _source(placeholder).endswith("/10x30/5/100")
    cover.setProperty("width", 0)
    assert _source(placeholder) == ""
    assert_quiet(quick_window)


# 6
def test_shadow_layers(quick_window, make_item, named_items, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items)
    (shadow,) = named_items(cover, "shadowImage")
    assert "/22/-14/" in _source(shadow)
    _host, flat = _cover(make_item, named_items, "shadow: false")
    assert named_items(flat, "shadowImage") == []
    assert_quiet(quick_window)


# 7
def test_accessible_name_or_ignored(quick_window, make_item, named_items, assert_quiet):
    probes = ("property bool a11yIgnored: Accessible.ignored\n"
              "property bool isGraphic: Accessible.role === Accessible.Graphic\n")
    _host, named = _cover(make_item, named_items, probes + 'name: "Blue Lock cover"')
    assert named.property("a11yIgnored") is False
    assert named.property("isGraphic") is True
    _host, silent = _cover(make_item, named_items, probes)
    assert silent.property("a11yIgnored") is True
    assert_quiet(quick_window)


# 8
def test_app_covers_answers_qml(quick_window, snippet, assert_quiet):
    probe = snippet(quick_window.engine, """
import QtQuick
import MeManga.Backend
QtObject {
    property string emptyKey: App.covers.key("")
    property int hue: App.covers.hue("Blue Lock")
    property int letter: App.covers.letter("one piece")
    property int revision: App.covers.revision
}
""")
    assert probe.property("emptyKey") == ""
    assert probe.property("hue") == 238
    assert probe.property("letter") == ord("O")
    assert probe.property("revision") == 0
    assert_quiet(quick_window)
