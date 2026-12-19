pragma ComponentBehavior: Bound
// The confirm step of the import (App.trackerImport.confirm): the totals,
// what changes, the series that will download by themselves with the
// risk in an amber box, what is refreshed and that nothing is sent.
import QtQuick
import MeManga.Controls
import MeManga.Theme
import "../tracker"

ImportStepBody {
    id: root

    property var confirm: ({})

    Label {
        objectName: "confirmTotals"
        width: parent.width
        pal: root.pal
        font: Theme.sans(14.5, Font.DemiBold)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.confirm.totals || ""
    }

    StepText {
        objectName: "confirmChanges"
        visible: text !== ""
        pal: root.pal
        text: root.confirm.changes || ""
    }

    Label {
        objectName: "confirmAutoHeading"
        visible: text !== ""
        width: parent.width
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(12.5, Font.DemiBold)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.confirm.autoHeading || ""
    }

    LineList {
        objectName: "confirmAutoLines"
        pal: root.pal
        heading: root.confirm.autoHeading || ""
        lines: root.confirm.autoLines || []
    }

    Rectangle {
        objectName: "confirmRisk"
        visible: risk.text !== ""
        width: parent.width
        height: risk.implicitHeight + 22
        radius: 14
        color: root.pal.amberSoft

        Label {
            id: risk

            x: 14
            y: 11
            width: parent.width - 28
            pal: root.pal
            font: Theme.sans(13)
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            text: root.confirm.risk || ""
        }
    }

    StepText {
        objectName: "confirmRefresh"
        visible: text !== ""
        pal: root.pal
        text: root.confirm.refresh || ""
    }

    Label {
        objectName: "confirmSent"
        width: parent.width
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.confirm.sent || ""
    }
}
