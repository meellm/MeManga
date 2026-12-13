"""The title bar's hit test maths for MeManga's own caption over the
system frame (S46): signed coordinates from a message, the resize
borders at 100 % and 150 %, the maximise button, the bar's controls,
the caption, and the client area when maximised. Numbers only."""

from __future__ import annotations

import pytest

from memanga.gui.quick.platform import hit_test as ht

# A 1100 x 750 window at (200, 100) on the screen, the bar 54 high.
WINDOW = (200, 100, 1300, 850)
MAX = (1012, 0, 1056, 54)
EXCLUSIONS = [(968, 0, 1012, 54), (1056, 0, 1100, 54), (300, 12, 400, 42)]


def _code(x, y, *, window=WINDOW, ratio=1.0, maximized=False, fullscreen=False):
    return ht.code(x, y, window, bar_height=round(54 * ratio),
                   exclusions=[ht.scale(r, ratio) for r in EXCLUSIONS],
                   max_button=ht.scale(MAX, ratio), border=round(8 * ratio),
                   maximized=maximized, fullscreen=fullscreen)


# S46 1
@pytest.mark.parametrize("value, expected", [(0, 0), (1, 1), (0x7FFF, 32767), (0x8000, -32768),
                                             (0xFFFF, -1), (0x1FFFE, -2), (-5, -5)])
def test_signed_word(value, expected):
    assert ht.signed_word(value) == expected


def test_point_from_lparam_on_a_screen_left_of_and_above_the_primary():
    assert ht.point_from_lparam((300 << 16) | 200) == (200, 300)
    lparam = ((-40 & 0xFFFF) << 16) | (-1500 & 0xFFFF)
    assert ht.point_from_lparam(lparam) == (-1500, -40)
    # A sign-extended LPARAM, as a 64-bit message may carry it.
    assert ht.point_from_lparam(-((1 << 16) - 10)) == (10, -1)


# S46 2
@pytest.mark.parametrize("ratio", [1.0, 1.5])
def test_each_edge_and_corner(ratio):
    width, height = round(1100 * ratio), round(750 * ratio)
    window = (200, 100, 200 + width, 100 + height)
    b = round(8 * ratio)
    left, top, right, bottom = window
    mid_x, mid_y = left + width // 2, top + height // 2
    cases = {
        (left, mid_y): ht.HTLEFT, (left + b - 1, mid_y): ht.HTLEFT,
        (right - 1, mid_y): ht.HTRIGHT, (right - b, mid_y): ht.HTRIGHT,
        (mid_x, top): ht.HTTOP, (mid_x, top + b - 1): ht.HTTOP,
        (mid_x, bottom - 1): ht.HTBOTTOM,
        (left, top): ht.HTTOPLEFT, (left + 2 * b - 1, top): ht.HTTOPLEFT,
        (left, top + 2 * b - 1): ht.HTTOPLEFT,
        (right - 1, top): ht.HTTOPRIGHT, (left, bottom - 1): ht.HTBOTTOMLEFT,
        (right - 1, bottom - 1): ht.HTBOTTOMRIGHT,
        (right - 2 * b, bottom - 1): ht.HTBOTTOMRIGHT,
    }
    for (x, y), expected in cases.items():
        assert _code(x, y, window=window, ratio=ratio) == expected, (x, y)
    # Just inside the borders.
    assert _code(left + b, mid_y, window=window, ratio=ratio) == ht.HTCLIENT
    # None when maximised: the bar's corner is caption, the left edge client.
    assert _code(left, top + 30, window=window, ratio=ratio, maximized=True) == ht.HTCAPTION
    assert _code(left, mid_y, window=window, ratio=ratio, maximized=True) == ht.HTCLIENT


# S46 3
def test_the_top_border_wins_over_the_caption_then_the_bar_is_caption():
    assert _code(700, 100) == ht.HTTOP
    assert _code(700, 107) == ht.HTTOP
    assert _code(700, 108) == ht.HTCAPTION
    assert _code(700, 153) == ht.HTCAPTION
    # The top border also wins over the maximise button.
    assert _code(1230, 103) == ht.HTTOP


# S46 4
def test_the_bar_s_regions():
    assert _code(1230, 130) == ht.HTMAXBUTTON
    assert _code(1180, 130) == ht.HTCLIENT  # minimise
    assert _code(1270, 130) == ht.HTCLIENT  # close
    assert _code(550, 130) == ht.HTCLIENT  # a tab
    assert _code(700, 130) == ht.HTCAPTION
    assert _code(700, 154) == ht.HTCLIENT  # below the bar
    assert _code(199, 130) is None
    assert _code(1300, 130) is None
    assert _code(700, 850) is None
    assert _code(700, 130, fullscreen=True) is None
    # At 150 % the regions scale with the window.
    assert _code(200 + 1530, 100 + 60, window=(200, 100, 1850, 1225), ratio=1.5) \
        == ht.HTMAXBUTTON


# S46 5
def test_client_rect_is_inset_only_when_maximised():
    proposed = (-8, -8, 1928, 1048)
    assert ht.client_rect(proposed, maximized=False, frame=(8, 8)) == proposed
    assert ht.client_rect(proposed, maximized=True, frame=(8, 8)) == (0, 0, 1920, 1040)
    assert ht.client_rect((0, 0, 100, 100), maximized=True, frame=(3, 5)) == (3, 5, 97, 95)


def test_scale_rounds_to_whole_pixels():
    assert ht.scale((10, 20.5, 30, 40), 1.5) == (15, 31, 45, 60)
    assert ht.scale((1, 2, 3, 4), 1.0) == (1, 2, 3, 4)
