pragma ComponentBehavior: Bound
// The end of a tracker flow (connected, disconnected, and the Sync now
// steps that end without a review): one paragraph per line, the first in
// ink, then, when there are any, the notes under their heading.
import QtQuick
import MeManga.Controls
import MeManga.Theme

StepBody {
    id: root

    property var paragraphs: []
    property string listHeading: ""
    property var lines: []

    Repeater {
        model: root.paragraphs

        StepText {
            required property string modelData
            required property int index

            pal: root.pal
            tone: index === 0 ? "ink" : "ink2"
            text: modelData
        }
    }

    Label {
        objectName: "trackerListHeading"
        visible: root.lines.length > 0 && text !== ""
        width: parent.width
        pal: root.pal
        font: Theme.sans(14, Font.DemiBold)
        text: root.listHeading
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }

    LineList {
        objectName: "syncNotes"
        pal: root.pal
        heading: root.listHeading
        lines: root.lines
    }
}
