"""The pages of a chapter read online through the sample seam
(``seams/read_online.py``): paper-coloured pages with a soft diagonal band
pattern and "Page n" in the lower corner, written as JPEG files.

Runs on a worker thread: only QImage and QPainter, never a pixmap.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPolygonF

WIDTH, HEIGHT = 1000, 1500
BASE_PAGES = 14
PAPER = "#F4EFE6"
BAND = QColor(120, 104, 80, 22)
INK = "#8A8275"
BAND_EVERY, BAND_WIDTH = 180, 70


def page_count(chapter: object) -> int:
    """14 plus the whole chapter number modulo 9 (14 for a chapter that is
    not a number)."""
    try:
        whole = int(float(str(chapter)))
    except (TypeError, ValueError, OverflowError):
        return BASE_PAGES
    return BASE_PAGES + abs(whole) % 9


def page_image(number: int) -> QImage:
    image = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB32)
    image.fill(QColor(PAPER))
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(BAND)
        for left in range(-HEIGHT, WIDTH, BAND_EVERY):
            painter.drawPolygon(QPolygonF([
                QPointF(left, 0), QPointF(left + BAND_WIDTH, 0),
                QPointF(left + BAND_WIDTH + HEIGHT, HEIGHT), QPointF(left + HEIGHT, HEIGHT)]))
        font = QFont()
        font.setPixelSize(34)
        painter.setFont(font)
        painter.setPen(QColor(INK))
        painter.drawText(QRectF(0, 0, WIDTH - 56, HEIGHT - 48),
                         int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom),
                         f"Page {number}")
    finally:
        painter.end()
    return image


def write_chapter(folder: Path, count: int) -> list[Path]:
    """Write ``count`` pages ("001.jpg" …) into ``folder`` (made if needed).
    Raises OSError when a page cannot be written."""
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for number in range(1, count + 1):
        path = folder / f"{number:03d}.jpg"
        if not page_image(number).save(str(path), "JPG", 85):
            raise OSError(f"Could not write {path.name}")
        written.append(path)
    return written
