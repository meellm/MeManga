"""The Cover control on the real cover service: the tint shown at once, the
striped placeholder and a cached cover rendered to files and loaded from
them, rounded corners, the image ids, the shadow and the accessible name.
Renders run inline; the service's bus is polled by the waits. Pixels are
read from a window grab, with the cover on an opaque magenta box so
transparent corners show it."""

from __future__ import annotations

from types import SimpleNamespace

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
import MeManga.Backend
import MeManga.Controls
Rectangle {
    color: "#ff00ff"
    width: 200
    height: 260
    Cover {
        objectName: "cover"
        x: 20
        y: 20
        covers: App.covers
        %s
    }
}
"""


class InlineExecutor:
    def submit(self, fn, *args):
        fn(*args)


@pytest.fixture(autouse=True)
def cover_env(quick_services, tmp_path):
    """A real Covers with a render folder, a real cover cache holding a
    200x300 PNG for ``URL``, and inline renders; installed before the
    engine is built."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    from memanga.gui.cache import CoverCache
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.covers import Covers

    cache = CoverCache(tmp_path / "config", EventBus())
    key = cache.key_for(URL)
    image = QImage(200, 300, QImage.Format.Format_RGB32)
    image.fill(QColor(*BASE))
    painter = QPainter(image)
    painter.fillRect(QRect(90, 140, 20, 20), QColor(*CENTRE))
    painter.end()
    assert image.save(str(cache.path_for_key(key)), "PNG")
    events = EventBus()
    controller = SimpleNamespace(events=events, is_closing=lambda: False, worker=None,
                                 config=None, network=None)
    covers = Covers(controller, cache, render_dir=tmp_path / "renders",
                    executor=InlineExecutor())
    events.subscribe("cover_rendered", covers.on_cover_rendered)
    quick_services.cover_cache = cache
    quick_services.covers = covers
    yield SimpleNamespace(covers=covers, events=events, key=key)
    covers.stop()


def _cover(make_item, named_items, props="", size="width: 120; height: 180"):
    host = make_item(HOST % (size + "\n" + props))
    (cover,) = named_items(host, "cover")
    return host, cover


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _until(qtbot, cover_env, condition, timeout=5000):
    """Waits for ``condition``, delivering the service's bus meanwhile."""
    def check():
        cover_env.events.poll()
        return condition()
    qtbot.waitUntil(check, timeout=timeout)


def _wait_ready(qtbot, quick_window, snippet, cover_env, image):
    probe = snippet(quick_window.engine, READY_PROBE)
    probe.setProperty("target", image)
    _until(qtbot, cover_env, lambda: probe.property("ready") is True)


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


def _hex(color):
    from PySide6.QtGui import QColor

    return color.name(QColor.NameFormat.HexRgb).lower()


def _source(image) -> str:
    return image.property("source").toString()


# 1
def test_the_tint_shows_at_once(quick_window, make_item, named_items, cover_env,
                                assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items, "shadow: false; hue: 238")
    tint = _one(named_items, cover, "coverTint")
    assert _hex(tint.property("color")) == cover_env.covers.tint(238, False)
    assert tint.property("radius") == 12
    assert_quiet(quick_window)


def test_without_the_service_only_the_tint_shows(quick_window, make_item, named_items,
                                                 assert_quiet):
    host = make_item("import QtQuick\nimport MeManga.Controls\n"
                     "Cover { objectName: \"bare\"; width: 120; height: 180 }")
    tint = _one(named_items, host, "coverTint")
    assert tint.property("visible") is True
    assert _source(_one(named_items, host, "coverPlaceholder")) == ""
    assert_quiet(quick_window)


# 2
def test_placeholder_loads_from_a_file_with_bands_and_round_corners(
        qtbot, quick_window, make_item, named_items, snippet, cover_env, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items, "shadow: false")
    placeholder = _one(named_items, cover, "coverPlaceholder")
    _wait_ready(qtbot, quick_window, snippet, cover_env, placeholder)
    assert _source(placeholder).startswith("file:")
    assert cover.property("loaded") is False
    assert _close(_pixel(quick_window, cover, *OUTSIDE_CORNER), MAGENTA)
    colour = _pixel(quick_window, cover, 20, 20)
    assert any(_close(colour, band) for band in _bands(0, False)), colour
    assert_quiet(quick_window)


# 3
def test_the_theme_changes_tint_and_placeholder(qtbot, quick_window, make_item, named_items,
                                                snippet, cover_env, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items, "shadow: false")
    placeholder = _one(named_items, cover, "coverPlaceholder")
    tint = _one(named_items, cover, "coverTint")
    _wait_ready(qtbot, quick_window, snippet, cover_env, placeholder)
    light = _pixel(quick_window, cover, 60, 90)
    light_source = _source(placeholder)
    quick_window.services.appearance.setTheme("dark")
    assert _hex(tint.property("color")) == cover_env.covers.tint(0, True)
    assert "/0/1/0/" in cover.property("placeholderId")
    _until(qtbot, cover_env, lambda: _source(placeholder) not in ("", light_source))
    _until(qtbot, cover_env, lambda: _pixel(quick_window, cover, 60, 90) != light)
    dark = _pixel(quick_window, cover, 60, 90)
    assert any(_close(dark, band) for band in _bands(0, True)), dark
    assert_quiet(quick_window)


# 4
def test_a_cached_cover_is_shown_with_round_corners(qtbot, quick_window, make_item,
                                                    named_items, cover_env, assert_quiet):
    _host, cover = _cover(make_item, named_items,
                          f'shadow: false; coverKey: "{cover_env.key}"')
    _until(qtbot, cover_env, lambda: cover.property("loaded") is True)
    assert _source(_one(named_items, cover, "coverImage")).startswith("file:")
    assert _close(_pixel(quick_window, cover, 60, 90), CENTRE)
    assert _close(_pixel(quick_window, cover, 20, 30), BASE)
    assert _close(_pixel(quick_window, cover, *OUTSIDE_CORNER), MAGENTA)
    assert _close(_pixel(quick_window, cover, *INSIDE_CORNER), BASE)
    assert_quiet(quick_window)


# 5
def test_an_unknown_key_keeps_the_placeholder(qtbot, quick_window, make_item, named_items,
                                              snippet, cover_env, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items,
                          'shadow: false; coverKey: "' + "f" * 32 + '"')
    _wait_ready(qtbot, quick_window, snippet, cover_env,
                _one(named_items, cover, "coverPlaceholder"))
    _wait_ready(qtbot, quick_window, snippet, cover_env,
                _one(named_items, cover, "coverImage"))
    colour = _pixel(quick_window, cover, 20, 20)
    assert any(_close(colour, band) for band in _bands(0, False)), colour
    assert_quiet(quick_window)


def test_no_source_uses_an_image_provider(qtbot, quick_window, make_item, named_items,
                                          cover_env, assert_quiet):
    _host, cover = _cover(make_item, named_items,
                          f'shadow: false; coverKey: "{cover_env.key}"')
    _until(qtbot, cover_env, lambda: cover.property("loaded") is True)
    for name in ("coverPlaceholder", "coverImage"):
        assert not _source(_one(named_items, cover, name)).startswith("image://")
    assert_quiet(quick_window)


# 6
def test_image_ids(quick_window, make_item, named_items, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items, "hue: 238; letter: 66",
                          size="width: 148; height: 222")
    assert cover.property("placeholderId") == "p/238/0/66/148x222/12/100"
    assert cover.property("coverId") == ""
    cover.setProperty("coverKey", "0123456789abcdef0123456789abcdef")
    assert cover.property("coverId") == (
        "u/0123456789abcdef0123456789abcdef/238/0/66/148x222/12/100")
    assert_quiet(quick_window)


def test_the_radius_never_exceeds_half_a_side(quick_window, make_item, named_items,
                                              assert_quiet):
    _host, cover = _cover(make_item, named_items, size="width: 10; height: 30")
    assert cover.property("placeholderId").endswith("/10x30/5/100")
    cover.setProperty("width", 0)
    assert cover.property("placeholderId") == ""
    assert _source(_one(named_items, cover, "coverPlaceholder")) == ""
    assert_quiet(quick_window)


# 7
def test_shadow_layers(quick_window, make_item, named_items, assert_quiet):
    quick_window.services.appearance.setTheme("light")
    _host, cover = _cover(make_item, named_items)
    (shadow,) = named_items(cover, "shadowImage")
    assert "/22/-14/" in _source(shadow)
    _host, flat = _cover(make_item, named_items, "shadow: false")
    assert named_items(flat, "shadowImage") == []
    assert_quiet(quick_window)


# 8
def test_accessible_name_or_ignored(quick_window, make_item, named_items, assert_quiet):
    probes = ("property bool a11yIgnored: Accessible.ignored\n"
              "property bool isGraphic: Accessible.role === Accessible.Graphic\n")
    _host, named = _cover(make_item, named_items, probes + 'name: "Blue Lock cover"')
    assert named.property("a11yIgnored") is False
    assert named.property("isGraphic") is True
    _host, silent = _cover(make_item, named_items, probes)
    assert silent.property("a11yIgnored") is True
    assert_quiet(quick_window)


# 9
def test_app_covers_answers_qml(quick_window, snippet, cover_env, assert_quiet):
    probe = snippet(quick_window.engine, """
import QtQuick
import MeManga.Backend
QtObject {
    property string emptyKey: App.covers.key("")
    property int hue: App.covers.hue("Blue Lock")
    property int letter: App.covers.letter("one piece")
    property int revision: App.covers.revision
    property string tint: App.covers.tint(238, true)
    property string badFile: App.covers.file("nonsense")
}
""")
    assert probe.property("emptyKey") == ""
    assert probe.property("hue") == 238
    assert probe.property("letter") == ord("O")
    assert probe.property("revision") == 0
    assert probe.property("tint") == cover_env.covers.tint(238, True)
    assert probe.property("badFile") == ""
    assert_quiet(quick_window)
