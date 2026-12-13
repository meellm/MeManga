"""Child process of test_image_lock_order.py (not a test module).

Usage: python image_lock_child.py <case> <folder>

The main thread holds every mutex of Qt's signal/slot pool, the way the
GUI thread holds two of them while a model reset fires a single-shot
connection, then waits without the interpreter lock while a second
thread runs one piece of image work (<case>: a read, a scale, a paint
or Qt PDF work; see _prepare). Output lines:

- "armed": the pool is held and the work starts;
- "done <json>": the work's result, from the second thread;
- "held": the work ended while the pool was still held;
  "timeout": it did not end within HOLD_S (it waited without the
  interpreter lock).

A read that waits for a pool mutex while it keeps the interpreter lock
never ends, and the main thread can't go on either: the parent kills the
process. That is the freeze this guards against.

Qt 6.11 internals, checked by the control case: the pool is 131 mutexes,
an object's mutex is number (address % 1048) // 8 (address: the low 32
bits of the object's address), and Qt calls a single-shot connection's
sender's disconnectNotify with that mutex held, which a Python override
turns into the next link of the chain.

Image and PDF files are written to <folder> (the test's tmp_path);
nothing else is written.
"""

from __future__ import annotations

import io
import json
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
# The repository instead of this folder, whose test helpers would shadow
# modules of the same name.
sys.path[0] = str(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Qt, Signal, Slot  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QImageReader  # noqa: E402

POOL = 131
HOLD_S = 15.0
SIZE = (30, 20)


def _pool_index(obj: QObject) -> int:
    address = shiboken6.getCppPointer(obj)[0] & 0xFFFFFFFF
    return (address % (POOL * 8)) // 8


class Link(QObject):
    """One mutex of the pool: firing its signal removes its single-shot
    connection, and Qt then calls disconnectNotify with its mutex held."""

    fire = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.then = None
        self.fire.connect(self.fired, Qt.ConnectionType.SingleShotConnection)

    @Slot()
    def fired(self) -> None:
        pass

    def disconnectNotify(self, signal) -> None:  # noqa: N802 (Qt's name)
        then, self.then = self.then, None
        if then is not None:
            then()


def _chain() -> tuple[list[Link], list[Link]]:
    """One link per pool mutex, in pool order, and the spare links (kept
    alive so no address is reused)."""
    found: dict[int, Link] = {}
    spare: list[Link] = []
    for _ in range(100_000):
        link = Link()
        index = _pool_index(link)
        if index in found:
            spare.append(link)
            continue
        found[index] = link
        if len(found) == POOL:
            return [found[i] for i in range(POOL)], spare
    print(f"pool not covered: {len(found)} of {POOL}", flush=True)
    os._exit(3)


def _encoded(fmt: str) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", SIZE, (200, 40, 40)).save(buf, fmt)
    return buf.getvalue()


def _size(image) -> list[int] | None:
    return None if image is None or image.isNull() else [image.width(), image.height()]


def _buffer(data: bytes) -> QBuffer:
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    return buf


def _filled(width: int, height: int, fmt) -> QImage:
    image = QImage(width, height, fmt)
    image.fill(QColor(200, 40, 40))
    return image


def _prepare(case: str, folder: Path):
    """The work of *case*, with its inputs made now (before the hold).

    A case named "<name>-cold" is <name> without the warm-up the
    application does on its GUI thread (image_readers.warm_image_loader):
    a control that must be stuck, proving the hold reaches that work.
    The "pdf-..." cases are Qt PDF work (see _pdf_work)."""
    from PIL import features

    from memanga.gui.quick.providers import cover_maths, image_readers
    from memanga.gui.quick.reader import page_files

    case, cold = case.removesuffix("-cold"), case.endswith("-cold")
    if not cold:
        image_readers.warm_image_loader()  # the call the application makes
    if case.startswith("pdf-"):
        return _pdf_work(case, folder, page_files)
    png = _encoded("PNG")
    if case == "scale":
        # Smooth scaling and conversions of page-sized images, threaded by
        # Qt's GUI thread pool (scale_page on the decode workers, fitted on
        # the cover workers; an RGB888 page comes from a PDF image).
        page = _filled(1000, 1500, QImage.Format.Format_RGB32)
        rgb = _filled(1000, 1500, QImage.Format.Format_RGB888)
        ref = page_files.PageRef(folder / "p.png", page_files.KIND_IMAGE,
                                 width=1000, height=1500)
        spec = cover_maths.CoverSpec("u", "0" * 32, 215, False, "", 120, 180, 0.0, 100)
        return lambda: {
            "page": _size(page_files.scale_page(page, ref, 400, 600)),
            "rgb": _size(page_files.scale_page(rgb, ref, 400, 600)),
            "converted": _size(rgb.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)),
            "cover": _size(cover_maths.fitted(page, spec)),
        }
    if case == "paint":
        # What the workers paint: a PDF page on white, a cover placeholder
        # (gradient, letter, rounded corners), its PNG file.
        page = _filled(800, 1200, QImage.Format.Format_ARGB32_Premultiplied)
        spec = cover_maths.CoverSpec("p", "", 215, False, "M", 120, 180, 8.0, 100)
        path = folder / "placeholder.png"

        def paint():
            placeholder = cover_maths.placeholder(spec)
            return {"white": _size(page_files._on_white(page)),
                    "placeholder": _size(placeholder),
                    "saved": placeholder.save(str(path), "PNG")}
        return paint
    if cold:
        raise SystemExit(f"no cold control for {case!r}")
    if case == "control":
        def control():
            # A reader that probes the content, as every reader once did.
            buf = _buffer(png)
            try:
                size = QImageReader(buf).size()
            finally:
                buf.close()
            return [size.width(), size.height()]
        return control
    if case == "index":
        readable = image_readers.readable_formats()
        names = {"jpeg": "JPEG", "png": "PNG", "gif": "GIF", "webp": "WEBP"}
        data = {name: _encoded(fmt) for name, fmt in names.items()
                if name in readable and (name != "webp" or features.check("webp"))}
        return lambda: {name: page_files._probe_bytes(raw) for name, raw in data.items()}
    if case == "decode":
        path = folder / "page.png"
        path.write_bytes(_encoded("JPEG"))  # misnamed on purpose

        def decode():
            buf = _buffer(png)
            try:
                from_buffer = _size(page_files._read_image(buf))
            finally:
                buf.close()
            return {"buffer": from_buffer, "file": _size(page_files._read_image(str(path)))}
        return decode
    if case == "cover":
        path = folder / ("0" * 32 + ".jpg")
        path.write_bytes(png)  # a PNG under the cache's .jpg name
        spec = cover_maths.CoverSpec("u", "0" * 32, 215, False, "", 120, 180, 0.0, 100)
        return lambda: {"cover": _size(cover_maths.read_scaled(str(path), spec))}
    raise SystemExit(f"unknown case {case!r}")


def _pdf_work(case: str, folder: Path, page_files):
    """Qt PDF work of the reader's threads on a one-page PDF made now
    (60 x 40 points; the refs name its page a whole-page render):

    - "pdf-renderer" (control, run as "pdf-renderer-cold"): the page
      renderer made off the GUI thread, as the lane's host thread once
      made it; it is kept, so only its construction can be stuck;
    - "pdf-index": the index workers' sizing of the page;
    - "pdf-inline": the decode workers' render, from the file and from a
      buffer (a form page's path);
    - "pdf-lane": the host thread's start of one job, on a lane made on
      this (the GUI) thread before the hold, as PageLoader._ensure_lane
      makes it. Called directly: a queued job would wait for its wake-up
      until the hold ends."""
    from PIL import Image
    path = folder / "page.pdf"
    Image.new("RGB", (60, 40), (200, 40, 40)).save(path, "PDF")
    ref = page_files.PageRef(path, page_files.KIND_PDF_RENDER, page=0, width=60, height=40)
    if case == "pdf-renderer":
        kept = []

        def make():
            kept.append(page_files._new_pdf_renderer())
            return {"made": len(kept)}
        return make
    if case == "pdf-index":
        def index():
            unsized = page_files.PageRef(path, page_files.KIND_PDF_RENDER, page=0)
            with page_files._QT_PDF_LANE:
                (sized,) = page_files._sized_pdf_pages(path, [unsized], None)
            return {"index": [sized.width, sized.height]}
        return index
    if case == "pdf-inline":
        data = path.read_bytes()
        return lambda: {"file": _size(page_files._render_inline(ref, None)),
                        "buffer": _size(page_files._render_inline(ref, data))}
    if case == "pdf-lane":
        lane = page_files.PdfRenderLane()
        job = page_files._RenderJob(path, None, 0, (60, 40), None)

        def start():
            lane._bridge._start(job)
            return {"requested": lane.stats()["requested"]}
        return start
    raise SystemExit(f"unknown case {case!r}")


def main() -> None:
    case, folder = sys.argv[1], Path(sys.argv[2])
    app = QGuiApplication([sys.argv[0]])
    read = _prepare(case, folder)
    links, spare = _chain()
    start, ended = threading.Event(), threading.Event()
    results: list[str] = []

    def worker() -> None:
        start.wait()
        try:
            results.append("done " + json.dumps(read()))
        except Exception as error:  # noqa: BLE001 (reported to the parent)
            results.append(f"error {type(error).__name__}: {error}")
        print(results[-1], flush=True)
        ended.set()

    def hold() -> None:
        print("armed", flush=True)
        start.set()
        print("held" if ended.wait(HOLD_S) else "timeout", flush=True)

    for link, following in zip(links, links[1:]):
        link.then = following.fire.emit
    links[-1].then = hold
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    links[0].fire.emit()
    thread.join(HOLD_S)
    sys.stdout.flush()
    # No teardown: the links, the spares and the application go with the
    # process.
    os._exit(0 if results and results[0].startswith("done ") else 4)


if __name__ == "__main__":
    main()
