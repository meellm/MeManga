pragma ComponentBehavior: Bound
// "I'm currently on chapter" (digits and one dot only) and the reading
// status, side by side while each column can be 200 px wide, else one
// under the other.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Flow {
    id: root

    required property Scheme pal
    required property AddMangaViewModel vm
    readonly property real columnWidth: width >= 2 * 200 + spacing ? (width - spacing) / 2 : width

    spacing: 14

    Column {
        width: root.columnWidth
        spacing: 6

        FieldLabel {
            pal: root.pal
            text: qsTr("I'm currently on chapter")
            note: qsTr("optional")
        }

        TextField {
            objectName: "addChapter"
            width: parent.width
            pal: root.pal
            label: qsTr("I'm currently on chapter")
            shape: "field"
            size: "m"
            fill: "surface"
            font: Theme.mono(13.5)
            placeholderText: qsTr("blank = start fresh")
            inputMethodHints: Qt.ImhFormattedNumbersOnly
            validator: RegularExpressionValidator {
                regularExpression: /^\d{0,5}(\.\d{0,2})?$/
            }
            Component.onCompleted: text = root.vm.chapter
            onTextEdited: root.vm.setChapter(text)
        }
    }

    Column {
        width: root.columnWidth
        spacing: 6

        FieldLabel {
            pal: root.pal
            text: qsTr("Reading status")
        }

        Segmented {
            objectName: "addStatus"
            width: parent.width
            pal: root.pal
            label: qsTr("Reading status")
            fill: true
            compact: true
            track: "surface"
            segmentPadV: 9
            segmentPadH: 4
            model: root.vm.statuses
            value: root.vm.status
            onPicked: value => root.vm.setStatus(value)
        }
    }
}
