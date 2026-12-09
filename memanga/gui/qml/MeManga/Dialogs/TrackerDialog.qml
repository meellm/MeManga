pragma ComponentBehavior: Bound
// The tracker dialog (App.trackers): connecting or disconnecting an
// account, titled with the tracker's name ("Disconnect AniList?" while
// disconnecting), and Sync now, 640 wide. The body follows the step; the
// answers sit in the footer, with what Apply will do left of them on the
// review. Enter presses the focused control only (it never applies); when
// the step changes the focus moves to the step's first control (Cancel on
// a question) and the step's text is announced. Closing during a save or
// an apply is allowed: the save runs to its end and its outcome is a
// toast; the apply stops between series and its outcome goes to
// Notifications.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property TrackersViewModel tr: App.trackers
    readonly property TrackerConnectFlow flow: tr ? tr.connectFlow : null
    readonly property TrackerSyncFlow sync: tr ? tr.sync : null
    readonly property string step: tr ? tr.step : ""
    readonly property bool syncing: step.startsWith("sync_")
    readonly property bool cancelShown: ["setup", "waiting", "paste", "checking", "confirm",
                                         "disconnect", "sync_reading", "sync_review",
                                         "sync_outdated"].indexOf(step) >= 0
    readonly property bool doneShown: ["connected", "disconnected", "blocked", "sync_empty",
                                       "sync_done", "sync_failed"].indexOf(step) >= 0
    readonly property bool readAgainShown: ["sync_review", "sync_outdated",
                                            "sync_failed"].indexOf(step) >= 0
    readonly property string announced: syncing ? (sync ? sync.text : "")
                                                : (flow ? flow.text : "")
    // Where the focus goes on a new step.
    readonly property Item stepFocus: {
        if (["confirm", "disconnect", "sync_reading"].indexOf(root.step) >= 0)
            return cancel
        if (root.step === "sync_applying")
            return stop.visible ? stop : null
        if (root.step === "sync_outdated")
            return readAgain
        const body = stepLoader.item as StepBody
        if (body && body.firstControl)
            return body.firstControl
        if (root.doneShown)
            return done
        return root.cancelShown ? cancel : null
    }

    function focusStep() {
        const target = root.stepFocus
        if (root.opened && target && target.visible)
            target.forceActiveFocus(Qt.TabFocusReason)
        if (root.announced !== "")
            stepLoader.Accessible.announce(root.announced)
    }

    title: tr ? tr.title : ""
    panelWidth: tr && tr.wide ? 640 : 540
    primaryEnabled: false
    initialFocusItem: root.stepFocus

    onStepChanged: Qt.callLater(root.focusStep)

    TrackerSteps {
        id: stepLoader

        pal: root.pal
        tr: root.tr
    }

    // The dialog's action pills: 13.5 px DemiBold, 9 / 16.
    component FooterPill: PillButton {
        pal: root.pal
        px: 13.5
        weight: Font.DemiBold
        sidePadding: 16
        vertPadding: 9
    }

    footer: [
        // What Apply will do, left of the buttons (at most two lines).
        Label {
            objectName: "syncSummary"
            visible: root.step === "sync_review"
            width: Math.max(0, root.availableWidth - buttons.width - 10)
            height: Math.max(implicitHeight, buttons.height)
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(13)
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            text: root.sync ? root.sync.summary : ""
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        },
        Row {
            id: buttons

            spacing: 10

            FooterPill {
                id: readAgain

                objectName: "syncReadAgain"
                visible: root.readAgainShown
                fill: "sunk2"
                text: qsTr("Read again")
                Accessible.name: qsTr("Read the trackers again")
                onClicked: root.sync.readAgain()
            }

            FooterPill {
                objectName: "syncApply"
                visible: root.step === "sync_review" && root.sync.canApply
                variant: "primary"
                text: qsTr("Apply")
                Accessible.description: root.sync ? root.sync.summary : ""
                onClicked: root.sync.apply()
            }

            FooterPill {
                id: stop

                objectName: "syncStop"
                visible: root.step === "sync_applying" && root.sync.stopShown
                fill: "sunk2"
                text: qsTr("Stop")
                Accessible.name: qsTr("Stop the sync")
                onClicked: root.sync.stop()
            }

            FooterPill {
                id: cancel

                objectName: "trackerCancel"
                visible: root.cancelShown
                fill: "sunk2"
                text: qsTr("Cancel")
                onClicked: root.close()
            }

            FooterPill {
                objectName: "trackerSwitch"
                visible: root.step === "confirm"
                variant: "primary"
                text: qsTr("Switch account")
                onClicked: root.flow.switchAccount()
            }

            FooterPill {
                objectName: "trackerDanger"
                visible: root.step === "disconnect"
                variant: "danger"
                text: qsTr("Disconnect")
                onClicked: root.flow.disconnect()
            }

            FooterPill {
                id: done

                objectName: "trackerDone"
                visible: root.doneShown
                variant: "primary"
                text: root.step === "connected" || root.step === "disconnected"
                      ? qsTr("Done") : qsTr("Close")
                onClicked: root.syncing ? root.close() : root.flow.done()
            }
        }
    ]
}
