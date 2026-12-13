// The reader's short notice (the view-model's `noticeText`): one line of
// 12.5 px ink text, padding 7 / 14, on sunk2 with a 1 px off border and
// radius 8, never wider than `maxWidth` (then elided). Shown while there
// is a text; it takes no focus and no pointer, and each new text is read
// out.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
    property real maxWidth: Infinity
    readonly property string text: vm.noticeText

    objectName: "readerNotice"
    visible: text !== ""
    width: Math.min(label.implicitWidth + 28, maxWidth)
    height: label.implicitHeight + 14
    radius: 8
    color: pal.sunk2
    border.color: pal.off
    border.width: 1

    Accessible.role: Accessible.StaticText
    Accessible.name: text

    onTextChanged: {
        if (text !== "")
            Accessible.announce(text)
    }

    Label {
        id: label

        objectName: "readerNoticeText"
        x: 14
        y: 7
        width: Math.max(0, root.width - 28)
        pal: root.pal
        text: root.text
        font: Theme.sans(12.5)
        tone: "ink"
        elide: Text.ElideRight
        Accessible.ignored: true
    }
}
