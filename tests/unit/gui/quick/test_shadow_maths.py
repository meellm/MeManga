"""The shadow image maths: id parsing, nine-slice sizes, the edge profile
and the rendered images."""

from __future__ import annotations

import math
import uuid

import pytest

from memanga.gui.quick.providers import shadow_maths as sm

# The design's shadow layers: (radius, blur, spread, colour).
DESIGN_LAYERS = [
    (24, 2, 0, "0F3C3214"),
    (24, 40, -24, "403C3214"),
    (12, 22, -14, "73281E0A"),
    (12, 24, -12, "B3000000"),
    (28, 90, -30, "99000000"),
    (14, 40, -16, "73000000"),
]


def _id(radius, blur, spread, colour, dpr100):
    return f"{radius}/{blur}/{spread}/{colour}/{dpr100}"


@pytest.mark.parametrize("dpr100", [100, 200])
@pytest.mark.parametrize("layer", DESIGN_LAYERS)
def test_parse_accepts_the_design_tokens(layer, dpr100):
    spec = sm.parse(_id(*layer, dpr100))
    assert spec == sm.ShadowSpec(*map(float, layer[:3]), layer[3], dpr100)


def test_parse_accepts_decimal_numbers():
    spec = sm.parse("12.5/2.5/-0.5/000000/125")
    assert spec == sm.ShadowSpec(12.5, 2.5, -0.5, "000000", 125)


@pytest.mark.parametrize("id_", [
    "",
    "24/2/0",
    "a/2/0/000000/100",
    "24/-2/0/000000/100",
    "24/300/0/000000/100",
    "24/2/0/00000/100",
    "24/2/0/000000/10",
    "-1/2/0/000000/100",
    "24/2/0/zz/100",
    "24/2/0/000000/100/1",
])
def test_parse_rejects_bad_ids(id_):
    assert sm.parse(id_) is None


def _spec(radius, blur, spread, dpr100=100, colour="000000"):
    return sm.ShadowSpec(radius, blur, spread, colour, dpr100)


def test_pad_and_border():
    assert sm.pad(2) == 3
    assert sm.pad(40) == 60
    assert sm.border(_spec(24, 2, 0)) == 30
    assert sm.border(_spec(24, 40, -24)) == 120
    assert sm.shadow_radius(0, 10) == 0
    assert sm.shadow_radius(0, -10) == 0
    assert sm.shadow_radius(12, -14) == 0
    assert sm.shadow_radius(24, 4) == 28


def test_border_px_rounds_up_at_fractional_ratios():
    spec = _spec(24, 2, 0, dpr100=125)
    assert sm.border_px(spec) == 38
    assert sm.image_px(spec) == 77


def test_edge_profile_is_monotonic_and_half_at_the_box_edge():
    spec = _spec(0, 40, 0)
    profile = sm.edge_profile(spec)
    assert len(profile) == sm.border_px(spec)
    assert all(a <= b for a, b in zip(profile, profile[1:]))
    # Pixel i has its centre at d = i + 0.5 - pad from the box edge.
    nearest = min(range(len(profile)), key=lambda i: abs(i + 0.5 - sm.pad(40)))
    assert abs(profile[nearest] - 0.5) < 0.03
    assert profile[0] < 0.01
    assert profile[-1] > 0.99


def _alpha(image, x, y):
    return image.pixelColor(x, y).alpha()


def test_render_square_path_size_symmetry_and_colour(qapp_session):
    from PySide6.QtGui import QImage

    image = sm.render(sm.parse("0/40/-24/403C3214/100"))
    n = 241
    assert (image.width(), image.height()) == (n, n)
    assert image.format() == QImage.Format.Format_ARGB32_Premultiplied
    for i in range(0, n, 17):
        for j in range(0, n, 23):
            pixel = image.pixel(i, j)
            assert pixel == image.pixel(n - 1 - i, j), (i, j)
            assert pixel == image.pixel(i, n - 1 - j), (i, j)
    centre = image.pixelColor(n // 2, n // 2)
    assert abs(centre.alpha() - 0x40) <= 2
    assert _alpha(image, 0, 0) == 0
    # pixelColor un-premultiplies.
    for got, want in zip((centre.red(), centre.green(), centre.blue()), (0x3C, 0x32, 0x14)):
        assert abs(got - want) <= 2


def test_render_rounded_path_corner_is_lighter_than_the_edge(qapp_session):
    spec = sm.parse("24/2/0/0F3C3214/200")
    image = sm.render(spec)
    n = sm.image_px(spec)
    assert (image.width(), image.height()) == (n, n)
    # 1 logical px inside the box edge, which sits pad px inside the image.
    depth = round((sm.pad(2) + 1) * spec.dpr)
    edge = _alpha(image, n // 2, depth)
    corner = _alpha(image, depth, depth)
    assert edge > corner
    # Mirrored quadrants: symmetric in both directions.
    assert image.pixel(depth, n // 3) == image.pixel(n - 1 - depth, n // 3)
    assert image.pixel(n // 3, depth) == image.pixel(n // 3, n - 1 - depth)


def test_large_rounded_quadrants_use_half_resolution(qapp_session):
    spec = sm.parse("20/30/0/000000/200")
    assert (sm.border_px(spec) + 1) ** 2 > sm.MAX_QUADRANT_PIXELS
    image = sm.render(spec)
    assert image.width() == sm.image_px(spec)
    centre = sm.border_px(spec)
    assert abs(_alpha(image, centre, centre) - 255) <= 2


def test_cache_returns_the_same_image_and_bad_ids_give_one_pixel(qapp_session, caplog):
    first = sm.cached("0/2/0/000000/100")
    assert sm.cached("0/2/0/000000/100") is first
    bad_id = f"bad-id-{uuid.uuid4().hex}"
    with caplog.at_level("WARNING", logger="memanga.gui.quick"):
        bad = sm.cached(bad_id)
        sm.cached(bad_id)
    assert (bad.width(), bad.height()) == (1, 1)
    assert bad.pixelColor(0, 0).alpha() == 0
    assert len([r for r in caplog.records if bad_id in r.getMessage()]) == 1


def test_no_blur_and_no_corner_is_one_opaque_pixel(qapp_session):
    image = sm.render(sm.parse("0/0/0/FF000000/100"))
    assert (image.width(), image.height()) == (1, 1)
    assert _alpha(image, 0, 0) == 255


def test_pad_matches_three_sigma():
    for blur in (2, 22, 40, 90):
        assert sm.pad(blur) == math.ceil(3 * blur / 2)
