pragma ComponentBehavior: Bound
// What the import did (App.trackerImport.result): the summary, the series
// added, those that download by themselves with their note, the chapters
// read ahead, the note on series without a source, and that nothing was
// sent.
import QtQuick
import MeManga.Controls
import MeManga.Theme
import "../tracker"

ImportStepBody {
    id: root

    property var result: ({})

    Label {
        objectName: "resultSummary"
        width: parent.width
        pal: root.pal
        font: Theme.sans(14.5, Font.DemiBold)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.result.summary || ""
    }

    LineList {
        objectName: "resultAdded"
        pal: root.pal
        heading: qsTr("Added")
        lines: root.result.added || []
    }

    LineList {
        objectName: "resultAuto"
        pal: root.pal
        heading: qsTr("Downloading by themselves")
        lines: root.result.auto || []
    }

    ResultNote {
        objectName: "resultAutoNote"
        text: root.result.autoNote || ""
    }

    ResultNote {
        objectName: "resultAhead"
        text: root.result.ahead || ""
    }

    ResultNote {
        objectName: "resultNoSource"
        text: root.result.noSource || ""
    }

    ResultNote {
        objectName: "resultSent"
        text: root.result.sent || ""
    }

    component ResultNote: Label {
        visible: text !== ""
        width: parent ? parent.width : 0
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
    }
}
