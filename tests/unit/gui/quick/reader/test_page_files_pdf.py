"""
Reader PDF pages (issues #390, #382).

Covers the image path through pikepdf and its whole-page fallback, the
kept document of an image PDF chapter and the render lane that renders
whole pages off the interpreter lock.
"""

import threading
from pathlib import Path

import pytest

from .test_page_files import _edit_pdf, _image_pdf, _jpg, _png, _tone_and_line_jpeg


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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
                                                    index_chapter_file)
        pages = index_chapter_file(pdf)
        assert pages and all(p.kind == KIND_PDF_PIKEPDF for p in pages)
        return pages

    def test_jpeg_page_loads_straight_into_qimage(
            self, qapp, tmp_path, monkeypatch, pil_saves):
        import pikepdf
        from memanga.gui.quick.reader.page_files import decode_page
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
        from memanga.gui.quick.reader.page_files import decode_page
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
        from memanga.gui.quick.reader.page_files import decode_page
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
        from memanga.gui.quick.reader.page_files import decode_page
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
        from memanga.gui.quick.reader.page_files import decode_page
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
        from memanga.gui.quick.reader.page_files import decode_page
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
            "import sys, memanga.gui.quick.reader.page_files; "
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
            "from memanga.gui.quick.reader.page_files import index_chapter_file; "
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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_RENDER,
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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_FORM,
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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_FORM,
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
        from memanga.gui.quick.reader.page_files import (decode_page,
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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_FORM,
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
        from memanga.gui.quick.reader.page_files import (decode_page,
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
        from memanga.gui.quick.reader.page_files import (decode_page,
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
        from memanga.gui.quick.reader.page_files import (decode_page,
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
        from memanga.gui.quick.reader import page_files
        pdf = _image_pdf(tmp_path / "c.pdf", [
            (_jpg((80, 120)), "/DCTDecode", "/DeviceRGB", (80, 120)),
        ])
        _edit_pdf(pdf, lambda doc: self._add_text_field(
            doc, doc.pages[0], appearance=True))
        (ref,) = page_files.index_chapter_file(pdf)

        def broken(ref):
            raise RuntimeError("flatten failed")
        monkeypatch.setattr(page_files, "_flattened_form_page", broken)
        assert page_files.decode_page(ref).isNull()

    def test_rendered_pages_decode_concurrently(self, qapp, tmp_path):
        # The reader decodes on a worker pool; Qt PDF serializes PDFium.
        from concurrent.futures import ThreadPoolExecutor
        from memanga.gui.quick.reader.page_files import (KIND_PDF_RENDER,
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
    from memanga.gui.quick.reader import page_files
    real = page_files._is_plain_jpeg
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
    monkeypatch.setattr(page_files, "_is_plain_jpeg", held)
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
        from memanga.gui.quick.reader.page_files import ChapterIndexer
        indexer = ChapterIndexer(files)
        job = indexer.request(path, False)
        assert job.done.wait(10)
        return indexer, job

    @staticmethod
    def _loader(files):
        """A loader on *files* and its deliveries: index -> (token,
        image, reason, natural), received on the GUI thread."""
        from PySide6.QtCore import QObject, Qt
        from memanga.gui.quick.reader.page_files import PageLoader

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
        from memanga.gui.quick.reader import layout as rl
        from memanga.gui.quick.reader.page_files import FilesInUse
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
        from memanga.gui.quick.reader.page_files import FilesInUse, PageLoader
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
        from memanga.gui.quick.reader.page_files import FilesInUse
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
        from memanga.gui.quick.reader import page_files
        from memanga.gui.quick.reader.page_files import FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        docs = _PdfDocs(monkeypatch)
        real = page_files._read_image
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
        monkeypatch.setattr(page_files, "_read_image", held)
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
        from memanga.gui.quick.reader import page_files
        real = page_files.index_chapter_file
        started, gate = threading.Event(), threading.Event()

        def held(path, cancelled=None):
            started.set()
            gate.wait(10)
            return real(path, cancelled=cancelled)
        monkeypatch.setattr(page_files, "index_chapter_file", held)
        return started, gate

    def test_an_index_ending_after_the_chapter_was_left_keeps_nothing(
            self, qapp, tmp_path, monkeypatch):
        from memanga.gui.quick.reader.page_files import (ChapterIndexer,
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
        from memanga.gui.quick.reader.page_files import ChapterIndexer, FilesInUse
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
        from memanga.gui.quick.reader.page_files import FilesInUse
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
        from memanga.gui.quick.reader.page_files import FilesInUse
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
        from memanga.gui.quick.reader import page_files
        from memanga.gui.quick.reader.page_files import FilesInUse
        pdf = self._small_pdf(tmp_path / "c.pdf")
        new_bytes = self._small_pdf(
            tmp_path / "new.pdf",
            ("yellow", "black", "cyan", "magenta")).read_bytes()
        docs = _PdfDocs(monkeypatch)
        real = page_files._file_signature
        checks = []

        def signature(path):
            if threading.current_thread().name.startswith("memanga-reader"):
                checks.append(path)
                if len(checks) == 2:  # after the copy, before its check
                    path.write_bytes(new_bytes)
            return real(path)
        monkeypatch.setattr(page_files, "_file_signature", signature)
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
        from memanga.gui.quick.reader.page_files import (KIND_PDF_PIKEPDF,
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
    from memanga.gui.quick.reader.page_files import LANE_THREAD_NAME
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
    """Forwarding spy on page_files._open_qt_pdf: every call as
    (on a lane thread, source), in order. With *hold*, the first call on
    a lane thread waits after the real open (its document, and the file,
    are open) until ``release`` is set."""

    def __init__(self, monkeypatch, hold=False, log=None):
        from memanga.gui.quick.reader import page_files
        real = page_files._open_qt_pdf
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
        monkeypatch.setattr(page_files, "_open_qt_pdf", spy)

    def lane_sources(self):
        return [source for lane, source in self.calls if lane]


class _LaneLock:
    """Stands in for page_files._QT_PDF_LANE around the real lock;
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
    from memanga.gui.quick.reader.page_files import PageLoader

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
    from memanga.gui.quick.reader.page_files import live_lanes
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
        from memanga.gui.quick.reader import page_files
        assert not page_files._QT_PDF_LANE.locked()
        yield
        assert not page_files._QT_PDF_LANE.locked()

    @pytest.fixture
    def python_renders(self, monkeypatch):
        """Forwarding spy on the only place a Python thread renders a PDF
        page (the inline path): the threads that did."""
        from memanga.gui.quick.reader import page_files
        real = page_files._render_inline
        threads = []

        def spy(ref, data):
            threads.append(threading.current_thread().name)
            return real(ref, data)
        monkeypatch.setattr(page_files, "_render_inline", spy)
        return threads

    def test_lane_pixels_equal_the_inline_render(self, qapp, qtbot,
                                                 tmp_path):
        # 1: the same document, size, options and white paper as the
        # inline render, at the natural size and both strip widths.
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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

    def test_a_reused_request_fails_its_job_and_retires_the_lane(
            self, qapp, qtbot, tmp_path, monkeypatch, python_renders):
        # 15 (N3): a renderer that answers with the id of a request still
        # pending (Qt does so for one that was never rendered) would leave
        # the job unanswered forever: it fails at once, the renderer goes
        # and the lane retires (a renderer is made only on the GUI
        # thread); the next page renders on a decode worker.
        from PySide6.QtPdf import QPdfPageRenderer
        from memanga.gui.quick.reader import page_files as rp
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
            assert made == ["Reusing"]
            assert len(python_renders) == 1
            assert python_renders[0].startswith("memanga-reader")
            lane = loader._lane
            assert lane.thread.isRunning()
            stats = lane.stats()
            assert stats["rebuilt"] == 1
            assert stats["failed"] == 1
            assert stats["requested"] == stats["rendered"] == 1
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
        from memanga.gui.quick.reader import page_files as rp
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
        from memanga.gui.quick.reader import page_files as rp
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
