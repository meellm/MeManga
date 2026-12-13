"""What a page's row says (no Qt): its state, message, description and
the tiles its pixels are drawn in (the roles of ``models.reader_window``)."""

from __future__ import annotations

from ....image_limits import exceeds_pixel_limit
from ..providers.page_maths import page_id, tile_rects

EMPTY, SHARP, PREVIEW, FAILED, TOO_LARGE = "empty", "sharp", "preview", "failed", "tooLarge"
DESCRIPTIONS = {EMPTY: "Loading", SHARP: "Shown", PREVIEW: "Shown, sharpening",
                FAILED: "Couldn't be loaded", TOO_LARGE: "Too large to show"}
PAGE_SOURCE = "image://page/"


def page_description(page: int, state: str, pending: bool) -> str:
    """What the page's item says about its state; ``pending``: the page is
    still on its way from the source."""
    return f"Page {page + 1} is loading" if pending else DESCRIPTIONS[state]


def page_message(page: int, state: str, ref) -> str:
    """The text a page that cannot be shown says (page ``page`` of the
    chapter, ``ref`` its reference); "" for any other state."""
    if state == TOO_LARGE:
        if exceeds_pixel_limit(ref.width, ref.height):
            return (f"Page {page + 1} is too large to show "
                    f"({ref.width} x {ref.height} pixels).")
        return f"Page {page + 1} is too large to show."
    if state == FAILED:
        return f"Page {page + 1} couldn't be loaded."
    return ""


def page_tiles(serial: int, page: int, width: int, height: int) -> list[dict]:
    """The tiles of a ``width`` x ``height`` raster of ``page`` of chapter
    ``serial``: each one's image source and its place as fractions."""
    return [{"source": PAGE_SOURCE + page_id(serial, page, width, height, index),
             "fx": x / width, "fy": y / height, "fw": w / width, "fh": h / height}
            for index, (x, y, w, h) in enumerate(tile_rects(width, height))]
