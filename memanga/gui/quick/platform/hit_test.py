"""The title bar's hit test and client area as plain numbers, for a window
that draws its own caption over the system frame (``chrome_windows``).
No Qt and no system calls here.

Rectangles are ``(left, top, right, bottom)`` tuples in device pixels;
right and bottom are outside the rectangle, as in a Win32 RECT. The bar's
rectangles (``exclusions``, ``max_button``) are relative to the client
area's top-left corner.
"""

from __future__ import annotations

from typing import Iterable

Rect = tuple[int, int, int, int]

# WM_NCHITTEST answers (winuser.h).
HTCLIENT = 1
HTCAPTION = 2
HTMINBUTTON = 8
HTMAXBUTTON = 9
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17
HTCLOSE = 20


def signed_word(value: int) -> int:
    """The low 16 bits of ``value`` as a signed number (two's complement)."""
    word = int(value) & 0xFFFF
    return word - 0x10000 if word & 0x8000 else word


def point_from_lparam(lparam: int) -> tuple[int, int]:
    """The screen point packed in a mouse message's ``lParam``: x in the
    low word, y in the high word, both signed (a screen left of or above
    the primary one has negative coordinates)."""
    return signed_word(lparam), signed_word(int(lparam) >> 16)


def _inside(x: int, y: int, rect: Rect) -> bool:
    left, top, right, bottom = rect
    return left <= x < right and top <= y < bottom


def _border(x: int, y: int, width: int, height: int, border: int) -> int | None:
    """The resize code at (x, y) of a window ``width`` x ``height``, or
    None away from its borders. A corner is a ``2 * border`` square and
    wins over the edges."""
    top, bottom = y < border, y >= height - border
    left, right = x < border, x >= width - border
    if not (top or bottom or left or right):
        return None
    corner = 2 * border
    near_top, near_bottom = y < corner, y >= height - corner
    near_left, near_right = x < corner, x >= width - corner
    if (top or left) and near_top and near_left:
        return HTTOPLEFT
    if (top or right) and near_top and near_right:
        return HTTOPRIGHT
    if (bottom or left) and near_bottom and near_left:
        return HTBOTTOMLEFT
    if (bottom or right) and near_bottom and near_right:
        return HTBOTTOMRIGHT
    if top:
        return HTTOP
    if bottom:
        return HTBOTTOM
    return HTLEFT if left else HTRIGHT


def code(x: int, y: int, window: Rect, *, bar_height: int, exclusions: Iterable[Rect],
         max_button: Rect | None, border: int, maximized: bool,
         fullscreen: bool) -> int | None:
    """The answer to WM_NCHITTEST for the screen point (``x``, ``y``), or
    None to leave it to the system. ``window`` is the client area on the
    screen (the whole window unless maximised). In order: outside the
    window or in fullscreen, None; the resize borders (not when
    maximised); the maximise button; another control of the bar
    (``exclusions``); the rest of the bar, the caption; below it, the
    client area."""
    if fullscreen or not _inside(x, y, window):
        return None
    left, top, right, bottom = window
    rx, ry = x - left, y - top
    if not maximized:
        edge = _border(rx, ry, right - left, bottom - top, border)
        if edge is not None:
            return edge
    if max_button is not None and _inside(rx, ry, max_button):
        return HTMAXBUTTON
    if any(_inside(rx, ry, rect) for rect in exclusions):
        return HTCLIENT
    if ry < bar_height:
        return HTCAPTION
    return HTCLIENT


def client_rect(proposed: Rect, *, maximized: bool, frame: tuple[int, int]) -> Rect:
    """The client area for the window rectangle ``proposed``: all of it,
    or when maximised inset by the frame thickness (``frame`` is the
    horizontal and vertical thickness), because a maximised window
    reaches past the screen's edges by that much."""
    if not maximized:
        return proposed
    fx, fy = frame
    left, top, right, bottom = proposed
    return left + fx, top + fy, right - fx, bottom - fy


def scale(rect, ratio: float) -> Rect:
    """``rect`` multiplied by ``ratio`` and rounded to whole pixels."""
    return tuple(int(round(float(value) * ratio)) for value in rect)  # type: ignore[return-value]
