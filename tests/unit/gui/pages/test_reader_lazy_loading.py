"""
Lazy, off-UI-thread reader page loading (issues #389, #390).

Covers header-only chapter indexing for every format, the per-page decode
and scale, the bounded pixmap cache, the worker loader's thread handoff
and stale-result handling, and the reader's page window: no decode on the
main thread, memory bounded by the window instead of the chapter length,
paged-mode prefetch, resume position and failed pages.
"""

import io
import threading
import time
import zipfile
from pathlib import Path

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


def _stage_chapter(app_window, manga, make_cbz, *, pages, chapter="1"):
    """Drop a downloaded CBZ where the reader looks for it."""
    app_window.config.set("manga", [manga])
    title = manga["title"]
    dl = Path(app_window.config.download_dir) / title
    dl.mkdir(parents=True, exist_ok=True)
    cbz = make_cbz(pages=pages, name=f"ch{chapter}.cbz")
    (dl / f"{title} - Chapter {chapter}.cbz").write_bytes(cbz.read_bytes())
    app_window.app_state.add_downloaded_chapter(title, chapter)
    return title


def _settle(qtbot, reader):
    """Wait until every requested page has come back to the GUI thread."""
    qtbot.waitUntil(lambda: not reader._page_loader.has_pending(),
                    timeout=10000)


def _window_bound(reader):
    """Most pages the reader may hold decoded for its current position."""
    first, last, step = reader._visible_page_range()
    return ((last - first + 1)
            + (reader.PAGE_PREFETCH_AHEAD + reader.PAGE_PREFETCH_BEHIND)
            * step)


# ── Indexing ─────────────────────────────────────────────────────────────


class TestIndexing:
    def test_cbz_index_keeps_order_and_header_sizes(self, qapp, tmp_path):
        from memanga.gui.pages.reader_pages import index_chapter_file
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
        from memanga.gui.pages.reader_pages import index_chapter_file
        pages = index_chapter_file(self._writer_epub(tmp_path))
        assert [p.member for p in pages] == [
            "EPUB/images/page_000.jpg", "EPUB/images/page_001.jpg",
            "EPUB/images/page_002.jpg"]

    def test_epub_distinct_cover_is_kept(self, qapp, tmp_path):
        from memanga.gui.pages.reader_pages import index_chapter_file
        pages = index_chapter_file(self._writer_epub(tmp_path,
                                                     cover="white"))
        assert [p.member for p in pages] == [
            "EPUB/images/cover.jpg", "EPUB/images/page_000.jpg",
            "EPUB/images/page_001.jpg", "EPUB/images/page_002.jpg"]

    def test_epub2_cover_meta_is_resolved_against_the_package(
            self, qapp, tmp_path):
        # EPUB 2 names the cover only by <meta name="cover">; the href is
        # a URL relative to the package document.
        from memanga.gui.pages.reader_pages import index_chapter_file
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
        from memanga.gui.pages.reader_pages import index_chapter_file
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
        from memanga.gui.pages.reader_pages import index_chapter_file
        epub = self._epub(tmp_path, [
            ("images/cover.jpg", _jpg()),
            ("images/page000.jpg", _jpg()),
            ("images/page001.jpg", _jpg(color="red"))], opf)
        pages = index_chapter_file(epub)
        assert [p.member for p in pages] == ["images/page000.jpg",
                                             "images/page001.jpg"]

    def test_epub_distinct_cover_without_package_is_kept(self, qapp,
                                                         tmp_path):
        from memanga.gui.pages.reader_pages import index_chapter_file
        epub = self._epub(tmp_path, [
            ("images/cover.jpg", _jpg(color="red")),
            ("images/page000.jpg", _jpg())])
        pages = index_chapter_file(epub)
        assert [p.member for p in pages] == ["images/cover.jpg",
                                             "images/page000.jpg"]

    def test_folder_index(self, qapp, tmp_path):
        from memanga.gui.pages.reader_pages import index_chapter_folder
        (tmp_path / "p001.png").write_bytes(_png((30, 90)))
        (tmp_path / "p000.jpg").write_bytes(_jpg((20, 40)))
        (tmp_path / "info.txt").write_text("x")
        pages = index_chapter_folder(tmp_path)
        assert [p.source.name for p in pages] == ["p000.jpg", "p001.png"]
        assert [(p.width, p.height) for p in pages] == [(20, 40), (30, 90)]

    def test_pdf_index_and_decode(self, qapp, tmp_path):
        import img2pdf
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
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
        from memanga.gui.pages.reader_pages import index_chapter_file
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
        from memanga.gui.pages import reader_pages
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            for i in range(50):
                zf.writestr(f"page{i:03d}.jpg", _jpg((20, 30)))
        probed = []
        real_probe = reader_pages._probe_bytes
        monkeypatch.setattr(reader_pages, "_probe_bytes",
                            lambda data: (probed.append(1),
                                          real_probe(data))[1])
        cancelled, asked = self._cancel_after(3)
        with pytest.raises(reader_pages.IndexCancelled):
            reader_pages.index_chapter_file(cbz, cancelled=cancelled)
        # Three members read; asked before the fourth, it stopped there.
        assert len(probed) == 3 and len(asked) == 4
        assert _reader_warnings(caplog) == []
        # Without the callback, the same call indexes every page.
        probed.clear()
        assert len(reader_pages.index_chapter_file(cbz)) == 50
        assert len(probed) == 50

    @pytest.mark.parametrize("kind", ["pdf", "folder", "epub"])
    def test_cancelled_index_stops_between_pages(self, qapp, tmp_path,
                                                 caplog, kind):
        from memanga.gui.pages import reader_pages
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
        with pytest.raises(reader_pages.IndexCancelled):
            reader_pages.index_chapter(path, kind == "folder",
                                       cancelled=cancelled)
        assert len(asked) == 3
        assert _reader_warnings(caplog) == []
        assert len(reader_pages.index_chapter(path, kind == "folder")) == 6

    def test_a_failure_after_cancelling_is_not_logged(self, qapp, tmp_path,
                                                      caplog):
        from memanga.gui.pages.reader_pages import (IndexCancelled,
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
        from memanga.gui.pages.reader_pages import (decode_page,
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

    def test_writer_archive_tiff_page_is_read_when_qt_can(
            self, qapp, tmp_path):
        from PySide6.QtGui import QImageReader
        from memanga.gui.pages.reader_pages import (decode_page,
                                                    index_chapter_file)
        if b"tiff" not in [bytes(f) for f in
                           QImageReader.supportedImageFormats()]:
            pytest.skip("this Qt build has no TIFF image reader")
        cbz = self._archive(tmp_path, [("TIFF", (25, 35), "p.jpg")])
        (page,) = index_chapter_file(cbz)
        assert page.member == "page_000.tif"
        assert (page.width, page.height) == (25, 35)
        assert not decode_page(page).isNull()

    def test_writer_archive_ppm_page_is_read_when_qt_can(
            self, qapp, tmp_path):
        """PPM passes the page check (Pillow decodes it) and is archived
        as .ppm; the reader must index and decode it like any page."""
        from PySide6.QtGui import QImageReader
        from memanga.gui.pages.reader_pages import (decode_page,
                                                    index_chapter_file)
        if b"ppm" not in [bytes(f) for f in
                          QImageReader.supportedImageFormats()]:
            pytest.skip("this Qt build has no PPM image reader")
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
        from memanga.gui.pages.reader_pages import (IMAGE_EXTENSIONS,
                                                    archive_member_extensions)
        assert {ext for ext, _ in _PAGE_SIGNATURES} <= set(IMAGE_EXTENSIONS)
        # Pillow-identified pages (.ppm, ...) are indexed in archives too.
        assert archive_page_extensions() <= archive_member_extensions()
        assert ".ppm" in archive_member_extensions()


# ── Decode / scale ───────────────────────────────────────────────────────


class TestRenderPage:
    def test_page_is_scaled_to_exactly_the_requested_size(self, qapp,
                                                          tmp_path):
        from memanga.gui.pages import reader_layout as rl
        from memanga.gui.pages.reader_pages import (index_chapter_folder,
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
        from memanga.gui.pages.reader_pages import (KIND_IMAGE, PageRef,
                                                    render_page)
        path = tmp_path / "p.png"
        path.write_bytes(_png((600, 400)))
        # Laid out as a 2:3 portrait (no usable header size).
        ref = PageRef(path, KIND_IMAGE)
        img, natural = render_page(ref, 400, 600)
        assert natural == (600, 400)
        assert (img.width(), img.height()) == (400, 266)

    def test_missing_source_decodes_null(self, qapp, tmp_path):
        from memanga.gui.pages.reader_pages import (KIND_ZIP, PageRef,
                                                    decode_page)
        ref = PageRef(tmp_path / "gone.cbz", KIND_ZIP, member="p.jpg",
                      width=10, height=10)
        assert decode_page(ref).isNull()

    # Every page is decoded whole and then smooth-scaled, so what the
    # reader shows is exactly that; a PDF's JPEG stream is read like an
    # archive page (QImageReader, which releases the interpreter lock).

    @staticmethod
    def _cbz_jpeg(tmp_path, size):
        from memanga.gui.pages.reader_pages import index_chapter_file
        cbz = tmp_path / "c.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page000.jpg", _jpg(size))
        return index_chapter_file(cbz)[0]

    @staticmethod
    def _pdf_jpeg(tmp_path, jpeg_size, declared):
        pytest.importorskip("pikepdf")
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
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
        from memanga.gui.pages import reader_pages
        calls = []
        real = reader_pages.scale_page

        def spy(img, ref, target_w, target_h, *args, **kwargs):
            calls.append(((img.width(), img.height()), (target_w, target_h)))
            return real(img, ref, target_w, target_h, *args, **kwargs)
        monkeypatch.setattr(reader_pages, "scale_page", spy)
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
        from memanga.gui.pages import reader_layout as rl
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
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
        from memanga.gui.pages.reader_pages import (index_chapter_folder,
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
        from memanga.gui.pages import reader_pages
        ref = self._pdf_jpeg(tmp_path, (1000, 1500), (1000, 1500))
        reads = []
        real = reader_pages._read_image

        def spy(device):
            img = real(device)
            reads.append((img.width(), img.height()))
            return img
        monkeypatch.setattr(reader_pages, "_read_image", spy)
        calls = self._scale_calls(monkeypatch)
        img, natural = reader_pages.render_page(ref, 400, 600)
        # One read of the JPEG as stored, at full size, then the scale.
        assert reads == [(1000, 1500)]
        assert calls == [((1000, 1500), (400, 600))]
        assert (img.width(), img.height()) == (400, 600)
        assert natural == (1000, 1500)
        reads.clear()
        img = reader_pages.decode_page(ref)
        assert reads == [(1000, 1500)]
        assert (img.width(), img.height()) == (1000, 1500)

    def test_a_pdf_image_unlike_its_declared_size_settles_at_once(
            self, qapp, tmp_path):
        # /Width and /Height say 30 x 30; the JPEG is 40 x 60. The first
        # decode reports the decoded size, the reader lays the page out
        # from it, and every later decode reports the same size: one
        # correction (_correct_page_size), never a loop.
        from memanga.gui.pages.reader_pages import render_page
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
        from memanga.gui.pages.reader_pages import (DECODE_TOO_LARGE,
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
        from memanga.gui.pages.reader_pages import (DECODE_FAILED,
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
        from memanga.gui.pages import reader_pages  # noqa: F401 (sets it)
        from memanga.image_limits import MAX_PAGE_PIXELS
        # 4 bytes per pixel, as Qt holds an RGB32/ARGB32 page.
        assert QImageReader.allocationLimit() * (1 << 20) > MAX_PAGE_PIXELS * 4

    @pytest.mark.slow
    def test_tall_strip_over_qts_default_limit_is_shown(
            self, qapp, tmp_path, declared_png):
        """1,024 x 66,000 RGB decodes to about 270 MB, over Qt's default
        256 MiB allocation limit but within the page limit."""
        from memanga.gui.pages.reader_pages import (decode_page,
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
        from memanga.gui.pages.reader_pages import (decode_page,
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
        from memanga.gui.pages.reader_pages import (decode_page,
                                                    index_chapter_folder)
        (tmp_path / "001.png").write_bytes(declared_png(2048, 65536))
        ref = index_chapter_folder(tmp_path)[0]
        assert decode_page(ref).isNull()
        assert any("megapixel limit" in m for m in _reader_warnings(caplog))

    def test_page_within_limit_decodes_as_before(self, qapp, tmp_path,
                                                 monkeypatch):
        from memanga import image_limits
        from memanga.gui.pages.reader_pages import (decode_page,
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
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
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


def _blue_square_form(pdf):
    """A 30x30 pt form XObject that paints itself blue."""
    import pikepdf
    form = pdf.make_stream(b"0 0 1 rg 0 0 30 30 re f")
    form.Type = pikepdf.Name.XObject
    form.Subtype = pikepdf.Name.Form
    form.BBox = pikepdf.Array([0, 0, 30, 30])
    return form


def _rendered(pt):
    """Pixels of *pt* points at the reader's PDF render resolution."""
    return round(pt * 150 / 72)


class TestPdfFallback:
    @pytest.fixture(autouse=True)
    def _pikepdf(self):
        pytest.importorskip("pikepdf")

    @pytest.fixture
    def pil_saves(self, monkeypatch):
        from PIL import Image
        saves = []
        real_save = Image.Image.save

        def spy(img, fp, format=None, **params):
            saves.append(format)
            return real_save(img, fp, format, **params)
        monkeypatch.setattr(Image.Image, "save", spy)
        return saves

    @staticmethod
    def _pages(pdf):
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
                                                    index_chapter_file)
        pages = index_chapter_file(pdf)
        assert pages and all(p.kind == KIND_PDF_PIKEPDF for p in pages)
        return pages

    def test_jpeg_page_loads_straight_into_qimage(
            self, qapp, tmp_path, monkeypatch, pil_saves):
        import pikepdf
        from memanga.gui.pages.reader_pages import decode_page
        jpg = _jpg((80, 120), "red")
        pdf = _image_pdf(tmp_path / "c.pdf",
                         [(jpg, "/DCTDecode", "/DeviceRGB", (80, 120))])
        ref = self._pages(pdf)[0]
        pil_saves.clear()

        def no_pillow(self):
            raise AssertionError("JPEG page went through Pillow")
        monkeypatch.setattr(pikepdf.PdfImage, "as_pil_image", no_pillow)
        img = decode_page(ref)
        assert (img.width(), img.height()) == (80, 120)
        assert pil_saves == []

    def test_jpeg_in_calibrated_colour_space_still_loads(
            self, qapp, tmp_path, pil_saves):
        # pikepdf has no Pillow mode for /CalRGB; the stream is still a
        # plain JPEG that Qt reads as stored.
        import pikepdf
        from memanga.gui.pages.reader_pages import decode_page
        cal_rgb = pikepdf.Array([pikepdf.Name.CalRGB, pikepdf.Dictionary(
            WhitePoint=pikepdf.Array([0.9505, 1.0, 1.089]))])
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", cal_rgb, (80, 120)),
        ])
        ref = self._pages(pdf)[0]
        pil_saves.clear()
        img = decode_page(ref)
        assert (img.width(), img.height()) == (80, 120)
        color = img.pixelColor(40, 60)
        assert color.red() > 200 and color.green() < 60
        assert pil_saves == []

    @pytest.mark.parametrize("colorspace, pixel, expected", [
        ("/DeviceRGB", bytes((200, 30, 60)), (200, 30, 60)),
        ("/DeviceGray", bytes((128,)), (128, 128, 128)),
    ])
    def test_flate_page_decodes_without_reencoding(
            self, qapp, tmp_path, pil_saves, colorspace, pixel, expected):
        import zlib
        from memanga.gui.pages.reader_pages import decode_page
        width, height = 40, 60
        data = zlib.compress(pixel * (width * height))
        pdf = _image_pdf(tmp_path / "c.pdf",
                         [(data, "/FlateDecode", colorspace, (width, height))])
        ref = self._pages(pdf)[0]
        assert (ref.width, ref.height) == (width, height)
        img = decode_page(ref)
        assert (img.width(), img.height()) == (width, height)
        color = img.pixelColor(width // 2, height // 2)
        assert (color.red(), color.green(), color.blue()) == expected
        assert pil_saves == []

    def test_pages_keep_their_order(self, qapp, tmp_path):
        import zlib
        from memanga.gui.pages.reader_pages import decode_page
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((30, 50)), "/DCTDecode", "/DeviceRGB", (30, 50)),
            (zlib.compress(b"\x00" * (20 * 70)), "/FlateDecode",
             "/DeviceGray", (20, 70)),
        ])
        pages = self._pages(pdf)
        assert [decode_page(p).size().toTuple() for p in pages] == \
            [(30, 50), (20, 70)]

    def test_broken_page_decodes_null_and_logs_a_warning(
            self, qapp, tmp_path, caplog):
        import logging
        from memanga.gui.pages.reader_pages import decode_page
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (b"\xff\xd8 not a jpeg", "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        ref = self._pages(pdf)[0]
        with caplog.at_level(logging.WARNING,
                             logger="memanga.gui.quick.reader.page_files"):
            assert decode_page(ref).isNull()
        warnings = [r for r in caplog.records
                    if r.name == "memanga.gui.quick.reader.page_files"
                    and r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "c.pdf" in warnings[0].getMessage()

    def test_installed_pymupdf_is_never_used(
            self, qapp, tmp_path, monkeypatch):
        # PyMuPDF is AGPL and undeclared (issue #382): having it installed
        # must not change how the reader reads a PDF.
        import sys
        import types
        from memanga.gui.pages.reader_pages import decode_page
        touched = []

        def stub(name):
            mod = types.ModuleType(name)

            def getattr_(attr):
                if attr.startswith("__"):
                    raise AttributeError(attr)
                touched.append((name, attr))
                raise AttributeError(attr)
            mod.__getattr__ = getattr_
            return mod
        for name in ("fitz", "pymupdf"):
            monkeypatch.setitem(sys.modules, name, stub(name))
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        pages = self._pages(pdf)
        assert [(p.width, p.height) for p in pages] == [(80, 120)]
        assert decode_page(pages[0]).size().toTuple() == (80, 120)
        assert touched == []

    def test_reader_pages_do_not_import_pymupdf(self):
        import subprocess
        import sys
        code = (
            "import sys, memanga.gui.pages.reader_pages; "
            "sys.exit(1 if any(m.split('.')[0] in ('fitz', 'pymupdf') "
            "for m in sys.modules) else 0)"
        )
        assert subprocess.run([sys.executable, "-c", code],
                              timeout=60).returncode == 0

    def test_own_pdf_pages_are_shown_as_stored(self, qapp, tmp_path):
        # A MeManga (img2pdf) page is exactly one image: pikepdf, native
        # size, Qt PDF not even loaded.
        import subprocess
        import sys
        import img2pdf
        pdf = tmp_path / "c.pdf"
        pdf.write_bytes(img2pdf.convert([_jpg((40, 60)), _png((30, 90))]))
        assert [(p.width, p.height) for p in self._pages(pdf)] == \
            [(40, 60), (30, 90)]
        code = (
            "import sys; from pathlib import Path; "
            "from memanga.gui.pages.reader_pages import index_chapter_file; "
            "index_chapter_file(Path(sys.argv[1])); "
            "sys.exit(1 if 'PySide6.QtPdf' in sys.modules else 0)"
        )
        assert subprocess.run([sys.executable, "-c", code, str(pdf)],
                              timeout=60).returncode == 0

    @staticmethod
    def _add_text(pdf, page):
        import pikepdf
        page.obj.Resources.Font = pikepdf.Dictionary(F1=pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
            BaseFont=pikepdf.Name.Helvetica))
        page.contents_add(pdf.make_stream(
            b"BT 0 g /F1 40 Tf 5 10 Td (HI) Tj ET"))

    @staticmethod
    def _add_vector(pdf, page):
        page.contents_add(pdf.make_stream(b"0 0 1 rg 10 10 30 30 re f"))

    @staticmethod
    def _add_link(pdf, page):
        # A link whose appearance stream paints a visible blue box.
        import pikepdf
        page.obj.Annots = pdf.make_indirect(pikepdf.Array([
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link,
                Rect=pikepdf.Array([10, 10, 40, 40]),
                Border=pikepdf.Array([0, 0, 0]),
                AP=pikepdf.Dictionary(N=_blue_square_form(pdf)))]))

    @staticmethod
    def _add_form_xobject(pdf, page):
        page.obj.Resources.XObject.Fx0 = _blue_square_form(pdf)
        page.contents_add(pdf.make_stream(b"q 1 0 0 1 10 10 cm /Fx0 Do Q"))

    @pytest.mark.parametrize("extra", [
        "_add_text", "_add_vector", "_add_link", "_add_form_xobject",
    ], ids=["text", "vector", "visible-link", "form-xobject"])
    def test_page_with_more_than_its_image_is_rendered_whole(
            self, qapp, tmp_path, extra):
        # Showing only the image would drop the rest of the page
        # (issue #382): such a page is rendered whole, at 150 dpi.
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
                                                    KIND_PDF_RENDER,
                                                    decode_page,
                                                    index_chapter_file)
        jpg = _jpg((80, 120), "red")
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (jpg, "/DCTDecode", "/DeviceRGB", (80, 120)),
            (jpg, "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        # The second page gets the extra content.
        _edit_pdf(pdf, lambda doc: getattr(self, extra)(doc, doc.pages[1]))
        pages = index_chapter_file(pdf)
        assert [(p.kind, p.page) for p in pages] == [
            (KIND_PDF_PIKEPDF, 0), (KIND_PDF_RENDER, 1)]
        size = (_rendered(80), _rendered(120))
        assert (pages[1].width, pages[1].height) == size
        img = decode_page(pages[1])
        assert img.size().toTuple() == size
        # Top of the page: the image, red.
        top = img.pixelColor(_rendered(40), _rendered(20))
        assert top.red() > 200 and top.blue() < 60
        # Bottom left: the extra content, not the image's red.
        bottom = [img.pixelColor(x, y)
                  for x in range(_rendered(10), _rendered(40))
                  for y in range(_rendered(80), _rendered(110))]
        if extra == "_add_text":
            assert any(c.red() < 100 for c in bottom)
        else:
            centre = img.pixelColor(_rendered(25), _rendered(120 - 25))
            assert centre.blue() > 200 and centre.red() < 60

    @pytest.mark.parametrize("change, size", [
        ("rotate", (120, 80)),
        ("crop", (40, 60)),
    ])
    def test_rotated_or_cropped_page_is_rendered_as_shown(
            self, qapp, tmp_path, change, size):
        import pikepdf
        from memanga.gui.pages.reader_pages import (KIND_PDF_RENDER,
                                                    decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])

        def edit(doc):
            if change == "rotate":
                doc.pages[0].obj.Rotate = 90
            else:
                doc.pages[0].obj.CropBox = pikepdf.Array([0, 0, 40, 60])
        _edit_pdf(pdf, edit)
        (ref,) = index_chapter_file(pdf)
        expected = (_rendered(size[0]), _rendered(size[1]))
        assert ref.kind == KIND_PDF_RENDER
        assert (ref.width, ref.height) == expected
        assert decode_page(ref).size().toTuple() == expected

    def test_page_without_image_is_rendered_on_white(self, qapp, tmp_path):
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
                                                    KIND_PDF_RENDER,
                                                    decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120)), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: doc.add_blank_page(page_size=(72, 144)))
        pages = index_chapter_file(pdf)
        assert [p.kind for p in pages] == [KIND_PDF_PIKEPDF, KIND_PDF_RENDER]
        img = decode_page(pages[1])
        assert img.size().toTuple() == (150, 300)
        corner = img.pixelColor(5, 5)
        assert (corner.red(), corner.green(), corner.blue(),
                corner.alpha()) == (255, 255, 255, 255)

    @staticmethod
    def _add_text_field(pdf, page, *, appearance, need_appearances=None,
                        value="HI", flags=4):
        """A text field over the image's bottom left, filled with *value*.
        With *appearance* it carries its own blue appearance stream;
        without, by default the form asks the viewer to draw the value
        (NeedAppearances)."""
        import pikepdf
        field = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget,
            FT=pikepdf.Name.Tx, T=pikepdf.String("name"),
            F=flags, DA=pikepdf.String("/Helv 30 Tf 0 g"),
            Rect=pikepdf.Array([10, 10, 40, 40]),
            P=page.obj)
        if value is not None:
            field.V = pikepdf.String(value)
        if appearance:
            field.AP = pikepdf.Dictionary(N=_blue_square_form(pdf))
        if need_appearances is None:
            need_appearances = not appearance
        field = pdf.make_indirect(field)
        page.obj.Annots = pdf.make_indirect(pikepdf.Array([field]))
        pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(
            Fields=pikepdf.Array([field]),
            NeedAppearances=need_appearances,
            DA=pikepdf.String("/Helv 30 Tf 0 g"),
            DR=pikepdf.Dictionary(Font=pikepdf.Dictionary(
                Helv=pikepdf.Dictionary(
                    Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                    BaseFont=pikepdf.Name.Helvetica)))))

    @pytest.mark.parametrize("appearance", [True, False],
                             ids=["own-appearance", "need-appearances"])
    def test_filled_form_field_is_drawn(self, qapp, tmp_path, appearance):
        # Qt PDF draws no form fields: the page's fields are burned into a
        # one-page copy in memory first (issue #382). The file is only read.
        from memanga.gui.pages.reader_pages import (KIND_PDF_FORM,
                                                    decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_text_field(
            doc, doc.pages[1], appearance=appearance))
        before = pdf.read_bytes()
        pages = index_chapter_file(pdf)
        assert pages[1].kind == KIND_PDF_FORM
        size = (_rendered(80), _rendered(120))
        assert (pages[1].width, pages[1].height) == size
        img = decode_page(pages[1])
        assert img.size().toTuple() == size
        top = img.pixelColor(_rendered(40), _rendered(20))
        assert top.red() > 200 and top.blue() < 60
        field = [img.pixelColor(x, y)
                 for x in range(_rendered(10), _rendered(40))
                 for y in range(_rendered(80), _rendered(110))]
        if appearance:
            centre = img.pixelColor(_rendered(25), _rendered(120 - 25))
            assert centre.blue() > 200 and centre.red() < 60
        else:
            # qpdf drew the value "HI" in black from the field's /DA.
            assert any(c.red() < 100 for c in field)
        assert pdf.read_bytes() == before

    def test_filled_field_without_appearance_fails_visibly(
            self, qapp, tmp_path, caplog):
        # No /AP and no NeedAppearances: nothing can draw the value, so the
        # page is a failed page, not the page without its field.
        import logging
        from memanga.gui.pages.reader_pages import (KIND_PDF_FORM,
                                                    decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120)), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_text_field(
            doc, doc.pages[0], appearance=False, need_appearances=False))
        (ref,) = index_chapter_file(pdf)
        assert ref.kind == KIND_PDF_FORM
        with caplog.at_level(logging.WARNING,
                             logger="memanga.gui.quick.reader.page_files"):
            assert decode_page(ref).isNull()
        warnings = [r.getMessage() for r in caplog.records
                    if r.name == "memanga.gui.quick.reader.page_files"
                    and r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "no appearance to draw" in warnings[0]

    @pytest.mark.parametrize("value, flags", [
        (None, 4),   # empty field: nothing to lose
        ("", 4),
        ("HI", 4 | 2),   # hidden
        ("HI", 4 | 32),  # not shown on screen (NoView)
    ], ids=["no-value", "empty-value", "hidden", "no-view"])
    def test_field_with_nothing_to_show_does_not_fail_the_page(
            self, qapp, tmp_path, value, flags):
        from memanga.gui.pages.reader_pages import (decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_text_field(
            doc, doc.pages[0], appearance=False, need_appearances=False,
            value=value, flags=flags))
        (ref,) = index_chapter_file(pdf)
        img = decode_page(ref)
        assert img.size().toTuple() == (_rendered(80), _rendered(120))
        top = img.pixelColor(_rendered(40), _rendered(20))
        assert top.red() > 200 and top.blue() < 60

    @staticmethod
    def _add_checkbox_from_parent(pdf, page, *, value, appearance):
        """A checkbox widget with no /AS whose parent field holds the
        value; with *appearance* the widget has a blue /Yes state."""
        import pikepdf
        parent = pdf.make_indirect(pikepdf.Dictionary(
            FT=pikepdf.Name.Btn, T=pikepdf.String("box"),
            V=pikepdf.Name(value)))
        widget = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, F=4,
            Parent=parent, Rect=pikepdf.Array([10, 10, 40, 40]),
            P=page.obj)
        if appearance:
            widget.AP = pikepdf.Dictionary(N=pikepdf.Dictionary(
                Yes=_blue_square_form(pdf)))
        widget = pdf.make_indirect(widget)
        parent.Kids = pikepdf.Array([widget])
        page.obj.Annots = pdf.make_indirect(pikepdf.Array([widget]))
        pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(
            Fields=pikepdf.Array([parent])))

    def test_checkbox_checked_by_parent_value_without_appearance_fails(
            self, qapp, tmp_path, caplog):
        # /V /Yes on the parent, no /AS and no /AP on the widget: the
        # checked state can't be drawn, so the page fails visibly.
        import logging
        from memanga.gui.pages.reader_pages import (KIND_PDF_FORM,
                                                    decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120)), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_checkbox_from_parent(
            doc, doc.pages[0], value="/Yes", appearance=False))
        (ref,) = index_chapter_file(pdf)
        assert ref.kind == KIND_PDF_FORM
        with caplog.at_level(logging.WARNING,
                             logger="memanga.gui.quick.reader.page_files"):
            assert decode_page(ref).isNull()
        warnings = [r.getMessage() for r in caplog.records
                    if r.name == "memanga.gui.quick.reader.page_files"
                    and r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "1 filled-in form field(s)" in warnings[0]

    def test_checkbox_checked_by_parent_value_draws_its_state(
            self, qapp, tmp_path):
        # No /AS, but the parent's /V names a state the widget can draw.
        from memanga.gui.pages.reader_pages import (decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_checkbox_from_parent(
            doc, doc.pages[0], value="/Yes", appearance=True))
        before = pdf.read_bytes()
        (ref,) = index_chapter_file(pdf)
        img = decode_page(ref)
        centre = img.pixelColor(_rendered(25), _rendered(120 - 25))
        assert centre.blue() > 200 and centre.red() < 60
        assert pdf.read_bytes() == before

    @pytest.mark.parametrize("appearance", [False, True],
                             ids=["no-appearance", "with-appearance"])
    def test_unchecked_parent_value_does_not_fail_the_page(
            self, qapp, tmp_path, appearance):
        from memanga.gui.pages.reader_pages import (decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_checkbox_from_parent(
            doc, doc.pages[0], value="/Off", appearance=appearance))
        (ref,) = index_chapter_file(pdf)
        img = decode_page(ref)
        assert img.size().toTuple() == (_rendered(80), _rendered(120))
        # Nothing drawn over the image where the box would be.
        centre = img.pixelColor(_rendered(25), _rendered(120 - 25))
        assert centre.red() > 200 and centre.blue() < 60

    @pytest.mark.parametrize("state, drawn", [
        ("/Yes", True), ("/Maybe", False),
    ], ids=["state-with-appearance", "state-without-appearance"])
    def test_checked_box_needs_an_appearance_for_its_state(
            self, qapp, tmp_path, state, drawn):
        # A checkbox's appearance is a dictionary of states; the one /AS
        # names must exist, as qpdf never generates button appearances.
        import pikepdf
        from memanga.gui.pages.reader_pages import (decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])

        def add_box(doc):
            page = doc.pages[0]
            box = doc.make_indirect(pikepdf.Dictionary(
                Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget,
                FT=pikepdf.Name.Btn, T=pikepdf.String("box"), F=4,
                V=pikepdf.Name(state), AS=pikepdf.Name(state),
                Rect=pikepdf.Array([10, 10, 40, 40]), P=page.obj,
                AP=pikepdf.Dictionary(N=pikepdf.Dictionary(
                    Yes=_blue_square_form(doc)))))
            page.obj.Annots = doc.make_indirect(pikepdf.Array([box]))
            doc.Root.AcroForm = doc.make_indirect(pikepdf.Dictionary(
                Fields=pikepdf.Array([box])))
        _edit_pdf(pdf, add_box)
        (ref,) = index_chapter_file(pdf)
        img = decode_page(ref)
        if drawn:
            centre = img.pixelColor(_rendered(25), _rendered(120 - 25))
            assert centre.blue() > 200 and centre.red() < 60
        else:
            assert img.isNull()

    def test_broken_form_page_fails_visibly(self, qapp, tmp_path,
                                            monkeypatch):
        # A form page that can't be flattened is a failed page, never the
        # page without its fields.
        from memanga.gui.pages import reader_pages
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120)), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_text_field(
            doc, doc.pages[0], appearance=True))
        (ref,) = reader_pages.index_chapter_file(pdf)

        def broken(ref):
            raise RuntimeError("flatten failed")
        monkeypatch.setattr(reader_pages, "_flattened_form_page", broken)
        assert reader_pages.decode_page(ref).isNull()

    def test_rendered_pages_decode_concurrently(self, qapp, tmp_path):
        # The reader decodes on a worker pool; Qt PDF serializes PDFium.
        from concurrent.futures import ThreadPoolExecutor
        from memanga.gui.pages.reader_pages import (KIND_PDF_RENDER,
                                                    decode_page,
                                                    index_chapter_file)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ] * 6)

        def rotate(doc):
            for page in doc.pages:
                page.obj.Rotate = 180
        _edit_pdf(pdf, rotate)
        pages = index_chapter_file(pdf)
        assert all(p.kind == KIND_PDF_RENDER for p in pages)
        with ThreadPoolExecutor(max_workers=4) as pool:
            images = list(pool.map(decode_page, pages * 3))
        assert all(img.size().toTuple() == (_rendered(80), _rendered(120))
                   for img in images)


# ── Cache ────────────────────────────────────────────────────────────────


class TestPixmapCache:
    def test_byte_budget_evicts_least_recent(self, qapp):
        from PySide6.QtGui import QPixmap
        from memanga.gui.pages.reader_pages import PixmapCache, pixmap_bytes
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
        from memanga.gui.pages.reader_pages import PixmapCache
        cache = PixmapCache(max_bytes=1)
        cache.put("a", QPixmap(10, 10))
        cache.put("b", QPixmap(10, 10))
        assert cache.keys() == ["b"]


# ── Loader thread handoff ────────────────────────────────────────────────


class TestPageLoader:
    def _ref(self, tmp_path):
        from memanga.gui.pages.reader_pages import index_chapter_folder
        (tmp_path / "p.png").write_bytes(_png((40, 60)))
        return index_chapter_folder(tmp_path)[0]

    def test_decodes_off_thread_and_delivers_on_gui_thread(
            self, qapp, qtbot, tmp_path, monkeypatch):
        from PySide6.QtCore import QObject, Qt
        from memanga.gui.pages import reader_pages
        decode_threads = []
        real_decode = reader_pages.decode_page

        def spy(ref, *args, **kwargs):
            decode_threads.append(threading.current_thread())
            return real_decode(ref, *args, **kwargs)
        monkeypatch.setattr(reader_pages, "decode_page", spy)

        class Receiver(QObject):
            """GUI-thread QObject, like the reader page."""
            def __init__(self):
                super().__init__()
                self.got = []

            def on_ready(self, *args):
                self.got.append((threading.current_thread(), args))

        loader = reader_pages.PageLoader()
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
        from memanga.gui.pages.reader_pages import PageLoader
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
        from memanga.gui.pages.reader_pages import PageLoader
        loader = PageLoader()
        loader.shutdown()
        assert loader.request(0, self._ref(tmp_path), 800, 1200) is False

    def test_wait_idle_matches_a_folder_chapter_by_its_images(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.pages import reader_pages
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
            return reader_pages.QImage()
        monkeypatch.setattr(reader_pages, "decode_page", held_decode)
        loader = reader_pages.PageLoader()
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
        from memanga.gui.pages import reader_pages
        real = reader_pages.index_chapter_file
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
        monkeypatch.setattr(reader_pages, "index_chapter_file", held)
        return (lambda name: event(gates, name),
                lambda name: event(started, name), threads)

    def test_wait_idle_also_sees_an_index_job_of_the_file(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.pages import reader_pages
        cbz = self._one_page_cbz(tmp_path / "c.cbz")
        other = tmp_path / "d.cbz"
        gate, started, _threads = self._held_index(monkeypatch)
        files = reader_pages.FilesInUse()
        loader = reader_pages.PageLoader(files=files)
        indexer = reader_pages.ChapterIndexer(files)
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
        from memanga.gui.pages import reader_pages
        read = []
        monkeypatch.setattr(reader_pages, "index_chapter",
                            lambda *args, **kwargs: read.append(args) or [])

        class HeldFiles(reader_pages.FilesInUse):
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
        indexer = reader_pages.ChapterIndexer(files)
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
        from memanga.gui.pages import reader_pages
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
        indexer = reader_pages.ChapterIndexer(reader_pages.FilesInUse())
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
        from memanga.gui.pages import reader_pages
        cbz = self._one_page_cbz(tmp_path / "c.cbz")
        gate, started, _threads = self._held_index(monkeypatch)

        class Receiver(QObject):
            def __init__(self):
                super().__init__()
                self.got = []

            def on_indexed(self, token):
                self.got.append(token)

        receiver = Receiver()
        indexer = reader_pages.ChapterIndexer(reader_pages.FilesInUse())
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


# ── Reader page window ───────────────────────────────────────────────────


@pytest.fixture
def decode_spy(monkeypatch):
    """Record which thread decodes which page."""
    from memanga.gui.pages import reader_pages
    calls = []
    real_decode = reader_pages.decode_page

    def spy(ref, *args, **kwargs):
        calls.append((ref.member, threading.current_thread()))
        return real_decode(ref, *args, **kwargs)
    monkeypatch.setattr(reader_pages, "decode_page", spy)
    return calls


class TestReaderLazyLoading:
    def test_open_decodes_only_the_window_and_never_on_main_thread(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            decode_spy):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=30)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        # Every page is known (and laid out) up front...
        assert len(reader._images) == 30
        assert len(reader._page_labels) == 30
        _settle(qtbot, reader)

        # ...but only the pages around the reading position were decoded.
        assert decode_spy, "the visible page was never decoded"
        assert all(t is not threading.main_thread() for _, t in decode_spy)
        decoded = {member for member, _ in decode_spy}
        assert len(decoded) <= _window_bound(reader) < 30
        assert "page000.jpg" in decoded
        assert "page029.jpg" not in decoded

    def test_scrolling_keeps_memory_bounded(self, app_window, qapp, qtbot,
                                            sample_manga, make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=30)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        assert 0 in reader._shown_pages

        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum() // 2)
        _settle(qtbot, reader)

        first, last, _ = reader._visible_page_range()
        assert first > 2
        assert set(range(first, last + 1)) <= reader._shown_pages
        # The first page left the window: its pixmap is released.
        assert 0 not in reader._shown_pages
        assert reader._page_slots[0].pixmap().isNull()
        assert len(reader._shown_pages) <= _window_bound(reader) + 2
        assert reader._page_cache.total_bytes <= reader.PAGE_CACHE_BYTES

    def test_cache_budget_holds_while_reading_through(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=20)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()
        reader = app_window._pages["reader"]
        reader._page_cache.max_bytes = 3 * 400 * 600 * 4
        sb = reader._scroll.verticalScrollBar()
        for step in range(1, 11):
            sb.setValue(sb.maximum() * step // 10)
            _settle(qtbot, reader)
            assert (reader._page_cache.total_bytes
                    <= reader._page_cache.max_bytes
                    or len(reader._page_cache) == 1)

    def test_single_mode_prefetches_next_pages(self, app_window, qapp,
                                               qtbot, sample_manga,
                                               make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=8)
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        cached = {key[0] for key in reader._page_cache.keys()}
        assert {0, 1, 2, 3} <= cached
        assert 7 not in cached

        # The prefetched page shows at once, without waiting for a worker.
        reader._go_to_page(1)
        assert not reader._page_labels[0].pixmap().isNull()

    def test_double_mode_prefetches_whole_spreads(self, app_window, qapp,
                                                  qtbot, sample_manga,
                                                  make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=12)
        app_window.config.set("gui.reader_view_mode", "double")
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        # Cover alone, then spreads: (0), (1, 2), (3, 4), (5, 6), ...
        # The open view and the next three views are decoded.
        cached = {key[0] for key in reader._page_cache.keys()}
        assert set(range(0, 7)) <= cached
        assert 9 not in cached
        reader._go_to_page(2)
        assert reader._current_page == 1
        assert len(reader._page_labels) == 2
        assert all(not lbl.pixmap().isNull() for lbl in reader._page_labels)

    def test_continuous_resume_decodes_restored_position(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        title = _stage_chapter(app_window, sample_manga, make_cbz, pages=20)
        app_window.app_state.set_reader_position(
            title, "1", mode="continuous", scroll_ratio=0.5)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()  # restore is deferred one event-loop turn
        qapp.processEvents()
        reader = app_window._pages["reader"]
        sb = reader._scroll.verticalScrollBar()
        assert sb.value() == pytest.approx(sb.maximum() * 0.5,
                                           abs=sb.maximum() * 0.05)
        _settle(qtbot, reader)
        first, last, _ = reader._visible_page_range()
        assert first > 2
        assert set(range(first, last + 1)) <= reader._shown_pages
        assert 0 not in reader._shown_pages
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_previous_chapter_results_are_ignored(self, app_window, qapp,
                                                  qtbot, sample_manga,
                                                  make_cbz):
        from PySide6.QtGui import QImage
        _stage_chapter(app_window, sample_manga, make_cbz, pages=4,
                       chapter="1")
        _stage_chapter(app_window, sample_manga, make_cbz, pages=4,
                       chapter="2")
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        old_token = reader._page_loader.token
        reader._go_next_chapter()
        assert reader._chapter == "2"
        _settle(qtbot, reader)

        stale = QImage(7, 7, QImage.Format.Format_RGB32)
        key = (3, *reader._page_targets[3])
        reader._page_cache.clear()
        reader._on_page_ready(old_token, *key, 7, 7, stale)
        assert key not in reader._page_cache
        assert reader._page_slots[3].pixmap().isNull() or \
            reader._page_slots[3].pixmap().width() != 7

    def test_failed_small_page_keeps_its_message_readable(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch,
            tmp_path):
        from PySide6.QtGui import QImage
        from memanga.gui.pages import reader_pages

        def tiny_cbz(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                for i in range(pages):
                    zf.writestr(f"page{i:03d}.jpg", _jpg((12, 12)))
            return out
        monkeypatch.setattr(reader_pages, "decode_page",
                            lambda ref, *args, **kwargs: QImage())
        _stage_chapter(app_window, sample_manga, tiny_cbz, pages=2)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)

        label = reader._page_slots[0]
        metrics = label.fontMetrics()
        assert "couldn't be loaded" in label.text()
        assert label.height() >= metrics.height()
        assert label.width() >= min(metrics.horizontalAdvance(label.text()),
                                    reader._page_target_w)
        # The next page moved down with it.
        assert reader._page_offsets[1] >= (reader._page_offsets[0]
                                           + label.height())

    def test_over_limit_page_says_it_is_too_large(
            self, app_window, qapp, qtbot, sample_manga, tmp_path,
            declared_png):
        """Issue #386: the reader says why the page is missing, and the
        page's declared size doesn't stretch its slot."""
        def cbz_with_bomb(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                zf.writestr("page000.jpg", _jpg((400, 600)))
                zf.writestr("page001.png", declared_png(2048, 65536))
            return out
        _stage_chapter(app_window, sample_manga, cbz_with_bomb, pages=2)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)

        assert 1 in reader._failed_pages
        label = reader._page_slots[1]
        assert label.text() == ("Page 2 is too large to show "
                                "(2048 x 65536 pixels).")
        assert label.height() <= 2 * reader._page_target_w
        assert "couldn't be loaded" not in label.text()

    def test_failed_page_shows_placeholder_and_is_not_retried(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        from PySide6.QtGui import QImage
        from memanga.gui.pages import reader_pages
        calls = []

        def broken(ref, *args, **kwargs):
            calls.append(ref.member)
            return QImage()
        monkeypatch.setattr(reader_pages, "decode_page", broken)
        _stage_chapter(app_window, sample_manga, make_cbz, pages=3)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)

        assert 0 in reader._failed_pages
        assert "couldn't be loaded" in reader._page_slots[0].text()
        before = len(calls)
        reader._update_page_window()
        _settle(qtbot, reader)
        assert len(calls) == before

    def test_leaving_the_reader_releases_pages(self, app_window, qapp,
                                               qtbot, sample_manga,
                                               make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=6)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        assert len(reader._page_cache)
        app_window.show_page("detail", manga=sample_manga)
        assert len(reader._page_cache) == 0
        assert not reader._shown_pages
        assert not reader._page_loader.has_pending()

    def test_close_stops_the_page_workers(self, app_window, qapp, tmp_path):
        from memanga.gui.pages.reader_pages import index_chapter_folder
        (tmp_path / "p.png").write_bytes(_png())
        ref = index_chapter_folder(tmp_path)[0]
        reader = app_window._pages["reader"]
        app_window.close()
        assert reader._page_loader.request(0, ref, 800, 1200) is False

    def test_zoom_resizes_continuous_pages_in_place(self, app_window, qapp,
                                                    qtbot, sample_manga,
                                                    make_cbz):
        _stage_chapter(app_window, sample_manga, make_cbz, pages=12)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        labels = list(reader._page_labels)
        old_width = labels[0].width()
        old_key = (0, *reader._page_rasters[0])
        assert old_key in reader._page_cache
        assert labels[0].pixmap().size().toTuple() == reader._page_rasters[0]

        reader._zoom_in()
        # Same widgets, new sizes: no per-page widget rebuild on zoom,
        # and the page keeps its pixels while it is enlarged.
        assert reader._page_labels == labels
        assert labels[0].width() > old_width
        assert not labels[0].pixmap().isNull()
        assert reader._image_layout.indexOf(reader._end_panel) >= 0

        qtbot.waitUntil(lambda: not reader._zoom_settle_timer.isActive(),
                        timeout=5000)
        _settle(qtbot, reader)
        new_key = (0, *reader._page_rasters[0])
        assert new_key in reader._page_cache
        assert 0 in reader._shown_pages
        # Sharp: the pixmap is the wanted raster (here the page's natural
        # size, since 110 % enlarges past it), painted at the new size.
        assert reader._page_slots[0].pixmap().size().toTuple() == \
            reader._page_rasters[0]


# ── An image PDF chapter's kept document (S-4) ───────────────────────────


class _PdfDocs:
    """Forwarding spies on pikepdf.open and Pdf.close: every document
    opened (with its thread's name) and every close, by identity. Install
    after the fixture files are written (pikepdf.new closes too)."""

    def __init__(self, monkeypatch):
        import pikepdf
        self.opened = []
        self.closed = []
        real_open = pikepdf.open
        real_close = pikepdf.Pdf.close

        def open_spy(*args, **kwargs):
            pdf = real_open(*args, **kwargs)
            self.opened.append((threading.current_thread().name, pdf))
            return pdf

        def close_spy(pdf):
            self.closed.append(pdf)
            return real_close(pdf)
        monkeypatch.setattr(pikepdf, "open", open_spy)
        monkeypatch.setattr(pikepdf.Pdf, "close", close_spy)

    def threads(self):
        return [name for name, _pdf in self.opened]

    def closes_of(self, pdf):
        return sum(1 for closed in self.closed if closed is pdf)

    def all_closed_once(self):
        return all(self.closes_of(pdf) == 1 for _name, pdf in self.opened)


def _no_job_counts(files, path, timeout=5.0) -> bool:
    """Wait until no index or decode job counts *path* in *files*. A job
    sets job.done, or emits its page, before it leaves using(), so those
    alone do not mean it is gone. A kept document is not such a count:
    this never waits for it (wait_idle would, by design)."""
    with files._idle:
        return files._idle.wait_for(lambda: path not in files._running,
                                    timeout)


def _hold_copy(monkeypatch):
    """The next page decode on a loader worker waits inside the kept
    document's lock (in _is_plain_jpeg, just before its bytes are copied)
    until the returned gate is set. Returns (entered, gate)."""
    from memanga.gui.pages import reader_pages
    real = reader_pages._is_plain_jpeg
    entered, gate = threading.Event(), threading.Event()
    lock = threading.Lock()
    armed = [True]

    def held(pdf_image):
        if threading.current_thread().name.startswith("memanga-reader"):
            with lock:
                hold, armed[0] = armed[0], False
            if hold:
                entered.set()
                gate.wait(30)
        return real(pdf_image)
    monkeypatch.setattr(reader_pages, "_is_plain_jpeg", held)
    return entered, gate


class TestPdfDocumentHold:
    """The reader's chapter index hands its open image-PDF document to the
    page loader through their shared FilesInUse; pages copy their stored
    JPEG bytes out of it, so none opens the file again, and the document
    is closed before the chapter file can be removed. Real pikepdf, real
    indexer and loader; only forwarding spies and event holds."""

    COLORS = ("red", "green", "blue", "white")

    @pytest.fixture(autouse=True)
    def _pikepdf(self):
        pytest.importorskip("pikepdf")

    @classmethod
    def _small_pdf(cls, path, colors=None):
        return _image_pdf(path, [
            (_jpg((40, 60), color), "/DCTDecode", "/DeviceRGB", (40, 60))
            for color in (colors or cls.COLORS)])

    @staticmethod
    def _expected(data, size):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        img = QImage.fromData(data)
        if (img.width(), img.height()) != tuple(size):
            img = img.scaled(size[0], size[1],
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        return img.convertToFormat(QImage.Format.Format_RGB32)

    @staticmethod
    def _same(image, expected):
        from PySide6.QtGui import QImage
        return image.convertToFormat(QImage.Format.Format_RGB32) == expected

    @staticmethod
    def _index(files, path):
        from memanga.gui.pages.reader_pages import ChapterIndexer
        indexer = ChapterIndexer(files)
        job = indexer.request(path, False)
        assert job.done.wait(10)
        return indexer, job

    @staticmethod
    def _loader(files):
        """A loader on *files* and its deliveries: index -> (token,
        image, reason, natural), received on the GUI thread."""
        from PySide6.QtCore import QObject, Qt
        from memanga.gui.pages.reader_pages import PageLoader

        class Receiver(QObject):
            def __init__(self):
                super().__init__()
                self.got = {}

            def on_ready(self, token, index, w, h, nat_w, nat_h, image,
                         reason):
                self.got[index] = (token, image, reason, (nat_w, nat_h))

        loader = PageLoader(files=files)
        receiver = Receiver()
        loader.page_ready.connect(receiver.on_ready,
                                  Qt.ConnectionType.QueuedConnection)
        loader._test_receiver = receiver  # kept alive with the loader
        return loader, receiver.got

    def test_one_open_serves_the_index_and_every_page(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # Four pages on two workers at once, at two strip widths: pixel
        # for pixel the same as a full read and a smooth scale of the
        # stored JPEG, and no page opens the file.
        from memanga.gui.pages import reader_layout as rl
        from memanga.gui.pages.reader_pages import FilesInUse
        data = _tone_and_line_jpeg()
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (data, "/DCTDecode", "/DeviceRGB", (1000, 1500))] * 4)
        docs = _PdfDocs(monkeypatch)
        files = FilesInUse()
        indexer, job = self._index(files, pdf)
        loader, got = self._loader(files)
        try:
            assert len(job.pages) == 4
            assert len(docs.opened) == 1
            assert docs.threads()[0].startswith("memanga-index")
            assert docs.closed == []
            # With no job counting the file any more, the kept document
            # alone still makes it busy (the removal backstop).
            assert _no_job_counts(files, pdf)
            assert files.wait_idle(0, pdf) is False
            sizes = [rl.strip_page_size((1000, 1500), width, 1.0)
                     for width in (828, 745, 828, 745)]
            for index, ref in enumerate(job.pages):
                assert loader.request(index, ref, *sizes[index])
            qtbot.waitUntil(lambda: len(got) == 4, timeout=20000)
            assert len(docs.opened) == 1
            for index in range(4):
                _token, image, reason, natural = got[index]
                assert reason == "ok" and natural == (1000, 1500)
                assert self._same(image, self._expected(data, sizes[index]))
            assert docs.closed == []
            assert _no_job_counts(files, pdf)
            assert files.wait_idle(0, pdf) is False  # still kept
            loader.reset()  # the reader leaves the chapter
            assert docs.all_closed_once()
            assert files.wait_idle(0, pdf) is True
        finally:
            loader.shutdown()
            indexer.shutdown()

    def test_reset_with_nothing_running_closes_it_at_once(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.pages.reader_pages import FilesInUse, PageLoader
        pdf = self._small_pdf(tmp_path / "c.pdf")
        docs = _PdfDocs(monkeypatch)
        files = FilesInUse()
        indexer, job = self._index(files, pdf)
        loader = PageLoader(files=files)
        try:
            assert len(docs.opened) == 1 and docs.closed == []
            assert _no_job_counts(files, pdf)  # the index job has left
            assert files.wait_idle(0, pdf) is False  # kept
            loader.reset()
            assert docs.all_closed_once()
            assert files.wait_idle(0, pdf) is True
            loader.reset()  # nothing left to close twice
            assert docs.all_closed_once()
        finally:
            loader.shutdown()
            indexer.shutdown()

    def test_reset_during_a_copy_closes_at_its_release(
            self, qapp, qtbot, tmp_path, monkeypatch):
        from memanga.gui.pages.reader_pages import FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        docs = _PdfDocs(monkeypatch)
        entered, gate = _hold_copy(monkeypatch)
        files = FilesInUse()
        indexer, job = self._index(files, pdf)
        loader, got = self._loader(files)
        try:
            assert loader.request(0, job.pages[0], 40, 60)
            assert entered.wait(5)
            loader.reset()  # left while the page copies from it
            assert docs.closed == []  # its lease keeps it open
            assert files.wait_idle(0, pdf) is False
        finally:
            gate.set()
        try:
            qtbot.waitUntil(lambda: files.wait_idle(0, pdf), timeout=5000)
            assert docs.all_closed_once()
            qapp.processEvents()
            assert got == {}  # the stale page is never delivered
        finally:
            loader.shutdown()
            indexer.shutdown()

    def test_the_document_may_close_while_a_page_reads_its_bytes(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # A page's lease ends once its bytes are copied: leaving the
        # chapter while the JPEG is being read closes the document at
        # once, and the read finishes on the copied bytes alone, with no
        # fallback open.
        from memanga.gui.pages import reader_pages
        from memanga.gui.pages.reader_pages import FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        docs = _PdfDocs(monkeypatch)
        real = reader_pages._read_image
        entered, gate, done = (threading.Event(), threading.Event(),
                               threading.Event())
        reads = []

        def held(device):
            if not threading.current_thread().name.startswith(
                    "memanga-reader"):
                return real(device)
            entered.set()
            gate.wait(30)
            img = real(device)
            reads.append((img.width(), img.height()))
            done.set()
            return img
        monkeypatch.setattr(reader_pages, "_read_image", held)
        files = FilesInUse()
        indexer, job = self._index(files, pdf)
        loader, got = self._loader(files)
        try:
            assert loader.request(0, job.pages[0], 40, 60)
            assert entered.wait(5)
            assert docs.closed == []
            loader.reset()
            assert docs.all_closed_once()  # closed while the read waits
            assert files.wait_idle(0, pdf) is False  # its job still counts
        finally:
            gate.set()
        try:
            assert done.wait(5)
            assert reads == [(40, 60)]
            qtbot.waitUntil(lambda: files.wait_idle(0, pdf), timeout=5000)
            assert len(docs.opened) == 1  # the copied bytes sufficed
            assert docs.all_closed_once()
            qapp.processEvents()
            assert got == {}  # left: the page is never delivered
        finally:
            loader.shutdown()
            indexer.shutdown()

    @staticmethod
    def _held_index(monkeypatch):
        """The next index job waits until the returned gate is set.
        Returns (started, gate)."""
        from memanga.gui.pages import reader_pages
        real = reader_pages.index_chapter_file
        started, gate = threading.Event(), threading.Event()

        def held(path, cancelled=None):
            started.set()
            gate.wait(10)
            return real(path, cancelled=cancelled)
        monkeypatch.setattr(reader_pages, "index_chapter_file", held)
        return started, gate

    def test_an_index_ending_after_the_chapter_was_left_keeps_nothing(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.pages.reader_pages import (ChapterIndexer,
                                                    FilesInUse, PageLoader)
        pdf = self._small_pdf(tmp_path / "c.pdf")
        docs = _PdfDocs(monkeypatch)
        started, gate = self._held_index(monkeypatch)
        files = FilesInUse()
        indexer = ChapterIndexer(files)
        loader = PageLoader(files=files)
        try:
            job = indexer.request(pdf, False)
            assert started.wait(5)
            loader.reset()  # the job itself is not cancelled here
            gate.set()
            assert job.done.wait(10)
            assert len(job.pages) == 4  # indexed, but not kept
            assert _no_job_counts(files, pdf)  # the index job has left
            assert len(docs.opened) == 1 and docs.all_closed_once()
            assert files.wait_idle(0, pdf) is True
        finally:
            gate.set()
            loader.shutdown()
            indexer.shutdown()

    def test_a_cancelled_index_job_keeps_nothing(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.pages.reader_pages import ChapterIndexer, FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        docs = _PdfDocs(monkeypatch)
        started, gate = self._held_index(monkeypatch)
        files = FilesInUse()
        indexer = ChapterIndexer(files)
        try:
            job = indexer.request(pdf, False)
            assert started.wait(5)
            indexer.cancel()  # its path is still the allowed one
            gate.set()
            assert job.done.wait(10)
            assert job.pages is None
            assert _no_job_counts(files, pdf)  # the index job has left
            assert docs.all_closed_once()
            assert files.wait_idle(0, pdf) is True
        finally:
            gate.set()
            indexer.shutdown()

    def test_a_reopen_while_an_old_lease_runs_gets_its_own_document(
            self, qapp, qtbot, tmp_path, monkeypatch):
        from memanga.gui.pages.reader_pages import FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        docs = _PdfDocs(monkeypatch)
        entered, gate = _hold_copy(monkeypatch)
        files = FilesInUse()
        indexer, job = self._index(files, pdf)
        loader, got = self._loader(files)
        try:
            assert loader.request(0, job.pages[0], 40, 60)
            assert entered.wait(5)
            loader.reset()  # left, then the same chapter opened again
            job2 = indexer.request(pdf, False)
            assert job2.done.wait(10)
            assert len(docs.opened) == 2
            first, second = docs.opened[0][1], docs.opened[1][1]
            assert docs.closed == []  # one leased, one kept
        finally:
            gate.set()
        try:
            # The old lease's end closes the old document only.
            qtbot.waitUntil(lambda: docs.closes_of(first) == 1,
                            timeout=5000)
            assert docs.closes_of(second) == 0
            assert loader.request(1, job2.pages[1], 40, 60)
            qtbot.waitUntil(lambda: 1 in got, timeout=5000)
            _token, image, reason, _natural = got[1]
            assert reason == "ok"
            assert self._same(image, self._expected(
                _jpg((40, 60), "green"), (40, 60)))
            assert len(docs.opened) == 2  # served by the new document
            assert 0 not in got  # the stale page is never delivered
            loader.reset()
            assert docs.all_closed_once()
        finally:
            loader.shutdown()
            indexer.shutdown()

    def test_a_file_rewritten_in_place_goes_to_the_per_page_path(
            self, qapp, qtbot, tmp_path, monkeypatch):
        from memanga.gui.pages.reader_pages import FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        new_bytes = self._small_pdf(
            tmp_path / "new.pdf",
            ("yellow", "black", "cyan", "magenta")).read_bytes()
        docs = _PdfDocs(monkeypatch)
        files = FilesInUse()
        indexer, job = self._index(files, pdf)
        loader, got = self._loader(files)
        try:
            kept = docs.opened[0][1]
            pdf.write_bytes(new_bytes)  # same inode, new content
            assert loader.request(0, job.pages[0], 40, 60)
            qtbot.waitUntil(lambda: 0 in got, timeout=5000)
            _token, image, reason, _natural = got[0]
            assert reason == "ok"
            # The page of the file as it is now, read by the per-page path.
            assert self._same(image, self._expected(
                _jpg((40, 60), "yellow"), (40, 60)))
            assert len(docs.opened) == 2
            assert docs.closes_of(kept) == 1  # let go, not used again
            qtbot.waitUntil(lambda: files.wait_idle(0, pdf), timeout=5000)
        finally:
            loader.shutdown()
            indexer.shutdown()

    def test_a_rewrite_after_the_copy_discards_its_bytes(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # The file changes between the byte copy and the check after it:
        # the copied bytes are not used, the page is read again from the
        # file as it is now.
        from memanga.gui.pages import reader_pages
        from memanga.gui.pages.reader_pages import FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        new_bytes = self._small_pdf(
            tmp_path / "new.pdf",
            ("yellow", "black", "cyan", "magenta")).read_bytes()
        docs = _PdfDocs(monkeypatch)
        real = reader_pages._file_signature
        checks = []

        def signature(path):
            if threading.current_thread().name.startswith("memanga-reader"):
                checks.append(path)
                if len(checks) == 2:  # after the copy, before its check
                    path.write_bytes(new_bytes)
            return real(path)
        monkeypatch.setattr(reader_pages, "_file_signature", signature)
        files = FilesInUse()
        indexer, job = self._index(files, pdf)
        loader, got = self._loader(files)
        try:
            kept = docs.opened[0][1]
            assert loader.request(0, job.pages[0], 40, 60)
            qtbot.waitUntil(lambda: 0 in got, timeout=5000)
            _token, image, reason, _natural = got[0]
            assert reason == "ok"
            assert len(checks) == 2
            assert self._same(image, self._expected(
                _jpg((40, 60), "yellow"), (40, 60)))
            assert len(docs.opened) == 2
            assert docs.closes_of(kept) == 1
        finally:
            loader.shutdown()
            indexer.shutdown()

    def test_rendered_and_non_jpeg_pages_keep_the_per_page_path(
            self, qapp, qtbot, tmp_path, monkeypatch):
        from contextlib import contextmanager
        from memanga.gui.pages.reader_pages import (KIND_PDF_PIKEPDF,
                                                    KIND_PDF_RENDER,
                                                    FilesInUse)
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((40, 60), "red"), "/DCTDecode", "/DeviceRGB", (40, 60)),
            (b"\x80" * (20 * 30 * 3), None, "/DeviceRGB", (20, 30))])
        _edit_pdf(pdf, lambda doc: doc.add_blank_page(page_size=(72, 144)))
        docs = _PdfDocs(monkeypatch)
        files = FilesInUse()
        leases = []
        real_lease = files.lease_pdf

        @contextmanager
        def lease(path):
            with real_lease(path) as record:
                leases.append(record is not None)
                yield record
        monkeypatch.setattr(files, "lease_pdf", lease)
        indexer, job = self._index(files, pdf)
        loader, got = self._loader(files)
        try:
            assert [p.kind for p in job.pages] == [
                KIND_PDF_PIKEPDF, KIND_PDF_PIKEPDF, KIND_PDF_RENDER]
            for index, ref in enumerate(job.pages):
                assert loader.request(index, ref, ref.width, ref.height)
            qtbot.waitUntil(lambda: len(got) == 3, timeout=10000)
            assert [got[i][2] for i in range(3)] == ["ok", "ok", "ok"]
            # The JPEG page and the non-JPEG image page look the kept
            # document up; the rendered page never does.
            assert leases == [True, True]
            # Only the non-JPEG page opened the file again (the Pillow
            # path, unchanged); the rendered page uses Qt PDF.
            assert len(docs.opened) == 2
            loader.reset()
            assert docs.all_closed_once()
        finally:
            loader.shutdown()
            indexer.shutdown()


# ── Render lane: whole-page PDF renders off the interpreter lock ─────────


def _vector_pdf(path, count=1, size=(80, 120)):
    """A PDF of *count* pages with drawn content and no image: every page
    is a whole-page render. A filled square (its shade changes per page)
    and a diagonal stroke, so smoothing shows in the pixels."""
    import pikepdf
    with pikepdf.new() as pdf:
        for i in range(count):
            page = pdf.add_blank_page(page_size=size)
            shade = (i % 5) / 5
            page.obj.Contents = pdf.make_stream(
                b"%.2f 0 1 rg 10 10 30 30 re f 0 0 0 RG 2 w 0 0 m %d %d l S"
                % (shade, size[0], size[1]))
        pdf.save(path)
    return path


def _form_pdf(path):
    """One image page with a filled form field (a whole-page render after
    the field is burned in)."""
    pdf = _image_pdf(path, [
        (_jpg((80, 120), "red"), "/DCTDecode", "/DeviceRGB", (80, 120))])
    _edit_pdf(pdf, lambda doc: TestPdfFallback._add_text_field(
        doc, doc.pages[0], appearance=True))
    return pdf


def _on_lane() -> bool:
    """True on a render lane's host thread (a Qt thread: its Python name
    says nothing, its Qt object name does)."""
    from PySide6.QtCore import QThread
    from memanga.gui.pages.reader_pages import LANE_THREAD_NAME
    return QThread.currentThread().objectName() == LANE_THREAD_NAME


def _open_fds(path) -> int:
    """Descriptors of this process open on *path* (Linux /proc)."""
    import os
    fd_dir = Path("/proc/self/fd")
    if not fd_dir.is_dir():
        pytest.skip("needs /proc/self/fd")
    target = str(Path(path).resolve())
    count = 0
    for entry in fd_dir.iterdir():
        try:
            if os.readlink(entry) == target:
                count += 1
        except OSError:
            pass
    return count


class _LaneOpens:
    """Forwarding spy on reader_pages._open_qt_pdf: every call as
    (on a lane thread, source), in order. With *hold*, the first call on
    a lane thread waits after the real open (its document, and the file,
    are open) until ``release`` is set."""

    def __init__(self, monkeypatch, hold=False, log=None):
        from memanga.gui.pages import reader_pages
        real = reader_pages._open_qt_pdf
        self.calls = []
        self.entered, self.release = threading.Event(), threading.Event()
        self._hold = hold
        self._log = log

        def spy(source):
            doc = real(source)
            lane = _on_lane()
            self.calls.append((lane, source))
            if self._log is not None:
                self._log.append(("lane-open" if lane else "open"))
            if lane and self._hold:
                self._hold = False
                self.entered.set()
                assert self.release.wait(30), "the held open was never released"
            return doc
        monkeypatch.setattr(reader_pages, "_open_qt_pdf", spy)

    def lane_sources(self):
        return [source for lane, source in self.calls if lane]


class _LaneLock:
    """Stands in for reader_pages._QT_PDF_LANE around the real lock;
    ``attempted`` is set when the thread named *name* tries to take it."""

    def __init__(self, inner, name):
        self._inner = inner
        self._name = name
        self.attempted = threading.Event()

    def _note(self):
        if threading.current_thread().name == self._name:
            self.attempted.set()

    def acquire(self, *args, **kwargs):
        self._note()
        return self._inner.acquire(*args, **kwargs)

    def release(self):
        return self._inner.release()

    def locked(self):
        return self._inner.locked()

    def __enter__(self):
        self._note()
        return self._inner.__enter__()

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)


def _lane_loader(files, max_workers=2):
    """A loader on *files* and its deliveries (index -> (token, image,
    reason, natural)), received on the GUI thread."""
    from PySide6.QtCore import QObject, Qt
    from memanga.gui.pages.reader_pages import PageLoader

    class Receiver(QObject):
        def __init__(self):
            super().__init__()
            self.got = {}

        def on_ready(self, token, index, w, h, nat_w, nat_h, image, reason):
            self.got[index] = (token, image, reason, (nat_w, nat_h))

    loader = PageLoader(files=files, max_workers=max_workers)
    receiver = Receiver()
    loader.page_ready.connect(receiver.on_ready,
                              Qt.ConnectionType.QueuedConnection)
    loader._test_receiver = receiver  # kept alive with the loader
    return loader, receiver.got


def _scaled_sizes(ref):
    """The natural size and two strip widths for the pixel-identity
    checks."""
    return [(ref.width, ref.height)] + [
        (width, round(width * ref.height / ref.width))
        for width in (828, 745)]


def _assert_lane_gone(lane):
    from memanga.gui.pages.reader_pages import live_lanes
    assert lane.closed
    assert lane.thread.isFinished()
    assert lane not in live_lanes()


class TestPdfRenderLane:
    """A page loader renders whole PDF pages through its render lane: Qt
    PDF's page renderer on a Qt thread that runs no Python. Real loader,
    FilesInUse, indexer and PDFs; only forwarding spies and event holds
    (at the lane's document open, after the real open)."""

    @pytest.fixture(autouse=True)
    def _pikepdf(self):
        pytest.importorskip("pikepdf")

    @pytest.fixture(autouse=True)
    def _lane_lock_free(self):
        from memanga.gui.pages import reader_pages
        assert not reader_pages._QT_PDF_LANE.locked()
        yield
        assert not reader_pages._QT_PDF_LANE.locked()

    @pytest.fixture
    def python_renders(self, monkeypatch):
        """Forwarding spy on the only place a Python thread renders a PDF
        page (the inline path): the threads that did."""
        from memanga.gui.pages import reader_pages
        real = reader_pages._render_inline
        threads = []

        def spy(ref, data):
            threads.append(threading.current_thread().name)
            return real(ref, data)
        monkeypatch.setattr(reader_pages, "_render_inline", spy)
        return threads

    def test_lane_pixels_equal_the_inline_render(self, qapp, qtbot,
                                                 tmp_path):
        # 1: the same document, size, options and white paper as the
        # inline render, at the natural size and both strip widths.
        from memanga.gui.pages import reader_pages as rp
        vector = _vector_pdf(tmp_path / "v.pdf")
        form = _form_pdf(tmp_path / "f.pdf")
        refs = [rp.index_chapter_file(vector)[0],
                rp.index_chapter_file(form)[0]]
        assert [r.kind for r in refs] == [rp.KIND_PDF_RENDER,
                                          rp.KIND_PDF_FORM]
        wanted = []
        for ref in refs:
            natural = rp._render_pdf_page(ref)  # no lane here: inline
            assert natural.size().toTuple() == (ref.width, ref.height)
            for size in _scaled_sizes(ref):
                wanted.append((ref, size,
                               rp.scale_page(natural, ref, *size)))
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        assert loader._lane is None
        try:
            for index, (ref, size, _expected) in enumerate(wanted):
                assert loader.request(index, ref, *size)
            qtbot.waitUntil(lambda: len(got) == len(wanted), timeout=20000)
            lane = loader._lane
            assert lane in rp.live_lanes()
            stats = lane.stats()
            assert stats["requested"] == stats["rendered"] == len(wanted)
            assert stats["failed"] == stats["abandoned"] == 0
            for index, (ref, size, expected) in enumerate(wanted):
                _token, image, reason, natural = got[index]
                assert reason == "ok"
                assert natural == (ref.width, ref.height)
                assert image.size().toTuple() == size
                assert image == expected
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_renders_leave_python_threads_and_arrive_without_the_gui_loop(
            self, qapp, qtbot, tmp_path, monkeypatch, python_renders):
        # 2: the render runs on the lane, never on a Python thread, and
        # its result reaches the waiting worker while the GUI thread
        # turns no event loop.
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf")
        ref = rp.index_chapter_file(pdf)[0]
        opens = _LaneOpens(monkeypatch, hold=True)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        try:
            assert loader.request(0, ref, ref.width, ref.height)
            assert opens.entered.wait(10)
            assert files.wait_idle(0, pdf) is False
            opens.release.set()
            # From the request to here no event loop has turned.
            assert files.wait_idle(10, pdf) is True
            assert got == {}
            stats = loader._lane.stats()
            assert stats["requested"] == stats["rendered"] == 1
            assert stats["finished"] == 1
            assert opens.lane_sources() == [pdf]
            qtbot.waitUntil(lambda: 0 in got, timeout=5000)
            assert got[0][2] == "ok"
            assert python_renders == []
            lane = loader._lane
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_the_file_is_closed_before_its_worker_leaves(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # 3 (N1): Qt PDF keeps the file open until the document is
        # destroyed; the lane destroys it before the worker is woken.
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf")
        ref = rp.index_chapter_file(pdf)[0]
        assert _open_fds(pdf) == 0
        opens = _LaneOpens(monkeypatch, hold=True)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        try:
            assert loader.request(0, ref, ref.width, ref.height)
            assert opens.entered.wait(10)
            # Held with its document open: the file is open and in use.
            assert _open_fds(pdf) >= 1
            assert files.wait_idle(0, pdf) is False
            opens.release.set()
            assert files.wait_idle(10, pdf) is True
            assert _open_fds(pdf) == 0
            qtbot.waitUntil(lambda: 0 in got, timeout=5000)
            assert got[0][2] == "ok"
            lane = loader._lane
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_reset_finishes_queued_jobs_without_opening_the_file(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # 4: two jobs wait behind a held one; after reset they are
        # finished as stale and never open the file.
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf", count=3)
        refs = rp.index_chapter_file(pdf)
        opens = _LaneOpens(monkeypatch, hold=True)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files, max_workers=3)
        try:
            for index, ref in enumerate(refs):
                assert loader.request(index, ref, ref.width, ref.height)
            assert opens.entered.wait(10)
            lane = loader._lane
            qtbot.waitUntil(lambda: lane.queued() == 2, timeout=10000)
            loader.reset()
            opens.release.set()
            assert _no_job_counts(files, pdf)
            qapp.processEvents()
            assert got == {}  # nothing for the old token
            assert opens.lane_sources() == [pdf]
            stats = lane.stats()
            assert stats["abandoned"] == 2
            assert stats["requested"] == stats["rendered"] == 1
            assert _open_fds(pdf) == 0
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_an_index_waits_for_a_lane_render_to_end(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # 5: no other thread enters Qt PDF while the lane renders.
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf")
        other = _vector_pdf(tmp_path / "w.pdf", size=(100, 50))
        ref = rp.index_chapter_file(pdf)[0]
        order = []
        lock = _LaneLock(rp._QT_PDF_LANE, "index")
        monkeypatch.setattr(rp, "_QT_PDF_LANE", lock)
        real_destroy = rp._destroy_qt_pdf

        def destroy(doc):
            order.append("lane-destroy" if _on_lane() else "destroy")
            return real_destroy(doc)
        monkeypatch.setattr(rp, "_destroy_qt_pdf", destroy)
        opens = _LaneOpens(monkeypatch, hold=True, log=order)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        pages, errors = [], []

        def index():
            try:
                pages.extend(rp.index_chapter_file(other))
            except BaseException as exc:  # surfaced by the test
                errors.append(exc)
        try:
            assert loader.request(0, ref, ref.width, ref.height)
            assert opens.entered.wait(10)
            indexer = threading.Thread(target=index, name="index")
            indexer.start()
            assert lock.attempted.wait(10)
            assert indexer.is_alive()
            assert order == ["lane-open"]
            opens.release.set()
            indexer.join(10)
            assert not indexer.is_alive()
            assert errors == []
            assert order == ["lane-open", "lane-destroy", "open", "destroy"]
            assert [(p.width, p.height) for p in pages] == [
                (_rendered(100), _rendered(50))]
            qtbot.waitUntil(lambda: 0 in got, timeout=5000)
            assert got[0][2] == "ok"
            lane = loader._lane
        finally:
            opens.release.set()
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_failed_pages_fail_as_inline_and_the_lane_goes_on(
            self, qapp, qtbot, tmp_path, caplog):
        # 6: a file Qt PDF can't open and a page out of range fail with
        # the inline path's reason and log line, leave no descriptor, and
        # the next page renders.
        import logging
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf")
        good = rp.index_chapter_file(pdf)[0]
        bad_file = tmp_path / "bad.pdf"
        bad_file.write_bytes(b"not a pdf at all")
        bad = rp.PageRef(bad_file, rp.KIND_PDF_RENDER, page=0,
                         width=50, height=50)
        missing = rp.PageRef(pdf, rp.KIND_PDF_RENDER, page=7,
                             width=good.width, height=good.height)

        def warnings():
            return [r.getMessage() for r in caplog.records
                    if r.name == "memanga.gui.quick.reader.page_files"
                    and r.levelno == logging.WARNING]
        caplog.set_level(logging.WARNING, logger="memanga.gui.quick.reader.page_files")
        inline = []
        for ref in (bad, missing):
            caplog.clear()
            assert rp.decode_page(ref).isNull()
            assert rp.decode_failure_reason() == rp.DECODE_FAILED
            inline.append(warnings())
        assert all(len(found) == 1 for found in inline)

        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        try:
            for index, ref in enumerate((bad, missing)):
                caplog.clear()
                assert loader.request(index, ref, ref.width, ref.height)
                qtbot.waitUntil(lambda: index in got, timeout=10000)
                _token, image, reason, natural = got[index]
                assert image.isNull()
                assert reason == rp.DECODE_FAILED
                assert natural == (0, 0)
                assert _no_job_counts(files, ref.source)
                assert warnings() == inline[index]
                assert _open_fds(ref.source) == 0
            assert loader.request(2, good, good.width, good.height)
            qtbot.waitUntil(lambda: 2 in got, timeout=10000)
            assert got[2][2] == "ok"
            lane = loader._lane
            stats = lane.stats()
            assert stats["failed"] == 1  # the load
            assert stats["requested"] == stats["rendered"] == 2
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_shutdown_ends_an_idle_lane(self, qapp, qtbot, tmp_path):
        # 7: the host thread finishes and leaves the registry.
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf")
        ref = rp.index_chapter_file(pdf)[0]
        before = set(rp.live_lanes())
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        assert loader._lane is None
        assert loader.request(0, ref, ref.width, ref.height)
        qtbot.waitUntil(lambda: 0 in got, timeout=10000)
        lane = loader._lane
        assert lane.thread.isRunning()
        assert set(rp.live_lanes()) == before | {lane}
        loader.shutdown()
        _assert_lane_gone(lane)
        assert loader._lane is None
        assert set(rp.live_lanes()) == before
        assert loader.request(1, ref, ref.width, ref.height) is False

    def test_shutdown_waits_for_a_render_in_flight(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # 8: the join waits; the held open is released only once the
        # join has begun, from inside it.
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf")
        ref = rp.index_chapter_file(pdf)[0]
        opens = _LaneOpens(monkeypatch, hold=True)
        joins = []
        real_join = rp.PdfRenderLane.join

        def join(lane, timeout):
            joins.append(timeout)
            opens.release.set()
            return real_join(lane, timeout)
        monkeypatch.setattr(rp.PdfRenderLane, "join", join)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        try:
            assert loader.request(0, ref, ref.width, ref.height)
            assert opens.entered.wait(10)
            lane = loader._lane
        finally:
            loader.shutdown()
        assert joins == [rp.LANE_JOIN_S]
        _assert_lane_gone(lane)
        assert _no_job_counts(files, pdf)
        assert _open_fds(pdf) == 0
        qapp.processEvents()
        assert got == {}  # closed: nothing delivered
        stats = lane.stats()
        assert stats["requested"] == stats["rendered"] == 1

    def test_fifty_pages_through_one_lane(self, qapp, qtbot, tmp_path):
        # 9: every job is finished exactly once; the same page and size
        # asked again is rendered again (no pending request is reused).
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf", count=5)
        refs = rp.index_chapter_file(pdf)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        sizes = {}
        try:
            for index in range(50):
                ref = refs[index % 5]
                size = ((ref.width, ref.height) if index % 2 == 0
                        else (ref.width // 2, ref.height // 2))
                sizes[index] = size
                assert loader.request(index, ref, *size)
            qtbot.waitUntil(lambda: len(got) == 50, timeout=60000)
            for index in range(50):
                _token, image, reason, _natural = got[index]
                assert reason == "ok"
                assert image.size().toTuple() == sizes[index]
            lane = loader._lane
            stats = lane.stats()
            assert stats["requested"] == stats["rendered"] == 50
            assert stats["finished"] == 50
            assert stats["failed"] == stats["abandoned"] == 0
            assert stats["rebuilt"] == 0
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_without_a_lane_pages_render_inline(
            self, qapp, qtbot, tmp_path, monkeypatch, caplog,
            python_renders):
        # 10: the lane can't start: the workers render as before, with the
        # same pixels.
        import logging
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf")
        ref = rp.index_chapter_file(pdf)[0]
        expected = rp._render_pdf_page(ref)
        python_renders.clear()

        def refuse():
            raise RuntimeError("no thread")
        monkeypatch.setattr(rp, "_new_render_lane", refuse)
        before = set(rp.live_lanes())
        caplog.set_level(logging.WARNING, logger="memanga.gui.quick.reader.page_files")
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        try:
            assert loader.request(0, ref, ref.width, ref.height)
            assert loader.request(1, ref, *_scaled_sizes(ref)[1])
            qtbot.waitUntil(lambda: len(got) == 2, timeout=10000)
            assert got[0][2] == got[1][2] == "ok"
            assert got[0][1] == expected
            assert got[1][1] == rp.scale_page(expected, ref,
                                              *_scaled_sizes(ref)[1])
            assert loader._lane is None and loader._lane_failed
            assert len(python_renders) == 2
            assert all(name.startswith("memanga-reader")
                       for name in python_renders)
            started = [r for r in caplog.records
                       if "render lane did not start" in r.getMessage()]
            assert len(started) == 1
            assert set(rp.live_lanes()) == before
        finally:
            loader.shutdown()

    def test_a_mixed_pdf_keeps_its_image_path(
            self, qapp, qtbot, tmp_path, monkeypatch, python_renders):
        # 11: the image page still comes from the kept document (no
        # pikepdf.open of its own), the drawn page from the lane.
        from memanga.gui.pages import reader_pages as rp
        jpg = _jpg((80, 120), "red")
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (jpg, "/DCTDecode", "/DeviceRGB", (80, 120)),
            (jpg, "/DCTDecode", "/DeviceRGB", (80, 120))])
        _edit_pdf(pdf, lambda doc: TestPdfFallback._add_vector(
            doc, doc.pages[1]))
        docs = _PdfDocs(monkeypatch)
        files = rp.FilesInUse()
        indexer, job = TestPdfDocumentHold._index(files, pdf)
        loader, got = _lane_loader(files)
        try:
            assert [p.kind for p in job.pages] == [rp.KIND_PDF_PIKEPDF,
                                                   rp.KIND_PDF_RENDER]
            assert len(docs.opened) == 1
            for index, ref in enumerate(job.pages):
                assert loader.request(index, ref, ref.width, ref.height)
            qtbot.waitUntil(lambda: len(got) == 2, timeout=10000)
            assert got[0][2] == got[1][2] == "ok"
            assert len(docs.opened) == 1
            assert docs.threads()[0].startswith("memanga-index")
            assert TestPdfDocumentHold._same(
                got[0][1], TestPdfDocumentHold._expected(jpg, (80, 120)))
            lane = loader._lane
            stats = lane.stats()
            assert stats["requested"] == stats["rendered"] == 1
            assert python_renders == []
            python_renders.clear()
            assert got[1][1] == rp._render_pdf_page(job.pages[1])
        finally:
            loader.shutdown()
            indexer.shutdown()
        _assert_lane_gone(lane)

    def test_every_qt_pdf_document_dies_under_the_lane_lock(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # 14 (N2): opened and destroyed in equal numbers, each destroyed
        # while _QT_PDF_LANE is held: index (sized, Qt PDF failing,
        # cancelled while sizing), inline (ok, failing) and lane (ok,
        # failing).
        from PySide6.QtPdf import QPdfDocument
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf", count=2)
        bad_file = tmp_path / "bad.pdf"
        bad_file.write_bytes(b"not a pdf at all")
        opened, destroyed = [], []
        real_open, real_destroy = rp._open_qt_pdf, rp._destroy_qt_pdf

        def open_(source):
            opened.append(source)
            return real_open(source)

        def destroy(doc):
            destroyed.append(rp._QT_PDF_LANE.locked())
            return real_destroy(doc)
        monkeypatch.setattr(rp, "_open_qt_pdf", open_)
        monkeypatch.setattr(rp, "_destroy_qt_pdf", destroy)

        refs = rp.index_chapter_file(pdf)
        assert [(r.width, r.height) for r in refs] == [
            (_rendered(80), _rendered(120))] * 2
        with monkeypatch.context() as m:
            real_load = QPdfDocument.load
            m.setattr(QPdfDocument, "load",
                      lambda doc, source: real_load(doc, str(bad_file)))
            unsized = rp.index_chapter_file(pdf)
        assert [(r.width, r.height) for r in unsized] == [(0, 0)] * 2
        calls = []

        def cancelled():
            calls.append(None)
            # Two pages read, the check before the Qt PDF part, then
            # the first page being sized.
            return len(calls) >= 4
        with pytest.raises(rp.IndexCancelled):
            rp.index_chapter_file(pdf, cancelled=cancelled)
        assert not rp._render_pdf_page(refs[0]).isNull()
        bad = rp.PageRef(bad_file, rp.KIND_PDF_RENDER, page=0,
                         width=50, height=50)
        with pytest.raises(ValueError):
            rp._render_pdf_page(bad)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        try:
            assert loader.request(0, refs[1], refs[1].width, refs[1].height)
            assert loader.request(1, bad, 50, 50)
            qtbot.waitUntil(lambda: len(got) == 2, timeout=10000)
            assert got[0][2] == "ok" and got[1][2] == rp.DECODE_FAILED
            lane = loader._lane
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)
        assert len(opened) == 7
        assert len(destroyed) == len(opened)
        assert all(destroyed)
        assert _open_fds(pdf) == 0 and _open_fds(bad_file) == 0

    def test_a_reused_request_fails_its_job_and_rebuilds_the_renderer(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # 15 (N3): a renderer that answers with the id of a request still
        # pending (Qt does so for one that was never rendered) would leave
        # the job unanswered forever: it fails at once, and the next job
        # renders on a new renderer.
        from PySide6.QtPdf import QPdfPageRenderer
        from memanga.gui.pages import reader_pages as rp
        pdf = _vector_pdf(tmp_path / "v.pdf", count=3)
        refs = rp.index_chapter_file(pdf)
        made = []

        class Reusing(QPdfPageRenderer):
            def __init__(self):
                super().__init__()
                self.asked = 0

            def requestPage(self, page, size, options):
                self.asked += 1
                if self.asked == 1:
                    return super().requestPage(page, size, options)
                return 1  # the first request's id, as if still pending

        def factory():
            renderer = Reusing() if not made else QPdfPageRenderer()
            made.append(type(renderer).__name__)
            return renderer
        monkeypatch.setattr(rp, "_new_pdf_renderer", factory)
        files = rp.FilesInUse()
        loader, got = _lane_loader(files)
        try:
            for index, ref in enumerate(refs):
                assert loader.request(index, ref, ref.width, ref.height)
                qtbot.waitUntil(lambda: index in got, timeout=10000)
                assert _no_job_counts(files, pdf)
            assert [got[i][2] for i in range(3)] == [
                "ok", rp.DECODE_FAILED, "ok"]
            assert made == ["Reusing", "QPdfPageRenderer"]
            lane = loader._lane
            assert lane.thread.isRunning()
            stats = lane.stats()
            assert stats["rebuilt"] == 1
            assert stats["failed"] == 1
            assert stats["requested"] == stats["rendered"] == 2
            assert _open_fds(pdf) == 0
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_a_failing_detach_still_destroys_then_drops_before_waking(
            self, qapp, qtbot, tmp_path, monkeypatch):
        # A renderer whose setDocument(None) raises an unexpected error:
        # the document is still destroyed, then the form buffer dropped,
        # both under the lane lock and while the worker still counts the
        # file; the job fails, the lock is free, the next job renders.
        # The renderer runs in Qt PDF's MultiThreaded mode.
        from PySide6.QtPdf import QPdfPageRenderer
        from memanga.gui.pages import reader_pages as rp
        form = _form_pdf(tmp_path / "f.pdf")
        ref = rp.index_chapter_file(form)[0]
        assert ref.kind == rp.KIND_PDF_FORM
        files = rp.FilesInUse()
        events = []
        raised = []

        class Detaching(QPdfPageRenderer):
            def setDocument(self, document):
                if document is None:
                    events.append(("detach", self.renderMode()))
                    if not raised:
                        raised.append(True)
                        raise RuntimeError("detach failed")
                return super().setDocument(document)

        def state():
            return (rp._QT_PDF_LANE.locked(),
                    files.wait_idle(0, form) is False)
        real_destroy, real_drop = rp._destroy_qt_pdf, rp._drop_buffer

        def destroy(doc):
            if _on_lane():
                events.append(("destroy",) + state())
            return real_destroy(doc)

        def drop(buf):
            if _on_lane():
                events.append(("drop",) + state())
            return real_drop(buf)
        monkeypatch.setattr(rp, "_new_pdf_renderer", Detaching)
        monkeypatch.setattr(rp, "_destroy_qt_pdf", destroy)
        monkeypatch.setattr(rp, "_drop_buffer", drop)
        loader, got = _lane_loader(files)
        try:
            assert loader.request(0, ref, ref.width, ref.height)
            qtbot.waitUntil(lambda: 0 in got, timeout=10000)
            assert _no_job_counts(files, form)
            multi = QPdfPageRenderer.RenderMode.MultiThreaded
            assert events == [("detach", multi),
                              ("destroy", True, True),
                              ("drop", True, True)]
            _token, image, reason, _natural = got[0]
            assert image.isNull() and reason == rp.DECODE_FAILED
            assert files.wait_idle(0, form) is True
            assert not rp._QT_PDF_LANE.locked()
            lane = loader._lane
            assert lane.stats()["failed"] == 1

            events.clear()
            assert loader.request(1, ref, ref.width, ref.height)
            qtbot.waitUntil(lambda: 1 in got, timeout=10000)
            assert got[1][2] == "ok"
            assert events == [("detach", multi),
                              ("destroy", True, True),
                              ("drop", True, True)]
            assert _no_job_counts(files, form)
            stats = lane.stats()
            assert stats["requested"] == stats["rendered"] == 2
            assert stats["finished"] == 1 and stats["failed"] == 1
            assert _open_fds(form) == 0
        finally:
            loader.shutdown()
        _assert_lane_gone(lane)

    def test_the_exit_backstop_stops_every_lane(self, qapp, monkeypatch):
        # The interpreter's thread shutdown runs the hook before its
        # thread joins: every lane still running is closed and waited
        # for, so no running Qt thread is destroyed.
        from memanga.gui.pages import reader_pages as rp
        registered = []
        monkeypatch.setattr(rp, "_lanes_exit_hook", False)
        monkeypatch.setattr(threading, "_register_atexit",
                            registered.append, raising=False)
        lane = rp.PdfRenderLane()
        try:
            assert registered == [rp._stop_lanes_at_exit]
            assert lane in rp.live_lanes()
            assert lane.thread.isRunning()
            rp._stop_lanes_at_exit()
            _assert_lane_gone(lane)
        finally:
            lane.close()
            lane.join(5)


class TestRemoveAfterReadWithLazyPages:
    """Pages are decoded from the chapter file on demand, so
    remove-after-read (#104) deletes it only once the reader leaves the
    chapter, after its page jobs are cancelled — exactly once."""

    def _finish_chapter(self, app_window, qapp, qtbot, sample_manga,
                        make_cbz, chapters=("1",)):
        app_window.config.set("reader.remove_after_read", True)
        for chapter in chapters:
            title = _stage_chapter(app_window, sample_manga, make_cbz,
                                   pages=20, chapter=chapter)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga,
                             chapter=chapters[0])
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum())
        qapp.processEvents()
        _settle(qtbot, reader)
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter {chapters[0]}.cbz")
        return reader, title, artifact

    def _finish_pdf_chapter(self, app_window, qapp, qtbot, sample_manga,
                            chapters=("1",)):
        """As _finish_chapter, for image-PDF chapters as MeManga writes
        them (img2pdf): 20 JPEG pages of 400 x 600."""
        pytest.importorskip("pikepdf")
        import img2pdf
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("manga", [sample_manga])
        title = sample_manga["title"]
        dl = Path(app_window.config.download_dir) / title
        dl.mkdir(parents=True, exist_ok=True)
        pages = [_jpg((400, 600), color) for color in ("white", "gray") * 10]
        for chapter in chapters:
            (dl / f"{title} - Chapter {chapter}.pdf").write_bytes(
                img2pdf.convert(pages))
            app_window.app_state.add_downloaded_chapter(title, chapter)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga,
                             chapter=chapters[0])
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum())
        qapp.processEvents()
        _settle(qtbot, reader)
        return reader, title, dl / f"{title} - Chapter {chapters[0]}.pdf"

    def _finish_vector_chapter(self, app_window, qapp, qtbot, sample_manga,
                               chapters=("1",)):
        """As _finish_pdf_chapter, for chapters of drawn pages only: every
        page renders through the reader's render lane."""
        pytest.importorskip("pikepdf")
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("manga", [sample_manga])
        title = sample_manga["title"]
        dl = Path(app_window.config.download_dir) / title
        dl.mkdir(parents=True, exist_ok=True)
        for chapter in chapters:
            _vector_pdf(dl / f"{title} - Chapter {chapter}.pdf", count=10,
                        size=(200, 300))
            app_window.app_state.add_downloaded_chapter(title, chapter)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga,
                             chapter=chapters[0])
        qapp.processEvents()
        reader = app_window._pages["reader"]
        _settle(qtbot, reader)
        sb = reader._scroll.verticalScrollBar()
        assert sb.maximum() > 0
        sb.setValue(sb.maximum())
        qapp.processEvents()
        _settle(qtbot, reader)
        return reader, title, dl / f"{title} - Chapter {chapters[0]}.pdf"

    def _hold_a_lane_render(self, reader, monkeypatch, qtbot):
        """Hold the next lane render with its document open, and start it
        (smaller rasters than any rendered so far, as _hold_decodes)."""
        lane = reader._page_loader._lane
        assert lane is not None and lane.thread.isRunning()
        opens = _LaneOpens(monkeypatch, hold=True)
        reader._zoom_out()
        qtbot.waitUntil(opens.entered.is_set, timeout=5000)
        return lane, opens

    def _record_removals(self, reader, monkeypatch, artifact):
        """_remove_after_read forwarded, with the descriptors open on
        *artifact* at each call."""
        seen = []
        real_remove = reader._remove_after_read

        def remove(*args):
            seen.append((args, _open_fds(artifact)))
            return real_remove(*args)
        monkeypatch.setattr(reader, "_remove_after_read", remove)
        return seen

    def test_next_waits_for_a_lane_render_then_removes_once(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        # 12: the removal's bounded wait covers a render on the lane; it
        # runs once, with the file closed.
        reader, title, artifact = self._finish_vector_chapter(
            app_window, qapp, qtbot, sample_manga, chapters=("1", "2"))
        assert app_window.app_state.is_chapter_read(title, "1")
        assert reader._page_loader._lane.stats()["rendered"] >= 1
        lane, opens = self._hold_a_lane_render(reader, monkeypatch, qtbot)
        assert _open_fds(artifact) >= 1
        files = reader._files_in_use
        busy_at_wait = []
        real_wait = files.wait_idle

        def wait_idle(timeout, path=None):
            if path == artifact and not busy_at_wait:
                busy_at_wait.append(real_wait(0, path) is False)
                opens.release.set()  # the render ends inside the wait
            return real_wait(timeout, path)
        monkeypatch.setattr(files, "wait_idle", wait_idle)
        seen = self._record_removals(reader, monkeypatch, artifact)
        try:
            reader._go_next_chapter()
        finally:
            opens.release.set()
        assert reader._chapter == "2"
        assert busy_at_wait == [True]
        assert seen == [((title, "1", artifact), 0)]
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert lane.thread.isRunning()  # the reader goes on with it

    def test_close_waits_for_a_lane_render_then_removes(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        # 13: the loader's shutdown joins the lane before the removal
        # wait; the render ends inside the join and the file is removed.
        from memanga.gui.pages import reader_pages as rp
        reader, title, artifact = self._finish_vector_chapter(
            app_window, qapp, qtbot, sample_manga)
        lane, opens = self._hold_a_lane_render(reader, monkeypatch, qtbot)
        joins = []
        real_join = rp.PdfRenderLane.join

        def join(self_, timeout):
            joins.append(timeout)
            opens.release.set()  # the render ends inside the join
            return real_join(self_, timeout)
        monkeypatch.setattr(rp.PdfRenderLane, "join", join)
        seen = self._record_removals(reader, monkeypatch, artifact)
        try:
            assert app_window.close() is True
        finally:
            opens.release.set()
        assert joins == [rp.LANE_JOIN_S]
        _assert_lane_gone(lane)
        assert seen == [((title, "1", artifact), 0)]
        assert not artifact.exists()
        from memanga.state import State
        saved = State(app_window.config.config_dir)
        assert not saved.is_chapter_downloaded(title, "1")
        assert saved.is_chapter_read(title, "1")

    @pytest.mark.slow
    def test_close_with_a_lane_render_past_the_bounds_keeps_the_chapter(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        # 13, second half: the render outlasts the join and the removal
        # wait: the file is kept, the user is told, and the lane is left
        # to the exit backstop until its render ends.
        from memanga.gui.pages import reader_pages as rp
        reader, title, artifact = self._finish_vector_chapter(
            app_window, qapp, qtbot, sample_manga)
        lane, opens = self._hold_a_lane_render(reader, monkeypatch, qtbot)
        seen = self._record_removals(reader, monkeypatch, artifact)
        try:
            began = time.monotonic()
            assert app_window.close() is True
            # The join and the removal wait, each bounded.
            assert (time.monotonic() - began
                    < rp.LANE_JOIN_S + reader.REMOVAL_WAIT_S + 1.5)
            assert seen == []
            assert artifact.exists()
            assert app_window.app_state.is_chapter_downloaded(title, "1")
            assert any("still in use" in n["message"] for n in
                       app_window.app_state.get_notifications())
            assert lane in rp.live_lanes()
            assert not lane.thread.isFinished()
        finally:
            opens.release.set()
        assert lane.join(10)
        _assert_lane_gone(lane)
        assert _open_fds(artifact) == 0

    @pytest.mark.parametrize("how", ["next", "back", "close"])
    def test_a_finished_pdf_is_removed_after_its_document_closes(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch, how):
        docs = _PdfDocs(monkeypatch)
        reader, title, artifact = self._finish_pdf_chapter(
            app_window, qapp, qtbot, sample_manga,
            chapters=("1", "2") if how == "next" else ("1",))
        assert app_window.app_state.is_chapter_read(title, "1")
        # Only the chapter's index opened it; every page came from the
        # document it handed over.
        assert len(docs.opened) == 1
        assert docs.threads()[0].startswith("memanga-index")
        kept = docs.opened[0][1]
        files = reader._files_in_use
        seen = []
        real_remove = reader._remove_after_read

        def remove(*args):
            seen.append((args, docs.closes_of(kept), files._held))
            return real_remove(*args)
        monkeypatch.setattr(reader, "_remove_after_read", remove)
        if how == "next":
            reader._go_next_chapter()
            assert reader._chapter == "2"
        elif how == "back":
            app_window.show_page("detail", manga=sample_manga)
        else:
            app_window.close()
        assert len(seen) == 1
        args, closes_at_removal, held_at_removal = seen[0]
        assert args == (title, "1", artifact)
        # Closed (once) before the file was moved, and no longer kept.
        assert closes_at_removal == 1
        assert held_at_removal is None or held_at_removal.pdf is not kept
        assert not artifact.exists()
        assert app_window.app_state.is_chapter_read(title, "1")
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        if how == "close":
            from memanga.state import State
            saved = State(app_window.config.config_dir)
            assert not saved.is_chapter_downloaded(title, "1")
            assert saved.is_chapter_read(title, "1")

    @pytest.mark.slow
    def test_close_while_a_pdf_page_copies_keeps_the_chapter(
            self, app_window, qapp, qtbot, sample_manga, monkeypatch):
        reader, title, artifact = self._finish_pdf_chapter(
            app_window, qapp, qtbot, sample_manga)
        files = reader._files_in_use
        entered, gate = _hold_copy(monkeypatch)
        # Smaller rasters than any decoded so far: once the zoom settles,
        # a worker copies a page out of the kept document again.
        reader._zoom_out()
        qtbot.waitUntil(entered.is_set, timeout=5000)
        try:
            began = time.monotonic()
            app_window.close()
            # The close waited out the deadline, but no longer.
            assert time.monotonic() - began < reader.REMOVAL_WAIT_S + 1.5
            # The document is still leased: nothing deleted, nothing lost,
            # and the user is told.
            assert artifact.exists()
            assert app_window.app_state.is_chapter_downloaded(title, "1")
            assert any("Couldn't move" in note["message"] for note in
                       app_window.app_state.get_notifications())
        finally:
            gate.set()
        # The lease ends: the document closes and the file is free.
        qtbot.waitUntil(lambda: files.wait_idle(0, artifact), timeout=5000)
        assert files._held is None

    def test_revisit_after_zoom_renders_until_the_chapter_is_left(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            decode_spy):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        # Marked read at once; the file stays while the chapter is open.
        assert app_window.app_state.is_chapter_read(title, "1")
        assert artifact.exists()
        assert app_window.app_state.is_chapter_downloaded(title, "1")
        assert 0 not in reader._shown_pages  # first page was released

        # Zooming out asks for smaller rasters than any decoded so far
        # (400x600 pages are already at their natural size, so zooming in
        # would need no decode at all).
        reader._zoom_out()
        reader._scroll.verticalScrollBar().setValue(0)
        decode_spy.clear()
        _settled_zoom(qtbot, reader)
        assert reader._page_rasters[0] != (400, 600)
        # Page 0 was decoded again, from the kept chapter file.
        assert "page000.jpg" in [member for member, _t in decode_spy]
        assert 0 in reader._shown_pages
        assert reader._page_slots[0].pixmap().size().toTuple() == \
            reader._page_rasters[0]
        assert not reader._failed_pages

        app_window.show_page("detail", manga=sample_manga)
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")

    def test_removal_runs_exactly_once(self, app_window, qapp, qtbot,
                                       sample_manga, make_cbz, monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        calls = []
        real_remove = reader._remove_after_read
        monkeypatch.setattr(reader, "_remove_after_read",
                            lambda *args: (calls.append(args),
                                           real_remove(*args)))
        app_window.show_page("detail", manga=sample_manga)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        app_window.show_page("detail", manga=sample_manga)
        app_window.close()
        assert calls == [(title, "1", artifact)]
        assert not artifact.exists()

    def test_next_chapter_removes_the_finished_one(self, app_window, qapp,
                                                   qtbot, sample_manga,
                                                   make_cbz):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz,
            chapters=("1", "2"))
        assert artifact.exists()
        reader._go_next_chapter()
        assert reader._chapter == "2"
        assert reader._images
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_downloaded(title, "2")

    def test_close_removes_before_the_final_state_flush(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        from memanga.state import State
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        app_window.close()
        assert not artifact.exists()
        saved = State(app_window.config.config_dir)
        assert not saved.is_chapter_downloaded(title, "1")
        assert saved.is_chapter_read(title, "1")

    def test_removal_waits_for_a_running_decode(self, app_window, qapp,
                                                qtbot, sample_manga,
                                                make_cbz, monkeypatch):
        from memanga.gui.pages import reader_pages
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        events = []
        sources = []
        gate = threading.Event()
        real_decode = reader_pages.decode_page

        def slow_decode(ref, *args, **kwargs):
            sources.append(ref.source)
            events.append("decode-start")
            gate.wait(5)
            image = real_decode(ref, *args, **kwargs)
            events.append("decode-end")  # the file read has finished
            return image
        monkeypatch.setattr(reader_pages, "decode_page", slow_decode)
        real_remove = reader._remove_after_read
        monkeypatch.setattr(reader, "_remove_after_read",
                            lambda *args: (events.append("remove"),
                                           real_remove(*args)))

        # Smaller rasters than any decoded so far: once the zoom settles,
        # the workers read the chapter file again.
        reader._zoom_out()
        qtbot.waitUntil(lambda: "decode-start" in events, timeout=5000)
        assert sources[0] == artifact  # a decode is reading this file
        release = threading.Timer(0.3, gate.set)
        release.start()
        try:
            app_window.show_page("detail", manga=sample_manga)
        finally:
            gate.set()
            release.cancel()

        removed_at = events.index("remove")
        before = events[:removed_at]
        assert before.count("decode-start") == before.count("decode-end")
        assert "decode-start" not in events[removed_at:]
        assert not artifact.exists()

    def _hold_decodes(self, reader, monkeypatch, qtbot, artifact):
        """Make the next page decodes block until the returned gate is
        set, and start them: a decode of *artifact* is then running."""
        from memanga.gui.pages import reader_pages
        gate = threading.Event()
        started = threading.Event()
        sources = []
        real_decode = reader_pages.decode_page

        def stuck_decode(ref, *args, **kwargs):
            sources.append(ref.source)
            started.set()
            gate.wait(30)
            return real_decode(ref, *args, **kwargs)
        monkeypatch.setattr(reader_pages, "decode_page", stuck_decode)
        # Smaller rasters than any decoded so far (the 400x600 pages are
        # at their natural size already, so zooming in decodes nothing):
        # once the zoom settles, the workers read the chapter file again.
        reader._zoom_out()
        qtbot.waitUntil(started.is_set, timeout=5000)
        assert sources and sources[0] == artifact
        return gate

    @pytest.mark.slow
    def test_removal_past_the_deadline_is_kept_and_retried(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        # Pages left showing the chapter must refresh once it is removed.
        refreshed = []
        detail = app_window._pages["detail"]
        library = app_window._pages["library"]
        monkeypatch.setattr(
            detail, "_refresh_chapter_list",
            lambda: refreshed.append(("detail", app_window.app_state
                                      .is_chapter_downloaded(title, "1"))))
        monkeypatch.setattr(
            library, "_on_check_done",
            lambda: refreshed.append(("library", app_window.app_state
                                      .is_chapter_downloaded(title, "1"))))
        gate = self._hold_decodes(reader, monkeypatch, qtbot, artifact)
        try:
            began = time.monotonic()
            app_window.show_page("detail", manga=sample_manga)
            # The UI waited out the deadline, but no longer.
            assert time.monotonic() - began < reader.REMOVAL_WAIT_S + 1.5
            # A decode still reads the file: nothing deleted, nothing lost.
            assert artifact.exists()
            assert app_window.app_state.is_chapter_downloaded(title, "1")
            assert reader._removal_queue == [(title, "1", artifact)]
            assert reader._removal_timer.isActive()
        finally:
            gate.set()

        qtbot.waitUntil(lambda: not artifact.exists(), timeout=10000)
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert reader._removal_queue == []
        assert not reader._removal_timer.isActive()
        # Still on Detail, no navigation: both pages heard of the removal
        # and saw the chapter as no longer downloaded.
        qtbot.waitUntil(lambda: ("detail", False) in refreshed
                        and ("library", False) in refreshed, timeout=5000)
        assert detail._stats_label.text().startswith("Downloaded: 0 chapters")

    @pytest.mark.slow
    def test_reopening_a_queued_chapter_keeps_it_until_left_again(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        gate = self._hold_decodes(reader, monkeypatch, qtbot, artifact)
        try:
            app_window.show_page("detail", manga=sample_manga)
            assert reader._removal_queue == [(title, "1", artifact)]
            # The held decode ends just before the reopen, so the loader
            # is idle during the reopen's bounded wait: the exact window
            # in which the queued removal used to delete the file.
            gate.set()
            app_window.show_page("reader", manga=sample_manga, chapter="1")
        finally:
            gate.set()

        assert artifact.exists()
        assert reader._removal_queue == []
        assert reader._pending_removal == (title, "1", artifact)
        assert len(reader._images) == 20
        _settle(qtbot, reader)
        # The chapter was read, so Back saved no resume position and the
        # reopen starts at the top. The pages on screen come from the
        # kept file.
        first, last, _ = reader._visible_page_range()
        assert set(range(first, last + 1)) <= reader._shown_pages
        assert not reader._page_slots[first].pixmap().isNull()
        assert not reader._failed_pages
        assert app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        # The retry timer leaves the open chapter alone.
        qtbot.wait(3 * reader.REMOVAL_RETRY_MS)
        assert artifact.exists()

        app_window.show_page("detail", manga=sample_manga)
        assert not artifact.exists()
        assert not app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")

    @pytest.mark.slow
    def test_close_with_a_stuck_decode_keeps_the_chapter(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, title, artifact = self._finish_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        gate = self._hold_decodes(reader, monkeypatch, qtbot, artifact)
        try:
            app_window.close()
        finally:
            gate.set()
        # No retry is possible after close: file and state stay in step,
        # and the user is told why.
        assert artifact.exists()
        assert app_window.app_state.is_chapter_downloaded(title, "1")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert any("still in use" in n["message"]
                   for n in app_window.app_state.get_notifications())
        assert reader._removal_queue == []


class TestChapterRemovedRefresh:
    """chapter_removed, published after a deferred remove-after-read,
    refreshes pages already showing the manga without navigation."""

    def test_visible_detail_refreshes_hero_and_list(self, app_window, qapp,
                                                    sample_manga,
                                                    monkeypatch):
        title = sample_manga["title"]
        app_window.config.set("manga", [sample_manga])
        for chapter in ("1", "2"):
            app_window.app_state.add_downloaded_chapter(title, chapter)
        app_window.show()
        app_window.show_page("detail", manga=sample_manga)
        detail = app_window._pages["detail"]
        assert detail._stats_label.text().startswith("Downloaded: 2 chapters")
        lists = []
        real_refresh = detail._refresh_chapter_list
        monkeypatch.setattr(detail, "_refresh_chapter_list",
                            lambda: (lists.append(True), real_refresh()))

        app_window.app_state.remove_downloaded_chapter(title, "1")
        app_window.events.publish("chapter_removed",
                                  {"title": "Other Manga", "chapter": "1"})
        app_window.events.poll()
        assert lists == []  # another manga: untouched

        app_window.events.publish("chapter_removed",
                                  {"title": title, "chapter": "1"})
        app_window.events.poll()
        assert lists == [True]
        assert detail._stats_label.text().startswith("Downloaded: 1 chapters")

    def test_library_schedules_its_refresh(self, app_window, qapp,
                                           sample_manga, monkeypatch):
        library = app_window._pages["library"]
        calls = []
        monkeypatch.setattr(library, "_on_check_done",
                            lambda: calls.append(True))
        app_window.events.publish("chapter_removed",
                                  {"title": sample_manga["title"],
                                   "chapter": "1"})
        app_window.events.poll()
        assert calls == [True]


# ── Layout model in the reader: fit, spreads, anchored position ──────────

# Page sizes of a mixed chapter: narrow pages (under the strip column) of
# very different heights, as in a webtoon.
STRIP_SIZES = [(400, 600), (400, 2400), (400, 1200), (400, 3000),
               (400, 900), (400, 1800), (400, 600), (400, 2000)]


@pytest.fixture
def sized_cbz(tmp_path):
    """Factory: a CBZ maker for _stage_chapter with the given page sizes."""
    def factory(sizes):
        def make(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                for i, size in enumerate(sizes):
                    zf.writestr(f"page{i:03d}.jpg", _jpg(size))
            return out
        return make
    return factory


def _laid_out(qtbot, reader):
    """Let the window settle and the resize debounce re-fit the pages."""
    qtbot.wait(reader.RESIZE_DEBOUNCE_MS + 80)
    qtbot.waitUntil(
        lambda: (not reader._relayout_timer.isActive()
                 and reader._layout_viewport
                 == reader._layout_viewport_size()),
        timeout=5000)


def _open_shown(app_window, qapp, qtbot, manga, make, *, mode, pages=8):
    app_window.config.set("gui.reader_view_mode", mode)
    title = _stage_chapter(app_window, manga, make, pages=pages)
    app_window.show()
    app_window.show_page("reader", manga=manga, chapter="1")
    qapp.processEvents()
    reader = app_window._pages["reader"]
    _laid_out(qtbot, reader)
    return reader, title


def _top_anchor(reader):
    """The page and offset actually at the top of the viewport."""
    from memanga.gui.pages import reader_layout as rl
    y = reader._scroll.verticalScrollBar().value()
    return rl.capture_anchor(reader._page_offsets, reader._page_heights, y)


def _same_place(reader, before, after):
    assert after.page == before.page
    height = reader._page_heights[after.page]
    assert abs(after.offset - before.offset) * height <= 1


def _padded_viewport(reader):
    from memanga.gui.pages import reader_layout as rl
    inner, _pad = rl.paged_viewport(reader._layout_viewport_size())
    return inner


class TestPagedFit:
    def test_single_page_fits_the_window_without_scrolling(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="single", pages=3)
        assert reader._fit == "page"
        label = reader._page_labels[0]
        width, height = _padded_viewport(reader)
        assert label.width() <= width and label.height() <= height
        # Fitted, not just small: one axis fills the padded viewport.
        assert width - label.width() <= 1 or height - label.height() <= 1
        assert reader._scroll.verticalScrollBar().maximum() == 0
        assert reader._scroll.horizontalScrollBar().maximum() == 0

    def test_resize_refits_once_after_the_debounce(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="single", pages=3)
        assert reader._relayout_timer.isSingleShot()
        assert reader._relayout_timer.interval() == 120
        calls = []
        real = reader._rebuild_images
        monkeypatch.setattr(reader, "_rebuild_images",
                            lambda: (calls.append(True), real()))
        before = reader._page_labels[0].size()

        app_window.resize(app_window.width() + 200,
                          app_window.height() + 120)
        qtbot.waitUntil(lambda: len(calls) == 1, timeout=5000)
        qtbot.wait(reader.RESIZE_DEBOUNCE_MS * 3)
        assert len(calls) == 1  # no feedback loop (scroll bars, ...)
        assert reader._page_labels[0].size() != before
        assert reader._scroll.verticalScrollBar().maximum() == 0

        # The same size again: nothing to lay out.
        reader._schedule_relayout()
        qtbot.wait(reader.RESIZE_DEBOUNCE_MS * 3)
        assert len(calls) == 1

    def test_fit_keys_change_and_remember_the_fit(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        # Pages larger than the window, so no fit hits the 2x cap.
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(1000, 1500)] * 3),
                                    mode="single", pages=3)

        def press(key):
            reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key,
                                           Qt.KeyboardModifier.NoModifier))

        width, _height = _padded_viewport(reader)
        press(Qt.Key.Key_W)
        assert reader._fit == "width"
        label = reader._page_labels[0]
        # Fit width: the page (taller than the window now) fills the
        # width left beside the vertical scroll bar.
        bar = reader._scroll.verticalScrollBar().sizeHint().width()
        assert abs(label.width() - (width - bar)) <= 1
        # ...and it opens at the top of the page, not in its middle.
        vbar = reader._scroll.verticalScrollBar()
        assert vbar.maximum() > 0 and vbar.value() == 0

        # Zoom keeps the point at the centre of the window.
        vbar.setValue(vbar.maximum() // 2)
        span = vbar.maximum() + vbar.pageStep()
        centre = (vbar.value() + vbar.pageStep() / 2) / span
        reader._zoom_in()
        span = vbar.maximum() + vbar.pageStep()
        assert (vbar.value() + vbar.pageStep() / 2) / span == \
            pytest.approx(centre, abs=0.01)
        reader._reset_zoom()
        press(Qt.Key.Key_O)
        assert reader._page_labels[0].size().toTuple() == (1000, 1500)
        # W and B give width and page (F is fullscreen now).
        press(Qt.Key.Key_W)
        assert reader._fit == "width"
        press(Qt.Key.Key_B)
        assert reader._fit == "page"
        press(Qt.Key.Key_H)
        entry = next(m for m in app_window.config.get("manga")
                     if m["title"] == title)
        assert entry["reader_fit"] == "height"

        app_window.show_page("detail", manga=sample_manga)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        assert reader._fit == "height"

    def test_two_up_wide_page_is_alone_and_steps_return(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        sizes = [(400, 600)] * 3 + [(1200, 600)] + [(400, 600)] * 4
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(sizes), mode="double")
        assert reader._views == [(0, 0), (1, 2), (3, 3), (4, 5), (6, 7)]
        reader._go_to_page(3)
        assert reader._current_view() == (3, 3)
        assert len(reader._page_labels) == 1
        label = reader._page_labels[0]
        width, height = _padded_viewport(reader)
        assert width - label.width() <= 1 or height - label.height() <= 1

        seen = [reader._current_view()]
        for step in (+1, +1, -1, -1):
            reader._page_step(step)
            seen.append(reader._current_view())
        assert seen == [(3, 3), (4, 5), (6, 7), (4, 5), (3, 3)]
        # A pair shares one height and touches.
        reader._go_to_page(4)
        left, right = reader._page_labels
        assert left.height() == right.height()
        assert reader._scroll.horizontalScrollBar().maximum() == 0


    @pytest.mark.parametrize("layout, target, first",
                             [("single", 1, 1), ("double", 2, 1)])
    def test_prefetched_view_shows_at_once_on_a_visible_reader(
            self, app_window, qapp, qtbot, sample_manga, make_cbz, layout,
            target, first):
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode=layout, pages=12)
        _settle(qtbot, reader)
        viewport = reader._layout_viewport
        view = reader._views[rl.view_index(reader._views, target)]
        expected = reader._view_sizes(view)
        rasters = {index: reader._raster_for(index, size)
                   for index, size in expected.items()}
        # The next view was prefetched at the raster it is shown at...
        for index, (w, h) in rasters.items():
            assert (index, w, h) in reader._page_cache

        reader._go_to_page(target)
        # ...so the page turn shows it at once, from the cache, laid out
        # for the same viewport.
        assert reader._current_page == first
        assert reader._layout_viewport == viewport
        assert reader._page_targets == expected
        assert all(not lbl.pixmap().isNull() for lbl in reader._page_labels)
        assert all(lbl.state() == "sharp" for lbl in reader._page_labels)
        for index, (w, h) in rasters.items():
            assert not reader._page_loader.is_pending((index, w, h))


    @pytest.mark.parametrize("fit", ["width", "page"])
    def test_open_lays_out_once_at_the_final_size(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz, fit):
        make = sized_cbz([(1000, 1500)] * 3)
        for chapter in ("1", "2"):
            title = _stage_chapter(app_window, sample_manga, make, pages=3,
                                   chapter=chapter)
        app_window.config.set("gui.reader_view_mode", "single")
        app_window.config.update_manga(
            title, lambda entry: entry.update(reader_fit=fit))
        app_window.show()
        qapp.processEvents()
        reader = app_window._pages["reader"]

        def check(open_chapter):
            open_chapter()
            # Straight after opening: the final size, at the page's top.
            size = reader._page_labels[0].size()
            assert reader._scroll.verticalScrollBar().value() == 0
            _laid_out(qtbot, reader)
            assert reader._page_labels[0].size() == size
            bar = reader._scroll.verticalScrollBar()
            assert bar.value() == 0
            if fit == "width":
                assert bar.maximum() > 0  # the page overflows downwards

        check(lambda: app_window.show_page("reader", manga=sample_manga,
                                           chapter="1"))
        check(lambda: (app_window.show_page("detail", manga=sample_manga),
                       app_window.show_page("reader", manga=sample_manga,
                                            chapter="1")))
        check(reader._go_next_chapter)
        assert str(reader._chapter) == "2"

    def test_resize_keeps_a_page_read_from_its_top(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 3),
                                mode="single", pages=3)
        _key(reader, "Key_W")
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0 and bar.value() == 0
        width, height = app_window.width(), app_window.height()
        for size in ((width + 200, height + 150), (width, height)):
            before = reader._page_labels[0].size()
            app_window.resize(*size)
            qtbot.waitUntil(
                lambda: reader._page_labels[0].size() != before,
                timeout=5000)
            _laid_out(qtbot, reader)
            assert reader._scroll.verticalScrollBar().value() == 0


class TestAnchoredPosition:
    def _scroll_into(self, reader, page, fraction):
        y = (reader._page_offsets[page]
             + int(reader._page_heights[page] * fraction))
        reader._scroll.verticalScrollBar().setValue(y)
        return _top_anchor(reader)

    def test_zoom_keeps_the_page_and_offset_at_the_top(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        before = self._scroll_into(reader, 3, 0.4)
        for zoom in (reader._zoom_in, reader._zoom_in,
                     reader._zoom_out, reader._zoom_out):
            zoom()
            assert reader._pending_anchor is None
            _same_place(reader, before, _top_anchor(reader))
        assert reader._zoom_level == pytest.approx(1.0)
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_late_size_correction_above_keeps_the_place(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from PySide6.QtGui import QImage
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(STRIP_SIZES), mode="continuous")
        _settle(qtbot, reader)
        before = self._scroll_into(reader, 5, 0.3)
        _settle(qtbot, reader)
        w, h = reader._page_targets[0]
        image = QImage(w, h, QImage.Format.Format_RGB32)
        # The decode says page 0 is twice as tall as its header said.
        reader._on_page_ready(reader._page_loader.token, 0, w, h,
                              400, 1200, image)
        qtbot.waitUntil(lambda: reader._page_targets[0] == (400, 1200),
                        timeout=5000)
        assert reader._page_heights[0] == 1200
        _same_place(reader, before, _top_anchor(reader))

    def test_layout_switch_keeps_the_page(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(STRIP_SIZES), mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[4] - 20)
        dominant = rl.dominant_page(reader._page_offsets,
                                    reader._page_heights, bar.value(),
                                    reader._scroll.viewport().height())
        assert dominant == 4
        reader._set_view_mode("single")
        assert reader._current_page == 4
        reader._set_view_mode("continuous")
        assert reader._pending_anchor is None
        bar = reader._scroll.verticalScrollBar()
        assert abs(bar.value() - reader._page_offsets[4]) <= 1
        reader._set_view_mode("double")
        assert reader._current_view()[0] <= 4 <= reader._current_view()[1]

    def test_position_saves_and_restores_as_an_anchor(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        before = self._scroll_into(reader, 3, 0.4)
        app_window.show_page("detail", manga=sample_manga)
        pos = app_window.app_state.get_reader_position(title, "1")
        assert pos["page_index"] == 3
        assert pos["page_offset"] == pytest.approx(0.4, abs=0.001)
        assert pos["page_count"] == 8
        assert 0 < pos["scroll_ratio"] < 1  # still read by older versions

        app_window.show_page("reader", manga=sample_manga, chapter="1")
        _laid_out(qtbot, reader)
        assert reader._pending_anchor is None
        _same_place(reader, before, _top_anchor(reader))
        assert not app_window.app_state.is_chapter_read(title, "1")

        reader._set_view_mode("single")
        reader._go_to_page(5)
        app_window.show_page("detail", manga=sample_manga)
        pos = app_window.app_state.get_reader_position(title, "1")
        assert (pos["page_index"], pos["page_count"]) == (5, 8)
        assert "page_offset" not in pos
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        assert reader._current_page == 5

    def test_legacy_and_stale_records(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        make = sized_cbz(STRIP_SIZES)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    make, mode="single")
        state = app_window.app_state

        def reopen(**position):
            app_window.show_page("detail", manga=sample_manga)
            state.set_reader_position(title, "1", **position)
            app_window.show_page("reader", manga=sample_manga, chapter="1")
            qapp.processEvents()

        # Older record, ratio only, opened paged: the page at half the
        # strip's height (heights 600, 2400, 1200, 3000, ...).
        reopen(mode="continuous", scroll_ratio=0.5)
        assert reader._current_page == 3

        reader._set_view_mode("continuous")
        reopen(mode="continuous", scroll_ratio=0.5)
        bar = reader._scroll.verticalScrollBar()
        assert bar.value() == pytest.approx(bar.maximum() * 0.5,
                                            abs=bar.maximum() * 0.05)

        # Saved against another page count: page kept, offset dropped.
        reopen(mode="continuous", page_index=3, page_offset=0.5,
               page_count=12)
        assert reader._pending_anchor is None
        bar = reader._scroll.verticalScrollBar()
        assert abs(bar.value() - reader._page_offsets[3]) <= 1

        # An index past the end is ignored.
        reopen(mode="continuous", page_index=8, page_offset=0.5,
               page_count=8)
        assert reader._scroll.verticalScrollBar().value() == 0
        assert not state.is_chapter_read(title, "1")


def _no_tracker_calls(app_window, monkeypatch):
    """Record the tracker updates a read mark would send."""
    asked = []
    monkeypatch.setattr(app_window.trackers, "chapter_finished",
                        lambda *a, **k: asked.append(a) or True)
    return asked


def _key(reader, name):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                   getattr(Qt.Key, name),
                                   Qt.KeyboardModifier.NoModifier))


def _wheel(reader, delta_y):
    """One plain wheel notch on the page (negative: towards the end)."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    reader.eventFilter(reader._scroll.viewport(), QWheelEvent(
        QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, delta_y),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def _drag(reader, delta_y):
    """Press, drag by *delta_y* and release on the page."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    viewport = reader._scroll.viewport()
    for kind, y, button in (
            (QEvent.Type.MouseButtonPress, 200, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, 200 + delta_y, Qt.MouseButton.NoButton),
            (QEvent.Type.MouseButtonRelease, 200 + delta_y,
             Qt.MouseButton.LeftButton)):
        reader.eventFilter(viewport, QMouseEvent(
            kind, QPointF(100, y), QPointF(100, y), button,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


# Explicit forward actions in continuous: keys and a wheel notch down.
FORWARD_ACTIONS = ["Key_Down", "Key_PageDown", "Key_Space", "Key_End",
                   "wheel"]


def _forward(reader, action):
    if action == "wheel":
        _wheel(reader, -120)
    else:
        _key(reader, action)


def _end_on_screen(reader):
    from memanga.gui.pages import reader_layout as rl
    return rl.strip_read(reader._page_offsets, reader._page_heights,
                         reader._scroll.verticalScrollBar().value(),
                         reader._viewport_height())


def _no_removal(reader):
    return reader._pending_removal is None and not reader._removal_queue


def _reopen(app_window, manga, how, request):
    """Leave the reader (Back) or restart the app (close, start again on
    the same config and state). Returns the window to read in."""
    if how == "reopen":
        app_window.show_page("detail", manga=manga)
        return app_window
    from memanga.gui.app import MeMangaApp
    app_window.config.save()
    app_window.close()
    window = MeMangaApp()

    def close():
        window.worker.shutdown()
        window.close()
    request.addfinalizer(close)
    window.show()
    return window


class TestGeometryNeverReads:
    """Changing how the chapter is shown (layout, window size, zoom) is
    not reading it: no read mark, no tracker update, no removal."""

    @pytest.mark.parametrize("layout", ["single", "double"])
    def test_switching_onto_an_unread_tall_last_page_marks_nothing(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, layout):
        from memanga.gui.pages import reader_layout as rl
        app_window.config.set("reader.remove_after_read", True)
        sizes = STRIP_SIZES[:-1] + [(400, 6000)]
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(sizes), mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[7] + 100)
        # The last page fills the window, its end is far below.
        offsets, heights = reader._page_offsets, reader._page_heights
        viewport_h = reader._viewport_height()
        assert rl.dominant_page(offsets, heights, bar.value(),
                                viewport_h) == 7
        assert not rl.strip_read(offsets, heights, bar.value(), viewport_h)

        reader._set_view_mode(layout)
        assert reader._current_view() == reader._views[-1] == (7, 7)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and reader._pending_removal is None

        # Turning forward from the last view is reading it.
        reader._page_step(+1)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        reader._page_step(+1)
        assert asked == [(title, ["1"])]

    @pytest.mark.parametrize("action", FORWARD_ACTIONS)
    def test_growing_the_window_at_the_end_marks_nothing(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, action):
        from memanga.gui.pages import reader_layout as rl
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]

        # The last page's bottom 60 px below the window.
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        before = bar.value()
        assert last_bottom > (before + reader._viewport_height()
                              + rl.READ_TOLERANCE)

        app_window.resize(app_window.width(), app_window.height() + 300)
        # The window grows (Qt may clamp the value to the smaller range;
        # the end panel below the pages can leave room)...
        qtbot.waitUntil(
            lambda: last_bottom <= (bar.value() + reader._viewport_height()
                                    + rl.READ_TOLERANCE),
            timeout=5000)
        _laid_out(qtbot, reader)
        # ...and the end is on screen now, but nobody scrolled to it.
        assert last_bottom <= (bar.value() + reader._viewport_height()
                               + rl.READ_TOLERANCE)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert reader._pending_anchor is None
        # At or past the end of the last page.
        assert bar.value() >= last_bottom - reader._viewport_height()

        # One explicit forward action with the end on screen finishes it,
        # whether or not the scroll bar can move further; once.
        _forward(reader, action)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        _forward(reader, action)
        assert asked == [(title, ["1"])]

    def test_zooming_out_at_the_end_marks_nothing_until_forward(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        assert not _end_on_screen(reader)

        reader._zoom_out()
        # The held place could not be reached: the view settled at the
        # bottom, nothing is left held, and the end is on screen.
        assert reader._pending_anchor is None
        assert _end_on_screen(reader)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _key(reader, "Key_Down")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_chapter_that_fits_after_zoom_out_needs_a_forward_action(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(400, 300)] * 3),
                                    mode="continuous", pages=3)
        asked = _no_tracker_calls(app_window, monkeypatch)
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0 and not _end_on_screen(reader)

        # Zoom out rung by rung until the pages fit. The end panel below
        # them is not part of the chapter and may still leave a range.
        def last_bottom():
            return reader._page_offsets[-1] + reader._page_heights[-1]

        for _rung in range(6):
            if last_bottom() <= reader._viewport_height():
                break
            reader._zoom_out()
        assert last_bottom() <= reader._viewport_height()
        assert bar.value() == 0 and _end_on_screen(reader)
        assert not state.is_chapter_read(title, "1")

        # Backward actions and a drag down (onto the panel, when there is
        # a range) are not finishing.
        for name in ("Key_Up", "Key_PageUp", "Key_Home"):
            _key(reader, name)
        _wheel(reader, 120)
        _drag(reader, -150)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _key(reader, "Key_Space")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_forward_key_waits_for_a_pending_restore(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(
            title, "1", mode="continuous", page_index=7, page_offset=1.0,
            page_count=8)
        asked = _no_tracker_calls(app_window, monkeypatch)
        # The window is not on screen: the range is not real yet, so the
        # restore waits.
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        assert reader._pending_is_restore

        _wheel(reader, -120)  # a forward action that moves nothing
        assert reader._pending_is_restore
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        # The restore applies once shown; the wheel step made while it was
        # waiting never counts, also after it has applied.
        app_window.show()
        _laid_out(qtbot, reader)
        qtbot.waitUntil(lambda: reader._pending_anchor is None,
                        timeout=5000)
        qapp.processEvents()
        assert _end_on_screen(reader)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert state.get_reader_position(title, "1")

        # A fresh forward action finishes it, once.
        _key(reader, "Key_Down")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter 1.cbz")
        app_window.show_page("detail", manga=sample_manga)
        assert asked == [(title, ["1"])]
        assert not artifact.exists()

    def test_relayout_at_the_start_keeps_the_top(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        assert bar.value() == 0
        reader._zoom_in()
        assert bar.value() == 0
        reader._zoom_out()
        assert bar.value() == 0
        reader._set_view_mode("single")
        reader._set_view_mode("continuous")
        assert reader._scroll.verticalScrollBar().value() == 0
        assert not app_window.app_state.is_chapter_read(title, "1")


class TestReadRule:
    @pytest.mark.parametrize("layout", ["continuous", "single"])
    def test_restore_never_marks_read(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, layout):
        """A position saved at the end of an unread chapter is shown as
        saved, and marks nothing; the next forward action does, once.
        (Supersedes the earlier rule that such a restore is dropped.)"""
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", layout)
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(
            title, "1", mode=layout, page_index=7,
            page_offset=0.9 if layout == "continuous" else None,
            page_count=8)
        asked = _no_tracker_calls(app_window, monkeypatch)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _laid_out(qtbot, reader)
        _settle(qtbot, reader)

        if layout == "continuous":
            assert reader._pending_anchor is None
            assert _top_anchor(reader).page == 7
            assert _end_on_screen(reader)
        else:
            assert reader._current_view() == reader._views[-1] == (7, 7)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert state.get_reader_position(title, "1")["page_index"] == 7

        if layout == "continuous":
            _key(reader, "Key_End")
        else:
            reader._page_step(+1)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    @pytest.mark.parametrize("how", ["reopen", "restart"])
    def test_unread_end_keeps_its_place(
            self, request, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, how):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        app_window.resize(app_window.width(), app_window.height() + 300)
        _laid_out(qtbot, reader)
        assert _end_on_screen(reader)
        before = _top_anchor(reader)

        window = _reopen(app_window, sample_manga, how, request)
        state = window.app_state
        assert not state.is_chapter_read(title, "1")
        pos = state.get_reader_position(title, "1")
        assert pos["page_index"] == before.page
        assert pos["page_offset"] == pytest.approx(before.offset, abs=0.001)
        assert pos["page_count"] == 8

        asked = _no_tracker_calls(window, monkeypatch)
        window.show_page("reader", manga=sample_manga, chapter="1")
        reader = window._pages["reader"]
        _laid_out(qtbot, reader)
        assert reader._pending_anchor is None
        _same_place(reader, before, _top_anchor(reader))
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _key(reader, "Key_End")
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    @pytest.mark.parametrize("how", ["reopen", "restart"])
    def test_unread_last_view_keeps_its_place(
            self, request, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, how):
        app_window.config.set("reader.remove_after_read", True)
        sizes = STRIP_SIZES[:-1] + [(400, 6000)]
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(sizes), mode="continuous")
        reader._scroll.verticalScrollBar().setValue(
            reader._page_offsets[7] + 100)
        reader._set_view_mode("single")
        assert reader._current_view() == (7, 7)

        window = _reopen(app_window, sample_manga, how, request)
        state = window.app_state
        assert not state.is_chapter_read(title, "1")
        pos = state.get_reader_position(title, "1")
        assert (pos["mode"], pos["page_index"], pos["page_count"]) == (
            "single", 7, 8)

        asked = _no_tracker_calls(window, monkeypatch)
        window.show_page("reader", manga=sample_manga, chapter="1")
        reader = window._pages["reader"]
        _laid_out(qtbot, reader)
        assert reader._view_mode == "single"
        assert reader._current_view() == reader._views[-1] == (7, 7)
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        assert state.get_reader_position(title, "1")["page_index"] == 7

        reader._page_step(+1)
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_one_view_paged_chapter_is_read_on_opening(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("gui.reader_view_mode", "single")
        title = _stage_chapter(app_window, sample_manga, make_cbz, pages=1)
        asked = _no_tracker_calls(app_window, monkeypatch)
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None

    def test_reading_to_the_end_leaves_no_position(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        reader._scroll.verticalScrollBar().setValue(3000)
        _key(reader, "Key_End")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        app_window.show_page("detail", manga=sample_manga)
        assert app_window.app_state.get_reader_position(title, "1") is None

    def test_leaving_from_the_last_view_clears_the_position(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    make_cbz, mode="double", pages=6)
        reader._go_to_page(5)
        assert reader._current_view() == (5, 5)
        assert app_window.app_state.is_chapter_read(title, "1")
        app_window.show_page("detail", manga=sample_manga)
        assert app_window.app_state.get_reader_position(title, "1") is None

    def test_continuous_marks_read_once_at_the_last_page_bottom(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        state = app_window.app_state
        calls = []
        real = state.mark_chapter_read
        monkeypatch.setattr(state, "mark_chapter_read",
                            lambda *a: (calls.append(a), real(*a))[1])
        bar = reader._scroll.verticalScrollBar()
        viewport_h = reader._scroll.viewport().height()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]

        # The old 0.98 scroll ratio, with the last page still below.
        bar.setValue(int(bar.maximum() * 0.98))
        assert last_bottom > bar.value() + viewport_h + 16
        assert calls == []

        bar.setValue(last_bottom - viewport_h - 17)
        assert calls == []
        bar.setValue(last_bottom - viewport_h - 16)
        assert calls == [(title, "1")]
        bar.setValue(bar.maximum())
        bar.setValue(bar.maximum() - 50)
        bar.setValue(bar.maximum())
        assert calls == [(title, "1")]
        track = reader._progress_track
        assert track.value() == track.maximum()  # the slider at its end


# ── What marks a continuous chapter read: explicit forward input, or the
# user carrying the view past the furthest point it has reached ──────────


def _wheel_scroll(reader, delta_y):
    """A real wheel notch on the page: it goes through the reader's filter
    and Qt's wheel handling, and scrolls the view."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    QApplication.sendEvent(reader._scroll.viewport(), QWheelEvent(
        QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, delta_y),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def _drag_path(reader, offsets):
    """Press on the page, move through *offsets* (px from the press, down
    is positive), release."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    viewport = reader._scroll.viewport()

    def send(kind, y, button):
        reader.eventFilter(viewport, QMouseEvent(
            kind, QPointF(100, y), QPointF(100, y), button,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    bar = reader._scroll.verticalScrollBar()
    values = []
    send(QEvent.Type.MouseButtonPress, 300, Qt.MouseButton.LeftButton)
    for offset in offsets:
        send(QEvent.Type.MouseMove, 300 + offset, Qt.MouseButton.NoButton)
        values.append(bar.value())
    send(QEvent.Type.MouseButtonRelease, 300 + offsets[-1],
         Qt.MouseButton.LeftButton)
    return values


class TestReadIntent:
    """The end came on screen by geometry or a restore; only an explicit
    forward input, or the user moving the view past the furthest point it
    has been at, finishes the chapter. Checked before and after leaving,
    when remove-after-read acts."""

    @pytest.fixture
    def opened(self, app_window, qapp, qtbot, sample_manga, sized_cbz,
               monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter 1.cbz")
        return reader, title, asked, artifact

    @staticmethod
    def _grow_to_the_end(app_window, qtbot, reader, short_by=0):
        """Grow the window so the end of the chapter comes on screen
        without the user moving the view. With *short_by*, the view stays
        that many px above the end of the last page (the scroll value
        where its bottom edge meets the bottom of the window); the end
        panel below the pages is not part of the chapter."""
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 50)
        assert not _end_on_screen(reader)
        grow = 300 if not short_by else 50 - short_by
        app_window.resize(app_window.width(), app_window.height() + grow)
        qtbot.waitUntil(lambda: _end_on_screen(reader), timeout=5000)
        _laid_out(qtbot, reader)
        assert _end_on_screen(reader)
        return bar

    @staticmethod
    def _unread_and_kept(app_window, reader, title, asked, artifact,
                         manga):
        state = app_window.app_state
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        app_window.show_page("detail", manga=manga)
        assert not state.is_chapter_read(title, "1")
        assert asked == []
        assert artifact.exists() and state.is_chapter_downloaded(title, "1")
        assert state.get_reader_position(title, "1") is not None

    @staticmethod
    def _read_once(app_window, reader, title, asked, artifact, manga):
        state = app_window.app_state
        assert state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]
        assert reader._pending_removal is not None
        app_window.show_page("detail", manga=manga)
        assert asked == [(title, ["1"])]
        assert not artifact.exists()
        assert not state.is_chapter_downloaded(title, "1")
        assert state.get_reader_position(title, "1") is None

    def test_wiggle_back_to_the_same_value_marks_nothing(
            self, app_window, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader)
        start = bar.value()
        moved = _drag_path(reader, [30, 0])  # up 30 px, then back
        assert moved == [start - 30, start]
        assert bar.value() == start
        self._unread_and_kept(app_window, reader, title, asked, artifact,
                              sample_manga)

    def test_wheel_up_marks_nothing(self, app_window, qapp, qtbot,
                                    sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader)
        start = bar.value()
        _wheel_scroll(reader, 120)
        qapp.processEvents()
        assert bar.value() < start
        self._unread_and_kept(app_window, reader, title, asked, artifact,
                              sample_manga)

    def test_short_forward_drag_past_the_furthest_point_reads(
            self, app_window, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader, short_by=2)
        page_end = (reader._page_offsets[-1] + reader._page_heights[-1]
                    - reader._viewport_height())
        remaining = page_end - bar.value()
        assert 0 < remaining <= 8
        assert not app_window.app_state.is_chapter_read(title, "1")
        # A drag (past the 6 px drag threshold: up 10 px first) that ends
        # carrying the view forward over the last page's own pixels.
        moved = _drag_path(reader, [10, -remaining])
        assert moved == [bar.value() - remaining - 10, page_end]
        assert bar.value() == page_end
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    def test_drag_at_the_bound_marks_nothing_down_key_does(
            self, app_window, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = self._grow_to_the_end(app_window, qtbot, reader)
        # At or past the end of the last page (below it is the end
        # panel, which is not part of the chapter).
        page_end = (reader._page_offsets[-1] + reader._page_heights[-1]
                    - reader._viewport_height())
        assert bar.value() >= page_end
        _drag_path(reader, [-150])  # down onto the panel, or nothing moves
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        _key(reader, "Key_Down")
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    def test_restored_end_wheel_up_and_back_then_wheel_down(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(title, "1", mode="continuous",
                                  page_index=7, page_offset=0.9,
                                  page_count=8)
        asked = _no_tracker_calls(app_window, monkeypatch)
        artifact = (Path(app_window.config.download_dir) / title
                    / f"{title} - Chapter 1.cbz")
        app_window.show()
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        _laid_out(qtbot, reader)
        bar = reader._scroll.verticalScrollBar()
        assert reader._pending_anchor is None and _end_on_screen(reader)
        restored = bar.value()

        _wheel_scroll(reader, 120)
        qapp.processEvents()
        backed = bar.value()
        assert backed < restored
        _drag_path(reader, [-20])  # forward, still short of the restore
        assert backed < bar.value() < restored
        assert not state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)

        _wheel_scroll(reader, -120)
        qtbot.waitUntil(lambda: state.is_chapter_read(title, "1"),
                        timeout=5000)
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    @pytest.mark.parametrize("device", ["wheel", "key", "drag"])
    def test_reading_forward_reads_once(
            self, app_window, qapp, qtbot, sample_manga, opened, device):
        reader, title, asked, artifact = opened
        state = app_window.app_state
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 200)
        for _step in range(40):
            if state.is_chapter_read(title, "1"):
                break
            if device == "wheel":
                _wheel_scroll(reader, -120)
                qapp.processEvents()
            elif device == "key":
                _key(reader, "Key_Down")
            else:
                _drag_path(reader, [-40])
        self._read_once(app_window, reader, title, asked, artifact,
                        sample_manga)

    def test_relayout_restarts_the_furthest_point(
            self, app_window, qapp, qtbot, sample_manga, opened):
        reader, title, asked, artifact = opened
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        # Zooming in moves every value up: the furthest point restarts at
        # the new place instead of staying at the old, lower number.
        reader._zoom_in()
        assert bar.value() > last_bottom - reader._viewport_height() - 60
        assert reader._furthest == bar.value()
        reader._zoom_out()  # back to 100 %
        assert reader._furthest == bar.value()
        reader._zoom_out()  # 90 %: the end comes on screen
        assert reader._furthest == bar.value()
        assert _end_on_screen(reader)
        after_zoom = bar.value()
        _wheel_scroll(reader, 120)  # back
        qapp.processEvents()
        assert bar.value() < after_zoom
        _drag_path(reader, [bar.value() - after_zoom])  # forward, same spot
        assert bar.value() == after_zoom
        self._unread_and_kept(app_window, reader, title, asked, artifact,
                              sample_manga)


# ── Rendering: rasters, previews, zoom input and Retry ───────────────────


def _request_spy(reader, monkeypatch):
    """Record every decode request (page, raster w, raster h, source)."""
    calls = []
    real = reader._page_loader.request

    def spy(index, ref, target_w, target_h):
        calls.append((index, target_w, target_h, ref.source))
        return real(index, ref, target_w, target_h)
    monkeypatch.setattr(reader._page_loader, "request", spy)
    return calls


def _zoom_wheel_at(reader, x, y, delta=120):
    """A Ctrl+wheel event at viewport point (x, y)."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    reader.eventFilter(reader._scroll.viewport(), QWheelEvent(
        QPointF(x, y), QPointF(x, y), QPoint(0, 0), QPoint(0, delta),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase, False))


def _settled_zoom(qtbot, reader):
    qtbot.waitUntil(lambda: not reader._zoom_settle_timer.isActive(),
                    timeout=5000)
    _settle(qtbot, reader)


def _all_show_pixels(reader):
    return all(not w.pixmap().isNull() for w in reader._page_labels)


def _point_in_viewport(reader, widget, fx, fy):
    from PySide6.QtCore import QPoint
    corner = widget.mapTo(reader._scroll.viewport(), QPoint(0, 0))
    return (corner.x() + fx * widget.width(),
            corner.y() + fy * widget.height())


class TestRasterAndPreview:
    def test_hidpi_raster_is_one_pixel_per_device_pixel(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        from memanga.gui.pages.reader_page_widget import PageWidget
        reader = app_window._pages["reader"]
        monkeypatch.setattr(reader, "_device_ratio", lambda: 2.0)
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(2000, 3000)] * 3),
                                mode="single", pages=3)
        _settle(qtbot, reader)
        widget = reader._page_labels[0]
        assert isinstance(widget, PageWidget)
        expected = rl.raster_size(widget.size().toTuple(), (2000, 3000), 2.0)
        assert reader._page_rasters[0] == expected
        assert widget.pixmap().size().toTuple() == expected
        assert widget.pixmap().devicePixelRatio() == 1.0
        assert widget.state() == "sharp"
        # The widget shows the cache's own pixmap, not a copy.
        cached = reader._page_cache.get((0, *expected))
        assert cached.cacheKey() == widget.pixmap().cacheKey()

    def test_reader_never_scales_pixmaps_on_the_gui_thread(self):
        from memanga.gui.pages import (reader, reader_page_widget,
                                        reader_view_modes)
        for module in (reader, reader_page_widget, reader_view_modes):
            source = Path(module.__file__).read_text(encoding="utf-8")
            assert "setScaledContents" not in source
            assert ".scaled(" not in source

    def test_zooming_a_page_capped_at_natural_size_decodes_nothing(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=6)
        _settle(qtbot, reader)
        assert reader._page_rasters[0] == (400, 600)  # natural size
        calls = _request_spy(reader, monkeypatch)
        reader._zoom_in()
        _settled_zoom(qtbot, reader)
        first, last, _step = reader._visible_page_range()
        assert not [c for c in calls if first <= c[0] <= last]
        assert all(reader._page_slots[i].state() == "sharp"
                   for i in range(first, last + 1))

    def test_zoom_burst_keeps_pixels_and_asks_once_after(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1600, 2400)] * 6),
                                mode="continuous", pages=6)
        _settle(qtbot, reader)
        showing = sorted(reader._shown_pages)
        assert showing
        calls = _request_spy(reader, monkeypatch)
        for _step in range(5):
            reader._zoom_in()
            # Never blank while the zoom settles.
            assert all(not reader._page_slots[i].pixmap().isNull()
                       for i in showing)
        assert calls == []  # nothing decoded during the burst
        _settled_zoom(qtbot, reader)
        first, last, _step = reader._visible_page_range()
        for index in range(first, last + 1):
            assert len([c for c in calls if c[0] == index]) <= 1
            assert reader._page_slots[index].state() == "sharp"

    @pytest.mark.parametrize("layout", ["single", "double"])
    def test_paged_zoom_resize_and_fit_never_blank_the_view(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            layout):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode=layout, pages=6)
        reader._go_to_page(1)
        _settle(qtbot, reader)
        assert _all_show_pixels(reader)
        reader._zoom_in()
        assert _all_show_pixels(reader)
        app_window.resize(app_window.width() + 150,
                          app_window.height() + 100)
        _laid_out(qtbot, reader)
        assert _all_show_pixels(reader)
        _key(reader, "Key_W")
        assert _all_show_pixels(reader)

    def test_resize_then_page_turn_shows_the_page_at_once(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode="single", pages=6)
        _settle(qtbot, reader)
        app_window.resize(app_window.width() + 150,
                          app_window.height() + 100)
        reader._page_step(+1)  # inside the resize debounce
        assert reader._current_page == 1
        assert _all_show_pixels(reader)
        _laid_out(qtbot, reader)
        assert _all_show_pixels(reader)
        _settle(qtbot, reader)
        assert reader._page_labels[0].state() == "sharp"

    def test_no_request_while_zoom_settles_or_after_leaving(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        make = sized_cbz([(1600, 2400)] * 4)
        _stage_chapter(app_window, sample_manga, make, pages=4, chapter="2")
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    make, mode="continuous", pages=4)
        _settle(qtbot, reader)
        old_source = reader._images[0].source
        calls = _request_spy(reader, monkeypatch)
        reader._zoom_in()
        assert reader._zoom_settle_timer.isActive()
        qtbot.wait(30)
        assert calls == []
        reader._go_next_chapter()  # leaves while the zoom settles
        assert not reader._zoom_settle_timer.isActive()
        qtbot.wait(reader.ZOOM_SETTLE_MS * 2)
        assert not [c for c in calls if c[3] == old_source]

    def test_previews_are_released_outside_the_reading_window(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1600, 2400)] * 12),
                                mode="continuous", pages=12)
        _settle(qtbot, reader)
        reader._zoom_in()  # new rasters: the pages on screen are previews
        assert reader._preview_pages
        assert 0 in reader._preview_pages
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[10])
        assert 0 not in reader._preview_pages
        assert reader._page_slots[0].pixmap().isNull()
        assert reader._page_slots[0].state() == "empty"

    def test_ratio_change_rerasters_and_keeps_pixels(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1600, 2400)] * 4),
                                mode="continuous", pages=4)
        _settle(qtbot, reader)
        before = reader._page_rasters[0]
        size = reader._page_targets[0]
        monkeypatch.setattr(reader, "_device_ratio", lambda: 2.0)
        event_type = getattr(QEvent.Type, "DevicePixelRatioChange", None)
        if event_type is not None:
            QApplication.sendEvent(reader, QEvent(event_type))
        else:
            reader._on_ratio_changed()
        assert reader._layout_ratio == 2.0
        assert reader._page_targets[0] == size  # same layout, new raster
        assert reader._page_rasters[0] == rl.raster_size(size, (1600, 2400),
                                                          2.0)
        assert reader._page_rasters[0] != before
        assert not reader._page_slots[0].pixmap().isNull()
        _settle(qtbot, reader)
        assert reader._page_slots[0].state() == "sharp"
        assert reader._page_slots[0].pixmap().size().toTuple() == \
            reader._page_rasters[0]

    def test_older_raster_previews_an_empty_page_only(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        from PySide6.QtGui import QImage
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=4)
        _settle(qtbot, reader)
        widget = reader._page_slots[0]
        raster = reader._page_rasters[0]
        token = reader._page_loader.token
        older = QImage(raster[0] // 2, raster[1] // 2,
                       QImage.Format.Format_RGB32)
        older.fill(0)
        reader._on_page_ready(token, 0, older.width(), older.height(),
                              400, 600, older, "ok")
        # Sharp page: the older raster is cached, not shown.
        assert widget.state() == "sharp"
        assert widget.pixmap().size().toTuple() == raster
        assert (0, older.width(), older.height()) in reader._page_cache
        # Empty page: it beats the placeholder, as a preview.
        widget.release()
        reader._shown_pages.discard(0)
        reader._on_page_ready(token, 0, older.width() - 1,
                              older.height() - 1, 400, 600,
                              older.copy(0, 0, older.width() - 1,
                                         older.height() - 1), "ok")
        assert widget.state() == "preview"
        assert (0, older.width() - 1, older.height() - 1) in \
            reader._page_cache


class TestZoomInput:
    def test_ctrl_wheel_counts_whole_notches(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=4)
        now = [100.0]
        monkeypatch.setattr(reader, "_clock", lambda: now[0])
        _zoom_wheel_at(reader, 100, 100, 60)
        assert reader._zoom_level == pytest.approx(1.0)
        _zoom_wheel_at(reader, 100, 100, 60)
        assert reader._zoom_level == pytest.approx(1.10)
        _zoom_wheel_at(reader, 100, 100, 60)
        now[0] += 0.5  # a pause restarts the count
        _zoom_wheel_at(reader, 100, 100, 60)
        assert reader._zoom_level == pytest.approx(1.10)
        now[0] += 1
        _zoom_wheel_at(reader, 100, 100, 120)
        _zoom_wheel_at(reader, 100, 100, -120)
        assert reader._zoom_level == pytest.approx(1.10)
        now[0] += 1
        _zoom_wheel_at(reader, 100, 100, 240)
        assert reader._zoom_level == pytest.approx(1.50)

    def test_wheel_zoom_keeps_the_strip_point_under_the_cursor(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        from memanga.gui.pages import reader_layout as rl
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(STRIP_SIZES), mode="continuous")
        monkeypatch.setattr(reader, "_clock", lambda: 100.0)
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[3] + 500)
        vx, vy = 150, 300
        point = rl.capture_anchor(reader._page_offsets, reader._page_heights,
                                  bar.value() + vy)

        def under_cursor():
            return (rl.resolve_anchor(reader._page_offsets,
                                      reader._page_heights, point)
                    - bar.value())
        _settle(qtbot, reader)
        showing = sorted(reader._shown_pages)
        assert showing
        _zoom_wheel_at(reader, vx, vy)
        assert abs(under_cursor() - vy) <= 2
        # The cursor zoom keeps the pixels on screen while it settles.
        assert all(not reader._page_slots[i].pixmap().isNull()
                   for i in showing)
        for _step in range(6):  # one gesture: the first step's pin
            _zoom_wheel_at(reader, vx, vy)
        assert reader._zoom_level > 2.0
        assert abs(under_cursor() - vy) <= 2
        assert reader._pending_anchor is None

    @staticmethod
    def _page_point(reader, vx, vy):
        """(page, fx, fy) of the page point at viewport (vx, vy)."""
        viewport = reader._scroll.viewport()
        widget = next(w for w in reader._page_labels
                      if w.geometry().contains(
                          w.parentWidget().mapFrom(viewport,
                                                   _qpoint(vx, vy))))
        x, y = _point_in_viewport(reader, widget, 0, 0)
        return (widget.index(), (vx - x) / widget.width(),
                (vy - y) / widget.height())

    @pytest.mark.parametrize("layout", ["single", "double"])
    def test_wheel_zoom_keeps_the_page_point_under_the_cursor(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch, layout):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode=layout, pages=6)
        monkeypatch.setattr(reader, "_clock", lambda: 100.0)
        reader._go_to_page(1)
        hbar = reader._scroll.horizontalScrollBar()
        vbar = reader._scroll.verticalScrollBar()
        # Zoom until both axes scroll well, then put the view mid-range,
        # so the pin is not held back by a scroll bound on either axis.
        for _rung in range(9):
            if hbar.maximum() >= 200 and vbar.maximum() >= 200:
                break
            reader._zoom_in()
        assert hbar.maximum() >= 200 and vbar.maximum() >= 200
        assert reader._zoom_level < 4.0
        hbar.setValue(hbar.maximum() // 2)
        vbar.setValue(vbar.maximum() // 2)
        _settled_zoom(qtbot, reader)
        qapp.processEvents()
        viewport = reader._scroll.viewport()
        vx, vy = int(viewport.width() * 0.6), int(viewport.height() * 0.6)
        page, fx, fy = self._page_point(reader, vx, vy)
        for _step in range(2):  # one gesture, while rungs remain
            _zoom_wheel_at(reader, vx, vy)
            assert _all_show_pixels(reader)  # never blank
            qapp.processEvents()
            assert 0 < hbar.value() < hbar.maximum()
            assert 0 < vbar.value() < vbar.maximum()
            px, py = _point_in_viewport(reader, reader._page_slots[page],
                                        fx, fy)
            assert abs(px - vx) <= 2
            assert abs(py - vy) <= 2

    def test_wheel_zoom_on_a_page_narrower_than_the_window_clamps(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz([(1000, 1500)] * 6),
                                mode="single", pages=6)
        reader._go_to_page(1)
        _settle(qtbot, reader)
        qapp.processEvents()
        viewport = reader._scroll.viewport()
        vx, vy = int(viewport.width() * 0.6), int(viewport.height() * 0.6)
        page, fx, fy = self._page_point(reader, vx, vy)
        _zoom_wheel_at(reader, vx, vy)
        assert _all_show_pixels(reader)
        qapp.processEvents()
        hbar = reader._scroll.horizontalScrollBar()
        vbar = reader._scroll.verticalScrollBar()
        # Horizontally the page still fits: the pin can't hold there, and
        # the view stays at the bound (the page stays centred).
        assert hbar.maximum() == 0 and hbar.value() == 0
        # Vertically the page now scrolls and the pin holds.
        assert 0 < vbar.value() <= vbar.maximum()
        _px, py = _point_in_viewport(reader, reader._page_slots[page],
                                     fx, fy)
        assert abs(py - vy) <= 2

    @staticmethod
    def _h_centre(reader):
        bar = reader._scroll.horizontalScrollBar()
        return ((bar.value() + bar.pageStep() / 2)
                / (bar.maximum() + bar.pageStep()))

    def test_keyboard_zoom_centres_a_strip_that_becomes_wider(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(800, 1200)] * 8),
                                    mode="continuous")
        hbar = reader._scroll.horizontalScrollBar()
        assert hbar.maximum() == 0  # fits the width at 100 %
        reader._scroll.verticalScrollBar().setValue(
            reader._page_offsets[3] + 300)
        before = _top_anchor(reader)
        for _step in range(2):
            _key(reader, "Key_Plus")
            # The top line holds, and the strip's middle stays in the
            # middle of the window instead of the view sticking left.
            _same_place(reader, before, _top_anchor(reader))
            assert abs(self._h_centre(reader) - 0.5) <= 0.01
        assert hbar.maximum() > 0
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_keyboard_zoom_keeps_the_horizontal_centre_of_a_wide_strip(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz([(800, 1200)] * 8),
                                    mode="continuous")
        hbar = reader._scroll.horizontalScrollBar()
        for _rung in range(3):
            _key(reader, "Key_Plus")
        assert hbar.maximum() > 100  # scrolls sideways before and after
        reader._scroll.verticalScrollBar().setValue(
            reader._page_offsets[3] + 300)
        hbar.setValue(int(hbar.maximum() * 0.3))  # off centre
        centre = self._h_centre(reader)
        before = _top_anchor(reader)
        for key in ("Key_Plus", "Key_Plus", "Key_Minus"):
            _key(reader, key)
            assert 0 < hbar.value() < hbar.maximum()
            assert abs(self._h_centre(reader) - centre) <= 0.01
            _same_place(reader, before, _top_anchor(reader))
        assert not app_window.app_state.is_chapter_read(title, "1")

    def test_wheel_zoom_waits_for_a_pending_restore(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        from memanga.gui.pages import reader_layout as rl
        title = _stage_chapter(app_window, sample_manga,
                               sized_cbz(STRIP_SIZES), pages=8)
        state = app_window.app_state
        state.set_reader_position(title, "1", mode="continuous",
                                  page_index=5, page_offset=0.5,
                                  page_count=8)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        reader = app_window._pages["reader"]
        assert reader._pending_is_restore
        _zoom_wheel_at(reader, 100, 100)
        assert reader._zoom_level == pytest.approx(1.10)
        assert reader._pending_is_restore
        assert reader._pending_anchor == rl.Anchor(5, 0.5)
        app_window.show()
        _laid_out(qtbot, reader)
        qtbot.waitUntil(lambda: reader._pending_anchor is None,
                        timeout=5000)
        anchor = _top_anchor(reader)
        assert anchor.page == 5
        assert abs(anchor.offset - 0.5) * reader._page_heights[5] <= 1
        assert not state.is_chapter_read(title, "1")

    def test_wheel_zoom_out_at_the_end_never_reads(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        app_window.config.set("reader.remove_after_read", True)
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        asked = _no_tracker_calls(app_window, monkeypatch)
        bar = reader._scroll.verticalScrollBar()
        last_bottom = reader._page_offsets[-1] + reader._page_heights[-1]
        bar.setValue(last_bottom - reader._viewport_height() - 60)
        _zoom_wheel_at(reader, 150, 300, -120)
        _zoom_wheel_at(reader, 150, 300, -120)
        assert reader._zoom_level < 1.0
        assert not app_window.app_state.is_chapter_read(title, "1")
        assert asked == [] and _no_removal(reader)
        _key(reader, "Key_End")
        assert app_window.app_state.is_chapter_read(title, "1")
        assert asked == [(title, ["1"])]

    def test_position_saved_after_wheel_zoom_reopens_the_same(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz):
        reader, title = _open_shown(app_window, qapp, qtbot, sample_manga,
                                    sized_cbz(STRIP_SIZES),
                                    mode="continuous")
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[3] + 800)
        _zoom_wheel_at(reader, 150, 250)
        saved = _top_anchor(reader)
        app_window.show_page("detail", manga=sample_manga)
        pos = app_window.app_state.get_reader_position(title, "1")
        assert pos["page_index"] == saved.page
        assert pos["page_offset"] == pytest.approx(saved.offset, abs=0.001)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        _laid_out(qtbot, reader)
        assert reader._zoom_level == pytest.approx(1.0)
        reopened = _top_anchor(reader)
        assert reopened.page == saved.page
        assert abs(reopened.offset - saved.offset) * \
            reader._page_heights[saved.page] <= 1


def _qpoint(x, y):
    from PySide6.QtCore import QPoint
    return QPoint(x, y)


class TestRetry:
    @staticmethod
    def _broken(monkeypatch, members):
        from PySide6.QtGui import QImage
        from memanga.gui.pages import reader_pages
        real = reader_pages.decode_page

        def decode(ref, *args, **kwargs):
            if ref.member in members:
                return QImage()
            return real(ref, *args, **kwargs)
        monkeypatch.setattr(reader_pages, "decode_page", decode)

    def test_page_over_the_limit_is_known_at_layout_and_never_decoded(
            self, app_window, qapp, qtbot, sample_manga, tmp_path,
            declared_png, monkeypatch):
        def cbz(pages, name):
            out = tmp_path / name
            with zipfile.ZipFile(out, "w") as zf:
                zf.writestr("page000.jpg", _jpg((400, 600)))
                zf.writestr("page001.png", declared_png(2048, 65536))
            return out
        _stage_chapter(app_window, sample_manga, cbz, pages=2)
        reader = app_window._pages["reader"]
        calls = _request_spy(reader, monkeypatch)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        widget = reader._page_slots[1]
        assert widget.state() == "too_large"
        assert widget.retry_button().isHidden()
        _settle(qtbot, reader)
        reader._retry_page(1)
        _key(reader, "Key_R")
        _settle(qtbot, reader)
        assert not [c for c in calls if c[0] == 1]
        assert widget.state() == "too_large"

    def test_failed_page_retries_once_per_request(
            self, app_window, qapp, qtbot, sample_manga, make_cbz,
            monkeypatch):
        broken = {"page001.jpg", "page004.jpg"}
        self._broken(monkeypatch, broken)
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=5)
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[1])
        _settle(qtbot, reader)
        widget = reader._page_slots[1]
        assert widget.state() == "failed"
        assert not widget.retry_button().isHidden()
        assert widget.retry_button().focusPolicy() == Qt_TabFocus()

        calls = _request_spy(reader, monkeypatch)
        widget.retry_button().click()
        _settle(qtbot, reader)
        assert [c[0] for c in calls] == [1]
        assert widget.state() == "failed"  # no automatic retry

        broken.discard("page001.jpg")
        broken.discard("page004.jpg")
        _key(reader, "Key_R")  # retries the failed pages on screen only
        _settle(qtbot, reader)
        assert [c[0] for c in calls] == [1, 1]
        assert widget.state() == "sharp"
        assert reader._page_slots[4].state() == "failed"

    def test_retry_keeps_the_reading_position(
            self, app_window, qapp, qtbot, sample_manga, sized_cbz,
            monkeypatch):
        sizes = [(400, 600)] * 2 + [(12, 12)] + [(400, 600)] * 5
        self._broken(monkeypatch, {"page002.jpg"})
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                sized_cbz(sizes), mode="continuous")
        _settle(qtbot, reader)
        widget = reader._page_slots[2]
        assert widget.state() == "failed"
        assert widget.height() > 12  # grown for the message and Retry
        bar = reader._scroll.verticalScrollBar()
        bar.setValue(reader._page_offsets[5] + 100)
        before = _top_anchor(reader)
        reader._retry_page(2)
        assert widget.height() == 12
        _same_place(reader, before, _top_anchor(reader))
        # It fails again: the slot grows back, the place still holds.
        _settle(qtbot, reader)
        assert widget.state() == "failed"
        assert widget.height() > 12
        _same_place(reader, before, _top_anchor(reader))

    def test_stale_raster_failure_keeps_the_page(
            self, app_window, qapp, qtbot, sample_manga, make_cbz):
        from PySide6.QtGui import QImage
        reader, _ = _open_shown(app_window, qapp, qtbot, sample_manga,
                                make_cbz, mode="continuous", pages=4)
        _settle(qtbot, reader)
        widget = reader._page_slots[0]
        raster = reader._page_rasters[0]
        token = reader._page_loader.token
        # A failure for a raster no longer wanted (an older zoom).
        reader._on_page_ready(token, 0, raster[0] // 2, raster[1] // 2,
                              0, 0, QImage(), "failed")
        assert widget.state() == "sharp"
        assert 0 not in reader._failed_pages
        # A failure for the raster wanted now is a failure.
        reader._on_page_ready(token, 0, raster[0], raster[1], 0, 0,
                              QImage(), "failed")
        assert widget.state() == "failed"
        assert 0 in reader._failed_pages


def Qt_TabFocus():
    from PySide6.QtCore import Qt
    return Qt.FocusPolicy.TabFocus
