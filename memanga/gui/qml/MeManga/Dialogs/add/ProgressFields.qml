pragma ComponentBehavior: Bound
// "I'm currently on chapter" and the reading status, side by side while each column can be 200 px wide, else one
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

    ChapterField {
        width: root.columnWidth
        pal: root.pal
        fieldName: "addChapter"
        startText: root.vm.chapter
        onEdited: text => root.vm.setChapter(text)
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
