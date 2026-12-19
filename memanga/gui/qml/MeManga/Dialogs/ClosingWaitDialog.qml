// "Closing MeManga" (App.closeFlow): shown while the close waits for the
// chapters and jobs still ending, with what is finishing and a moving
// bar. No button: nothing but the end of that work closes it, and Esc
// does nothing. A changed text is announced, at most once a second.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property CloseFlow flow: App.closeFlow
    property string announced: ""

    function announceNow() {
        if (waitText.text === root.announced)
            return
        root.announced = waitText.text
        waitText.Accessible.announce(waitText.text)
        announceTimer.restart() // the next one waits a second
    }

    title: qsTr("Closing MeManga")
    panelWidth: 460
    ownsClose: true
    closeShown: false
    primaryEnabled: false
    initialFocusItem: waitText

    Timer {
        id: announceTimer

        interval: 1000
        onTriggered: root.announceNow()
    }

    Column {
        width: parent ? parent.width : 0
        spacing: 14

        StepText {
            id: waitText

            objectName: "closingWaitText"
            pal: root.pal
            text: root.flow ? root.flow.waitText : ""
            onTextChanged: {
                if (!announceTimer.running)
                    root.announceNow()
            }
        }

        ProgressBar {
            objectName: "closingWaitBar"
            width: parent.width
            pal: root.pal
            thickness: 6
            indeterminate: true
            label: qsTr("Closing")
        }
    }
}
