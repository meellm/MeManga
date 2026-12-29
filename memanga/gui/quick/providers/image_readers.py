"""Image readers that are safe on worker threads.

A Python thread keeps the interpreter lock for the whole of most Qt
calls. If such a call waits for one of Qt's signal/slot mutexes, and the
GUI thread holds that mutex while it waits for the interpreter lock
(Qt asks the binding whether Python overrides ``disconnectNotify`` with
the mutex held, when a single-shot connection fires), both threads stop
for good. Two things make an image call off the GUI thread take such a
mutex:

1. A reader that finds the format by probing the content: every image
   plugin is asked whether it can read the bytes, and the SVG plugin's
   answer connects two new objects.
2. The first use in a process of Qt's image plugin loader, of its paint
   engine, or of its GUI thread pool (a smooth scale or a large format
   conversion builds it, and its constructor connects signals).

So every QImageReader of the interface is made here, told its format
from the image's leading bytes (no probe, and never from the file name),
and :func:`warm_image_loader` uses the loader, a painter, a smooth scale
and a conversion once on the GUI thread before any pool that decodes,
scales or paints exists. Formats with
no signature (TGA, WBMP) and text formats (SVG, XPM, XBM) are not read.
``QImage.fromData`` / ``loadFromData`` without a format probe the same
way and are not used off the GUI thread.

A format this Qt has no reader for is read with Pillow
(:func:`pillow_image`), which makes no Qt call. WebP is one on ARM
Linux: Qt's plugin for it needs libwebp.so.6 there, which current
systems no longer have.

No QtQuick import: the engine-free tests use this module directly.
"""

from __future__ import annotations

import os
from io import BytesIO

from PIL import Image
from PySide6.QtCore import QCoreApplication, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QImageReader, QPainter

from ....image_limits import open_image

_PIL_QT_FORMATS = {
    "L": QImage.Format.Format_Grayscale8,
    "RGB": QImage.Format.Format_RGB888,
    "RGBA": QImage.Format.Format_RGBA8888,
}

# The formats this Qt can read, read once on the GUI thread; None until
# warm_image_loader has run.
_formats: frozenset[str] | None = None


def _read_formats() -> frozenset[str]:
    return frozenset(bytes(name.data()).decode("ascii", "replace").lower()
                     for name in QImageReader.supportedImageFormats())


def warm_image_loader() -> None:
    """Build what Qt makes on the first use of its image plugin loader,
    its paint engine, its text drawing and its GUI thread pool (which
    every smooth scale and every large format conversion asks for, at any
    size, and whose constructor connects signals). GUI thread, before a
    pool that decodes, scales or paints images starts; later calls do
    nothing."""
    global _formats
    if _formats is not None:
        return
    from ....downloader.formats.cbz import sniff_format  # noqa: F401 (loaded here)

    formats = _read_formats()
    pixel = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
    pixel.fill(0)
    target = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
    target.fill(0)
    painter = QPainter(target)
    painter.drawImage(0, 0, pixel)
    if isinstance(QCoreApplication.instance(), QGuiApplication):
        painter.drawText(0, 3, "M")  # the font database and engine
    painter.end()
    target.scaled(2, 2, Qt.AspectRatioMode.IgnoreAspectRatio,
                  Qt.TransformationMode.SmoothTransformation)
    target.convertToFormat(QImage.Format.Format_RGB888)
    _formats = formats


def readable_formats() -> frozenset[str]:
    """The formats Qt can read: the warm set, else read in place (a direct
    call with no pool owner, as in unit tests)."""
    return _formats if _formats is not None else _read_formats()


def _leading_bytes(source) -> bytes | None:
    from ....downloader.formats.cbz import SNIFF_BYTES

    if isinstance(source, QIODevice):
        return bytes(source.peek(SNIFF_BYTES).data())
    try:
        with open(os.fspath(source), "rb") as file:
            return file.read(SNIFF_BYTES)
    except (OSError, TypeError, ValueError):
        return None


def _named_format(source, head: bytes | None) -> str | None:
    from ....downloader.formats.cbz import sniff_format

    if head is None:
        head = _leading_bytes(source)
    return sniff_format(head) if head else None


def pinned_reader(source, head: bytes | None = None) -> QImageReader | None:
    """A reader of the image in ``source`` (a file name or an open
    QIODevice) told its format, or None when the leading bytes name no
    format or Qt has no reader for the one they name.

    ``head``: the image's first bytes when the caller has them; otherwise
    they are read here (from the file, or peeked from the device without
    moving it)."""
    image_format = _named_format(source, head)
    if image_format is None or image_format not in readable_formats():
        return None
    reader = QImageReader(source if isinstance(source, QIODevice) else os.fspath(source))
    reader.setFormat(image_format.encode("ascii"))
    reader.setAutoDetectImageFormat(False)
    reader.setDecideFormatFromContent(False)
    return reader


def pillow_image(source, head: bytes | None = None) -> Image.Image | None:
    """The image in ``source`` (as for :func:`pinned_reader`) opened with
    Pillow, its pixels not decoded yet, when its leading bytes name a
    format this Qt has no reader for. None for any other source and when
    Pillow cannot open it either. Raises ImageTooLargeError over the pixel
    limit. The device is not moved. The caller closes the image."""
    image_format = _named_format(source, head)
    if image_format is None or image_format in readable_formats():
        return None
    if isinstance(source, QIODevice):
        file = BytesIO(bytes(source.peek(source.bytesAvailable()).data()))
    else:
        file = os.fspath(source)
    try:
        return open_image(file)
    except (OSError, SyntaxError):
        return None


def qimage_from_pil(pil_img: Image.Image) -> QImage:
    """Copy a Pillow image's pixels into a QImage, without re-encoding; a
    mode QImage does not take as it is becomes grey, RGB or RGBA first.
    Closes ``pil_img``."""
    try:
        if pil_img.mode not in _PIL_QT_FORMATS:
            alpha = (pil_img.mode in ("LA", "La", "PA", "RGBa")
                     or "transparency" in pil_img.info)
            target = "RGBA" if alpha else ("L" if pil_img.mode == "1"
                                           else "RGB")
            converted = pil_img.convert(target)
            pil_img.close()
            pil_img = converted
        width, height = pil_img.size
        data = pil_img.tobytes()
        img = QImage(data, width, height,
                     width * len(pil_img.getbands()),
                     _PIL_QT_FORMATS[pil_img.mode])
        # Deep copy: QImage doesn't own *data*.
        return img.copy()
    finally:
        pil_img.close()
