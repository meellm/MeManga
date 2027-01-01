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
# https://developers.google.com/speed/webp/faq#what_is_the_maximum_size_a_webp_image_can_be
WEBP_MAX_SIDE = 16383


def _fit_jpeg(img, name=""):
    """Scale *img* down in place, keeping its shape, when a side is over
    what a JPEG can be written with. Any other image is left as it is."""
    if max(img.size) > JPEG_MAX_SIDE:
        before = img.size
        img.thumbnail((JPEG_MAX_SIDE, JPEG_MAX_SIDE), Image.Resampling.LANCZOS)
        logger.info("Page %s is %d x %d pixels, more than a JPEG holds on "
                    "one side; saved as %d x %d", name, *before, *img.size)
    return img


def _eight_bits(img):
    """The 16-bit grey *img*, which is closed, with its shades scaled to 8
    bits: Pillow's own conversion cuts every shade over 255 off to white."""
    grey = img.convert('I').point(lambda shade: shade * (1 / 257) + 0.5).convert('L')
    clear = img.info.get('transparency')
    if isinstance(clear, int):
        grey.info['transparency'] = round(clear / 257)
    img.close()
    return grey


def _to_rgb(img, keep_clear=False):
    """*img* as RGB, for a writer that takes no other mode; *img* itself is
    closed if that is another image. What is see-through, in an alpha band
    or as one colour named by ``transparency``, lies on white; with
    *keep_clear* it stays so, in an RGBA image."""
    if img.mode.startswith('I'):
        img = _eight_bits(img)
    if img.mode in ('RGBA', 'LA', 'PA') or 'transparency' in img.info:
        converted = img.convert('RGBA')
        if not keep_clear:
            clear, converted = converted, Image.new('RGB', img.size, (255, 255, 255))
            converted.paste(clear, mask=clear.getchannel('A'))
            clear.close()
    elif img.mode == 'RGB':
        return img
    else:
        converted = img.convert('RGB')
    img.close()
    return converted


def _image_to_jpeg_bytes(img_path: Path) -> tuple:
    """Convert any image to JPEG bytes suitable for EPUB/Kindle.

    Returns (jpeg_bytes, width, height), the size of the JPEG written: a
    page with a side over JPEG_MAX_SIDE is scaled down to fit. Raises
    ImageTooLargeError for an image over the page pixel limit.
    """
    img = open_image(img_path)
    try:
        img = _to_rgb(img)
        _fit_jpeg(img, Path(img_path).name)
        width, height = img.size
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=95)
        return buf.getvalue(), width, height
    finally:
        img.close()
