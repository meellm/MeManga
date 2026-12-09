// A chapter button of the reader's top bar ("‹ Prev", "Next ›"): padding
// 6/11, radius 8, sans 13 px ink on sunk2 (line when hovered). The bar's
// key rule (ReaderBarButton).
import QtQuick
import MeManga.Controls
import MeManga.Theme

ReaderBarButton {
    id: root

    leftPadding: 11
    rightPadding: 11

    background: Rectangle {
        objectName: "chapterButtonFill"
        radius: root.cornerRadius
        color: root.hovered || root.down ? root.pal.line : root.pal.sunk2
    }

    contentItem: Label {
        objectName: "chapterButtonText"
        pal: root.pal
        text: root.text
        font: Theme.sans(13)
        tone: "ink"
        Accessible.ignored: true
    }
}
