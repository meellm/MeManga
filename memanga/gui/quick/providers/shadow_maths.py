"""Shadow images for the Qt Quick interface: a CSS box-shadow layer
rendered once as a nine-slice source image.

An image id names one layer: ``<radius>/<blur>/<spread>/<color>/<dpr100>``
(corner radius of the casting item, CSS blur and spread in logical pixels,
colour as hex without "#", device pixel ratio times 100). The image is
square and in physical pixels: a shadow box whose straight edges sit
``pad(blur)`` logical pixels inside the image edges, with one stretchable
centre row and column. The blur follows CSS: a Gaussian with sigma equal to
half the blur length.

No QtQuick import: the engine-free tests use this module directly.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter

logger = logging.getLogger("memanga.gui.quick")

MAX_BLUR = 256
DPR100_RANGE = (50, 800)
CACHE_SIZE = 64
# Rounded quadrants larger than this are computed at half resolution.
MAX_QUADRANT_PIXELS = 40_000
# Integration steps across the Gaussian for rounded corners.
STEPS = 8

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?\Z")
_HEX = re.compile(r"(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})\Z")
_SQRT2 = math.sqrt(2.0)


@dataclass(frozen=True)
class ShadowSpec:
    radius: float  # corner radius of the item casting the shadow, logical px
    blur: float  # CSS blur length, logical px, >= 0
    spread: float  # CSS spread, logical px, may be negative
    color: str  # "rrggbb" or "aarrggbb", no "#"
    dpr100: int  # device pixel ratio * 100

    @property
    def dpr(self) -> float:
        return self.dpr100 / 100.0


def parse(id_: str) -> ShadowSpec | None:
    """The layer an image id names, or None when the id is not valid."""
    parts = str(id_).split("/")
    if len(parts) != 5:
        return None
    radius, blur, spread, color, dpr100 = parts
    if not all(_NUMBER.match(p) for p in (radius, blur, spread, dpr100)):
        return None
    if not _HEX.match(color):
        return None
    spec = ShadowSpec(float(radius), float(blur), float(spread), color, round(float(dpr100)))
    if spec.radius < 0 or spec.blur < 0 or spec.blur > MAX_BLUR:
        return None
    if not DPR100_RANGE[0] <= spec.dpr100 <= DPR100_RANGE[1]:
        return None
    return spec


def pad(blur: float) -> int:
    """How far the shadow reaches past its box, logical px (3 sigma)."""
    return math.ceil(1.5 * blur)


def shadow_radius(radius: float, spread: float) -> float:
    """Corner radius of the shadow box (CSS: spread grows or shrinks it)."""
    return 0.0 if radius == 0 else max(0.0, radius + spread)


def border(spec: ShadowSpec) -> int:
    """Nine-slice border, logical px: blur on both sides of the box edge,
    plus the shadow's corner."""
    return 2 * pad(spec.blur) + math.ceil(shadow_radius(spec.radius, spec.spread))


def border_px(spec: ShadowSpec) -> int:
    """Nine-slice border, physical px."""
    return math.ceil(border(spec) * spec.dpr)


def image_px(spec: ShadowSpec) -> int:
    """Side of the square image, physical px."""
    return 2 * border_px(spec) + 1


def _sigma(blur: float) -> float:
    return max(blur / 2.0, 0.3)


def edge_profile(spec: ShadowSpec) -> list[float]:
    """Coverage of the straight edge at the centre of each physical pixel,
    counted from the outer edge of the image."""
    k = 1.0 / (_sigma(spec.blur) * _SQRT2)
    offset = pad(spec.blur)
    return [0.5 * (1.0 + math.erf(((i + 0.5) / spec.dpr - offset) * k))
            for i in range(border_px(spec))]


def _byte(value: float) -> int:
    return min(255, max(0, round(value * 255)))


def _alpha_image(rows: list[bytes], width: int) -> QImage:
    """An Alpha8 image that owns its data, from rows of ``width`` bytes."""
    stride = (width + 3) // 4 * 4
    data = b"".join(row + bytes(stride - width) for row in rows)
    return QImage(data, width, len(rows), stride, QImage.Format.Format_Alpha8).copy()


def _coloured(spec: ShadowSpec, size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(1.0)
    image.fill(QColor("#" + spec.color))
    return image


def _render_square(spec: ShadowSpec) -> QImage:
    # Square corners: coverage is the product of an x and a y profile.
    edge = edge_profile(spec)
    # No blur and no corner: no border, a single opaque centre pixel.
    centre = edge[-1] if edge else 1.0
    profile = bytes(_byte(v) for v in edge + [centre] + edge[::-1])
    n = len(profile)
    across = _alpha_image([profile], n).scaled(
        n, n, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    down = _alpha_image([bytes([v]) for v in profile], 1).scaled(
        n, n, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    image = _coloured(spec, n)
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, across)
    painter.drawImage(0, 0, down)
    painter.end()
    return image


def _image_rows(image: QImage) -> list[bytes]:
    """The alpha bytes of ``image``, one bytes object per row."""
    image = image.convertToFormat(QImage.Format.Format_Alpha8)
    width, stride = image.width(), image.bytesPerLine()
    data = bytes(image.constBits())
    return [data[r * stride:r * stride + width] for r in range(image.height())]


def _rounded_quadrant(spec: ShadowSpec, size: int, step_px: float) -> list[bytes]:
    """Top-left quadrant of ``size`` pixels as alpha rows, sampled every
    ``step_px`` physical pixels; its last row and column lie on the centre
    lines."""
    dpr = spec.dpr
    sigma = _sigma(spec.blur)
    k = 1.0 / (sigma * _SQRT2)
    corner = shadow_radius(spec.radius, spec.spread)
    centre_px = border_px(spec)
    box = pad(spec.blur)
    # Half the shadow box, measured so the centre pixel sits at 0.
    half = (centre_px + 0.5) / dpr - box
    straight = half - corner
    norm = 1.0 / (sigma * math.sqrt(2.0 * math.pi))
    reach = 3.0 * sigma

    def row(x: float, yy: float) -> float:
        delta = min(straight - abs(yy), 0.0)
        w = straight + math.sqrt(max(0.0, corner * corner - delta * delta))
        return 0.5 * (math.erf((x + w) * k) - math.erf((x - w) * k))

    def coverage(x: float, y: float) -> float:
        lo = max(-reach, y - half)
        hi = min(reach, y + half)
        if hi <= lo:
            return 0.0
        dt = (hi - lo) / STEPS
        total = 0.0
        for s in range(STEPS):
            t = lo + (s + 0.5) * dt
            total += row(x, y - t) * math.exp(-t * t / (2.0 * sigma * sigma))
        return total * norm * dt

    def position(index: int) -> float:
        pixel = min(index * step_px + (step_px - 1.0) / 2.0, centre_px)
        return (pixel + 0.5) / dpr - box - half

    coords = [position(i) for i in range(size)]
    return [bytes(_byte(coverage(x, y)) for x in coords) for y in coords]


def _render_rounded(spec: ShadowSpec) -> QImage:
    q = border_px(spec) + 1
    if q * q > MAX_QUADRANT_PIXELS:
        half_size = (q + 1) // 2
        small = _alpha_image(_rounded_quadrant(spec, half_size, 2.0), half_size)
        quadrant = _image_rows(small.scaled(
            q, q, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
    else:
        quadrant = _rounded_quadrant(spec, q, 1.0)
    # Mirror the quadrant into the full image; the centre row and column
    # appear once. (Byte mirroring: QImage has no flip call that is both in
    # Qt 6.8 and not deprecated in later versions.)
    half_rows = [row + row[-2::-1] for row in quadrant]
    alpha = _alpha_image(half_rows + half_rows[-2::-1], 2 * q - 1)
    image = _coloured(spec, 2 * q - 1)
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, alpha)
    painter.end()
    return image


def render(spec: ShadowSpec) -> QImage:
    """The nine-slice image of one shadow layer (premultiplied ARGB32)."""
    if shadow_radius(spec.radius, spec.spread) == 0:
        return _render_square(spec)
    return _render_rounded(spec)


def _empty() -> QImage:
    image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


_lock = threading.Lock()
_cache: OrderedDict[str, QImage] = OrderedDict()
_warned: set[str] = set()


def cached(id_: str) -> QImage:
    """The image for ``id_``, rendered once (LRU of CACHE_SIZE images). An
    invalid id gives a 1x1 transparent image and one warning."""
    with _lock:
        image = _cache.get(id_)
        if image is not None:
            _cache.move_to_end(id_)
            return image
        spec = parse(id_)
        if spec is None:
            if id_ not in _warned:
                _warned.add(id_)
                logger.warning("Invalid shadow image id: %r", id_)
            return _empty()
        image = render(spec)
        _cache[id_] = image
        if len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
        return image
