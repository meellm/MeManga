"""Cover image maths: OKLCH colours, image ids, the striped placeholder,
rounded corners, the scale-and-crop and the scaled decode. No QML engine."""

from __future__ import annotations

import pytest

from memanga.gui.quick.providers import cover_maths as cm

KEY = "0123456789abcdef0123456789abcdef"


def _hex(color) -> str:
    return "#%02x%02x%02x" % color


def _rgb(image, x, y):
    color = image.pixelColor(x, y)
    return color.red(), color.green(), color.blue()


def _alpha(image, x, y) -> int:
    return image.pixelColor(x, y).alpha()


def _close(actual, expected, tolerance):
    return all(abs(a - e) <= tolerance for a, e in zip(actual, expected))


def _spec(kind="p", w=120, h=180, radius=0.0, dpr100=100, hue=215, dark=False, letter=""):
    return cm.CoverSpec(kind, KEY if kind == "u" else "", hue, dark, letter, w, h, radius, dpr100)


# 3
@pytest.mark.parametrize("lch, expected", [
    ((0.80, 0.05, 215), "#9ac7d2"), ((0.76, 0.05, 215), "#8dbac5"),
    ((0.40, 0.05, 215), "#244f59"), ((0.35, 0.05, 215), "#15414b"),
    ((0.80, 0.05, 25), "#dcb2ae"), ((0.50, 0.05, 140), "#546b4f"),
    ((0.72, 0.05, 300), "#a99ec0"),
])
def test_oklch_reference_colours(lch, expected):
    rgb = cm.oklch_to_rgb(*lch)
    reference = tuple(int(expected[i:i + 2], 16) for i in (1, 3, 5))
    assert _close(rgb, reference, 1), (_hex(rgb), expected)


def test_stripe_colours_follow_the_theme(qapp):
    light = [c.name() for c in cm.stripe_colors(215, False)]
    dark = [c.name() for c in cm.stripe_colors(215, True)]
    assert light[:2] == ["#9ac7d2", "#8dbac5"]
    assert dark[:2] == ["#244f59", "#15414b"]


# 4
def test_parse_round_trips_both_kinds():
    assert cm.parse(f"u/{KEY}/238/1/66/148x222/12/200") == cm.CoverSpec(
        "u", KEY, 238, True, "B", 148, 222, 12.0, 200)
    assert cm.parse("p/0/0/0/34x48/7/100") == cm.CoverSpec(
        "p", "", 0, False, "", 34, 48, 7.0, 100)
    assert cm.parse("p/12/0/79/120x180/12.5/150?v=4") == cm.CoverSpec(
        "p", "", 12, False, "O", 120, 180, 12.5, 150)


@pytest.mark.parametrize("bad", [
    "u/0123/238/0/66/148x222/12/100",          # key
    f"u/{KEY.upper()}/238/0/66/148x222/12/100",
    "p/360/0/66/148x222/12/100",                # hue
    "p/10/2/66/148x222/12/100",                 # dark
    "p/10/0/66/0x222/12/100",                   # size 0
    "p/10/0/66/1025x222/12/100",                # size above MAX_SIDE
    "p/10/0/66/148x222/75/100",                 # radius above half
    "p/10/0/66/148x222/-1/100",
    "p/10/0/66/148x222/12/49",                  # dpr100
    "p/10/0/66/148x222/12/801",
    "p/10/0/55296/148x222/12/100",              # surrogate code point
    "p/10/0/1114112/148x222/12/100",
    "p/10/0/66/148x222/12",                     # part count
    f"u/{KEY}/10/0/66/148x222/12/100/9",
    "x/10/0/66/148x222/12/100",
    "",
])
def test_parse_refuses_invalid_ids(bad):
    assert cm.parse(bad) is None


# 5
def test_placeholder_bands(qapp):
    image = cm.placeholder(_spec())
    assert (image.width(), image.height()) == (120, 180)
    band1, band2, _ink = (c.getRgb()[:3] for c in cm.stripe_colors(215, False))
    for (x, y), band in (((3, 3), band1), ((12, 12), band2), ((30, 30), band2),
                         ((20, 20), band1)):
        assert _close(_rgb(image, x, y), band, 2), ((x, y), _rgb(image, x, y), band)


# 6
def test_placeholder_at_dpr_2(qapp):
    image = cm.placeholder(_spec(dpr100=200))
    assert (image.width(), image.height()) == (240, 360)
    band1, band2, _ink = (c.getRgb()[:3] for c in cm.stripe_colors(215, False))
    assert _close(_rgb(image, 6, 6), band1, 2)
    assert _close(_rgb(image, 24, 24), band2, 2)


@pytest.fixture
def fonts(qapp):
    """The bundled faces (a test host may have no system font)."""
    from memanga.gui.quick import launch

    launch.load_fonts()


# 7
def test_placeholder_letter_only_in_the_middle(fonts):
    plain = cm.placeholder(_spec())
    lettered = cm.placeholder(_spec(letter="B"))
    centre = [(x, y) for x in range(40, 80) for y in range(60, 120)]
    assert any(plain.pixel(x, y) != lettered.pixel(x, y) for x, y in centre)
    corner = [(x, y) for x in range(10) for y in range(10)]
    assert all(plain.pixel(x, y) == lettered.pixel(x, y) for x, y in corner)
    small = cm.placeholder(_spec(w=34, h=48))
    small_lettered = cm.placeholder(_spec(w=34, h=48, letter="B"))
    assert small == small_lettered


# 8
def test_rounded_corners(qapp):
    from PySide6.QtGui import QColor, QImage

    image = QImage(100, 150, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#ff0000"))
    result = cm.rounded(image, 12)
    assert (result.width(), result.height()) == (100, 150)
    assert _alpha(result, 0, 0) == 0
    assert _alpha(result, 50, 75) == 255
    assert _alpha(result, 2, 2) == 0
    assert _alpha(result, 12, 1) == 255
    assert cm.rounded(image, 0) is image


# 9
def test_fitted_scales_crops_and_rounds(qapp):
    from PySide6.QtGui import QColor, QImage

    red = QImage(300, 300, QImage.Format.Format_RGB32)
    red.fill(QColor("#ff0000"))
    result = cm.fitted(red, _spec(w=100, h=150, radius=10))
    assert (result.width(), result.height()) == (100, 150)
    assert _close(_rgb(result, 50, 75), (255, 0, 0), 1)
    assert _alpha(result, 0, 0) == 0
    assert _alpha(result, 99, 149) == 0


def test_fitted_crops_top_and_bottom_equally(qapp):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    tall = QImage(100, 400, QImage.Format.Format_RGB32)
    tall.fill(QColor("#ff0000"))
    painter = QPainter(tall)
    painter.fillRect(QRect(0, 175, 100, 50), QColor("#0000ff"))
    painter.end()
    result = cm.fitted(tall, _spec(w=100, h=150))
    assert all(_close(_rgb(result, x, 75), (0, 0, 255), 1) for x in range(100))
    assert _close(_rgb(result, 50, 2), (255, 0, 0), 1)
    assert _close(_rgb(result, 50, 147), (255, 0, 0), 1)


# 10
@pytest.mark.parametrize("dpr100, size", [(100, (120, 180)), (200, (240, 360))])
def test_read_scaled_gives_the_exact_pixel_box(qapp, tmp_path, dpr100, size):
    from PySide6.QtGui import QColor, QImage

    path = tmp_path / f"{KEY}.jpg"  # a PNG under the cache's .jpg name
    source = QImage(600, 900, QImage.Format.Format_RGB32)
    source.fill(QColor("#00ff00"))
    assert source.save(str(path), "PNG")
    result = cm.read_scaled(str(path), _spec(kind="u", dpr100=dpr100))
    assert result is not None
    assert (result.width(), result.height()) == size
    assert _close(_rgb(result, size[0] // 2, size[1] // 2), (0, 255, 0), 1)


def test_read_scaled_refuses_what_is_not_an_image(qapp, tmp_path):
    path = tmp_path / "not-an-image.jpg"
    path.write_bytes(b"<html>blocked</html>")
    assert cm.read_scaled(str(path), _spec(kind="u")) is None
    assert cm.read_scaled(str(tmp_path / "missing.jpg"), _spec(kind="u")) is None


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_read_scaled_reads_a_cover_by_its_bytes_not_its_name(qapp, tmp_path, fmt):
    from PIL import Image

    path = tmp_path / f"{KEY}.jpg"
    Image.new("RGB", (60, 90), (0, 255, 0)).save(path, fmt)
    result = cm.read_scaled(str(path), _spec(kind="u"))
    assert result is not None
    assert _close(_rgb(result, 60, 90), (0, 255, 0), 8)


def test_a_cover_qt_cannot_read_is_read_with_pillow(qapp, tmp_path, monkeypatch):
    from PIL import Image
    from memanga.gui.quick.providers import image_readers

    monkeypatch.setattr(image_readers, "_formats", frozenset({"png", "jpeg"}))
    path = tmp_path / f"{KEY}.jpg"
    turned = Image.new("RGB", (90, 60), (0, 255, 0))
    turned.paste((0, 0, 255), (0, 0, 45, 60))
    exif = Image.Exif()
    exif[0x0112] = 6
    turned.save(path, "WEBP", exif=exif)
    result = cm.read_scaled(str(path), _spec(kind="u"))
    assert result is not None
    assert (result.width(), result.height()) == (120, 180)
    assert _close(_rgb(result, 60, 30), (0, 0, 255), 12)
    assert _close(_rgb(result, 60, 150), (0, 255, 0), 12)
    path.write_bytes(path.read_bytes()[:40])
    assert cm.read_scaled(str(path), _spec(kind="u")) is None


def test_read_scaled_refuses_a_document_named_as_a_cover(qapp, tmp_path):
    path = tmp_path / f"{KEY}.jpg"
    path.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" width="60" height="90">'
                     b'<rect width="60" height="90" fill="lime"/></svg>')
    assert cm.read_scaled(str(path), _spec(kind="u")) is None


# 11: what the render workers draw
def test_render_reads_the_cover_of_a_u_spec(qapp, tmp_path):
    from PySide6.QtGui import QColor, QImage

    source = QImage(600, 900, QImage.Format.Format_RGB32)
    source.fill(QColor("#00ff00"))
    assert source.save(str(tmp_path / f"{KEY}.jpg"), "PNG")
    result = cm.render(_spec(kind="u"), lambda key: tmp_path / f"{key}.jpg")
    assert (result.width(), result.height()) == (120, 180)
    assert _close(_rgb(result, 60, 90), (0, 255, 0), 1)


@pytest.mark.parametrize("kind, path_for_key", [
    ("p", None),
    ("u", None),  # no cache
    ("u", lambda key: "/no/such/folder/x.jpg"),  # a missing file
])
def test_render_falls_back_to_the_placeholder(qapp, kind, path_for_key):
    spec = _spec(kind=kind)
    result = cm.render(spec, path_for_key)
    expected = cm.placeholder(spec)
    assert (result.width(), result.height()) == (expected.width(), expected.height())
    assert result == expected


def test_band_color_is_band_one(qapp):
    for hue, dark in ((0, False), (238, True), (167, False)):
        band1, _band2, _ink = cm.stripe_colors(hue, dark)
        assert cm.band_color(hue, dark) == band1.name()
        assert cm.band_color(hue, dark).startswith("#") and len(cm.band_color(hue, dark)) == 7
