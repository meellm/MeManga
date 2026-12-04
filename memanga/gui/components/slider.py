"""
JumpSlider: QSlider that jumps to the absolute clicked position.

A stock QSlider treats a click on the groove as a *page step*
(default 10). On short ranges like 1..8 a single page step saturates
at the minimum or maximum, so clicking only produces the
extremes. This subclass moves the handle to the clicked position
instead and grabs it there, so the press is a handle press: it emits
sliderPressed, a drag continues from it, and the release emits
sliderReleased, wherever between two steps the click landed.
"""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QSlider, QStyle, QStyleOptionSlider


class JumpSlider(QSlider):
    """QSlider whose groove clicks set the value at the click point."""

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None):
        super().__init__(orientation, parent)
        # Keep keyboard PageUp/PageDown sane on short ranges too.
        self.setPageStep(1)

    def _handle_rect(self):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        return opt, self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, opt,
            QStyle.SubControl.SC_SliderHandle, self,
        )

    def mousePressEvent(self, event):
        if (event.button() != Qt.MouseButton.LeftButton
                or self.minimum() == self.maximum()):
            super().mousePressEvent(event)
            return
        opt, handle = self._handle_rect()
        pos = event.position().toPoint()
        if handle.contains(pos):
            super().mousePressEvent(event)  # an ordinary handle grab
            return
        # The value under the pointer, the way QSlider maps a dragged
        # handle (the handle's centre on the pointer), so a drag that
        # follows the click continues from the same step.
        groove = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, opt,
            QStyle.SubControl.SC_SliderGroove, self,
        )
        if self.orientation() == Qt.Orientation.Horizontal:
            centre = handle.center().x() - handle.x()
            offset = pos.x() - centre - groove.x()
            span = groove.width() - handle.width()
        else:
            centre = handle.center().y() - handle.y()
            offset = pos.y() - centre - groove.y()
            span = groove.height() - handle.height()
        self.setSliderPosition(QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), offset, max(1, span),
            opt.upsideDown))
        self.triggerAction(QSlider.SliderAction.SliderMove)
        # The handle snapped to the nearest step, which need not be under
        # the pointer: QSlider would then take the press as a groove
        # press (a page step, never a slider-down). Press the handle
        # where it now is instead.
        _opt, handle = self._handle_rect()
        point = QPointF(handle.center())
        press = QMouseEvent(event.type(), point, self.mapToGlobal(point),
                            event.button(), event.buttons(),
                            event.modifiers())
        super().mousePressEvent(press)
        event.setAccepted(press.isAccepted())
