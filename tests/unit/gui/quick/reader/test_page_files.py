"""
Reader page files (issues #389, #390, #386).

Covers header-only chapter indexing for every format, the per-page decode
and scale, the page pixel limit, the bounded pixmap cache and the worker
loader's thread handoff and stale-result handling.
"""

import io
import struct
import threading
import zipfile

import pytest


def _png(size=(40, 60), color="white") -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _jpg(size=(40, 60), color="white") -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def _tone_and_line_jpeg() -> bytes:
    """A 1000 x 1500 manga-like page as JPEG (quality 90): dot screentone
    at pitches 3 to 8 px, 1 to 3 px lines and a gradient. Deterministic."""
    from PIL import Image, ImageDraw
    img = Image.new("L", (1000, 1500), 255)
    draw = ImageDraw.Draw(img)
    for row, pitch in enumerate((3, 4, 5, 6, 8)):
        top = 40 + row * 250
        dot = max(1, pitch // 2)
        for y in range(top, top + 220, pitch):
            for x in range(40, 480, pitch):
                draw.rectangle([x, y, x + dot - 1, y + dot - 1], fill=0)
    for i in range(28):
        y = 40 + i * 45
        draw.line([(520, y), (960, y + 40)], fill=0, width=1 + i % 3)
    for x in range(1000):
        draw.line([(x, 1320), (x, 1480)], fill=x * 255 // 999)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()


# ── Indexing ─────────────────────────────────────────────────────────────


class TestIndexing:
    def test_cbz_index_keeps_order_and_header_sizes(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page001.jpg", _jpg((50, 70)))
            zf.writestr("page000.png", _png((40, 60)))
            zf.writestr("notes.txt", b"not a page")
            zf.writestr("__MACOSX/page000.png", _png())
            # A block page saved under an image name is not a page.
            zf.writestr("page002.jpg", b"<html>blocked</html>")
        pages = index_chapter_file(cbz)
        assert [p.member for p in pages] == ["page000.png", "page001.jpg"]
        assert [(p.width, p.height) for p in pages] == [(40, 60), (50, 70)]

    @staticmethod
    def _writer_epub(tmp_path, cover=None):
        """A three-page EPUB made by the real writer; pages differ."""
        from memanga.downloader import _images_to_epub
        paths = []
        for i, color in enumerate(("red", "green", "blue")):
            path = tmp_path / f"{i}.png"
            path.write_bytes(_png(color=color))
            paths.append(path)
        cover_path = None
        if cover is not None:
            cover_path = tmp_path / "cover.png"
            cover_path.write_bytes(_png(color=cover))
        epub = tmp_path / "c.epub"
        _images_to_epub(paths, epub, "Example", "1", cover_path)
        return epub

    @staticmethod
    def _epub(tmp_path, members, opf=None, opf_path="OEBPS/content.opf"):
        epub = tmp_path / "c.epub"
        with zipfile.ZipFile(epub, "w") as zf:
            zf.writestr("mimetype", b"application/epub+zip")
            if opf is not None:
                zf.writestr("META-INF/container.xml", f"""<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="{opf_path}"
    media-type="application/oebps-package+xml"/></rootfiles>
</container>""")
                zf.writestr(opf_path, opf)
            for name, data in members:
                zf.writestr(name, data)
        return epub

    def test_epub_cover_copy_of_first_page_is_shown_once(self, qapp,
                                                         tmp_path):
        # Without a separate cover the writer repeats page 1 as the
        # cover image (issue #391).
        from memanga.gui.quick.reader.page_files import index_chapter_file
        pages = index_chapter_file(self._writer_epub(tmp_path))
        assert [p.member for p in pages] == [
            "EPUB/images/page_000.jpg", "EPUB/images/page_001.jpg",
            "EPUB/images/page_002.jpg"]

    def test_epub_distinct_cover_is_kept(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        pages = index_chapter_file(self._writer_epub(tmp_path,
                                                     cover="white"))
        assert [p.member for p in pages] == [
            "EPUB/images/cover.jpg", "EPUB/images/page_000.jpg",
            "EPUB/images/page_001.jpg", "EPUB/images/page_002.jpg"]

    def test_epub2_cover_meta_is_resolved_against_the_package(
            self, qapp, tmp_path):
        # EPUB 2 names the cover only by <meta name="cover">; the href is
        # a URL relative to the package document.
        from memanga.gui.quick.reader.page_files import index_chapter_file
        opf = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
  <metadata><meta name="cover" content="art"/></metadata>
  <manifest>
    <item id="art" href="img/front%20art.jpg" media-type="image/jpeg"/>
    <item id="p1" href="img/a.jpg" media-type="image/jpeg"/>
  </manifest>
</package>"""
        epub = self._epub(tmp_path, [
            ("OEBPS/img/front art.jpg", _jpg(color="red")),
            ("OEBPS/img/a.jpg", _jpg(color="red")),
            ("OEBPS/img/b.jpg", _jpg(color="blue"))], opf)
        pages = index_chapter_file(epub)
        assert [p.member for p in pages] == ["OEBPS/img/a.jpg",
                                             "OEBPS/img/b.jpg"]

    def test_epub_cover_matching_a_later_page_is_kept(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        opf = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <manifest>
    <item id="c" href="c.jpg" media-type="image/jpeg"
          properties="cover-image"/>
  </manifest>
</package>"""
        epub = self._epub(tmp_path, [
            ("OEBPS/c.jpg", _jpg(color="blue")),
            ("OEBPS/p1.jpg", _jpg(color="red")),
            ("OEBPS/p2.jpg", _jpg(color="blue"))], opf)
        pages = index_chapter_file(epub)
        assert [p.member for p in pages] == ["OEBPS/c.jpg", "OEBPS/p1.jpg",
                                             "OEBPS/p2.jpg"]

    @pytest.mark.parametrize("opf", [None, "<package><manifest>"])
    def test_epub_without_readable_package_uses_cover_name(
            self, qapp, tmp_path, opf):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        epub = self._epub(tmp_path, [
            ("images/cover.jpg", _jpg()),
            ("images/page000.jpg", _jpg()),
            ("images/page001.jpg", _jpg(color="red"))], opf)
        pages = index_chapter_file(epub)
        assert [p.member for p in pages] == ["images/page000.jpg",
                                             "images/page001.jpg"]

    def test_epub_distinct_cover_without_package_is_kept(self, qapp,
                                                         tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        epub = self._epub(tmp_path, [
            ("images/cover.jpg", _jpg(color="red")),
            ("images/page000.jpg", _jpg())])
        pages = index_chapter_file(epub)
        assert [p.member for p in pages] == ["images/cover.jpg",
                                             "images/page000.jpg"]

    def test_folder_index(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_folder
        (tmp_path / "p001.png").write_bytes(_png((30, 90)))
        (tmp_path / "p000.jpg").write_bytes(_jpg((20, 40)))
        (tmp_path / "info.txt").write_text("x")
        pages = index_chapter_folder(tmp_path)
        assert [p.source.name for p in pages] == ["p000.jpg", "p001.png"]
        assert [(p.width, p.height) for p in pages] == [(20, 40), (30, 90)]

    def test_pdf_index_and_decode(self, qapp, tmp_path):
        import img2pdf
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
                                                    decode_page,
                                                    index_chapter_file)
        pdf = tmp_path / "c.pdf"
        pdf.write_bytes(img2pdf.convert([_jpg((40, 60)), _jpg((40, 60))]))
        pages = index_chapter_file(pdf)
        assert len(pages) == 2
        assert all(p.kind == KIND_PDF_PIKEPDF for p in pages)
        assert (pages[0].width, pages[0].height) == (40, 60)
        assert all(not decode_page(p).isNull() for p in pages)

    def test_unreadable_archive_indexes_empty(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        bad = tmp_path / "c.cbz"
        bad.write_bytes(b"not a zip")
        assert index_chapter_file(bad) == []

    @staticmethod
    def _cancel_after(answers):
        """A cancelled() callback that answers False *answers* times,
        then True; the list counts the questions."""
        asked = []

        def cancelled():
            asked.append(1)
            return len(asked) > answers
        return cancelled, asked

    def test_cancelled_archive_stops_at_the_next_member_unlogged(
            self, qapp, tmp_path, caplog, monkeypatch):
        from memanga.gui.quick.reader import page_files
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            for i in range(50):
                zf.writestr(f"page{i:03d}.jpg", _jpg((20, 30)))
        probed = []
        real_probe = page_files._probe_bytes
        monkeypatch.setattr(page_files, "_probe_bytes",
                            lambda data: (probed.append(1),
                                          real_probe(data))[1])
        cancelled, asked = self._cancel_after(3)
        with pytest.raises(page_files.IndexCancelled):
            page_files.index_chapter_file(cbz, cancelled=cancelled)
        # Three members read; asked before the fourth, it stopped there.
        assert len(probed) == 3 and len(asked) == 4
        assert _reader_warnings(caplog) == []
        # Without the callback, the same call indexes every page.
        probed.clear()
        assert len(page_files.index_chapter_file(cbz)) == 50
        assert len(probed) == 50

    @pytest.mark.parametrize("kind", ["pdf", "folder", "epub"])
    def test_cancelled_index_stops_between_pages(self, qapp, tmp_path,
                                                 caplog, kind):
        from memanga.gui.quick.reader import page_files
        pages = [_jpg((20, 30)) for _ in range(6)]
        if kind == "pdf":
            import img2pdf
            path = tmp_path / "c.pdf"
            path.write_bytes(img2pdf.convert(pages))
        elif kind == "folder":
            path = tmp_path / "Chapter 1"
            path.mkdir()
            for i, data in enumerate(pages):
                (path / f"p{i:03d}.jpg").write_bytes(data)
        else:
            path = self._epub(tmp_path, [(f"images/p{i:03d}.jpg", data)
                                         for i, data in enumerate(pages)])
        cancelled, asked = self._cancel_after(2)
        with pytest.raises(page_files.IndexCancelled):
            page_files.index_chapter(path, kind == "folder",
                                       cancelled=cancelled)
        assert len(asked) == 3
        assert _reader_warnings(caplog) == []
        assert len(page_files.index_chapter(path, kind == "folder")) == 6

    def test_a_failure_after_cancelling_is_not_logged(self, qapp, tmp_path,
                                                      caplog):
        from memanga.gui.quick.reader.page_files import (IndexCancelled,
                                                    index_chapter_file)
        bad = tmp_path / "c.cbz"
        bad.write_bytes(b"not a zip")
        with pytest.raises(IndexCancelled):
            index_chapter_file(bad, cancelled=lambda: True)
        assert _reader_warnings(caplog) == []
        assert index_chapter_file(bad, cancelled=lambda: False) == []
        assert len(_reader_warnings(caplog)) == 1

    @staticmethod
    def _encoded(fmt, size) -> bytes:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", size, (90, 30, 150)).save(buf, fmt)
        return buf.getvalue()

    def _archive(self, tmp_path, pages):
        """A CBZ made by the real archive writer from (format, size,
        local file name) pages; local names deliberately disagree."""
        from memanga.downloader import _images_to_cbz
        paths = []
        for i, (fmt, size, local) in enumerate(pages):
            path = tmp_path / f"{i}-{local}"
            path.write_bytes(self._encoded(fmt, size))
            paths.append(path)
        cbz = tmp_path / "c.cbz"
        _images_to_cbz(paths, cbz)
        return cbz

    def test_writer_archive_with_renamed_pages_is_read_in_full(
            self, qapp, tmp_path):
        """BMP pages used to be archived as .jpg and Qt read them by
        content; named .bmp now, they must still be indexed and shown."""
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_file)
        cbz = self._archive(tmp_path, [
            ("BMP", (30, 50), "p.jpg"),
            ("JPEG", (40, 60), "p.png"),
            ("PNG", (20, 70), "p.jpg"),
            ("GIF", (10, 30), "p"),
        ])
        pages = index_chapter_file(cbz)
        assert [p.member for p in pages] == [
            "page_000.bmp", "page_001.jpg", "page_002.png", "page_003.gif"]
        assert [(p.width, p.height) for p in pages] == [
            (30, 50), (40, 60), (20, 70), (10, 30)]
        for p in pages:
            img = decode_page(p)
            assert not img.isNull()
            assert (img.width(), img.height()) == (p.width, p.height)

    def test_writer_archive_tiff_page_is_read(
            self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_file)
        cbz = self._archive(tmp_path, [("TIFF", (25, 35), "p.jpg")])
        (page,) = index_chapter_file(cbz)
        assert page.member == "page_000.tif"
        assert (page.width, page.height) == (25, 35)
        assert not decode_page(page).isNull()

    def test_writer_archive_ppm_page_is_read(
            self, qapp, tmp_path):
        """PPM passes the page check (Pillow decodes it) and is archived
        as .ppm; the reader must index and decode it like any page."""
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_file)
        cbz = self._archive(tmp_path, [("PPM", (26, 34), "p.jpg"),
                                       ("JPEG", (40, 60), "p.png")])
        pages = index_chapter_file(cbz)
        assert [p.member for p in pages] == ["page_000.ppm", "page_001.jpg"]
        assert (pages[0].width, pages[0].height) == (26, 34)
        img = decode_page(pages[0])
        assert not img.isNull()
        assert (img.width(), img.height()) == (26, 34)

    def test_every_extension_the_writer_names_is_indexed(self, qapp):
        from memanga.downloader.formats.cbz import (_PAGE_SIGNATURES,
                                                    archive_page_extensions)
        from memanga.gui.quick.reader.page_files import (IMAGE_EXTENSIONS,
                                                    archive_member_extensions)
        assert {ext for ext, _ in _PAGE_SIGNATURES} <= set(IMAGE_EXTENSIONS)
        # Pillow-identified pages (.ppm, ...) are indexed in archives too.
        assert archive_page_extensions() <= archive_member_extensions()
        assert ".ppm" in archive_member_extensions()


# ── The format comes from the leading bytes ─────────────────────────────

_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="60">'
        b'<rect width="40" height="60" fill="red"/></svg>')


class TestFormatFromTheBytes:
    """Readers are told the format the leading bytes name (no content
    probe): a misnamed page still reads, a document under a page name
    does not."""

    def test_an_svg_named_as_a_page_is_not_a_page(self, qapp, tmp_path):
        from memanga.gui.quick.reader import page_files
        from memanga.gui.quick.reader.page_files import (DECODE_FAILED,
                                                    KIND_ZIP, PageRef,
                                                    decode_failure_reason,
                                                    index_chapter_file,
                                                    render_page)
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.png", _SVG)
            zf.writestr("page001.jpg", _jpg((40, 60)))
        assert page_files._probe_bytes(_SVG) is None
        assert [p.member for p in index_chapter_file(cbz)] == ["page001.jpg"]
        ref = PageRef(cbz, KIND_ZIP, member="page000.png", width=40, height=60)
        img, natural = render_page(ref, 40, 60)
        assert img.isNull() and natural == (0, 0)
        assert decode_failure_reason() == DECODE_FAILED

    def test_misnamed_pages_read_at_their_size(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_file,
                                                    index_chapter_folder)
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.png", _jpg((30, 50)))
            zf.writestr("page001.jpg", _png((20, 70)))
        folder = tmp_path / "folder"
        folder.mkdir()
        (folder / "p0.png").write_bytes(_jpg((30, 50)))
        (folder / "p1.jpg").write_bytes(_png((20, 70)))
        for pages in (index_chapter_file(cbz), index_chapter_folder(folder)):
            assert [(p.width, p.height) for p in pages] == [(30, 50), (20, 70)]
            for p in pages:
                img = decode_page(p)
                assert (img.width(), img.height()) == (p.width, p.height)

    def test_a_png_signature_with_a_broken_body_reads_nothing(self, qapp):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from memanga.gui.quick.reader import page_files
        broken = b"\x89PNG\r\n\x1a\n" + b"\x00" * 56
        # No size from the header: not a page, or the whole-entry retry.
        assert page_files._probe_bytes(broken) in (None, (0, 0))
        buf = QBuffer()
        buf.setData(QByteArray(broken))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        try:
            assert page_files._read_image(buf).isNull()
        finally:
            buf.close()

    def test_a_misnamed_page_over_the_limit_is_refused_from_its_header(
            self, qapp, tmp_path, monkeypatch):
        from memanga import image_limits
        from memanga.gui.quick.reader.page_files import (DECODE_TOO_LARGE,
                                                    KIND_IMAGE, PageRef,
                                                    decode_failure_reason,
                                                    render_page)
        path = tmp_path / "p.jpg"
        path.write_bytes(_png((40, 60)))
        ref = PageRef(path, KIND_IMAGE, width=40, height=60)
        monkeypatch.setattr(image_limits, "MAX_PAGE_PIXELS", 40 * 60 - 1)
        img, natural = render_page(ref, 20, 30)
        assert img.isNull() and natural == (0, 0)
        assert decode_failure_reason() == DECODE_TOO_LARGE

    def test_the_pool_owners_warm_the_image_loader(self, qapp, monkeypatch):
        from memanga.gui.quick.providers import image_readers
        from memanga.gui.quick.reader.page_files import (ChapterIndexer,
                                                    FilesInUse, PageLoader)
        for make in (PageLoader, lambda: ChapterIndexer(FilesInUse())):
            monkeypatch.setattr(image_readers, "_formats", None)
            owner = make()
            try:
                assert image_readers._formats
            finally:
                owner.shutdown()


# ── Decode / scale ───────────────────────────────────────────────────────


@pytest.mark.parametrize("name, mode", [
    ("RGBA.png", "RGBA"), ("LA.png", "LA"), ("palette.gif", "P"), ("RGBA.webp", "RGBA"),
    ("half.png", "half"), ("RGB.png", "RGB")])
def test_a_see_through_page_lies_on_white(qapp, tmp_path, name, mode):
    """The reader's background is dark: black ink on nothing was unreadable."""
    from PIL import Image

    from memanga.gui.quick.reader.page_files import decode_page, index_chapter_folder

    page = Image.new("RGBA", (40, 60), (0, 0, 0, 128 if mode == "half" else 0))
    page.paste((0, 0, 0, 255), (0, 0, 20, 60))
    if mode == "P":
        page = page.convert("P", palette=Image.Palette.ADAPTIVE)
        page.info["transparency"] = page.getpixel((30, 30))
    elif mode == "RGB":
        page = Image.new("RGB", (40, 60), "white")
        page.paste("black", (0, 0, 20, 60))
    elif mode == "LA":
        page = page.convert(mode)
    options = {"lossless": True} if name.endswith("webp") else {}
    page.save(tmp_path / name, **options)
    (ref,) = index_chapter_folder(tmp_path)
    image = decode_page(ref)
    assert not image.hasAlphaChannel()
    ink, paper = (image.pixelColor(x, 30).lightness() for x in (10, 30))
    assert ink <= 2 and abs(paper - (127 if mode == "half" else 255)) <= 2


class TestRenderPage:
    def test_page_is_scaled_to_exactly_the_requested_size(self, qapp,
                                                          tmp_path):
        from memanga.gui.quick.reader import layout as rl
        from memanga.gui.quick.reader.page_files import (index_chapter_folder,
                                                    render_page)
        (tmp_path / "p.png").write_bytes(_png((1000, 3000)))
        ref = index_chapter_folder(tmp_path)[0]
        # The placeholder size comes from the layout model; the decoded
        # page matches it pixel for pixel, so the layout never jumps.
        size = rl.strip_page_size((ref.width, ref.height), 500, 1.0)
        img, natural = render_page(ref, *size)
        assert (img.width(), img.height()) == size == (500, 1500)
        assert natural == (1000, 3000)

        zoomed = rl.strip_page_size((400, 600), 800, 1.5)
        (tmp_path / "q.png").write_bytes(_png((400, 600)))
        ref = index_chapter_folder(tmp_path)[1]
        img, natural = render_page(ref, *zoomed)
        assert (img.width(), img.height()) == zoomed == (600, 900)
        assert natural == (400, 600)

    def test_page_of_another_shape_is_fitted_not_stretched(self, qapp,
                                                           tmp_path):
        from memanga.gui.quick.reader.page_files import (KIND_IMAGE, PageRef,
                                                    render_page)
        path = tmp_path / "p.png"
        path.write_bytes(_png((600, 400)))
        # Laid out as a 2:3 portrait (no usable header size).
        ref = PageRef(path, KIND_IMAGE)
        img, natural = render_page(ref, 400, 600)
        assert natural == (600, 400)
        assert (img.width(), img.height()) == (400, 266)

    def test_missing_source_decodes_null(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import (KIND_ZIP, PageRef,
                                                    decode_page)
        ref = PageRef(tmp_path / "gone.cbz", KIND_ZIP, member="p.jpg",
                      width=10, height=10)
        assert decode_page(ref).isNull()

    # Every page is decoded whole and then smooth-scaled, so what the
    # reader shows is exactly that; a PDF's JPEG stream is read like an
    # archive page (QImageReader, whose read() releases the interpreter lock).

    @staticmethod
    def _cbz_jpeg(tmp_path, size):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.jpg", _jpg(size))
        return index_chapter_file(cbz)[0]

    @staticmethod
    def _pdf_jpeg(tmp_path, jpeg_size, declared):
        pytest.importorskip("pikepdf")
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg(jpeg_size), "/DCTDecode", "/DeviceRGB", declared)])
        ref = index_chapter_file(pdf)[0]
        assert ref.kind == KIND_PDF_PIKEPDF
        assert (ref.width, ref.height) == declared
        return ref

    @staticmethod
    def _scale_calls(monkeypatch):
        """Each scale_page call as (size handed in, target)."""
        from memanga.gui.quick.reader import page_files
        calls = []
        real = page_files.scale_page

        def spy(img, ref, target_w, target_h, *args, **kwargs):
            calls.append(((img.width(), img.height()), (target_w, target_h)))
            return real(img, ref, target_w, target_h, *args, **kwargs)
        monkeypatch.setattr(page_files, "scale_page", spy)
        return calls

    @pytest.mark.parametrize("width", [828, 745])
    @pytest.mark.parametrize("kind", ["cbz", "file", "pdf"])
    def test_a_page_shows_the_pixels_of_a_full_read_and_smooth_scale(
            self, qapp, tmp_path, kind, width):
        # Screentone, line art and a gradient: the content that shows
        # moire or heavier lines when a decoder resamples instead. The
        # expected raster is computed here with Qt alone (full decode,
        # then a smooth scale), nothing from the reader's own code.
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        from memanga.gui.quick.reader import layout as rl
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
                                                    index_chapter_file,
                                                    index_chapter_folder,
                                                    render_page)
        data = _tone_and_line_jpeg()
        if kind == "cbz":
            cbz = tmp_path / "c.cbz"
            with zipfile.ZipFile(cbz, "w") as zf:
                zf.writestr("page000.jpg", data)
            ref = index_chapter_file(cbz)[0]
        elif kind == "file":
            folder = tmp_path / "ch"
            folder.mkdir()
            (folder / "001.jpg").write_bytes(data)
            ref = index_chapter_folder(folder)[0]
        else:
            pytest.importorskip("pikepdf")
            pdf = _image_pdf(tmp_path / "c.pdf", [
                (data, "/DCTDecode", "/DeviceRGB", (1000, 1500))])
            ref = index_chapter_file(pdf)[0]
            assert ref.kind == KIND_PDF_PIKEPDF
        assert (ref.width, ref.height) == (1000, 1500)
        size = rl.strip_page_size((1000, 1500), width, 1.0)

        expected = QImage.fromData(data)
        assert (expected.width(), expected.height()) == (1000, 1500)
        expected = expected.scaled(
            size[0], size[1], Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        img, natural = render_page(ref, *size)
        assert natural == (1000, 1500)
        assert (img.width(), img.height()) == size
        fmt = QImage.Format.Format_RGB32
        assert img.convertToFormat(fmt) == expected.convertToFormat(fmt)

    def test_other_formats_are_read_whole_and_scaled_after(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.quick.reader.page_files import (index_chapter_folder,
                                                    render_page)
        (tmp_path / "p.png").write_bytes(_png((1000, 1500)))
        ref = index_chapter_folder(tmp_path)[0]
        calls = self._scale_calls(monkeypatch)
        img, natural = render_page(ref, 400, 600)
        assert (img.width(), img.height()) == (400, 600)
        assert natural == (1000, 1500)
        assert calls == [((1000, 1500), (400, 600))]

    def test_a_pdf_jpeg_page_goes_through_the_same_read(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.quick.reader import page_files
        ref = self._pdf_jpeg(tmp_path, (1000, 1500), (1000, 1500))
        reads = []
        real = page_files._read_image

        def spy(device):
            img = real(device)
            reads.append((img.width(), img.height()))
            return img
        monkeypatch.setattr(page_files, "_read_image", spy)
        calls = self._scale_calls(monkeypatch)
        img, natural = page_files.render_page(ref, 400, 600)
        # One read of the JPEG as stored, at full size, then the scale.
        assert reads == [(1000, 1500)]
        assert calls == [((1000, 1500), (400, 600))]
        assert (img.width(), img.height()) == (400, 600)
        assert natural == (1000, 1500)
        reads.clear()
        img = page_files.decode_page(ref)
        assert reads == [(1000, 1500)]
        assert (img.width(), img.height()) == (1000, 1500)

    def test_a_pdf_image_unlike_its_declared_size_settles_at_once(
            self, qapp, tmp_path):
        # /Width and /Height say 30 x 30; the JPEG is 40 x 60. The first
        # decode reports the decoded size, the reader lays the page out
        # from it, and every later decode reports the same size: one
        # correction (_correct_page_size), never a loop.
        from memanga.gui.quick.reader.page_files import render_page
        ref = self._pdf_jpeg(tmp_path, (40, 60), (30, 30))
        img, natural = render_page(ref, 300, 300)
        assert natural == (40, 60)
        assert (img.width(), img.height()) == (200, 300)
        img, again = render_page(ref, 300, 450)  # laid out from (40, 60)
        assert again == natural
        assert (img.width(), img.height()) == (300, 450)

    @pytest.mark.parametrize("kind", ["cbz", "file", "pdf"])
    def test_an_over_limit_jpeg_header_is_refused_before_reading(
            self, qapp, tmp_path, monkeypatch, kind):
        from memanga import image_limits
        from memanga.gui.quick.reader.page_files import (DECODE_TOO_LARGE,
                                                    KIND_IMAGE, PageRef,
                                                    decode_failure_reason,
                                                    render_page)
        if kind == "cbz":
            ref = self._cbz_jpeg(tmp_path, (40, 60))
        elif kind == "file":
            path = tmp_path / "p.jpg"
            path.write_bytes(_jpg((40, 60)))
            ref = PageRef(path, KIND_IMAGE, width=40, height=60)
        else:
            # The declared size is within the limit; only the JPEG's own
            # header is over it.
            ref = self._pdf_jpeg(tmp_path, (40, 60), (20, 30))
        monkeypatch.setattr(image_limits, "MAX_PAGE_PIXELS", 40 * 60 - 1)
        img, natural = render_page(ref, 20, 30)
        assert img.isNull() and natural == (0, 0)
        assert decode_failure_reason() == DECODE_TOO_LARGE

    def test_a_jpeg_without_a_readable_header_fails_as_before(
            self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import (DECODE_FAILED,
                                                    KIND_IMAGE, PageRef,
                                                    decode_failure_reason,
                                                    render_page)
        path = tmp_path / "p.jpg"
        path.write_bytes(_jpg((40, 60))[:20])  # cut before its size
        ref = PageRef(path, KIND_IMAGE, width=40, height=60)
        img, natural = render_page(ref, 40, 60)
        assert img.isNull() and natural == (0, 0)
        assert decode_failure_reason() == DECODE_FAILED


# ── Page pixel limit (issue #386) ───────────────────────────────────────


def _reader_warnings(caplog):
    import logging
    return [r.getMessage() for r in caplog.records
            if r.name == "memanga.gui.quick.reader.page_files"
            and r.levelno == logging.WARNING]


class TestPagePixelLimit:
    def test_qt_allocation_limit_covers_every_accepted_page(self, qapp):
        from PySide6.QtGui import QImageReader
        from memanga.gui.quick.reader import page_files  # noqa: F401 (sets it)
        from memanga.image_limits import MAX_PAGE_PIXELS
        # 4 bytes per pixel, as Qt holds an RGB32/ARGB32 page.
        assert QImageReader.allocationLimit() * (1 << 20) > MAX_PAGE_PIXELS * 4

    @pytest.mark.slow
    def test_tall_strip_over_qts_default_limit_is_shown(
            self, qapp, tmp_path, declared_png):
        """1,024 x 66,000 RGB decodes to about 270 MB, over Qt's default
        256 MiB allocation limit but within the page limit."""
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_file)
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.png", declared_png(1024, 66_000, filled=True))
        ref = index_chapter_file(cbz)[0]
        assert (ref.width, ref.height) == (1024, 66_000)
        img = decode_page(ref)
        assert (img.width(), img.height()) == (1024, 66_000)

    @pytest.mark.parametrize("size", [(2048, 65536), (100_000, 100_000)],
                             ids=["just-over", "far-over"])
    def test_over_limit_archive_page_is_refused_before_decoding(
            self, qapp, tmp_path, caplog, declared_png, size):
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_file)
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.png", declared_png(*size))
        ref = index_chapter_file(cbz)[0]
        # Indexed with its declared size, so the reader can say why.
        assert (ref.width, ref.height) == size
        # Refused by the header check (a decode attempt of this data-less
        # PNG would log "not a readable image" instead).
        assert decode_page(ref).isNull()
        assert any("megapixel limit" in m for m in _reader_warnings(caplog))

    def test_over_limit_folder_page_is_refused(self, qapp, tmp_path, caplog,
                                               declared_png):
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_folder)
        (tmp_path / "001.png").write_bytes(declared_png(2048, 65536))
        ref = index_chapter_folder(tmp_path)[0]
        assert decode_page(ref).isNull()
        assert any("megapixel limit" in m for m in _reader_warnings(caplog))

    def test_page_within_limit_decodes_as_before(self, qapp, tmp_path,
                                                 monkeypatch):
        from memanga import image_limits
        from memanga.gui.quick.reader.page_files import (decode_page,
                                                    index_chapter_file,
                                                    index_chapter_folder)
        monkeypatch.setattr(image_limits, "MAX_PAGE_PIXELS", 40 * 60)
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.png", _png((40, 60)))
        folder = tmp_path / "ch"
        folder.mkdir()
        (folder / "001.jpg").write_bytes(_jpg((40, 60)))
        for ref in (index_chapter_file(cbz)[0],
                    index_chapter_folder(folder)[0]):
            img = decode_page(ref)
            assert (img.width(), img.height()) == (40, 60)

    def test_over_limit_pdf_image_is_refused_before_decoding(
            self, qapp, tmp_path, caplog, monkeypatch):
        pikepdf = pytest.importorskip("pikepdf")
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
                                                    decode_page,
                                                    index_chapter_file)
        # A valid-size page whose image stream is tiny; only the image's
        # dictionary declares the oversized canvas, as a hostile file would.
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (b"\x00" * 12, None, "/DeviceGray", (32, 1024))])

        def declare_oversized(doc):
            image = doc.pages[0].images["/Im0"]
            image.Width = 2048
            image.Height = 65536
        _edit_pdf(pdf, declare_oversized)
        ref = index_chapter_file(pdf)[0]
        assert ref.kind == KIND_PDF_PIKEPDF
        assert (ref.width, ref.height) == (2048, 65536)

        def no_decode(self):
            raise AssertionError("over-limit PDF image was decoded")
        monkeypatch.setattr(pikepdf.PdfImage, "as_pil_image", no_decode)
        assert decode_page(ref).isNull()
        assert any("megapixel limit" in m for m in _reader_warnings(caplog))


# ── PDF pages via pikepdf (issues #390, #382) ────────────────────────────


def _image_pdf(path, images):
    """Write a PDF with one image XObject per page, drawn over the whole
    page the way img2pdf does. Each image is (stream data, /Filter name
    or None, colour space name or array, (width, height))."""
    import pikepdf
    with pikepdf.new() as pdf:
        for data, filter_, colorspace, (width, height) in images:
            image = pikepdf.Stream(pdf, b"")
            image.write(data, filter=(pikepdf.Name(filter_)
                                      if filter_ else None))
            image.Type = pikepdf.Name.XObject
            image.Subtype = pikepdf.Name.Image
            image.Width = width
            image.Height = height
            image.ColorSpace = (pikepdf.Name(colorspace)
                                if isinstance(colorspace, str)
                                else colorspace)
            image.BitsPerComponent = 8
            page = pdf.add_blank_page(page_size=(width, height))
            page.obj.Resources = pikepdf.Dictionary(
                XObject=pikepdf.Dictionary(Im0=image))
            page.obj.Contents = pdf.make_stream(
                b"q %d 0 0 %d 0 0 cm /Im0 Do Q" % (width, height))
        pdf.save(path)
    return path


def _edit_pdf(path, edit):
    """Change a saved PDF in place: edit(pdf) gets the open document."""
    import pikepdf
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        edit(pdf)
        pdf.save(path)
    return path


# ── Cache ────────────────────────────────────────────────────────────────


class TestPixmapCache:
    def test_byte_budget_evicts_least_recent(self, qapp):
        from PySide6.QtGui import QPixmap
        from memanga.gui.quick.reader.page_files import PixmapCache, pixmap_bytes
        one = pixmap_bytes(QPixmap(100, 100))
        cache = PixmapCache(max_bytes=one * 2)
        for key in ("a", "b"):
            cache.put(key, QPixmap(100, 100))
        cache.get("a")  # a is now the most recent
        cache.put("c", QPixmap(100, 100))
        assert cache.keys() == ["a", "c"]
        assert cache.total_bytes <= cache.max_bytes

    def test_oversized_newest_entry_is_kept(self, qapp):
        from PySide6.QtGui import QPixmap
        from memanga.gui.quick.reader.page_files import PixmapCache
        cache = PixmapCache(max_bytes=1)
        cache.put("a", QPixmap(10, 10))
        cache.put("b", QPixmap(10, 10))
        assert cache.keys() == ["b"]


# ── Loader thread handoff ────────────────────────────────────────────────


class TestPageLoader:
    def _ref(self, tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_folder
        (tmp_path / "p.png").write_bytes(_png((40, 60)))
        return index_chapter_folder(tmp_path)[0]

    def test_decodes_off_thread_and_delivers_on_gui_thread(
            self, qapp, qtbot, tmp_path, monkeypatch):
        from PySide6.QtCore import QObject, Qt
        from memanga.gui.quick.reader import page_files
        decode_threads = []
        real_decode = page_files.decode_page

        def spy(ref, *args, **kwargs):
            decode_threads.append(threading.current_thread())
            return real_decode(ref, *args, **kwargs)
        monkeypatch.setattr(page_files, "decode_page", spy)

        class Receiver(QObject):
            """GUI-thread QObject, like the reader page."""
            def __init__(self):
                super().__init__()
                self.got = []

            def on_ready(self, *args):
                self.got.append((threading.current_thread(), args))

        loader = page_files.PageLoader()
        receiver = Receiver()
        loader.page_ready.connect(receiver.on_ready,
                                  Qt.ConnectionType.QueuedConnection)
        try:
            token = loader.token
            assert loader.request(0, self._ref(tmp_path), 80, 120)
            qtbot.waitUntil(lambda: bool(receiver.got), timeout=10000)
        finally:
            loader.shutdown()
        delivered = receiver.got
        assert decode_threads
        assert all(t is not threading.main_thread() for t in decode_threads)
        assert decode_threads[0].name.startswith("memanga-reader")
        thread, (got_token, index, w, h, nat_w, nat_h, image,
                 reason) = delivered[0]
        assert thread is threading.main_thread()
        assert (got_token, index, reason) == (token, 0, "ok")
        # The requested display size, and the page's natural size.
        assert (w, h, image.width(), image.height()) == (80, 120, 80, 120)
        assert (nat_w, nat_h) == (40, 60)

    def test_reset_makes_results_stale(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import PageLoader
        loader = PageLoader()
        try:
            old = loader.token
            loader.request(0, self._ref(tmp_path), 800, 1200)
            loader.reset()
            assert not loader.has_pending()
            assert loader.finish(old, (0, 800, 1200)) is False
        finally:
            loader.shutdown()

    def test_shutdown_refuses_new_work(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import PageLoader
        loader = PageLoader()
        loader.shutdown()
        assert loader.request(0, self._ref(tmp_path), 800, 1200) is False

    def test_wait_idle_matches_a_folder_chapter_by_its_images(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.quick.reader import page_files
        folder = tmp_path / "Chapter 1"
        other = tmp_path / "Chapter 2"
        folder.mkdir()
        other.mkdir()
        ref = self._ref(folder)
        gate = threading.Event()
        started = threading.Event()

        def held_decode(ref, *args, **kwargs):
            started.set()
            gate.wait(10)
            return page_files.QImage()
        monkeypatch.setattr(page_files, "decode_page", held_decode)
        loader = page_files.PageLoader()
        try:
            loader.request(0, ref, 800, 1200)
            assert started.wait(5)
            # The job reads folder/p.png: the folder is busy, others not.
            assert loader.wait_idle(0, folder) is False
            assert loader.wait_idle(0, ref.source) is False
            assert loader.wait_idle(0, other) is True
            gate.set()
            assert loader.wait_idle(5, folder) is True
        finally:
            gate.set()
            loader.shutdown()

    @staticmethod
    def _one_page_cbz(path):
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("page000.jpg", _jpg((20, 30)))
        return path

    @staticmethod
    def _held_index(monkeypatch):
        """Index jobs wait at a gate per file name; returns (gates,
        started, threads)."""
        from memanga.gui.quick.reader import page_files
        real = page_files.index_chapter_file
        gates, started, threads = {}, {}, []
        lock = threading.Lock()

        def event(table, name):
            with lock:
                return table.setdefault(name, threading.Event())

        def held(path, cancelled=None):
            threads.append(threading.current_thread())
            event(started, path.name).set()
            event(gates, path.name).wait(10)
            return real(path, cancelled=cancelled)
        monkeypatch.setattr(page_files, "index_chapter_file", held)
        return (lambda name: event(gates, name),
                lambda name: event(started, name), threads)

    def test_wait_idle_also_sees_an_index_job_of_the_file(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.quick.reader import page_files
        cbz = self._one_page_cbz(tmp_path / "c.cbz")
        other = tmp_path / "d.cbz"
        gate, started, _threads = self._held_index(monkeypatch)
        files = page_files.FilesInUse()
        loader = page_files.PageLoader(files=files)
        indexer = page_files.ChapterIndexer(files)
        try:
            job = indexer.request(cbz, False)
            assert started("c.cbz").wait(5)
            # The index job reads c.cbz: busy for the loader's wait too.
            assert loader.wait_idle(0, cbz) is False
            assert loader.wait_idle(0, other) is True
            gate("c.cbz").set()
            assert loader.wait_idle(5, cbz) is True
            assert job.done.wait(5) and len(job.pages) == 1
        finally:
            gate("c.cbz").set()
            indexer.shutdown()
            loader.shutdown()

    def test_an_index_job_made_stale_before_its_check_never_reads(
            self, qapp, tmp_path, monkeypatch):
        from contextlib import contextmanager
        from memanga.gui.quick.reader import page_files
        read = []
        monkeypatch.setattr(page_files, "index_chapter",
                            lambda *args, **kwargs: read.append(args) or [])

        class HeldFiles(page_files.FilesInUse):
            """Holds a job right after it is counted, before its
            token check."""
            def __init__(self):
                super().__init__()
                self.entered = threading.Event()
                self.gate = threading.Event()

            @contextmanager
            def using(self, path):
                with super().using(path):
                    self.entered.set()
                    self.gate.wait(10)
                    yield

        files = HeldFiles()
        indexer = page_files.ChapterIndexer(files)
        cbz = self._one_page_cbz(tmp_path / "c.cbz")
        try:
            job = indexer.request(cbz, False)
            assert files.entered.wait(5)
            # Counted from before its token check.
            assert files.wait_idle(0, cbz) is False
            indexer.cancel()
            files.gate.set()
            assert files.wait_idle(5, cbz) is True
            assert job.done.wait(5)
            assert read == [] and job.pages is None
        finally:
            files.gate.set()
            indexer.shutdown()

    def test_only_the_current_index_job_reports_back_on_the_gui_thread(
            self, qapp, qtbot, tmp_path, monkeypatch):
        from PySide6.QtCore import QObject, Qt
        from memanga.gui.quick.reader import page_files
        older = self._one_page_cbz(tmp_path / "a.cbz")
        newer = self._one_page_cbz(tmp_path / "b.cbz")
        gate, started, threads = self._held_index(monkeypatch)

        class Receiver(QObject):
            def __init__(self):
                super().__init__()
                self.got = []

            def on_indexed(self, token):
                self.got.append((token, threading.current_thread()))

        receiver = Receiver()
        indexer = page_files.ChapterIndexer(page_files.FilesInUse())
        indexer.indexed.connect(receiver.on_indexed,
                                Qt.ConnectionType.QueuedConnection)
        try:
            first = indexer.request(older, False)
            assert started("a.cbz").wait(5)
            second = indexer.request(newer, False)
            assert second.token == indexer.token != first.token
            gate("b.cbz").set()
            qtbot.waitUntil(lambda: bool(receiver.got), timeout=5000)
            assert receiver.got == [(second.token, threading.main_thread())]
            assert len(second.pages) == 1
            gate("a.cbz").set()
            assert first.done.wait(5)
            qtbot.wait(100)
            # The stale job stopped at its first page: no pages, no
            # report.
            assert first.pages is None
            assert receiver.got == [(second.token, threading.main_thread())]
            assert all(t.name.startswith("memanga-index") for t in threads)
        finally:
            gate("a.cbz").set()
            gate("b.cbz").set()
            indexer.shutdown()

    def test_shutdown_drops_a_running_index_job(self, qapp, qtbot,
                                                tmp_path, monkeypatch):
        from PySide6.QtCore import QObject, Qt
        from memanga.gui.quick.reader import page_files
        cbz = self._one_page_cbz(tmp_path / "c.cbz")
        gate, started, _threads = self._held_index(monkeypatch)

        class Receiver(QObject):
            def __init__(self):
                super().__init__()
                self.got = []

            def on_indexed(self, token):
                self.got.append(token)

        receiver = Receiver()
        indexer = page_files.ChapterIndexer(page_files.FilesInUse())
        indexer.indexed.connect(receiver.on_indexed,
                                Qt.ConnectionType.QueuedConnection)
        try:
            job = indexer.request(cbz, False)
            assert started("c.cbz").wait(5)
            future = indexer._queued[-1]
            indexer.shutdown()
            assert indexer.closed
            assert indexer.request(cbz, False) is None
            gate("c.cbz").set()
            assert future.result(timeout=5) is None  # raised nothing
            qtbot.wait(100)
            assert receiver.got == [] and job.pages is None
        finally:
            gate("c.cbz").set()
            indexer.shutdown()


# ── Bounded archive member reads ────────────────────────────────────────


def _forged_member_zip(path, declared=100, crc=None, real_size=32 << 20,
                       name="page000.jpg", others=()):
    """An archive whose last member, *real_size* zero bytes deflated, has
    its directory entry claim *declared* bytes (and *crc* when given)."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for other, data in others:
            zf.writestr(other, data)
        zf.writestr(name, bytes(real_size))
    data = bytearray(path.read_bytes())
    entry = data.rfind(b"PK\x01\x02")
    struct.pack_into("<L", data, entry + 24, declared)
    if crc is not None:
        struct.pack_into("<L", data, entry + 16, crc)
    path.write_bytes(bytes(data))
    return path


def _epub_with(tmp_path, container: bytes, opf: bytes, members):
    epub = tmp_path / "c.epub"
    with zipfile.ZipFile(epub, "w") as zf:
        zf.writestr("mimetype", b"application/epub+zip")
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        for name, data in members:
            zf.writestr(name, data)
    return epub


_CONTAINER = """<?xml version="1.0" encoding="{enc}"?>{doctype}
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf"
    media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

_PACKAGE = """<?xml version="1.0" encoding="{enc}"?>{doctype}
<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
  <metadata><meta name="cover" content="art"/></metadata>
  <manifest>
    <item id="art" href="img/front.jpg" media-type="image/jpeg"/>
  </manifest>
</package>"""

_ENTITY_DOCTYPE = '\n<!DOCTYPE x [<!ENTITY e "expanded">]>'
_OEB_DOCTYPE = ('\n<!DOCTYPE package PUBLIC "+//ISBN 0-9673008-1-9//DTD OEB '
                '1.2 Package//EN" "http://openebook.org/dtds/oeb-1.2/'
                'oebpkg12.dtd">')


class TestBoundedMemberReads:
    """Archive members are read up to their declared size only, with
    the page budget as a cap, and only for stored or deflated members;
    EPUB metadata with entity declarations is not parsed."""

    def test_member_inflating_past_its_size_fails_in_little_memory(
            self, qapp, tmp_path):
        import tracemalloc
        from memanga.gui.quick.reader import page_files
        from memanga.gui.quick.reader.page_files import (DECODE_FAILED,
                                                    KIND_ZIP, PageRef,
                                                    decode_failure_reason,
                                                    decode_page,
                                                    index_chapter_file)
        cbz = _forged_member_zip(tmp_path / "c.cbz",
                                 others=[("page001.jpg", _jpg((40, 60)))])
        with zipfile.ZipFile(cbz) as zf:
            tracemalloc.start()
            try:
                with pytest.raises(zipfile.BadZipFile):
                    page_files._read_member(zf, "page000.jpg")
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        assert peak < 4 << 20
        ref = PageRef(cbz, KIND_ZIP, member="page000.jpg", width=40,
                      height=60)
        assert decode_page(ref).isNull()
        assert decode_failure_reason() == DECODE_FAILED
        # The damaged member is left out; the chapter's other page stays.
        assert [p.member for p in index_chapter_file(cbz)] == ["page001.jpg"]

    def test_member_with_matching_crc_gives_its_declared_size(
            self, qapp, tmp_path):
        import zlib
        from memanga.gui.quick.reader import page_files
        from memanga.gui.quick.reader.page_files import (KIND_ZIP, PageRef,
                                                    decode_page)
        cbz = _forged_member_zip(tmp_path / "c.cbz",
                                 crc=zlib.crc32(bytes(100)))
        with zipfile.ZipFile(cbz) as zf:
            assert page_files._read_member(zf, "page000.jpg") == bytes(100)
        ref = PageRef(cbz, KIND_ZIP, member="page000.jpg", width=40,
                      height=60)
        assert decode_page(ref).isNull()

    def test_member_over_the_cap_is_too_large(self, qapp, tmp_path,
                                              monkeypatch):
        from memanga.gui.quick.reader import page_files
        from memanga.gui.quick.reader.page_files import (DECODE_TOO_LARGE,
                                                    KIND_ZIP, PageRef,
                                                    decode_failure_reason,
                                                    decode_page)
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.jpg", _jpg((40, 60)) + bytes(5 << 10))
        monkeypatch.setattr(page_files, "_MEMBER_MAX", 1024)
        ref = PageRef(cbz, KIND_ZIP, member="page000.jpg", width=40,
                      height=60)
        assert decode_page(ref).isNull()
        assert decode_failure_reason() == DECODE_TOO_LARGE

    def test_member_with_another_compression_is_a_failed_page(
            self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import (DECODE_FAILED,
                                                    decode_failure_reason,
                                                    decode_page,
                                                    index_chapter_file)
        from memanga.gui.quick.reader.unreadable import keep_unreadable
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.jpg", _jpg((40, 60)),
                        compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("page001.jpg", _jpg((40, 60)),
                        compress_type=zipfile.ZIP_BZIP2)
        pages = index_chapter_file(cbz)
        assert [p.member for p in pages] == ["page000.jpg"]
        kept = keep_unreadable(pages, cbz, False)
        assert [p.member for p in kept] == ["page000.jpg", "page001.jpg"]
        assert decode_page(kept[1]).isNull()
        assert decode_failure_reason() == DECODE_FAILED

    @pytest.mark.parametrize("enc", ["utf-8", "utf-16"])
    @pytest.mark.parametrize("where", ["container", "package"])
    def test_entity_declarations_are_refused(self, qapp, tmp_path, where,
                                             enc):
        from memanga.gui.quick.reader import page_files
        from memanga.gui.quick.reader.page_files import index_chapter_file
        container = _CONTAINER.format(
            enc=enc, doctype=_ENTITY_DOCTYPE if where == "container" else "")
        opf = _PACKAGE.format(
            enc=enc, doctype=_ENTITY_DOCTYPE if where == "package" else "")
        epub = _epub_with(tmp_path, container.encode(enc), opf.encode(enc), [
            ("OEBPS/img/a.jpg", _jpg(color="red")),
            ("OEBPS/img/b.jpg", _jpg(color="blue"))])
        name = ("META-INF/container.xml" if where == "container"
                else "OEBPS/content.opf")
        with zipfile.ZipFile(epub) as zf:
            with pytest.raises(ValueError):
                page_files._read_epub_xml(zf, name)
        assert [p.member for p in index_chapter_file(epub)] == [
            "OEBPS/img/a.jpg", "OEBPS/img/b.jpg"]

    def test_plain_document_type_line_is_read(self, qapp, tmp_path):
        from memanga.gui.quick.reader.page_files import index_chapter_file
        epub = _epub_with(
            tmp_path,
            _CONTAINER.format(enc="utf-8", doctype="").encode(),
            _PACKAGE.format(enc="utf-8", doctype=_OEB_DOCTYPE).encode(), [
                ("OEBPS/img/front.jpg", _jpg(color="red")),
                ("OEBPS/img/a.jpg", _jpg(color="red")),
                ("OEBPS/img/b.jpg", _jpg(color="blue"))])
        # The declared cover equals the first page, so it is shown once.
        assert [p.member for p in index_chapter_file(epub)] == [
            "OEBPS/img/a.jpg", "OEBPS/img/b.jpg"]


class TestFormatsQtCannotRead:
    @pytest.fixture(autouse=True)
    def _qt_without_webp(self, monkeypatch):
        from memanga.gui.quick.providers import image_readers

        monkeypatch.setattr(image_readers, "_formats", frozenset({"png", "jpeg"}))

    @staticmethod
    def _page(size=(300, 200)) -> bytes:
        from PIL import Image

        buf = io.BytesIO()
        Image.effect_noise(size, 90).convert("RGB").save(buf, "WEBP", quality=100)
        return buf.getvalue()

    def test_a_webp_archive_opens(self, qapp, tmp_path):
        from memanga.gui.quick.reader import page_files

        big = self._page((500, 400))
        assert len(big) > page_files._HEADER_BYTES
        path = tmp_path / "chapter.cbz"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("001.webp", self._page())
            archive.writestr("002.webp", big)
        pages = page_files.index_chapter_file(path)
        assert [(p.width, p.height) for p in pages] == [(300, 200), (500, 400)]
        for page in pages:
            image = page_files._decode(page)
            assert (image.width(), image.height()) == (page.width, page.height)

    def test_a_webp_folder_opens(self, qapp, tmp_path):
        from memanga.gui.quick.reader import page_files

        (tmp_path / "001.webp").write_bytes(self._page())
        (tmp_path / "002.webp").write_bytes(b"RIFF\x24\x00\x00\x00WEBPVP8 ")
        pages = page_files.index_chapter_folder(tmp_path)
        assert (pages[0].width, pages[0].height) == (300, 200)
        assert page_files._decode(pages[0]).width() == 300

    def test_a_page_over_the_limit_is_listed_and_refused(self, qapp, tmp_path, monkeypatch):
        from memanga.gui.quick.reader import page_files
        from memanga import image_limits

        monkeypatch.setattr(image_limits, "MAX_PAGE_PIXELS", 1000)
        path = tmp_path / "001.webp"
        path.write_bytes(self._page())
        assert page_files.page_file_size(path) == (0, 0)
        with pytest.raises(image_limits.ImageTooLargeError):
            page_files._read_image(str(path))
