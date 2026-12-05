"""
One reader page on screen.

The widget's size is the page's layout size; the pixmap it paints is the
decoded raster, which may be smaller (capped at the page's natural size
and a pixel budget) or of an older size while a sharper one is decoded.
It is always painted stretched to the widget with explicit source and
target rectangles, from the same pixmap the reader's cache holds: no
scaled copy is ever made on the GUI thread.

States: ``empty`` (placeholder with the page number), ``sharp`` (pixmap
at the current raster size), ``preview`` (a pixmap of another size,
stretched until the sharp one arrives), ``failed`` (message and a Retry
button) and ``too_large`` (message, no Retry: the page is over the pixel
limit and is never decoded).
"""

from typing import Tuple

from PySide6.QtCore import QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QPushButton, QWidget

from .. import theme as T

EMPTY = "empty"
SHARP = "sharp"
PREVIEW = "preview"
FAILED = "failed"
TOO_LARGE = "too_large"

# Space around a failure message, and between it and the Retry button.
MESSAGE_PAD = 16
BUTTON_GAP = 8


class PageWidget(QWidget):
    """A page slot of the reader. ``pixmap()`` and ``text()`` keep the
    meaning they had on the label it replaces: the pixels shown (a null
    pixmap when none) and the failure message (empty otherwise)."""

    retry_requested = Signal(int)

    def __init__(self, index: int, parent=None):
        super().__init__(parent)
        self._index = index
        self._pixmap = QPixmap()
        self._raster: Tuple[int, int] = (0, 0)
        self._state = EMPTY
        self._text = ""
        # The Retry button is made on the page's first failure: almost no
        # page ever shows one, and a long chapter has a widget per page.
        self._retry = None
        self.setAccessibleName(f"Page {index + 1}")
        self._describe()

    def _retry_now(self) -> QPushButton:
        """The Retry button, made (hidden) the first time it is needed."""
        if self._retry is None:
            retry = QPushButton("Retry", self)
            # Issue #396: controls take focus from Tab only, so a click
            # leaves the keys with the reader.
            retry.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            retry.setAccessibleName(f"Retry page {self._index + 1}")
            retry.setCursor(Qt.CursorShape.PointingHandCursor)
            retry.clicked.connect(
                lambda checked=False: self.retry_requested.emit(self._index))
            retry.hide()
            self._retry = retry
        return self._retry

    # ── State ─────────────────────────────────────────────────────────

    def index(self) -> int:
        return self._index

    def state(self) -> str:
        return self._state

    def raster(self) -> Tuple[int, int]:
        """The raster size this page is wanted at."""
        return self._raster

    def pixmap(self) -> QPixmap:
        return self._pixmap

    def text(self) -> str:
        return self._text

    def retry_button(self) -> QPushButton:
        """The page's Retry button (made on first use; hidden until the
        page fails)."""
        return self._retry_now()

    def has_retry_button(self) -> bool:
        """Whether the Retry button exists, without making it."""
        return self._retry is not None

    def set_raster(self, size: Tuple[int, int]):
        """The raster size wanted from now on. Pixels of another size
        stay on screen as a preview."""
        self._raster = (int(size[0]), int(size[1]))
        if self._state in (SHARP, PREVIEW):
            self._state = SHARP if self._is_sharp(self._pixmap) else PREVIEW
            self._describe()

    def set_pixmap(self, pixmap: QPixmap):
        """Show *pixmap* (shared with the cache, never copied): sharp when
        it has the wanted raster size, else a preview."""
        self._pixmap = pixmap
        self._text = ""
        if self._retry is not None:
            self._retry.hide()
        self._state = SHARP if self._is_sharp(pixmap) else PREVIEW
        self._describe()
        self.update()

    def release(self):
        """Drop the pixels (the page left the reading window)."""
        if self._state in (SHARP, PREVIEW):
            self._pixmap = QPixmap()
            self._state = EMPTY
            self._describe()
            self.update()

    def set_empty(self):
        """Back to the placeholder: no pixels, no message."""
        self._pixmap = QPixmap()
        self._text = ""
        if self._retry is not None:
            self._retry.hide()
        self._state = EMPTY
        self._describe()
        self.update()

    def show_failure(self, text: str, retryable: bool):
        """Show why the page is missing; *retryable* offers Retry."""
        self._pixmap = QPixmap()
        self._text = text
        self._state = FAILED if retryable else TOO_LARGE
        if retryable:
            self._retry_now().setVisible(True)
        elif self._retry is not None:
            self._retry.hide()
        self._place_retry()
        self._describe()
        self.update()

    def retry_height(self) -> int:
        """Room the Retry button needs below a message."""
        return self._retry_now().sizeHint().height() + BUTTON_GAP

    def retry_width(self) -> int:
        return self._retry_now().sizeHint().width()

    def _is_sharp(self, pixmap: QPixmap) -> bool:
        return (not pixmap.isNull()
                and (pixmap.width(), pixmap.height()) == self._raster)

    def _describe(self):
        descriptions = {
            EMPTY: "Loading",
            SHARP: "Shown",
            PREVIEW: "Shown, sharpening",
            FAILED: "Couldn't be loaded",
            TOO_LARGE: "Too large to show",
        }
        self.setAccessibleDescription(descriptions[self._state])

    # ── Painting ──────────────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_retry()

    def _place_retry(self):
        if self._retry is None:
            return
        hint = self._retry.sizeHint()
        self._retry.setGeometry(
            max(0, (self.width() - hint.width()) // 2),
            max(0, self.height() - hint.height() - MESSAGE_PAD // 2),
            hint.width(), hint.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            if not self._pixmap.isNull():
                # The raster is stretched to the layout size; with its
                # ratio left at 1.0 the source rectangle is in its pixels.
                painter.setRenderHint(
                    QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.drawPixmap(
                    QRectF(self.rect()), self._pixmap,
                    QRectF(0, 0, self._pixmap.width(),
                           self._pixmap.height()))
                return
            tokens = T.tokens()
            painter.fillRect(self.rect(), QColor(tokens["surfaces.bg_1"]))
            painter.setPen(QColor(T.FG_MUTED))
            if self._state in (FAILED, TOO_LARGE):
                bottom = (self.retry_height()
                          if self._state == FAILED else 0)
                area = QRect(MESSAGE_PAD // 2, MESSAGE_PAD // 2,
                             max(1, self.width() - MESSAGE_PAD),
                             max(1, self.height() - MESSAGE_PAD - bottom))
                painter.drawText(
                    area, (Qt.AlignmentFlag.AlignCenter.value
                           | Qt.TextFlag.TextWordWrap.value), self._text)
            else:
                painter.drawText(self.rect(),
                                 Qt.AlignmentFlag.AlignCenter.value,
                                 str(self._index + 1))
        finally:
            painter.end()
