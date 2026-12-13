pragma ComponentBehavior: Bound
// A tracker step that waits ("Checking with AniList…", saving, removing):
// its paragraphs and a moving bar, 6 px, the full width.
import QtQuick
import MeManga.Controls

StepBody {
    id: root

    property var paragraphs: []

    Repeater {
        model: root.paragraphs

        StepText {
            required property string modelData

            pal: root.pal
            text: modelData
        }
    }

    ProgressBar {
        objectName: "trackerProgress"
        width: parent.width
        pal: root.pal
        thickness: 6
        indeterminate: true
        label: root.paragraphs.length > 0 ? root.paragraphs[0] : ""
    }
}
