"""Image-folder writer (jpg, png, webp output formats)."""

from contextlib import suppress
from pathlib import Path
from typing import List

from ...image_limits import open_image
from ..errors import DownloaderError
from .images import WEBP_MAX_SIDE, _fit_jpeg, _to_rgb


def _drop_former_page(saved: Path) -> None:
    """Remove what an earlier save of a WebP chapter left for this page,
    when the page was over WEBP_MAX_SIDE then and is not now, or the other
    way round. A PNG that fits in WebP is from a chapter saved as PNG."""
    if saved.suffix == ".png":
        saved.with_suffix(".webp").unlink(missing_ok=True)
        return
    former = saved.with_suffix(".png")
    with suppress(OSError, ValueError):
        with open_image(former) as img:
            too_large = max(img.size) > WEBP_MAX_SIDE
        if too_large:
            former.unlink()


def _images_to_folder(image_paths: List[Path], output_dir: Path, img_format: str):
    """Save images to a folder, converting to the specified format.

    A page with a side over WEBP_MAX_SIDE is saved as PNG among WebP pages:
    scaled down to fit, a long strip would be too narrow to read.

    Args:
        image_paths: Downloaded source images
        output_dir: Chapter folder to save into (e.g., downloads/Manga/Chapter 001/)
        img_format: Target format - "jpg", "png", or "webp"
    """
    if not image_paths:
        raise DownloaderError("No images to save")

    output_dir.mkdir(parents=True, exist_ok=True)

    pillow_format_map = {
        "jpg": ("JPEG", ".jpg", {"quality": 95}),
        "png": ("PNG", ".png", {}),
        "webp": ("WEBP", ".webp", {"quality": 90}),
    }

    for i, img_path in enumerate(image_paths):
        pil_format, ext, save_kwargs = pillow_format_map[img_format]
        img = open_image(img_path)
        try:
            if pil_format == "WEBP" and max(img.size) > WEBP_MAX_SIDE:
                pil_format, ext, save_kwargs = pillow_format_map["png"]
            img = _to_rgb(img, keep_clear=pil_format != "JPEG")
            if pil_format == "JPEG":
                _fit_jpeg(img, Path(img_path).name)
            out_path = output_dir / f"{i:03d}{ext}"
            img.save(out_path, format=pil_format, **save_kwargs)
            if img_format == "webp":
                _drop_former_page(out_path)
        finally:
            img.close()
