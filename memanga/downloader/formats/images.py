"""Image conversion shared by the output format writers."""

import io
import logging
from pathlib import Path

from PIL import Image

from ...image_limits import open_image

logger = logging.getLogger(__name__)

# libjpeg, which Pillow writes JPEG files with, stops at 65,500 pixels a
# side, a little under the 65,535 of the JPEG format.
JPEG_MAX_SIDE = 65500


def _fit_jpeg(img, name=""):
    """Scale *img* down in place, keeping its shape, when a side is over
    what a JPEG can be written with. Any other image is left as it is."""
    if max(img.size) > JPEG_MAX_SIDE:
        before = img.size
        img.thumbnail((JPEG_MAX_SIDE, JPEG_MAX_SIDE), Image.Resampling.LANCZOS)
        logger.info("Page %s is %d x %d pixels, more than a JPEG holds on "
                    "one side; saved as %d x %d", name, *before, *img.size)
    return img


def _image_to_jpeg_bytes(img_path: Path) -> tuple:
    """Convert any image to JPEG bytes suitable for EPUB/Kindle.

    Returns (jpeg_bytes, width, height), the size of the JPEG written: a
    page with a side over JPEG_MAX_SIDE is scaled down to fit. Raises
    ImageTooLargeError for an image over the page pixel limit.
    """
    img = open_image(img_path)
    try:
        # Flatten transparency onto white background
        if img.mode in ('RGBA', 'P', 'LA', 'PA'):
            rgba = img.convert('RGBA')
            bg = Image.new('RGB', img.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            rgba.close()
            img.close()
            img = bg
        elif img.mode != 'RGB':
            converted = img.convert('RGB')
            img.close()
            img = converted
        _fit_jpeg(img, Path(img_path).name)
        width, height = img.size
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=95)
        return buf.getvalue(), width, height
    finally:
        img.close()
