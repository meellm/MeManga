"""A page the indexer can't read keeps its place in the chapter (M4-2)."""

from __future__ import annotations

import io
import zipfile

from memanga.gui.quick.reader.page_files import (
    KIND_IMAGE,
    KIND_PDF_RENDER,
    KIND_ZIP,
    PageRef,
    index_chapter,
)
from memanga.gui.quick.reader.unreadable import keep_unreadable


def _png() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (80, 120), (200, 30, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def _cbz(path, pages):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in pages:
            archive.writestr(name, data)
    return path


def test_an_archive_keeps_an_unreadable_page_in_its_place(tmp_path):
    good = _png()
    path = _cbz(tmp_path / "c.cbz", [("p1.png", good), ("p2.png", b"garbage"),
                                      ("p3.png", good), ("__MACOSX/p2.png", b"x"),
                                      ("notes.txt", b"text")])
    indexed = index_chapter(path, False)
    assert [p.member for p in indexed] == ["p1.png", "p3.png"]  # the indexer drops it
    pages = keep_unreadable(indexed, path, False)
    assert [p.member for p in pages] == ["p1.png", "p2.png", "p3.png"]
    assert pages[0] is indexed[0] and pages[2] is indexed[1]
    assert pages[1] == PageRef(path, KIND_ZIP, member="p2.png")  # no size


def test_a_folder_keeps_an_unreadable_file_in_its_place(tmp_path):
    good = _png()
    for name, data in (("01.png", good), ("02.jpg", b"garbage"), ("03.png", good),
                       ("info.txt", b"text")):
        (tmp_path / name).write_bytes(data)
    indexed = index_chapter(tmp_path, True)
    assert len(indexed) == 2
    pages = keep_unreadable(indexed, tmp_path, True)
    assert [p.source.name for p in pages] == ["01.png", "02.jpg", "03.png"]
    assert pages[1] == PageRef(tmp_path / "02.jpg", KIND_IMAGE)


def test_nothing_readable_stays_empty_and_other_cases_are_kept(tmp_path):
    path = _cbz(tmp_path / "c.cbz", [("p1.png", b"garbage"), ("p2.png", b"garbage")])
    assert keep_unreadable(index_chapter(path, False), path, False) == []
    good = _png()
    path = _cbz(tmp_path / "d.cbz", [("p1.png", good)])
    indexed = index_chapter(path, False)
    assert keep_unreadable(indexed, None, False) == indexed
    other = [PageRef(tmp_path / "x.pdf", KIND_PDF_RENDER, page=0)]
    assert keep_unreadable(other, tmp_path / "x.pdf", False) == other
    # The chapter gone meanwhile: the pages as they are, logged.
    assert keep_unreadable(indexed, tmp_path / "gone.cbz", False) == indexed
    # A page no longer listed (the chapter changed): as they are.
    stale = [PageRef(path, KIND_ZIP, member="old.png", width=1, height=1)]
    assert keep_unreadable(stale, path, False) == stale


def test_the_stand_in_fails_to_decode(qapp, tmp_path):
    from memanga.gui.quick.reader import page_files

    path = _cbz(tmp_path / "c.cbz", [("p1.png", _png()), ("p2.png", b"garbage")])
    pages = keep_unreadable(index_chapter(path, False), path, False)
    assert page_files._decode(pages[1]).isNull()
