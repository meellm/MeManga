"""Image readers told their format by the leading bytes (no content probe),
and the warm-up of Qt's image loader on the GUI thread. No QML engine."""

from __future__ import annotations

import io

import pytest

from memanga.downloader.formats.cbz import (_PAGE_SIGNATURES, _SIGNATURE_FORMATS,
                                            SNIFF_BYTES, sniff_format)
from memanga.gui.quick.providers import image_readers


def _ftyp(major: bytes, *compatible: bytes) -> bytes:
    body = b"ftyp" + major + b"\x00\x00\x00\x00" + b"".join(compatible)
    return (len(body) + 4).to_bytes(4, "big") + body


SIGNATURES = [
    (b"\xff\xd8\xff\xe0\x00\x10JFIF", "jpeg"),
    (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "png"),
    (b"GIF87a\x01\x00", "gif"),
    (b"GIF89a\x01\x00", "gif"),
    (b"RIFF\x24\x00\x00\x00WEBPVP8 ", "webp"),
    (_ftyp(b"avif", b"avif", b"mif1"), "avif"),
    (_ftyp(b"avis", b"avis", b"msf1"), "avif"),
    (_ftyp(b"heic", b"mif1", b"heic"), "heic"),
    (_ftyp(b"heix", b"mif1", b"heix"), "heic"),
    (_ftyp(b"mif1", b"mif1", b"heic"), "heic"),
    (_ftyp(b"msf1", b"msf1", b"hevc"), "heic"),
    (_ftyp(b"mif1", b"mif1", b"miaf", b"avif"), "avif"),
    (b"II*\x00\x08\x00\x00\x00", "tiff"),
    (b"MM\x00*\x00\x00\x00\x08", "tiff"),
    (b"BM\x36\x00\x00\x00", "bmp"),
    (b"P1\n2 2\n", "pbm"),
    (b"P4 2 2\n", "pbm"),
    (b"P2\n2 2\n255\n", "pgm"),
    (b"P5\t2 2 255\n", "pgm"),
    (b"P3\r\n2 2\n255\n", "ppm"),
    (b"P6\n2 2\n255\n", "ppm"),
]


@pytest.mark.parametrize("head, expected", SIGNATURES)
def test_the_leading_bytes_name_the_format(head, expected):
    assert sniff_format(head) == expected
    assert sniff_format(head + b"\x00" * 64) == expected


@pytest.mark.parametrize("head", [
    b"", b"\xff\xd8", b"\x89PNG", b"P6", b"P7\n2 2\n", b"P6x", b"RIFF\x00\x00\x00\x00WAVE",
    b"<html>blocked</html>",
    b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',
    b"<?xml version='1.0'?><svg/>",
    b"/* XPM */\nstatic char *x[] = {",
    b"#define x_width 1\n",
    b"\x00\x00\x02\x00\x00\x00\x00\x00",  # a TGA header: no signature
])
def test_bytes_without_a_page_signature_name_nothing(head):
    assert sniff_format(head) is None


def test_every_page_signature_has_a_row():
    named = {expected for _, expected in SIGNATURES}
    for ext, _ in _PAGE_SIGNATURES:
        assert _SIGNATURE_FORMATS[ext] in named, ext
    assert all(len(head) <= SNIFF_BYTES for head, _ in SIGNATURES)


def _png() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (30, 20), "red").save(buf, "PNG")
    return buf.getvalue()


def _jpg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (30, 20), "red").save(buf, "JPEG")
    return buf.getvalue()


def test_a_file_reader_is_told_the_format_of_its_bytes(qapp, tmp_path):
    path = tmp_path / "cover.jpg"
    path.write_bytes(_png())
    reader = image_readers.pinned_reader(path)
    assert bytes(reader.format().data()) == b"png"
    assert reader.autoDetectImageFormat() is False
    assert reader.decideFormatFromContent() is False
    assert (reader.size().width(), reader.size().height()) == (30, 20)
    assert not reader.read().isNull()


def test_a_device_reader_peeks_without_moving_the_device(qapp):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    buf = QBuffer()
    buf.setData(QByteArray(_jpg()))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    try:
        reader = image_readers.pinned_reader(buf)
        assert buf.pos() == 0
        assert bytes(reader.format().data()) == b"jpeg"
        assert not reader.read().isNull()
    finally:
        buf.close()


def test_no_reader_without_a_signature_or_a_file(qapp, tmp_path):
    text = tmp_path / "page.png"
    text.write_bytes(b"<html>blocked</html>")
    assert image_readers.pinned_reader(text) is None
    assert image_readers.pinned_reader(tmp_path / "missing.png") is None
    assert image_readers.pinned_reader(text, head=b"") is None


def test_no_reader_for_a_format_this_qt_cannot_read(qapp, tmp_path, monkeypatch):
    path = tmp_path / "page.jpg"
    path.write_bytes(_jpg())
    monkeypatch.setattr(image_readers, "_formats", frozenset({"png"}))
    assert image_readers.pinned_reader(path) is None
    monkeypatch.setattr(image_readers, "_formats", frozenset({"jpeg"}))
    assert image_readers.pinned_reader(path) is not None


def _webp(size=(30, 20), mode="RGB") -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.effect_noise(size, 90).convert(mode).save(buf, "WEBP", quality=100)
    return buf.getvalue()


def test_pillow_opens_only_what_qt_cannot_read(qapp, tmp_path, monkeypatch):
    path = tmp_path / "page.jpg"
    path.write_bytes(_webp())
    monkeypatch.setattr(image_readers, "_formats", frozenset({"png", "webp"}))
    assert image_readers.pillow_image(path) is None
    monkeypatch.setattr(image_readers, "_formats", frozenset({"png"}))
    image = image_readers.pillow_image(path)
    assert image.size == (30, 20)
    drawn = image_readers.qimage_from_pil(image)
    assert (drawn.width(), drawn.height()) == (30, 20)
    path.write_bytes(_png())
    assert image_readers.pillow_image(path) is None
    path.write_bytes(b"<html>blocked</html>")
    assert image_readers.pillow_image(path) is None
    path.write_bytes(_webp()[:20])
    assert image_readers.pillow_image(path) is None


def test_pillow_reads_a_device_without_moving_it(qapp, monkeypatch):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    monkeypatch.setattr(image_readers, "_formats", frozenset({"png"}))
    buf = QBuffer()
    buf.setData(QByteArray(_webp()))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    try:
        with image_readers.pillow_image(buf) as image:
            assert image.size == (30, 20)
        assert buf.pos() == 0
    finally:
        buf.close()


def test_the_warm_up_reads_the_formats_once(qapp, monkeypatch):
    reads = []
    real = image_readers._read_formats
    monkeypatch.setattr(image_readers, "_formats", None)
    monkeypatch.setattr(image_readers, "_read_formats", lambda: reads.append(1) or real())
    # Not warm: every call reads the set in place and keeps nothing.
    assert "png" in image_readers.readable_formats()
    assert image_readers._formats is None
    image_readers.warm_image_loader()
    image_readers.warm_image_loader()
    assert "png" in image_readers.readable_formats()
    assert len(reads) == 2


def test_the_covers_warm_the_image_loader(qapp, monkeypatch):
    from memanga.gui.quick.core.covers import Covers

    monkeypatch.setattr(image_readers, "_formats", None)
    Covers()
    assert image_readers._formats


def test_the_launcher_warms_the_image_loader_before_the_services(qapp, config, state,
                                                                 qsettings, monkeypatch):
    from memanga.gui.quick import launch

    monkeypatch.setattr(image_readers, "_formats", None)
    warm_when_built = []
    real = launch.Toasts
    monkeypatch.setattr(launch, "Toasts",
                        lambda: warm_when_built.append(bool(image_readers._formats)) or real())
    launch.build_services(config, state, qsettings)
    assert warm_when_built == [True]
