pragma ComponentBehavior: Bound
// The review of a Sync now read: when it was read; "Raise the progress
// here" and "Send to the trackers", each a tick box over its list; the
// held updates, each with its own tick; the notes. Nothing changes before
// Apply. The focus starts on the first section's tick, else on the first
// held tick that can be ticked.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

StepBody {
    id: root

    required property TrackerSyncFlow sync
    readonly property Item firstHeld: {
        for (let i = 0; i < held.count; ++i) {
            const row = root.heldRow(i)
            if (row && row.box)
                return row.box
        }
        return null
    }

    firstControl: root.sync.raiseShown ? raiseBox
                                       : root.sync.sendShown ? sendBox : root.firstHeld

    function heldRow(index): var {
        return held.itemAt(index)
    }

    // A section's tick follows the flow again after each press.
    component SectionBox: CheckBox {
        id: box

        required property bool on

        signal pressedTo(bool on)

        width: Math.min(implicitWidth, parent ? parent.width : implicitWidth)
        checked: on
        onToggled: {
            box.pressedTo(box.checked)
            box.checked = Qt.binding(() => box.on)
        }
    }

    Label {
        objectName: "syncReadAt"
        width: parent.width
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        text: root.sync.readAt
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }

    SectionBox {
        id: raiseBox

        objectName: "syncRaiseBox"
        visible: root.sync.raiseShown
        pal: root.pal
        text: root.sync.raiseLabel
        on: root.sync.raiseOn
        onPressedTo: on => root.sync.setRaise(on)
    }

    LineList {
        objectName: "syncRaiseList"
        visible: root.sync.raiseShown
        pal: root.pal
        heading: root.sync.raiseLabel
        lines: root.sync.raiseLines
    }

    SectionBox {
        id: sendBox

        objectName: "syncSendBox"
        visible: root.sync.sendShown
        pal: root.pal
        text: root.sync.sendLabel
        on: root.sync.sendOn
        onPressedTo: on => root.sync.setSend(on)
    }

    LineList {
        objectName: "syncSendList"
        visible: root.sync.sendShown
        pal: root.pal
        heading: root.sync.sendLabel
        lines: root.sync.sendLines
    }

    Label {
        objectName: "syncHeldHeading"
        visible: text !== ""
        width: parent.width
        pal: root.pal
        font: Theme.sans(14, Font.DemiBold)
        text: root.sync.heldHeading
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }

    // By count: a tick changes a row's map, not the rows, so the boxes
    // (and the focus) stay.
    Repeater {
        id: held

        model: root.sync.held.length

        SyncHeldRow {
            required property int index

            objectName: "syncHeld_" + index
            pal: root.pal
            sync: root.sync
            row: root.sync.held[index] || ({})
        }
    }

    Label {
        objectName: "syncNotesHeading"
        visible: text !== ""
        width: parent.width
        pal: root.pal
        font: Theme.sans(14, Font.DemiBold)
        text: root.sync.notesHeading
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }

    LineList {
        objectName: "syncNotes"
        pal: root.pal
        heading: root.sync.notesHeading
        lines: root.sync.noteLines
    }
}
