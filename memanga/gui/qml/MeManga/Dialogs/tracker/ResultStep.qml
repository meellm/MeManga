pragma ComponentBehavior: Bound
// The end of a tracker flow (connected, disconnected): one paragraph per
// line, the first in ink.
import QtQuick

StepBody {
    id: root

    property var paragraphs: []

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
}
