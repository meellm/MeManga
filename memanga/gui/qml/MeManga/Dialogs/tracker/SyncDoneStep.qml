// The end of a Sync now apply: the stopped paragraph when it was stopped,
// the outcome (14.5 px DemiBold ink) and the result of each series.
import QtQuick
import MeManga.Backend
import MeManga.Theme

StepBody {
    id: root

    required property TrackerSyncFlow sync

    StepText {
        objectName: "syncResultText"
        visible: text !== ""
        pal: root.pal
        text: root.sync.resultText
    }

    StepText {
        objectName: "syncOutcome"
        pal: root.pal
        tone: "ink"
        font: Theme.sans(14.5, Font.DemiBold)
        text: root.sync.outcome
    }

    LineList {
        objectName: "syncResults"
        pal: root.pal
        heading: qsTr("Results")
        lines: root.sync.resultLines
    }
}
