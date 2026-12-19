pragma ComponentBehavior: Bound
// Under the active rows: "Up next" (the waiting chapters) and one line per
// source that asked to wait; a stopped source has a "Resume" link. A 1 px
// line separates them from the rows above.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    property Scheme pal: Theme.palette
    required property DownloadsViewModel vm
    property bool separated: false
    readonly property string upNext: vm ? vm.upNext : ""
    readonly property var holds: vm ? vm.holdLines : []
    readonly property bool shown: upNext !== "" || holds.length > 0

    objectName: "downloadsQueue"
    visible: shown

    Rectangle {
        objectName: "queueLine"
        width: root.width
        height: 1
        color: root.pal.sunk2
        visible: root.separated
    }

    Item {
        objectName: "downloadsUpNextBox"
        width: root.width
        height: upNextLabel.implicitHeight + 24
        visible: root.upNext !== ""

        Label {
            id: upNextLabel

            objectName: "downloadsUpNext"
            y: 12
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            text: root.upNext
        }
    }

    Repeater {
        objectName: "downloadsHolds"
        model: root.holds

        Item {
            id: holdRow

            required property var modelData
            readonly property bool stopped: modelData.stopped === true

            objectName: "holdLine"
            width: root.width
            height: Math.max(holdText.implicitHeight, resume.implicitHeight) + 12
                    + (root.upNext === "" && index === 0 ? 12 : 0)
            required property int index

            Label {
                id: holdText

                objectName: "holdText"
                y: holdRow.height - 12 - height
                width: Math.min(implicitWidth,
                                root.width - (resume.visible ? resume.implicitWidth + 8 : 0))
                pal: root.pal
                tone: holdRow.stopped ? "amber" : "ink3"
                font: Theme.sans(13)
                text: holdRow.modelData.text
            }

            LinkButton {
                id: resume

                objectName: "holdResume"
                x: holdText.width + 8
                y: holdText.y + (holdText.height - height) / 2
                visible: holdRow.stopped
                pal: root.pal
                tone: "accent"
                text: qsTr("Resume")
                Accessible.name: qsTr("Resume %1").arg(holdRow.modelData.text)
                onClicked: root.vm.resumeSource(holdRow.modelData.key)
            }
        }
    }
}
