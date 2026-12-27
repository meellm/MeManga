"""
Lazy page loading for the reader (issue #389).

Opening a chapter only *indexes* it: page order plus each page's natural
size, read from the image headers, on a worker pool of its own
(ChapterIndexer) so a long chapter leaves the window responsive. Pixels
are decoded per page on demand, on a small worker pool, and only for the
pages around the reading position. The reader keeps a bounded cache of
the scaled results.

Thread rules (Qt): QImage may be created and scaled on any thread; QPixmap
only on the GUI thread. Workers therefore hand QImages back through a
queued signal, and PixmapCache is touched from the GUI thread only. Qt PDF
runs every PDFium call under one process-wide lock (PDFium is not
reentrant), and no Qt PDF call of the binding releases the interpreter
lock. The reader's page loader therefore hands whole-page PDF renders to
a render lane (PdfRenderLane): Qt PDF's own page renderer renders on a Qt
thread that never holds the interpreter lock, while the decode worker
waits. Every Qt PDF call, and every document's destruction, happens
under _QT_PDF_LANE, so no Python thread waits for Qt PDF's lock while
holding the interpreter lock.

Image headers are different: QImageReader.size() and canRead() keep the
interpreter lock for the whole call, including the creation of the image
handler and the read of the device (_probe_size on the index workers,
_read_image on the decode workers); QImageReader.read() releases it while
it decodes. A worker held up inside size() or canRead() therefore holds
up every Python thread, the window included. Off the GUI thread a Python
thread keeps the interpreter lock inside Qt only in calls that take no
signal/slot mutex: the GUI thread holds such a mutex while it waits for
the interpreter lock during a model reset, and a worker whose content
probe waited for it in size() once froze a chapter open. So no reader
probes the content (pinned_reader is told the format by the leading
bytes), and Qt's image loader, paint engine and GUI thread pool (smooth
scaling) are first used on the GUI thread (warm_image_loader, called by
PageLoader and ChapterIndexer); the rules are in
providers/image_readers.py. The render lane's host thread makes no Qt
object that connects and makes no connection: the page renderer is made
and connected on the GUI thread and handed to it. Qt PDF documents are
made on worker threads and on the host thread; they take no signal/slot
mutex.
"""

from __future__ import annotations

import atexit
import logging
import os
import posixpath
import threading
import time
import zipfile
import zlib
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import unquote
from xml.etree import ElementTree
from xml.parsers import expat

import shiboken6
from PySide6.QtCore import (QBuffer, QByteArray, QCoreApplication, QIODevice,
                            QObject, QSize, Qt, QThread, Signal, Slot)
from PySide6.QtGui import QImage, QImageReader, QPainter, QPixmap

from ....image_limits import (MAX_PAGE_PIXELS, ImageTooLargeError,
                              check_image_size, exceeds_pixel_limit)
from ..providers.image_readers import pinned_reader, warm_image_loader

logger = logging.getLogger(__name__)

# Pages are held to the pixel limit for page images (issue #386), checked
# against each image's header before decoding. Qt's own allocation limit
# (256 MiB by default, which refuses tall webtoon strips the downloader
# accepts) is raised to the same budget, 4 bytes per pixel, and stays the
# backstop for images whose header gives no size. Process-wide in Qt.
QImageReader.setAllocationLimit(-(-MAX_PAGE_PIXELS * 4 // (1 << 20)))

# Every extension the archive writer can name a page with
# (downloader/formats/cbz.py); the page's leading bytes still decide
# whether it is actually readable (pinned_reader).
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif",
                    ".bmp", ".tif", ".tiff", ".avif", ".heic")

# Enough to reach the size field of every supported format, including
# JPEGs with large EXIF/ICC segments. Rarer cases fall back to the whole
# entry.
_HEADER_BYTES = 64 * 1024

# Largest archive member read into memory: the decoded size of the largest
# accepted page (the same budget as Qt's allocation limit above).
_MEMBER_MAX = MAX_PAGE_PIXELS * 4
# Compression methods whose output is bounded by the size asked for. Other
# methods (bzip2, LZMA, zstd) may inflate without a bound on some Python
# releases, so their members are not read.
_MEMBER_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
# What a member that can't be read raises: a refusal below, or a damaged
# member (bad CRC, which is also what a member that inflates past its
# declared size gives).
_MEMBER_ERRORS = (ValueError, zipfile.BadZipFile, zlib.error, EOFError)


class MemberRefused(ValueError):
    """An archive member that is not read (compression method)."""


class MemberTooLarge(MemberRefused):
    """An archive member whose declared size is over the cap."""


def _read_member(zf: zipfile.ZipFile, member, cap: Optional[int] = None,
                 head: Optional[int] = None) -> bytes:
    """Bytes of one archive member, the only place that reads them.

    *member* is a name or a ZipInfo. With *head*, at most that many
    leading bytes. Otherwise the whole member, refused when its declared
    size is over *cap* (the page budget by default). Never more than the
    declared size plus one byte is asked for, so a member that inflates
    past what it declares can't fill memory: it fails its CRC check
    instead (BadZipFile)."""
    info = member if isinstance(member, zipfile.ZipInfo) else zf.getinfo(member)
    if info.compress_type not in _MEMBER_METHODS:
        raise MemberRefused(
            f"{info.filename}: compression method {info.compress_type} "
            "is not read")
    if head is not None:
        with zf.open(info) as fh:
            return fh.read(head)
    cap = _MEMBER_MAX if cap is None else cap
    if info.file_size > cap:
        raise MemberTooLarge(
            f"{info.filename} is too large ({info.file_size} bytes)")
    with zf.open(info) as fh:
        data = fh.read(info.file_size + 1)
    if len(data) > info.file_size:
        raise MemberRefused(f"{info.filename} is larger than it declares")
    return data


# Render resolution of whole PDF pages, the one the reader has always used
# for them, and a cap on the longest side so an oversized page (a poster,
# a broken page box) can't exhaust memory.
_PDF_DPI = 150
_PDF_MAX_SIDE = 8192

# Held by the one Python thread that is in Qt PDF, from before it creates
# a document until after that document is destroyed, and by the render
# lane for the same span around each render. Qt PDF has one process-wide
# lock of its own, and no Qt PDF binding call releases the interpreter lock, so
# a Python thread that called into Qt PDF while the lane renders would
# wait for Qt's lock holding the interpreter lock, stopping the window.
# The reader's index and decode workers take it; the GUI thread does only
# in the reader's fallback that indexes a chapter in place when the
# indexer's pool refuses the job, and may then wait for a render here.
_QT_PDF_LANE = threading.Lock()

# Backend kinds a PageRef can name. A PDF page that is exactly one image
# covering the whole page, which is how MeManga writes every page, shows
# that image as stored (pikepdf, no re-encode, native size). Every other
# PDF page is rendered whole with Qt PDF (PDFium, part of PySide6): text,
# drawings, annotations, rotation and cropping appear as in a PDF viewer.
# A page with form fields is rendered the same way after qpdf has burned
# the fields into it. PyMuPDF is never used, even when installed, because
# it is AGPL-licensed (issue #382).
KIND_ZIP = "zip"
KIND_IMAGE = "image"
KIND_PDF_PIKEPDF = "pdf-pikepdf"
KIND_PDF_RENDER = "pdf-render"
KIND_PDF_FORM = "pdf-form"
_RENDERED_PDF_KINDS = (KIND_PDF_RENDER, KIND_PDF_FORM)


@dataclass(frozen=True)
class PageRef:
    """Where one page lives and its natural size. Holds no pixels."""

    source: Path
    kind: str
    member: str = ""
    page: int = 0
    width: int = 0
    height: int = 0


# ── Indexing (header reads only) ─────────────────────────────────────────


class IndexCancelled(Exception):
    """An index was abandoned (the reader moved on). Not a failure: it is
    never logged and yields no pages."""


def _check(cancelled: Optional[Callable[[], bool]]):
    """Stop between two pages when the caller no longer wants the
    result."""
    if cancelled is not None and cancelled():
        raise IndexCancelled


# ── The open PDF chapter's document (S-4) ────────────────────────────────
# The index opens an image PDF with pikepdf anyway. When it runs for the
# reader (ChapterIndexer), that document is handed to the chapter's
# FilesInUse instead of being closed, and page decodes copy each page's
# stored JPEG bytes out of it under a lock of ours (pikepdf's own
# Pdf.lock() is a no-op on GIL builds in this version), so no page pays a
# pikepdf.open of its own. Anything unusual goes to the per-page path.

# The FilesInUse of the index or decode job running on this thread, set
# around index_chapter / render_page by ChapterIndexer and PageLoader;
# for a page decode also the loader's render lane and its stale check.
_pdf_context = threading.local()


@contextmanager
def _pdf_files(files: Optional["FilesInUse"],
               lane: Optional["PdfRenderLane"] = None,
               stale: Optional[Callable[[], bool]] = None):
    """Name *files* (and *lane*, *stale*) as this thread's for the block;
    the values before it are restored afterwards."""
    before = (getattr(_pdf_context, "files", None),
              getattr(_pdf_context, "lane", None),
              getattr(_pdf_context, "stale", None))
    _pdf_context.files = files
    _pdf_context.lane = lane
    _pdf_context.stale = stale
    try:
        yield
    finally:
        (_pdf_context.files, _pdf_context.lane,
         _pdf_context.stale) = before


def _file_signature(path: Path) -> Tuple[int, int, int]:
    """(inode, size, modification time in ns) of *path*: a change of the
    file on disk shows in one of them (detection, not a guarantee)."""
    st = os.stat(path)
    return (st.st_ino, st.st_size, st.st_mtime_ns)


class _HeldPdf:
    """A PDF chapter's open pikepdf document, kept by FilesInUse. Its
    fields other than *access* change only under FilesInUse's lock."""

    def __init__(self, path: Path, pdf, signature: Tuple[int, int, int]):
        self.path = path
        self.pdf = pdf
        self.signature = signature
        # Held around every use of *pdf* by a decode, never with
        # FilesInUse's lock and never across a close, a decode or a wait.
        self.access = threading.Lock()
        self.leases = 0
        self.retired = False
        self.closed = False


def _close_held(record: _HeldPdf):
    """Close a held document. Called once, with no lease left and no lock
    held."""
    try:
        record.pdf.close()
    except Exception as e:
        logger.debug("Closing %s failed: %s", record.path, e)


def _probe_size(device, head: Optional[bytes] = None
                ) -> Optional[Tuple[int, int]]:
    """Natural size of the image on *device* (a file name or an open
    QIODevice; *head*: its first bytes, when known), read from its header.

    None when Qt can't read it as an image at all (no signature, or no
    reader for it); (0, 0) when it is an image whose size the header
    doesn't give away."""
    reader = pinned_reader(device, head)
    if reader is None or not reader.canRead():
        return None
    size = reader.size()
    if not size.isValid():
        return (0, 0)
    return (size.width(), size.height())


def page_file_size(path: Path) -> Optional[Tuple[int, int]]:
    """Natural size of the image file *path*, as _probe_size answers it.
    Safe on any thread."""
    try:
        return _probe_size(str(path))
    except Exception:
        return None


def _probe_bytes(data: bytes) -> Optional[Tuple[int, int]]:
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    try:
        return _probe_size(buf, data)
    finally:
        buf.close()


@lru_cache(maxsize=1)
def archive_member_extensions() -> frozenset:
    """Extensions of archive members that may be pages: the common image
    extensions plus every one MeManga's archive writer can name a page
    with (Pillow-identified formats such as .ppm included)."""
    from ....downloader.formats.cbz import archive_page_extensions
    return frozenset(IMAGE_EXTENSIONS) | archive_page_extensions()


def _index_zip(filepath: Path, names: Iterable[str],
               cancelled=None) -> List[PageRef]:
    pages = []
    accepted = archive_member_extensions()
    with zipfile.ZipFile(filepath, "r") as zf:
        for name in names:
            if Path(name).suffix.lower() not in accepted:
                continue
            _check(cancelled)
            try:
                head = _read_member(zf, name, head=_HEADER_BYTES)
                size = _probe_bytes(head)
                if size == (0, 0) and len(head) >= _HEADER_BYTES:
                    size = _probe_bytes(_read_member(zf, name))
            except _MEMBER_ERRORS as e:
                # Left out like a non-image. In a .cbz or .zip the reader
                # puts a left-out member back as a page that failed
                # (unreadable.py); in an EPUB it is simply not a page.
                logger.debug("Archive member %s of %s left out: %s",
                             name, filepath, e)
                continue
            if size is None:
                continue
            pages.append(PageRef(filepath, KIND_ZIP, member=name,
                                 width=size[0], height=size[1]))
    return pages


# Largest container.xml or package document read to find an EPUB cover;
# real ones are a few KiB. Anything bigger is skipped, not parsed.
_EPUB_XML_MAX = 4 << 20


def _local_name(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _refuse_entity_declarations(data: bytes) -> None:
    """First pass over EPUB metadata: any entity declaration is refused.
    A plain document type line passes (older package files carry one)."""
    def refuse(*_args):
        raise ValueError("entity declarations are not read")
    guard = expat.ParserCreate()
    guard.EntityDeclHandler = refuse          # internal, external, parameter
    guard.UnparsedEntityDeclHandler = refuse  # NDATA
    guard.ExternalEntityRefHandler = refuse
    guard.Parse(data, True)                   # bytes, so UTF-16 is detected


def _read_epub_xml(zf: zipfile.ZipFile, name: str):
    data = _read_member(zf, name, cap=_EPUB_XML_MAX)
    _refuse_entity_declarations(data)
    return ElementTree.fromstring(data)


def _epub_package_path(zf: zipfile.ZipFile) -> Optional[str]:
    """The package document (OPF) named by META-INF/container.xml."""
    root = _read_epub_xml(zf, "META-INF/container.xml")
    rootfiles = [el for el in root.iter() if _local_name(el.tag) == "rootfile"
                 and el.get("full-path")]
    for el in rootfiles:
        if el.get("media-type") == "application/oebps-package+xml":
            return el.get("full-path")
    return rootfiles[0].get("full-path") if rootfiles else None


def _declared_epub_covers(zf: zipfile.ZipFile) -> Set[str]:
    """Archive members the package declares as the cover image: the EPUB 3
    manifest property cover-image, and the EPUB 2 <meta name="cover">
    that Kindle reads. Manifest hrefs are URLs relative to the OPF."""
    opf = _epub_package_path(zf)
    if not opf:
        return set()
    root = _read_epub_xml(zf, opf)
    base = posixpath.dirname(opf)
    items: Dict[str, str] = {}
    covers: Set[str] = set()
    cover_ids: Set[str] = set()
    for el in root.iter():
        name = _local_name(el.tag)
        if name == "item" and el.get("href"):
            href = unquote(el.get("href").split("#", 1)[0])
            member = posixpath.normpath(posixpath.join(base, href))
            if el.get("id"):
                items[el.get("id")] = member
            if "cover-image" in (el.get("properties") or "").split():
                covers.add(member)
        elif name == "meta" and el.get("name") == "cover":
            cover_ids.add(el.get("content", ""))
    covers.update(items[i] for i in cover_ids if i in items)
    return covers


def _epub_cover_members(zf: zipfile.ZipFile, names: Iterable[str]) -> Set[str]:
    """Members that may be the cover image. Without a declared cover (or a
    readable package), a member named cover.* is taken as one."""
    try:
        covers = _declared_epub_covers(zf)
    except Exception as e:
        logger.debug("Couldn't read the EPUB cover metadata: %s", e)
        covers = set()
    if covers:
        return covers
    return {n for n in names if Path(n).stem.lower() == "cover"}


def _same_member(zf: zipfile.ZipFile, a: str, b: str) -> bool:
    """True when two members hold the same bytes. Size and CRC-32 from
    the archive directory settle most pairs without reading either; a
    member that can't be read counts as different, so it stays a page."""
    ia, ib = zf.getinfo(a), zf.getinfo(b)
    if ia.file_size != ib.file_size or ia.CRC != ib.CRC:
        return False
    try:
        return _read_member(zf, ia) == _read_member(zf, ib)
    except Exception:
        return False


def _index_epub(filepath: Path, cancelled=None) -> List[PageRef]:
    """Image pages of an EPUB. A cover image identical to the first page,
    which is what an EPUB without a separate cover holds (MeManga writes
    the first page again as its cover), is shown once; a distinct cover
    stays a page of its own."""
    with zipfile.ZipFile(filepath, "r") as zf:
        names = sorted(zf.namelist())
        pages = _index_zip(filepath, names, cancelled)
        _check(cancelled)
        covers = _epub_cover_members(zf, names)
        first = next((p for p in pages if p.member not in covers), None)
        if first is None:
            return pages
        return [p for p in pages if p.member not in covers
                or not _same_member(zf, p.member, first.member)]


def _page_attr(page_obj, key):
    """A page attribute, inherited from the page tree when the page
    itself doesn't set it (Rotate, MediaBox, CropBox, Resources)."""
    node = page_obj
    for _ in range(64):  # bound a malformed /Parent loop
        if node is None:
            return None
        if key in node:
            return node[key]
        node = node.get("/Parent")
    return None


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 0.01


def _single_image_page(page) -> Optional[str]:
    """Name of the image XObject when the PDF page is exactly that image
    stretched over the whole page, as MeManga (img2pdf) writes every
    page, so showing the image as stored loses nothing. None for any
    other page: text, drawings, annotations, several or masked images,
    rotation, cropping, other placement, or a content stream pikepdf
    can't parse."""
    import pikepdf
    obj = page.obj
    if obj.get("/Annots"):
        return None
    rotate = _page_attr(obj, "/Rotate")
    if rotate is not None and int(rotate) % 360:
        return None
    media = _page_attr(obj, "/MediaBox")
    if media is None or len(media) != 4:
        return None
    box = [float(v) for v in media]
    crop = _page_attr(obj, "/CropBox")
    if crop is not None and [float(v) for v in crop] != box:
        return None
    names = list(page.images)
    if len(names) != 1:
        return None
    raw = page.images[names[0]]
    if any(key in raw for key in ("/SMask", "/Mask", "/Decode")):
        return None
    if bool(raw.get("/ImageMask", False)):
        return None
    try:
        instructions = pikepdf.parse_content_stream(page)
    except Exception:
        return None
    if [str(ins.operator) for ins in instructions] != ["q", "cm", "Do", "Q"]:
        return None
    matrix = instructions[1].operands
    target = instructions[2].operands
    if len(matrix) != 6 or len(target) != 1 or str(target[0]) != names[0]:
        return None
    a, b, c, d, e, f = (float(v) for v in matrix)
    x0, x1 = sorted(box[0::2])
    y0, y1 = sorted(box[1::2])
    if not (_close(a, x1 - x0) and _close(d, y1 - y0) and _close(b, 0)
            and _close(c, 0) and _close(e, x0) and _close(f, y0)):
        return None
    return names[0]


def _has_form_fields(page) -> bool:
    import pikepdf
    for annot in page.obj.get("/Annots", None) or ():
        if (isinstance(annot, pikepdf.Dictionary)
                and annot.get("/Subtype") == pikepdf.Name.Widget):
            return True
    return False


def _open_qt_pdf(source):
    """A loaded QPdfDocument for a file path or an open QIODevice, which
    must outlive the document. Both load synchronously: a local file and
    an in-memory buffer are complete when load() returns.

    Caller holds _QT_PDF_LANE and destroys the document with
    _destroy_qt_pdf before releasing it. When loading fails, the
    document is destroyed here before the error leaves."""
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    try:
        doc.load(str(source) if isinstance(source, Path) else source)
        if doc.status() != QPdfDocument.Status.Ready:
            raise ValueError(f"Qt PDF can't open it ({doc.error().name})")
    except BaseException:
        _destroy_qt_pdf(doc)
        raise
    return doc


def _destroy_qt_pdf(doc):
    """Close *doc* and destroy it now. Closing alone keeps the file open
    (Qt PDF frees its QFile only when the document is destroyed), and the
    destructor takes Qt PDF's lock: caller holds _QT_PDF_LANE."""
    try:
        doc.close()
    finally:
        shiboken6.delete(doc)


def _drop_buffer(buf):
    """Close and destroy a form page's buffer, after its document."""
    try:
        buf.close()
    finally:
        shiboken6.delete(buf)


def _pdf_buffer(data: bytes) -> QBuffer:
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    return buf


def _render_options():
    """The options of every whole-page render: annotations drawn."""
    from PySide6.QtPdf import QPdfDocumentRenderOptions
    options = QPdfDocumentRenderOptions()
    options.setRenderFlags(
        QPdfDocumentRenderOptions.RenderFlag.Annotations)
    return options


def _render_size(doc, page: int) -> Tuple[int, int]:
    """Pixel size of a whole page at _PDF_DPI. Qt PDF gives the visible
    page (crop box, page rotation applied) in points."""
    points = doc.pagePointSize(page)
    width = points.width() * _PDF_DPI / 72
    height = points.height() * _PDF_DPI / 72
    if width <= 0 or height <= 0:
        return (0, 0)
    shrink = min(1.0, _PDF_MAX_SIDE / max(width, height))
    return (max(1, round(width * shrink)), max(1, round(height * shrink)))


def _index_pdf(filepath: Path, cancelled=None) -> List[PageRef]:
    """One reader page per PDF page. Image pages report their image's
    size; whole-page renders their size at _PDF_DPI, read by Qt PDF only
    when the file has such pages.

    Run by the reader's ChapterIndexer, the open document is handed to
    its FilesInUse as the last step (_park_index_pdf) when that is
    allowed; on every other way out it is closed here, as before."""
    import pikepdf
    files = getattr(_pdf_context, "files", None)
    signature = None
    if files is not None:
        try:
            signature = _file_signature(filepath)  # before the open
        except OSError:
            signature = None
    pages = []
    pdf = pikepdf.open(str(filepath))
    parked = False
    try:
        for i, page in enumerate(pdf.pages):
            _check(cancelled)
            name = _single_image_page(page)
            if name is None:
                kind = (KIND_PDF_FORM if _has_form_fields(page)
                        else KIND_PDF_RENDER)
                pages.append(PageRef(filepath, kind, page=i))
                continue
            raw = page.images[name]
            try:
                width = int(raw.get("/Width", 0))
                height = int(raw.get("/Height", 0))
            except Exception:
                width = height = 0
            pages.append(PageRef(filepath, KIND_PDF_PIKEPDF, member=name,
                                 page=i, width=width, height=height))
        if any(p.kind in _RENDERED_PDF_KINDS for p in pages):
            _check(cancelled)
            # Waits (without the interpreter lock) while the render lane
            # renders; the whole Qt PDF section, the document's
            # destruction included, runs under the lane lock.
            with _QT_PDF_LANE:
                pages = _sized_pdf_pages(filepath, pages, cancelled)
        parked = _park_index_pdf(files, filepath, pdf, signature, pages,
                                 cancelled)
        return pages
    finally:
        if not parked:
            pdf.close()


def _sized_pdf_pages(filepath: Path, pages: List[PageRef],
                     cancelled) -> List[PageRef]:
    """*pages* with the whole-page renders sized by Qt PDF. Caller holds
    _QT_PDF_LANE; the document is destroyed before this returns or
    raises. When Qt PDF can't open the file, the pages keep no size and
    their decode fails and shows as such."""
    try:
        doc = _open_qt_pdf(filepath)
    except Exception as e:
        _check(cancelled)  # abandoned meanwhile: not worth a warning
        logger.warning("Couldn't read page sizes of %s: %s", filepath, e)
        return pages
    try:
        sized = []
        for p in pages:
            _check(cancelled)
            if p.kind in _RENDERED_PDF_KINDS:
                width, height = _render_size(doc, p.page)
                p = replace(p, width=width, height=height)
            sized.append(p)
        return sized
    finally:
        _destroy_qt_pdf(doc)


def _park_index_pdf(files: Optional[FilesInUse], filepath: Path, pdf,
                    signature, pages: List[PageRef], cancelled) -> bool:
    """Hand the index's open document to *files* (the reader's chapter
    index only): when its signature was taken, the job is still wanted,
    a page will read from it and *files* accepts it. False: the caller
    closes it."""
    if files is None or signature is None:
        return False
    if cancelled is not None and cancelled():
        return False
    if not any(p.kind == KIND_PDF_PIKEPDF for p in pages):
        return False
    return files.park_pdf(Path(filepath), pdf, signature)


def index_chapter_file(filepath: Path, cancelled=None) -> List[PageRef]:
    """Pages of a downloaded chapter file, in reading order.

    *cancelled*, when given, is asked between pages; once it answers
    True the index stops with IndexCancelled, and a failure seen after
    that is not logged either."""
    suffix = filepath.suffix.lower()
    try:
        if suffix in (".cbz", ".zip"):
            with zipfile.ZipFile(filepath, "r") as zf:
                names = sorted(n for n in zf.namelist()
                               if not n.startswith("__"))
            return _index_zip(filepath, names, cancelled)
        if suffix == ".pdf":
            return _index_pdf(filepath, cancelled)
        if suffix == ".epub":
            return _index_epub(filepath, cancelled)
    except IndexCancelled:
        raise
    except Exception as e:
        _check(cancelled)
        logger.warning("Couldn't index chapter %s: %s", filepath, e)
        logger.debug("Chapter index traceback", exc_info=True)
    return []


def index_chapter_folder(folder: Path, cancelled=None) -> List[PageRef]:
    """Pages of an image-folder chapter, in reading order. *cancelled* as
    for index_chapter_file."""
    pages = []
    files = sorted(f for f in folder.iterdir()
                   if f.suffix.lower() in IMAGE_EXTENSIONS)
    for f in files:
        _check(cancelled)
        size = page_file_size(f)
        if size is None:
            continue
        pages.append(PageRef(f, KIND_IMAGE, width=size[0], height=size[1]))
    return pages


def index_chapter(path: Path, is_folder: bool,
                  cancelled=None) -> List[PageRef]:
    """Pages of a chapter file or image folder, in reading order."""
    if is_folder:
        return index_chapter_folder(path, cancelled=cancelled)
    return index_chapter_file(path, cancelled=cancelled)


# ── Decoding (worker threads) ────────────────────────────────────────────


# Pillow modes whose pixel bytes QImage takes as they are.
_PIL_QT_FORMATS = {
    "L": QImage.Format.Format_Grayscale8,
    "RGB": QImage.Format.Format_RGB888,
    "RGBA": QImage.Format.Format_RGBA8888,
}


def _is_plain_jpeg(pdf_image) -> bool:
    """True when the PDF image stream is a standard JPEG file as stored:
    a lone DCTDecode filter, gray or YCbCr-coded RGB, and no /Decode
    remap — the cases any JPEG reader shows correctly. A colour space
    pikepdf has no mode for (CalRGB, ...) still gets the direct try: the
    JPEG's own header says how to read it."""
    if pdf_image.filters != ["/DCTDecode"]:
        return False
    if "/Decode" in pdf_image.obj:
        return False
    try:
        mode = pdf_image.mode
    except NotImplementedError:
        mode = None
    if mode == "L":
        return True
    if mode not in ("RGB", None):
        return False
    parms = pdf_image.filter_decodeparms[0][1]
    transform = 1 if parms is None else parms.get("/ColorTransform", 1)
    return int(transform) == 1


def _qimage_from_pil(pil_img) -> QImage:
    """Copy a Pillow image's pixels into a QImage, without re-encoding."""
    try:
        if pil_img.mode not in _PIL_QT_FORMATS:
            alpha = (pil_img.mode in ("LA", "La", "PA", "RGBa")
                     or "transparency" in pil_img.info)
            target = "RGBA" if alpha else ("L" if pil_img.mode == "1"
                                           else "RGB")
            converted = pil_img.convert(target)
            pil_img.close()
            pil_img = converted
        width, height = pil_img.size
        data = pil_img.tobytes()
        img = QImage(data, width, height,
                     width * len(pil_img.getbands()),
                     _PIL_QT_FORMATS[pil_img.mode])
        # Deep copy: QImage doesn't own *data*.
        return img.copy()
    finally:
        pil_img.close()


def _decode_pdf_image(raw) -> QImage:
    """One embedded PDF image, decoded with pikepdf.

    A plain JPEG stream is read as stored, at full size, by _read_image
    (QImageReader.read releases the interpreter lock while it decodes;
    QImage.loadFromData does not). Anything else is unpacked by pikepdf
    (filters, palettes, colour spaces) and its pixels copied straight into
    a QImage — never re-encoded to another format. An image over the pixel
    limit is refused before either."""
    import pikepdf
    check_image_size(int(raw.get("/Width", 0)), int(raw.get("/Height", 0)))
    pdf_image = pikepdf.PdfImage(raw)
    if _is_plain_jpeg(pdf_image):
        buf = QBuffer()
        buf.setData(QByteArray(raw.read_raw_bytes()))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        try:
            img = _read_image(buf)
        finally:
            buf.close()
        if not img.isNull():
            return img
    img = _qimage_from_pil(pdf_image.as_pil_image())
    if img.isNull():
        raise ValueError(f"unsupported PDF image {pdf_image!r}")
    return img


# Annotation flags (PDF 32000-1:2008, 12.5.3) that keep a field off screen.
_ANNOT_HIDDEN = 1 << 1
_ANNOT_NO_VIEW = 1 << 5


def _field_attr(widget, key):
    """A form field attribute, inherited from the parent fields when the
    widget doesn't set it (/FT, /V, ...)."""
    node = widget
    for _ in range(64):  # bound a malformed /Parent loop
        if node is None:
            return None
        if key in node:
            return node[key]
        node = node.get("/Parent")
    return None


# Button field flag (PDF 32000-1:2008, 12.7.4.2.1): a radio button group.
_FIELD_RADIO = 1 << 15


def _visible_widgets(page):
    """The page's form field widgets that are shown on screen."""
    import pikepdf
    for annot in page.obj.get("/Annots", None) or ():
        if (isinstance(annot, pikepdf.Dictionary)
                and annot.get("/Subtype") == pikepdf.Name.Widget
                and not int(annot.get("/F", 0))
                & (_ANNOT_HIDDEN | _ANNOT_NO_VIEW)):
            yield annot


def _normal_appearance(annot):
    """The widget's normal appearance: a stream, a dictionary of
    appearance states (buttons), or None."""
    import pikepdf
    ap = annot.get("/AP")
    return ap.get("/N") if isinstance(ap, pikepdf.Dictionary) else None


def _button_state(annot):
    """The appearance state a button widget shows: its /AS, else the state
    its field's value (/V, inherited from the parent field) selects. A
    radio button whose appearances lack the group's value is not the
    selected one, so it shows /Off."""
    import pikepdf
    state = annot.get("/AS")
    if state is not None:
        return state
    value = _field_attr(annot, "/V")
    if not isinstance(value, pikepdf.Name):
        return None
    normal = _normal_appearance(annot)
    if (isinstance(normal, pikepdf.Dictionary) and value not in normal
            and int(_field_attr(annot, "/Ff") or 0) & _FIELD_RADIO):
        return pikepdf.Name.Off
    return value


def _select_button_states(page):
    """Give each button widget without /AS the state its field's value
    selects, when it has an appearance for it. qpdf draws a button's
    state dictionary only through /AS; the copy is in memory only."""
    import pikepdf
    for annot in _visible_widgets(page):
        if (_field_attr(annot, "/FT") != pikepdf.Name.Btn
                or "/AS" in annot):
            continue
        state = _button_state(annot)
        normal = _normal_appearance(annot)
        if (state is not None and isinstance(normal, pikepdf.Dictionary)
                and state in normal):
            annot.AS = state


def _undrawable_filled_fields(page) -> int:
    """How many visible, filled-in form fields on *page* have no
    appearance stream to draw. Their value would be lost without a trace:
    PDF viewers draw a field from its appearance, and qpdf only generates
    one when the form sets NeedAppearances (and never for buttons). A
    button is filled when the state it shows (/AS, else its value) is not
    /Off."""
    import pikepdf
    count = 0
    for annot in _visible_widgets(page):
        normal = _normal_appearance(annot)
        if _field_attr(annot, "/FT") == pikepdf.Name.Btn:
            state = _button_state(annot)
            if state is None or state == pikepdf.Name.Off:
                continue
            if isinstance(normal, pikepdf.Stream) or (
                    isinstance(normal, pikepdf.Dictionary)
                    and state in normal):
                continue
        else:
            value = _field_attr(annot, "/V")
            if value is None or str(value) == "":
                continue
            if isinstance(normal, pikepdf.Stream):
                continue
        count += 1
    return count


def _flattened_form_page(ref: PageRef) -> bytes:
    """The PDF page alone, with its form fields burned into its content.

    Qt PDF draws no form fields: PDFium shows them only through its
    form-fill layer, which Qt PDF doesn't run. qpdf merges each visible
    field's appearance stream into the page, after generating text and
    choice fields' appearances when the form asks for that
    (NeedAppearances). All of it happens in memory; the file on disk is
    only read. A visible, filled-in field that still has no appearance
    raises, so its page shows as failed rather than without the field."""
    import io
    import pikepdf
    with pikepdf.open(str(ref.source)) as pdf:
        for i in reversed(range(len(pdf.pages))):
            if i != ref.page:
                del pdf.pages[i]
        pdf.generate_appearance_streams()
        _select_button_states(pdf.pages[0])
        missing = _undrawable_filled_fields(pdf.pages[0])
        if missing:
            raise ValueError(f"{missing} filled-in form field(s) on the page "
                             f"have no appearance to draw")
        pdf.flatten_annotations("screen")
        out = io.BytesIO()
        pdf.save(out)
    return out.getvalue()


def _render_pdf_page(ref: PageRef) -> QImage:
    """The whole PDF page, annotations and form fields included, on
    white paper.

    A form page is flattened first, here on the calling thread. On a page
    loader's worker the render itself goes to the loader's render lane
    (the worker waits without the interpreter lock); anywhere else, or
    when the lane refuses, it runs here under _QT_PDF_LANE. The same
    document, size, options and white paper either way."""
    data = _flattened_form_page(ref) if ref.kind == KIND_PDF_FORM else None
    lane = getattr(_pdf_context, "lane", None)
    page = None
    if lane is not None:
        page = lane.render(ref, data, getattr(_pdf_context, "stale", None))
    if page is None:
        page = _render_inline(ref, data)
    if page.isNull():
        raise ValueError("Qt PDF couldn't render the page")
    return _on_white(page)


def _render_inline(ref: PageRef, data: Optional[bytes]) -> QImage:
    """Render on this thread. A form page (its flattened bytes in *data*)
    is page 0 of its one-page copy."""
    with _QT_PDF_LANE:
        doc = buf = None
        try:
            if data is not None:
                buf = _pdf_buffer(data)
                doc, index = _open_qt_pdf(buf), 0
            else:
                doc, index = _open_qt_pdf(ref.source), ref.page
            size = _page_render_size(ref, doc, index)
            return doc.render(index, QSize(*size), _render_options())
        finally:
            if doc is not None:
                _destroy_qt_pdf(doc)
            if buf is not None:
                _drop_buffer(buf)


def _page_render_size(ref_or_size, doc, index: int) -> Tuple[int, int]:
    """The size the index found (a PageRef, or a (width, height) pair),
    else the page's size read from *doc*."""
    if isinstance(ref_or_size, PageRef):
        size = (ref_or_size.width, ref_or_size.height)
    else:
        size = ref_or_size or (0, 0)
    if size[0] and size[1]:
        return size
    return _render_size(doc, index)


def _on_white(page: QImage) -> QImage:
    """Qt PDF leaves every part of the page nothing paints transparent."""
    img = QImage(page.size(), QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.white)
    painter = QPainter(img)
    painter.drawImage(0, 0, page)
    painter.end()
    return img


def _read_image(device) -> QImage:
    """The image on *device* (a file name or an open QIODevice), refused
    before decoding when its header declares more than the pixel limit.
    A null image when its leading bytes name no format Qt reads."""
    reader = pinned_reader(device)
    if reader is None:
        return QImage()
    size = reader.size()
    if size.isValid():
        check_image_size(size.width(), size.height())
    return reader.read()


def _same_file(record: _HeldPdf) -> bool:
    """True while *record*'s file still has the signature it was indexed
    with (False too when it can't be read any more)."""
    try:
        return _file_signature(record.path) == record.signature
    except OSError:
        return False


def _copy_held_jpeg(record: _HeldPdf, ref: PageRef) -> Optional[bytes]:
    """The page's stored JPEG bytes from *record*'s document, copied
    under its access lock; None when the stream is not a plain JPEG, is
    over the pixel limit, or anything fails. Only bytes leave: every
    pikepdf object (and any exception, with its frames) is dropped before
    the lock is released, so none can outlive the document's close."""
    import pikepdf
    with record.access:
        raw = image = None
        try:
            raw = record.pdf.pages[ref.page].images[ref.member]
            width = int(raw.get("/Width", 0))
            height = int(raw.get("/Height", 0))
            if exceeds_pixel_limit(width, height):
                return None
            image = pikepdf.PdfImage(raw)
            if not _is_plain_jpeg(image):
                return None
            return bytes(raw.read_raw_bytes())
        except Exception as e:
            # The message only: a kept log record must not hold the
            # exception, whose frames reference pikepdf objects.
            logger.debug("Reader page %s (%s) from the kept document: %s",
                         ref.source, ref.member or ref.page, str(e))
            return None
        finally:
            raw = image = None


def _decode_held_pdf(ref: PageRef) -> Optional[QImage]:
    """The page from the chapter's kept document (S-4), or None for the
    per-page path: no document kept for this file, the file changed since
    the index (checked before and after copying the bytes), not a plain
    JPEG stream, over the pixel limit, or any error. Only the stored
    bytes are copied, under the document's lock (_copy_held_jpeg); the
    JPEG is read outside it and after the lease, exactly as
    _decode_pdf_image reads it."""
    files = getattr(_pdf_context, "files", None)
    if files is None:
        return None
    with files.lease_pdf(ref.source) as record:
        if record is None:
            return None
        if not _same_file(record):
            files.drop_pdf(record)
            return None
        data = _copy_held_jpeg(record, ref)
        if data is None:
            return None
        if not _same_file(record):
            files.drop_pdf(record)
            return None
    # From here on only immutable bytes: the document may close meanwhile.
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    try:
        img = _read_image(buf)
    except Exception as e:
        logger.debug("Reader page %s (%s) from the kept document: %s",
                     ref.source, ref.member or ref.page, e)
        return None
    finally:
        buf.close()
    return None if img.isNull() else img


def _decode(ref: PageRef) -> QImage:
    if ref.kind == KIND_ZIP:
        with zipfile.ZipFile(ref.source, "r") as zf:
            data = _read_member(zf, ref.member)
        buf = QBuffer()
        buf.setData(QByteArray(data))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        try:
            return _read_image(buf)
        finally:
            buf.close()
    if ref.kind == KIND_IMAGE:
        return _read_image(str(ref.source))
    if ref.kind == KIND_PDF_PIKEPDF:
        img = _decode_held_pdf(ref)
        if img is not None:
            return img
        import pikepdf
        with pikepdf.open(str(ref.source)) as pdf:
            return _decode_pdf_image(pdf.pages[ref.page].images[ref.member])
    if ref.kind in _RENDERED_PDF_KINDS:
        return _render_pdf_page(ref)
    return QImage()


# Why the last decode on this thread failed: "too_large" when the image
# declared more than the pixel limit or its archive member declared more
# bytes than the member limit, else "failed". Per thread, since decodes
# run on the loader's workers.
_decode_failure = threading.local()

DECODE_OK = "ok"
DECODE_FAILED = "failed"
DECODE_TOO_LARGE = "too_large"


def decode_failure_reason() -> str:
    """Reason of the last failed decode on the calling thread."""
    return getattr(_decode_failure, "reason", DECODE_FAILED)


def decode_page(ref: PageRef) -> QImage:
    """Decode one page at full resolution. Null image on failure, which
    is logged as a warning with its cause.

    Each call opens and closes its own handle, so concurrent decodes never
    share a file object and no handle outlives the call."""
    where = ref.member or ref.page
    _decode_failure.reason = DECODE_FAILED
    try:
        img = _decode(ref)
    except _RenderAbandoned:
        # Its page is no longer wanted (the reader moved on or closed);
        # the result is dropped anyway. Not a failure worth a warning.
        logger.debug("Reader page %s (%s) was not rendered: no longer "
                     "wanted", ref.source, where)
        return QImage()
    except Exception as e:
        if isinstance(e, (ImageTooLargeError, MemberTooLarge)):
            _decode_failure.reason = DECODE_TOO_LARGE
        logger.warning("Couldn't decode reader page %s (%s): %s",
                       ref.source, where, e)
        logger.debug("Reader page decode traceback", exc_info=True)
        return QImage()
    if img.isNull():
        logger.warning("Couldn't decode reader page %s (%s): not a "
                       "readable image", ref.source, where)
    return img


def scale_page(img: QImage, ref: PageRef, target_w: int,
               target_h: int) -> QImage:
    """Smooth-scale a decoded page to the size the reader laid it out at.

    The reader computes that size from the page's header size, so when
    the decoded image has exactly that size it is scaled to the target
    exactly, and the pixmap matches its placeholder pixel for pixel. An
    image of another size (no usable header, or one the decoder turned)
    is fitted inside the target instead of stretched; the reader then
    lays the page out again at its real shape."""
    target_w, target_h = max(1, target_w), max(1, target_h)
    if (img.width(), img.height()) == (target_w, target_h):
        return img
    exact = (img.width(), img.height()) == (ref.width, ref.height)
    mode = (Qt.AspectRatioMode.IgnoreAspectRatio if exact
            else Qt.AspectRatioMode.KeepAspectRatio)
    return img.scaled(target_w, target_h, mode,
                      Qt.TransformationMode.SmoothTransformation)


def render_page(ref: PageRef, target_w: int,
                target_h: int) -> Tuple[QImage, Tuple[int, int]]:
    """Decode one page and scale it to *target_w* x *target_h* for
    display. Returns the scaled image (null on failure) and the decoded
    natural size ((0, 0) on failure). Thread-safe."""
    img = decode_page(ref)
    if img.isNull():
        return img, (0, 0)
    natural = (img.width(), img.height())
    return scale_page(img, ref, target_w, target_h), natural


# ── Render lane: whole-page PDF renders off the interpreter lock ─────────
# Qt PDF's QPdfPageRenderer in MultiThreaded mode renders on a Qt thread
# of its own that runs no Python, so the render never holds the
# interpreter lock. It lives on a host QThread of the lane (its results
# are delivered there, never through the GUI's event loop, so a removal
# waiting on the GUI thread still sees the render end). One document and
# one render at a time; Qt PDF renders one at a time anyway.

LANE_THREAD_NAME = "memanga-pdf-lane"
# PageLoader.shutdown waits this long for a render in flight; past it the
# lane is waited for at interpreter exit (_stop_lanes_at_exit).
LANE_JOIN_S = 2.0
# A worker waiting for its render checks this often whether the lane's
# thread has ended without answering.
LANE_WAIT_SLICE_S = 0.25


class _RenderAbandoned(Exception):
    """A lane render that was not done because its page is no longer
    wanted (stale, or the lane closed). Never a visible failure."""


class _RenderJob:
    """One page for the lane. *path* or *data* (a form page's flattened
    one-page PDF); *size* (0, 0) means read it from the document."""

    def __init__(self, path: Optional[Path], data: Optional[bytes],
                 page: int, size: Tuple[int, int],
                 stale: Optional[Callable[[], bool]]):
        self.path = path
        self.data = data
        self.page = page
        self.size = size
        self._stale = stale
        self.done = threading.Event()
        self.image: Optional[QImage] = None
        self.error: Optional[str] = None
        self.abandoned = False
        self.refused = False  # its lane retired: the worker renders it

    def is_stale(self) -> bool:
        if self._stale is None:
            return False
        try:
            return bool(self._stale())
        except Exception:
            return False


# Every lane whose host thread may still run, held until a wait() has
# seen it finish: a running QThread must never be destroyed, and nothing
# else may be what keeps it alive (the reader and its loader are gone
# before any exit hook runs).
_lanes: List["PdfRenderLane"] = []
_lanes_guard = threading.Lock()
_lanes_exit_hook = False


def live_lanes() -> Tuple["PdfRenderLane", ...]:
    """The lanes whose host thread has not been seen to finish."""
    with _lanes_guard:
        return tuple(_lanes)


def _keep_lane(lane: "PdfRenderLane"):
    global _lanes_exit_hook
    with _lanes_guard:
        _lanes.append(lane)
        install, _lanes_exit_hook = not _lanes_exit_hook, True
    if install:
        # Before the interpreter joins its threads (the decode pool's
        # workers may be waiting for a lane) and before Qt's own exit
        # cleanup, as concurrent.futures does; plain atexit otherwise.
        register = getattr(threading, "_register_atexit", atexit.register)
        try:
            register(_stop_lanes_at_exit)
        except RuntimeError:  # the interpreter is already shutting down
            atexit.register(_stop_lanes_at_exit)


def _forget_lane(lane: "PdfRenderLane"):
    with _lanes_guard:
        if lane in _lanes:
            _lanes.remove(lane)


def _stop_lanes_at_exit():
    """Exit backstop: close every lane still running and wait for it, as
    the decode pool's own exit join waits for a render in flight. Only the
    app's limit on its exit (``memanga.gui.exit_limit``) ends that wait."""
    for lane in live_lanes():
        lane.close()
        lane.join(None)


def _new_pdf_renderer():
    """The lane's page renderer, made on the GUI thread (module notes)."""
    from PySide6.QtPdf import QPdfPageRenderer
    return QPdfPageRenderer()


class _LaneBridge(QObject):
    """Runs on the lane's host thread: takes jobs, opens each document,
    asks the renderer and finishes the job when the result arrives.
    Every accepted job is finished exactly once, and no exception leaves
    a slot."""

    wake = Signal()

    def __init__(self, lane: "PdfRenderLane"):
        super().__init__()
        self._lane = lane
        self._renderer = None
        self._active: Optional[_RenderJob] = None
        self._doc = None
        self._buf = None
        self._request_id = 0
        self._last_id = 0
        self._holds_lane = False
        # Queued even when emitted on the host itself: the next job never
        # starts inside the renderer's own signal.
        self.wake.connect(self._pump, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def _pump(self):
        try:
            while self._active is None:
                job = self._lane._take()
                if job is None:
                    if self._lane.closed:
                        self._teardown()
                    return
                if self._lane.closed or job.is_stale():
                    # Never opened: the file is not touched.
                    self._lane._finish(job, abandoned=True)
                    continue
                self._start(job)
        except BaseException as e:
            logger.error("Reader PDF render lane failed (%s)",
                         type(e).__name__)
            self._end_active(error="Qt PDF render lane failed")

    def _start(self, job: _RenderJob):
        self._active = job
        try:
            _QT_PDF_LANE.acquire()
            self._holds_lane = True
            if job.data is not None:
                self._buf = _pdf_buffer(job.data)
                self._doc = _open_qt_pdf(self._buf)
            else:
                self._doc = _open_qt_pdf(job.path)
            size = _page_render_size(job.size, self._doc, job.page)
            self._renderer.setDocument(self._doc)
            request_id = self._renderer.requestPage(
                job.page, QSize(*size), _render_options())
            if request_id and request_id <= self._last_id:
                # An earlier request with the same page, size and options
                # is still pending in the renderer and was never answered:
                # this one would never be rendered. The renderer goes, the
                # lane retires: later pages render on the decode workers.
                self._lane._count("rebuilt")
                self._drop_renderer()
                self._lane._retire()
                raise ValueError("Qt PDF render request was not taken")
            if not request_id:
                raise ValueError("Qt PDF render request was not taken")
            self._last_id = self._request_id = request_id
            self._lane._count("requested")
        except Exception as e:
            self._end_active(error=str(e) or type(e).__name__)

    def _on_rendered(self, page, size, image, options, request_id):
        try:
            if self._active is None or request_id != self._request_id:
                return
            self._lane._count("rendered")
            self._end_active(image=QImage(image))
        except BaseException as e:
            logger.error("Reader PDF render lane failed (%s)",
                         type(e).__name__)
            self._end_active(error="Qt PDF render lane failed")
        finally:
            self.wake.emit()

    def _end_active(self, image: Optional[QImage] = None,
                    error: Optional[str] = None):
        """Finish the active job: its document destroyed and the lane lock
        released first, so the file is closed before its worker leaves
        FilesInUse.using()."""
        job, self._active = self._active, None
        self._request_id = 0
        try:
            self._release_document()
        except BaseException as e:
            # The document and buffer are gone (_release_document); the
            # job fails all the same.
            logger.error("Reader PDF render lane: releasing the document "
                         "failed (%s)", type(e).__name__)
            if image is not None or error is None:
                image, error = None, "Qt PDF render lane failed"
        finally:
            try:
                if self._holds_lane:
                    self._holds_lane = False
                    _QT_PDF_LANE.release()
            finally:
                # Even when releasing the lock raises (that error goes
                # on to the slot's handler), the worker is woken.
                if job is not None:
                    self._lane._finish(job, image=image, error=error)

    def _release_document(self):
        """Detach, then destroy the document, then drop its buffer, on
        every path: whatever detaching raises still propagates (the
        caller fails the job), but only after the document is destroyed
        and the buffer dropped, in that order, under the lane lock."""
        doc, self._doc = self._doc, None
        buf, self._buf = self._buf, None
        try:
            if doc is not None and self._renderer is not None:
                try:
                    self._renderer.setDocument(None)
                except (TypeError, ValueError):
                    # Destroying the document clears the renderer's
                    # pointers to it as well.
                    pass
        finally:
            try:
                if doc is not None:
                    _destroy_qt_pdf(doc)
            finally:
                if buf is not None:
                    _drop_buffer(buf)

    def _drop_renderer(self):
        renderer, self._renderer = self._renderer, None
        self._last_id = 0
        if renderer is not None:
            # Its destructor stops and waits for its own (idle) thread.
            shiboken6.delete(renderer)

    def _teardown(self):
        """Closed and idle: the renderer goes, then the host thread."""
        try:
            self._drop_renderer()
        finally:
            self.thread().quit()


class PdfRenderLane:
    """Whole-page PDF renders for one page loader, on Qt PDF's page
    renderer, so no Python thread holds the interpreter lock while a page
    renders. Made on the GUI thread; render() is called by decode
    workers, which wait for their page without the interpreter lock.

    The host thread and the bridge have no parent and are kept in a
    module registry until a wait() has seen the thread finish."""

    def __init__(self):
        from PySide6.QtPdf import QPdfPageRenderer
        app = QCoreApplication.instance()
        if app is None or (shiboken6.getCppPointer(QThread.currentThread())
                           != shiboken6.getCppPointer(app.thread())):
            raise RuntimeError("the PDF render lane is made on the GUI thread")
        self._jobs: deque = deque()
        self._jobs_lock = threading.Lock()
        self._closed = self._retired = False
        self._stats = dict.fromkeys(
            ("submitted", "requested", "rendered", "finished", "failed",
             "abandoned", "rebuilt"), 0)
        thread = QThread()
        thread.setObjectName(LANE_THREAD_NAME)
        bridge = _LaneBridge(self)
        # Made and connected here, then handed over (module notes).
        renderer = _new_pdf_renderer()
        renderer.setRenderMode(QPdfPageRenderer.RenderMode.MultiThreaded)
        renderer.pageRendered.connect(bridge._on_rendered)
        bridge._renderer = renderer
        bridge.moveToThread(thread)
        renderer.moveToThread(thread)
        self._thread = thread
        self._bridge = bridge
        thread.start()
        if not thread.isRunning():
            raise RuntimeError("the PDF render thread did not start")
        _keep_lane(self)

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def retired(self) -> bool:
        return self._retired

    @property
    def thread(self) -> QThread:
        return self._thread

    def stats(self) -> Dict[str, int]:
        """Counts of jobs submitted, renders requested and delivered, and
        jobs finished, failed, abandoned; renderers dropped (it retired;
        the loader replaces it with the next chapter)."""
        with self._jobs_lock:
            return dict(self._stats)

    def queued(self) -> int:
        """Jobs waiting behind the one being rendered."""
        with self._jobs_lock:
            return len(self._jobs)

    def render(self, ref: PageRef, data: Optional[bytes],
               stale: Optional[Callable[[], bool]]) -> Optional[QImage]:
        """Render *ref* (a form page's flattened bytes in *data*) and wait.
        None when the lane takes no more jobs (the caller renders on its
        own). Raises ValueError for a failed render, _RenderAbandoned when
        the page is no longer wanted."""
        job = _RenderJob(None if data is not None else Path(ref.source),
                         data, 0 if data is not None else ref.page,
                         (ref.width, ref.height), stale)
        taken = self._submit(job)
        while taken and not job.done.wait(LANE_WAIT_SLICE_S):
            if self._thread.isFinished():
                # Nobody is left to answer it.
                self._finish(job, error="Qt PDF render lane stopped",
                             abandoned=job.is_stale())
        if not taken or job.refused:
            if job.is_stale():
                raise _RenderAbandoned()
            return None
        if job.abandoned:
            raise _RenderAbandoned()
        if job.error is not None:
            raise ValueError(job.error)
        return job.image if job.image is not None else QImage()

    def close(self):
        """No more jobs: queued ones are finished as abandoned, and the
        host thread ends after the render in flight. Any thread."""
        with self._jobs_lock:
            if self._closed:
                return
            self._closed = True
        self._wake()

    def join(self, timeout: Optional[float]) -> bool:
        """Wait for the host thread to finish (without limit when
        *timeout* is None), releasing the interpreter lock. True when it
        has; the lane then leaves the registry."""
        if timeout is None:
            done = self._thread.wait()
        else:
            done = self._thread.wait(max(0, int(timeout * 1000)))
        if done:
            _forget_lane(self)
        return done

    def _submit(self, job: _RenderJob) -> bool:
        with self._jobs_lock:
            if self._closed or self._retired or self._thread.isFinished():
                return False
            self._jobs.append(job)
            self._stats["submitted"] += 1
        self._wake()
        return True

    def _retire(self):
        """No more jobs; queued ones are refused (their workers render).
        Said once in the log."""
        with self._jobs_lock:
            if self._retired:
                return
            self._retired = True
            while self._jobs:
                job = self._jobs.popleft()
                job.refused = True
                job.done.set()
        logger.warning("Reader PDF render lane retired: whole PDF pages "
                       "render on the decode threads until the next chapter")

    def _wake(self):
        try:
            self._bridge.wake.emit()
        except RuntimeError:
            pass  # bridge gone with its finished thread

    def _take(self) -> Optional[_RenderJob]:
        with self._jobs_lock:
            return self._jobs.popleft() if self._jobs else None

    def _count(self, key: str):
        with self._jobs_lock:
            self._stats[key] += 1

    def _finish(self, job: _RenderJob, image: Optional[QImage] = None,
                error: Optional[str] = None, abandoned: bool = False):
        """Record *job*'s outcome and wake its worker, once."""
        with self._jobs_lock:
            if job.done.is_set():
                return
            job.image, job.error, job.abandoned = image, error, abandoned
            key = ("abandoned" if abandoned
                   else "failed" if error is not None else "finished")
            self._stats[key] += 1
            job.done.set()


def _new_render_lane() -> PdfRenderLane:
    return PdfRenderLane()


# ── Bounded cache (GUI thread) ───────────────────────────────────────────


def pixmap_bytes(pixmap: QPixmap) -> int:
    return pixmap.width() * pixmap.height() * max(1, pixmap.depth()) // 8


class PixmapCache:
    """LRU of scaled page pixmaps with a byte budget. GUI thread only.

    The newest entry is always kept, even when it alone exceeds the
    budget, so the page being read can never be evicted by itself."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes
        self._items: "OrderedDict[tuple, QPixmap]" = OrderedDict()
        self._bytes = 0

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key) -> bool:
        return key in self._items

    @property
    def total_bytes(self) -> int:
        return self._bytes

    def latest_for(self, page: int) -> Optional[QPixmap]:
        """The most recently used pixmap of *page* at any size (for a
        preview), without changing the recency order."""
        for key in reversed(self._items):
            if key[0] == page:
                return self._items[key]
        return None

    def keys(self) -> List[tuple]:
        return list(self._items)

    def get(self, key) -> Optional[QPixmap]:
        pixmap = self._items.get(key)
        if pixmap is not None:
            self._items.move_to_end(key)
        return pixmap

    def put(self, key, pixmap: QPixmap):
        old = self._items.pop(key, None)
        if old is not None:
            self._bytes -= pixmap_bytes(old)
        self._items[key] = pixmap
        self._bytes += pixmap_bytes(pixmap)
        while self._bytes > self.max_bytes and len(self._items) > 1:
            _, evicted = self._items.popitem(last=False)
            self._bytes -= pixmap_bytes(evicted)

    def clear(self):
        self._items.clear()
        self._bytes = 0


# ── Worker pools ─────────────────────────────────────────────────────────


class FilesInUse:
    """Chapter files (and image folders) a worker may have open, counted
    per path, so the reader can wait until none still reads a chapter it
    is about to remove (remove-after-read). Shared by the page loader and
    the chapter indexer; thread-safe.

    It also keeps the open chapter's pikepdf document when its index
    hands it over (S-4): at most one, only for the path the indexer was
    last asked for (allow_pdf), until the page loader's reset retires it.
    A kept document counts as a use of its file, so a removal waits for
    it like for a decode."""

    def __init__(self):
        self._idle = threading.Condition()
        self._running: Dict[Path, int] = {}
        # The chapter a document may be kept for, and the kept one.
        self._pdf_path: Optional[Path] = None
        self._held: Optional[_HeldPdf] = None

    def allow_pdf(self, path: Path):
        """The chapter being opened: its index may hand its document
        over. GUI thread (ChapterIndexer.request)."""
        with self._idle:
            self._pdf_path = Path(path)

    def park_pdf(self, path: Path, pdf, signature) -> bool:
        """Keep *pdf*, the index's open document of *path*. False when
        *path* is not the allowed chapter or a document is already kept;
        the caller then closes its own."""
        with self._idle:
            if self._pdf_path != path or self._held is not None:
                return False
            self._held = _HeldPdf(path, pdf, signature)
            return True

    @contextmanager
    def lease_pdf(self, path: Path):
        """The kept document of *path*, held open for the block, or None
        (none kept for it, or retired). Decode workers, inside using()."""
        with self._idle:
            record = self._held
            if record is None or record.path != path or record.retired:
                record = None
            else:
                record.leases += 1
        try:
            yield record
        finally:
            if record is not None:
                with self._idle:
                    record.leases -= 1
                    close = (record.retired and record.leases == 0
                             and not record.closed)
                    if close:
                        record.closed = True
                if close:
                    _close_held(record)

    def retire_pdf(self):
        """The reader lets go of its chapter (PageLoader.reset): no
        document is kept or accepted any more. The kept one closes now, or
        when its last lease ends. GUI thread."""
        with self._idle:
            self._pdf_path = None
            record, self._held = self._held, None
            close = False
            if record is not None:
                record.retired = True
                close = record.leases == 0 and not record.closed
                if close:
                    record.closed = True
        if close:
            _close_held(record)

    def drop_pdf(self, record: _HeldPdf):
        """Stop using *record* (its file changed): it leaves the slot if
        it is still there and closes at its last lease. Only *record* is
        touched, never a newer one."""
        with self._idle:
            if self._held is record:
                self._held = None
            record.retired = True
            close = record.leases == 0 and not record.closed
            if close:
                record.closed = True
        if close:
            _close_held(record)

    @contextmanager
    def using(self, path: Path):
        with self._idle:
            self._running[path] = self._running.get(path, 0) + 1
        try:
            yield
        finally:
            with self._idle:
                left = self._running[path] - 1
                if left:
                    self._running[path] = left
                else:
                    del self._running[path]
                self._idle.notify_all()

    def wait_idle(self, timeout: float,
                  path: Optional[Path] = None) -> bool:
        """Block until no worker uses *path* (any path when None), or
        *timeout* seconds pass. A file inside a folder counts for the
        folder. True when idle."""
        with self._idle:
            return self._idle.wait_for(lambda: not self._busy_with(path),
                                       timeout)

    def _busy_with(self, path: Optional[Path]) -> bool:
        # Caller holds self._idle. A kept document counts as a use of its
        # file, so a missed retire can only delay a removal (fail closed).
        held = self._held.path if self._held is not None else None
        if path is None:
            return bool(self._running) or held is not None
        sources = list(self._running)
        if held is not None:
            sources.append(held)
        return any(source == path or path in source.parents
                   for source in sources)


class PageLoader(QObject):
    """Decodes pages on worker threads and reports back on the GUI thread.

    Every chapter load calls reset(), which starts a new token: queued jobs
    are cancelled, running ones skip their work or have their result
    dropped by finish(). The pending map is GUI-thread state; workers only
    read the token."""

    # token, page index, target width, target height, decoded natural
    # width and height ((0, 0) = failed), scaled image (null = failed),
    # and the outcome: DECODE_OK, DECODE_FAILED or DECODE_TOO_LARGE.
    page_ready = Signal(int, int, int, int, int, int, QImage, str)

    def __init__(self, parent=None, max_workers: int = 2,
                 files: Optional[FilesInUse] = None):
        super().__init__(parent)
        warm_image_loader()  # GUI thread, before the pool (module notes)
        self._max_workers = max_workers
        self._executor: Optional[ThreadPoolExecutor] = None
        self._token = 0
        self._closed = False
        self._pending: Dict[tuple, Future] = {}
        self._lock = threading.Lock()
        # Jobs inside _run per source file, so a caller can wait until no
        # worker still has a chapter file open (remove-after-read). The
        # reader shares this with its chapter indexer.
        self._files = files if files is not None else FilesInUse()
        # Whole-page PDF renders, made with the first such request. When
        # it can't start, pages render on the workers as before. A retired
        # lane is replaced with the next chapter (reset()).
        self._lane: Optional[PdfRenderLane] = None
        self._lane_failed = False
        # Retired lanes replaced by reset(), kept until shutdown(): a decode
        # worker of the left chapter may still hold one.
        self._old_lanes: List[PdfRenderLane] = []

    @property
    def token(self) -> int:
        return self._token

    def has_pending(self) -> bool:
        return bool(self._pending)

    def is_pending(self, key: tuple) -> bool:
        return key in self._pending

    def reset(self) -> int:
        """Forget the current chapter's work and start a new token. The
        chapter's kept PDF document is let go (closed now, or when the
        last decode using it ends), before any removal wait. A retired
        render lane is closed; the next whole-page request makes a new
        one."""
        self._token += 1
        for future in self._pending.values():
            future.cancel()
        self._pending.clear()
        self._files.retire_pdf()
        self._replace_retired_lane()
        return self._token

    def request(self, index: int, ref: PageRef, target_w: int,
                target_h: int) -> bool:
        """Queue a page at a display size unless it is already pending.
        GUI thread only."""
        key = (index, target_w, target_h)
        if self._closed or key in self._pending:
            return False
        if ref.kind in _RENDERED_PDF_KINDS:
            self._ensure_lane()
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers,
                    thread_name_prefix="memanga-reader")
            executor = self._executor
        try:
            future = executor.submit(self._run, self._token, index, ref,
                                     target_w, target_h)
        except RuntimeError:
            return False  # pool shut down (app closing)
        self._pending[key] = future
        return True

    def cancel_outside(self, wanted: Iterable[tuple]):
        """Cancel queued jobs whose key is not in *wanted*. Jobs already
        running finish; their result still lands in the cache."""
        wanted = set(wanted)
        for key in [k for k in self._pending if k not in wanted]:
            if self._pending[key].cancel():
                del self._pending[key]

    def finish(self, token: int, key: tuple) -> bool:
        """Record a delivered result. False when it is stale."""
        if token != self._token:
            return False
        self._pending.pop(key, None)
        return True

    def wait_idle(self, timeout: float,
                  path: Optional[Path] = None) -> bool:
        """Block until no job is running, or *timeout* seconds pass; with
        *path*, only jobs reading that file (or an image inside that
        folder) count. A timeout of 0 just checks. Call after reset():
        jobs starting later see the stale token and never open their
        file. True when idle. With a shared FilesInUse, jobs of the
        chapter indexer count as well (call after its cancel())."""
        return self._files.wait_idle(timeout, path)

    def shutdown(self):
        """No more work. A render in flight on the lanes is waited for, up
        to LANE_JOIN_S, so a removal wait that follows finds it done;
        past that the lanes are waited for at interpreter exit."""
        self._closed = True
        self.reset()
        with self._lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        lanes, self._old_lanes = self._old_lanes, []
        lane, self._lane = self._lane, None
        if lane is not None:
            lanes.append(lane)
        for lane in lanes:
            lane.close()
        # One budget for all lanes: the first gets all of it, each next
        # one what is left.
        budget = LANE_JOIN_S
        for lane in lanes:
            started = time.monotonic()
            lane.join(budget)
            budget = max(0.0, budget - (time.monotonic() - started))

    def _replace_retired_lane(self):
        """GUI thread; never waits. The old lane's host thread ends on
        its own; shutdown() or the exit hook waits for it."""
        for old in self._old_lanes:
            old.join(0)  # finished: out of the registry
        lane = self._lane
        if lane is not None and lane.retired:
            self._lane = None
            lane.close()
            self._old_lanes.append(lane)

    def _ensure_lane(self):
        """The render lane, made on the GUI thread with the first request
        for a rendered page."""
        if self._lane is not None or self._lane_failed:
            return
        try:
            self._lane = _new_render_lane()
        except Exception as e:
            self._lane_failed = True
            logger.warning("Whole PDF pages render on the reader's decode "
                           "threads: the render lane did not start (%s)",
                           type(e).__name__)

    def _stale(self, token: int) -> bool:
        return self._closed or token != self._token

    def _run(self, token: int, index: int, ref: PageRef, target_w: int,
             target_h: int):
        # Counted before the token check, so a job that passes the check
        # is visible to wait_idle() for as long as it may touch the file.
        with self._files.using(ref.source):
            self._render_and_emit(token, index, ref, target_w, target_h)

    def _render_and_emit(self, token: int, index: int, ref: PageRef,
                         target_w: int, target_h: int):
        lane = self._lane  # before the token check: this chapter's lane
        if self._closed or token != self._token:
            return
        _decode_failure.reason = DECODE_FAILED
        try:
            with _pdf_files(self._files, lane=lane,
                            stale=lambda: self._stale(token)):
                image, natural = render_page(ref, target_w, target_h)
        except Exception as e:
            logger.warning("Couldn't render reader page %s (%s): %s",
                           ref.source, ref.member or ref.page, e)
            logger.debug("Reader page render traceback", exc_info=True)
            image, natural = QImage(), (0, 0)
        if self._closed or token != self._token:
            return
        try:
            reason = (DECODE_OK if not image.isNull()
                      else decode_failure_reason())
            self.page_ready.emit(token, index, target_w, target_h,
                                 natural[0], natural[1], image, reason)
        except RuntimeError:
            pass  # loader deleted while the app was closing


@dataclass(eq=False)
class IndexJob:
    """One chapter index request. A worker fills in *pages* (None when
    the job was abandoned) and then sets *done*; the GUI thread reads
    *pages* only after that."""

    token: int
    path: Path
    is_folder: bool
    done: threading.Event = field(default_factory=threading.Event)
    pages: Optional[List[PageRef]] = None


class ChapterIndexer(QObject):
    """Indexes the chapter being opened on worker threads of its own, so
    a long chapter does not freeze the window, and a queue of page
    decodes never delays an open (nor an open a decode).

    One job is current at a time: every request() or cancel() starts a
    new token. A stale job stops between two pages, delivers nothing and
    logs nothing. Workers only read and build PageRefs (Qt image and PDF
    objects are created and dropped on the worker); the GUI thread hears
    of a finished job through indexed(token), a queued signal, and takes
    the pages from the job it holds. Every job counts in the shared
    FilesInUse while it may touch the chapter file, from before its
    token check, so remove-after-read waits for it like for a decode."""

    indexed = Signal(int)

    def __init__(self, files: FilesInUse, parent=None,
                 max_workers: int = 2):
        super().__init__(parent)
        warm_image_loader()  # GUI thread, before the pool (module notes)
        self._files = files
        self._max_workers = max_workers
        self._executor: Optional[ThreadPoolExecutor] = None
        self._lock = threading.Lock()
        self._token = 0
        self._closed = False
        self._queued: List[Future] = []

    @property
    def token(self) -> int:
        return self._token

    @property
    def closed(self) -> bool:
        return self._closed

    def request(self, path: Path, is_folder: bool) -> Optional[IndexJob]:
        """Start indexing *path*; every earlier job becomes stale. None
        once shut down. Raises RuntimeError when the pool refuses the
        job. GUI thread only."""
        if self._closed:
            return None
        self.cancel()
        job = IndexJob(self._token, Path(path), bool(is_folder))
        # Its index may hand an open PDF document to the page loader.
        self._files.allow_pdf(job.path)
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers,
                    thread_name_prefix="memanga-index")
            executor = self._executor
        future = executor.submit(self._run, job)
        self._queued.append(future)
        return job

    def cancel(self):
        """Make every job stale: a queued one never starts, a running one
        stops at its next page. GUI thread only."""
        self._token += 1
        for future in self._queued:
            future.cancel()
        self._queued.clear()

    def shutdown(self):
        """App close: no job delivers anything after this, and the pool
        is not waited for."""
        self._closed = True
        self.cancel()
        with self._lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def _stale(self, job: IndexJob) -> bool:
        return self._closed or job.token != self._token

    def _run(self, job: IndexJob):
        try:
            with self._files.using(job.path):
                if self._stale(job):
                    return  # the file is never opened
                try:
                    with _pdf_files(self._files):
                        pages = index_chapter(
                            job.path, job.is_folder,
                            cancelled=lambda: self._stale(job))
                except IndexCancelled:
                    return
                except Exception as e:
                    if self._stale(job):
                        return
                    logger.warning("Couldn't index chapter %s: %s",
                                   job.path, e)
                    logger.debug("Chapter index traceback", exc_info=True)
                    pages = []
                job.pages = pages
                job.done.set()
                if self._stale(job):
                    return
                try:
                    self.indexed.emit(job.token)
                except RuntimeError:
                    pass  # indexer deleted while the app was closing
        finally:
            job.done.set()
