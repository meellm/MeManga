"""The shadow image provider behind the Shadow control: images load, the
nine-slice borders match the Python maths and the layout follows the CSS
shadow geometry."""

from __future__ import annotations

LARGE_CARD = 'radius: 24; blur: 40; spread: -24; offsetY: 18; shadowColor: "403C3214"'


def _shadow(make_item, named_items, size, layer=LARGE_CARD):
    width, height = size
    item = make_item(
        "import QtQuick\nimport MeManga.Controls\n"
        f"Shadow {{ width: {width}; height: {height}; {layer} }}")
    (image,) = named_items(item, "shadowImage")
    return item, image


def test_shadow_image_loads_and_borders_match_python(quick_window, make_item, named_items,
                                                     assert_quiet):
    from memanga.gui.quick.providers import shadow_maths as sm

    item, image = _shadow(make_item, named_items, (400, 300))
    dpr100 = round(item.property("dpr") * 100)
    spec = sm.parse(f"24/40/-24/403C3214/{dpr100}")
    # Loaded: the image has the provider's size and the item is shown.
    # (`status` and the `border` group are types Python cannot convert;
    # `edge` is what all four borders are bound to.)
    assert image.property("sourceSize").width() == sm.image_px(spec)
    assert image.property("visible") is True
    assert image.property("edge") == sm.border_px(spec)
    assert_quiet(quick_window)


def test_shadow_geometry(quick_window, make_item, named_items, assert_quiet):
    _item, image = _shadow(make_item, named_items, (400, 300))
    # x = offsetX - spread - pad, y = offsetY - spread - pad (pad 60).
    assert image.property("x") == -(-24) - 60 + 0
    assert image.property("y") == 18 + 24 - 60
    scale = image.property("scale")
    assert abs(image.property("width") * scale - (400 + 72)) < 1e-6
    assert abs(image.property("height") * scale - (300 + 72)) < 1e-6
    assert image.property("visible") is True
    assert_quiet(quick_window)


def test_shadow_hides_when_the_item_is_too_small(quick_window, make_item, named_items,
                                                 assert_quiet):
    _item, image = _shadow(make_item, named_items, (60, 60))
    assert image.property("visible") is False
    assert_quiet(quick_window)


def test_unknown_shadow_id_does_not_break_the_item(quick_window, make_item, named_items,
                                                   assert_quiet):
    _item, image = _shadow(make_item, named_items, (400, 300),
                           layer='radius: 24; blur: 2; shadowColor: "zz"')
    size = image.property("sourceSize")
    assert image.property("visible") is False or (size.width(), size.height()) == (1, 1)
    # The provider logs the bad id; the engine reports nothing.
    assert_quiet(quick_window)
