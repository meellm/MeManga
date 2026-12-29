"""Cover images for the Qt Quick interface: a cached cover scaled and
cropped to its box, or the striped placeholder, both with rounded corners.
:class:`~..core.covers.Covers` renders them to files on worker threads.

An image id names one image::

    u/<key>/<hue>/<dark 0|1>/<letter>/<w>x<h>/<radius>/<dpr100>
    p/<hue>/<dark 0|1>/<letter>/<w>x<h>/<radius>/<dpr100>

``u`` is a cached cover (``key``: the cache's file name, 32 hex digits) and
``p`` the placeholder; ``letter`` is a code point (0 for none). Sizes and the
radius are logical pixels; images are in physical pixels.

Thread-safe: no shared mutable state. No QtQuick import: the engine-free
tests use this module directly.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import ImageOps
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QGradient, QImage, QImageIOHandler,
                           QLinearGradient, QPainter)

from .image_readers import pillow_image, pinned_reader, qimage_from_pil

STRIPE = 12.0  # logical px per band; period 24
CHROMA = 0.05
LIGHT = (0.80, 0.76, 0.50)  # band 1, band 2, letter lightness
DARK = (0.40, 0.35, 0.72)
MAX_SIDE = 1024  # logical px; larger requests are refused
DPR100_RANGE = (50, 800)
# The letter is drawn on boxes at least this wide (logical px).
LETTER_MIN_WIDTH = 60
LETTER_SCALE = 0.42

_KEY = re.compile(r"[0-9a-f]{32}\Z")
_INT = re.compile(r"\d+\Z")
_NUMBER = re.compile(r"\d+(?:\.\d+)?\Z")
_SIZE = re.compile(r"(\d+)x(\d+)\Z")
_FORMAT = QImage.Format.Format_ARGB32_Premultiplied


@dataclass(frozen=True)
class CoverSpec:
    kind: str  # "u" (a cached cover) or "p" (placeholder)
    key: str  # 32 hex characters for "u"; "" for "p"
    hue: int  # 0-359
    dark: bool
    letter: str  # "" or one character
    width: int  # logical px
    height: int
    radius: float  # logical px
    dpr100: int

    @property
    def dpr(self) -> float:
        return self.dpr100 / 100.0

    def pixel_size(self) -> QSize:
        """The image's size in physical pixels."""
        return QSize(max(1, round(self.width * self.dpr)), max(1, round(self.height * self.dpr)))


def _srgb(linear: float) -> int:
    x = min(1.0, max(0.0, linear))
    encoded = 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
    return min(255, max(0, round(encoded * 255)))


def oklch_to_rgb(l: float, c: float, h_deg: float) -> tuple[int, int, int]:  # noqa: E741
    """An OKLCH colour as 8-bit sRGB (CSS Color 4; out-of-gamut channels
    are clipped)."""
    h = math.radians(h_deg)
    a, b = c * math.cos(h), c * math.sin(h)
    l_ = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (l - 0.0894841775 * a - 1.2914855480 * b) ** 3
    red = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
    green = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
    blue = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
    return _srgb(red), _srgb(green), _srgb(blue)


def stripe_colors(hue: int, dark: bool) -> tuple[QColor, QColor, QColor]:
    """Band 1, band 2 and the letter colour of a placeholder."""
    return tuple(QColor(*oklch_to_rgb(lightness, CHROMA, hue))
                 for lightness in (DARK if dark else LIGHT))


def band_color(hue: int, dark: bool) -> str:
    """Band 1 of a placeholder as ``"#rrggbb"`` (the flat tint shown
    until the image is ready)."""
    return stripe_colors(hue, dark)[0].name(QColor.NameFormat.HexRgb)


def _letter(code: str) -> str | None:
    """The letter a code point names: "" for 0, None when invalid."""
    if not _INT.match(code):
        return None
    value = int(code)
    if value == 0:
        return ""
    if value > 0x10FFFF or 0xD800 <= value <= 0xDFFF:
        return None
    return chr(value)


def parse(id_: str) -> CoverSpec | None:
    """The image an id names, or None when the id is not valid. A query
    part (``?v=...``) is ignored."""
    parts = str(id_).split("?", 1)[0].split("/")
    if not parts:
        return None
    kind = parts[0]
    if kind == "u" and len(parts) == 8:
        key, rest = parts[1], parts[2:]
        if not _KEY.match(key):
            return None
    elif kind == "p" and len(parts) == 7:
        key, rest = "", parts[1:]
    else:
        return None
    hue, dark, code, size, radius, dpr100 = rest
    if not (_INT.match(hue) and dark in ("0", "1") and _NUMBER.match(radius)
            and _INT.match(dpr100)):
        return None
    letter = _letter(code)
    match = _SIZE.match(size)
    if letter is None or match is None:
        return None
    width, height = int(match.group(1)), int(match.group(2))
    spec = CoverSpec(kind, key, int(hue), dark == "1", letter, width, height,
                     float(radius), int(dpr100))
    if spec.hue > 359:
        return None
    if not (1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE):
        return None
    if spec.radius > min(width, height) / 2:
        return None
    if not DPR100_RANGE[0] <= spec.dpr100 <= DPR100_RANGE[1]:
        return None
    return spec


def rounded(image: QImage, radius_px: float) -> QImage:
    """``image`` with antialiased rounded corners (transparent outside).
    The raster engine does not antialias clip paths, so the rounded
    rectangle is filled with the image as its brush."""
    if radius_px <= 0:
        return image
    result = QImage(image.size(), _FORMAT)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(image))
        painter.drawRoundedRect(QRectF(0, 0, image.width(), image.height()),
                                radius_px, radius_px)
    finally:
        painter.end()
    return result


def placeholder(spec: CoverSpec, serif_family: str = "Instrument Serif") -> QImage:
    """Diagonal stripes in the spec's hue (CSS ``repeating-linear-gradient``
    at 135deg, bands of ``STRIPE`` px starting with band 1 at the top-left
    corner), with the letter in the serif face on boxes of
    ``LETTER_MIN_WIDTH`` px or more."""
    image = QImage(spec.pixel_size(), _FORMAT)
    image.fill(Qt.GlobalColor.transparent)
    band1, band2, ink = stripe_colors(spec.hue, spec.dark)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.scale(spec.dpr, spec.dpr)
        period = 2 * STRIPE / math.sqrt(2.0)
        gradient = QLinearGradient(QPointF(0, 0), QPointF(period, period))
        gradient.setSpread(QGradient.Spread.RepeatSpread)
        gradient.setColorAt(0.0, band1)
        gradient.setColorAt(0.5, band1)
        gradient.setColorAt(0.5001, band2)
        gradient.setColorAt(1.0, band2)
        box = QRectF(0, 0, spec.width, spec.height)
        painter.fillRect(box, QBrush(gradient))
        if spec.letter and spec.width >= LETTER_MIN_WIDTH:
            font = QFont(serif_family)
            font.setPixelSize(max(1, round(LETTER_SCALE * spec.width)))
            painter.setFont(font)
            painter.setPen(ink)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, spec.letter)
    finally:
        painter.end()
    return rounded(image, spec.radius * spec.dpr)


def fitted(source: QImage, spec: CoverSpec) -> QImage:
    """``source`` scaled to cover the spec's box, its centre cropped to the
    box (as the widget interface's cover cache does), with rounded
    corners."""
    box = spec.pixel_size()
    image = source.scaled(box, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                          Qt.TransformationMode.SmoothTransformation)
    x = max(0, (image.width() - box.width()) // 2)
    y = max(0, (image.height() - box.height()) // 2)
    image = image.copy(x, y, box.width(), box.height()).convertToFormat(_FORMAT)
    return rounded(image, spec.radius * spec.dpr)


def _covering_size(stored: QSize, oriented: QSize, box: QSize) -> QSize | None:
    """The size to decode ``stored`` at so that, turned to ``oriented``, it
    still covers ``box``; None when that is not smaller than the file."""
    scale = max(box.width() / oriented.width(), box.height() / oriented.height())
    if scale >= 1:
        return None
    return QSize(max(1, math.ceil(stored.width() * scale)),
                 max(1, math.ceil(stored.height() * scale)))


def read_scaled(path: str, spec: CoverSpec) -> QImage | None:
    """The cover file at ``path`` decoded at about the box's size (the
    decoder scales JPEG and WebP while decoding), turned as its EXIF data
    says, then :func:`fitted`. None when it is missing or not an image.
    Cover files are named .jpg whatever they hold (PNG, WebP): the format
    comes from the file's leading bytes."""
    try:
        pil_img = pillow_image(path)
        if pil_img is not None:
            with pil_img:
                return fitted(qimage_from_pil(ImageOps.exif_transpose(pil_img)), spec)
    except (OSError, ValueError):
        return None
    reader = pinned_reader(path)
    if reader is None:
        return None
    reader.setAutoTransform(True)
    stored = reader.size()
    if stored.isValid() and not stored.isEmpty():
        oriented = stored
        if reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
            oriented = stored.transposed()
        scaled = _covering_size(stored, oriented, spec.pixel_size())
        if scaled is not None:
            reader.setScaledSize(scaled)
    image = reader.read()
    if image.isNull():
        return None
    return fitted(image, spec)


def render(spec: CoverSpec, path_for_key: Callable[[str], Path] | None = None) -> QImage:
    """The image ``spec`` names: a ``u`` spec reads the cover file of its
    key (``path_for_key``); without one, or when the file is missing or not
    an image, it is the placeholder, like a ``p`` spec."""
    if spec.kind == "u" and path_for_key is not None:
        image = read_scaled(str(path_for_key(spec.key)), spec)
        if image is not None:
            return image
    return placeholder(spec)
