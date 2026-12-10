"""Pages for reader tests: small JPEG files in a folder."""

from __future__ import annotations

from pathlib import Path


def write_pages(folder: Path, count: int) -> list[Path]:
    """Write ``count`` plain pages ("001.jpg" …) into ``folder``."""
    from PySide6.QtGui import QColor, QImage

    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for number in range(1, count + 1):
        image = QImage(200, 300, QImage.Format.Format_RGB32)
        image.fill(QColor("#F4EFE6"))
        path = folder / f"{number:03d}.jpg"
        assert image.save(str(path), "JPG"), path
        written.append(path)
    return written
