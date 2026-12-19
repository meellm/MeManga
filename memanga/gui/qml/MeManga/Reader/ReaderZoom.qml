// The reader bar's zoom group: "−" (30 x 28, radius 7, a 16 px ink2
// glyph), the zoom in Mono 12 px ink3 centred in 44 px, then "+". A
// button that cannot step further is disabled; one that loses `enabled`
// while focused hands the focus to the page.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Row {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
    // The page's key item (focus when a focused button is disabled).
    property Item keyTarget: null

    // A button that loses the focus because it was disabled (Qt takes
    // it away first, then reports the change) hands it to the page.
    function handOver(button) {
        if (!button.enabled && !button.activeFocus && keyTarget)
            keyTarget.forceActiveFocus(Qt.OtherFocusReason)
    }

    objectName: "readerZoom"
    spacing: 0

    ReaderBarButton {
        id: zoomOut

        objectName: "readerZoomOut"
        width: 30
        height: 28
        topPadding: 0
        bottomPadding: 0
        leftPadding: 0
        rightPadding: 0
        cornerRadius: 7
        vm: root.vm
        pal: root.pal
        glyph: "minus"
        enabled: root.vm.canZoomOut
        text: qsTr("Zoom out")
        toolTip: qsTr("Zoom out (−)")
        onClicked: root.vm.zoomOut()
        onActiveFocusChanged: root.handOver(zoomOut)

        contentItem: Item {
            Icon {
                objectName: "zoomGlyph"
                anchors.centerIn: parent
                pal: root.pal
                name: zoomOut.glyph
                size: 16
                tone: "ink2"
            }
        }
    }

    Item {
        objectName: "readerZoomLabel"
        width: 44
        height: 28

        Accessible.role: Accessible.StaticText
        Accessible.name: qsTr("Zoom")
        Accessible.description: root.vm.zoomText

        Mono {
            objectName: "readerZoomText"
            anchors.centerIn: parent
            pal: root.pal
            px: 12
            text: root.vm.zoomText
            Accessible.ignored: true
        }
    }

    ReaderBarButton {
        id: zoomIn

        objectName: "readerZoomIn"
        width: 30
        height: 28
        topPadding: 0
        bottomPadding: 0
        leftPadding: 0
        rightPadding: 0
        cornerRadius: 7
        vm: root.vm
        pal: root.pal
        glyph: "plus"
        enabled: root.vm.canZoomIn
        text: qsTr("Zoom in")
        toolTip: qsTr("Zoom in (+)")
        onClicked: root.vm.zoomIn()
        onActiveFocusChanged: root.handOver(zoomIn)

        contentItem: Item {
            Icon {
                objectName: "zoomGlyph"
                anchors.centerIn: parent
                pal: root.pal
                name: zoomIn.glyph
                size: 16
                tone: "ink2"
            }
        }
    }
}
