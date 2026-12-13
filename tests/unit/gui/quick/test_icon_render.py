"""The icon set and its renderer: the files are plain stroke shapes, every
listed icon renders, the colour is applied to every drawn pixel and bad ids
never raise."""

from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET

import pytest

from memanga.gui.quick.providers import icon_render as ir

SVG_NS = "{http://www.w3.org/2000/svg}"
ALLOWED_TAGS = {"svg", "g", "path", "rect", "circle"}
ALLOWED_COLOURS = {"none", "#000"}


def _files():
    return sorted(p.stem for p in ir.icons_dir().glob("*.svg"))


def test_icon_files_match_the_name_list():
    assert _files() == sorted(ir.ICON_NAMES)
    for name in ir.ICON_NAMES:
        assert re.fullmatch(r"[a-z]+(?:-[a-z]+)*", name), name


@pytest.mark.parametrize("name", ir.ICON_NAMES)
def test_icon_files_are_plain_shapes(name):
    text = (ir.icons_dir() / f"{name}.svg").read_text(encoding="utf-8")
    for banned in ("href", "style", "<text", "<image", "<script"):
        assert banned not in text, (name, banned)
    root = ET.fromstring(text)
    assert root.tag == SVG_NS + "svg"
    assert root.get("viewBox") == "0 0 16 16"
    for element in root.iter():
        assert element.tag.startswith(SVG_NS), (name, element.tag)
        assert element.tag[len(SVG_NS):] in ALLOWED_TAGS, (name, element.tag)
        for attribute in ("fill", "stroke"):
            value = element.get(attribute)
            assert value is None or value in ALLOWED_COLOURS, (name, attribute, value)


@pytest.mark.parametrize("name", ir.ICON_NAMES)
def test_every_icon_is_a_valid_svg(name):
    from PySide6.QtCore import QByteArray
    from PySide6.QtSvg import QSvgRenderer

    data = (ir.icons_dir() / f"{name}.svg").read_bytes()
    assert QSvgRenderer(QByteArray(data)).isValid()


@pytest.mark.parametrize("id_, expected", [
    ("close/3e6a2e/16", ("close", "3e6a2e", 16)),
    ("chevron-left/803E6A2E/512", ("chevron-left", "803E6A2E", 512)),
    ("more/000000/1", ("more", "000000", 1)),
    ("unknown/000000/16", None),
    ("../close/000000/16", None),
    ("../close", None),
    ("close/zz/16", None),
    ("close/000000/0", None),
    ("close/000000/513", None),
    ("close/000000/-1", None),
    ("close/000000/1.5", None),
    ("close/000000", None),
    ("", None),
])
def test_parse_accepts_and_rejects(id_, expected):
    assert ir.parse(id_) == expected


def test_render_size_and_format(qapp_session):
    from PySide6.QtGui import QImage

    image = ir.render("close", "000000", 32)
    assert (image.width(), image.height()) == (32, 32)
    assert image.format() == QImage.Format.Format_ARGB32_Premultiplied


def _pixels(image):
    for y in range(image.height()):
        for x in range(image.width()):
            yield x, y, image.pixelColor(x, y)


def test_render_tints_every_drawn_pixel(qapp_session):
    image = ir.cached("close/3e6a2e/32")
    solid = [c for _, _, c in _pixels(image) if c.alpha() == 255]
    assert solid
    assert {c.name() for c in solid} == {"#3e6a2e"}
    assert image.pixelColor(0, 31).alpha() == 0


def test_render_keeps_the_colour_alpha(qapp_session):
    image = ir.cached("minus/803e6a2e/32")
    assert abs(max(c.alpha() for _, _, c in _pixels(image)) - 0x80) <= 1


@pytest.mark.parametrize("name", ir.ICON_NAMES)
def test_every_icon_draws_something(qapp_session, name):
    image = ir.render(name, "000000", 32)
    drawn = sum(1 for _, _, c in _pixels(image) if c.alpha() > 0)
    assert drawn > 20, name


def test_cache_returns_the_same_image(qapp_session):
    assert ir.cached("check/000000/24") is ir.cached("check/000000/24")


def test_bad_id_gives_one_transparent_pixel_and_never_raises(qapp_session, caplog):
    bad_id = f"no-such-icon-{uuid.uuid4().hex}/000000/16"
    with caplog.at_level("WARNING", logger="memanga.gui.quick"):
        image = ir.cached(bad_id)
        ir.cached(bad_id)
    assert (image.width(), image.height()) == (1, 1)
    assert image.pixelColor(0, 0).alpha() == 0
    assert len([r for r in caplog.records if bad_id in r.getMessage()]) == 1


def test_unreadable_icon_file_gives_one_transparent_pixel(qapp_session, monkeypatch, tmp_path):
    monkeypatch.setattr(ir, "icons_dir", lambda: tmp_path)
    monkeypatch.setattr(ir, "_svg_bytes", {})
    monkeypatch.setattr(ir, "_cache", ir.OrderedDict())
    image = ir.cached("plus/000000/16")
    assert (image.width(), image.height()) == (1, 1)
    (tmp_path / "plus.svg").write_text("<svg", encoding="utf-8")
    image = ir.cached("plus/000000/17")
    assert (image.width(), image.height()) == (1, 1)
