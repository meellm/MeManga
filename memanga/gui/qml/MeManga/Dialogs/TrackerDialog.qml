pragma ComponentBehavior: Bound
// The tracker dialog (App.trackers): connecting or disconnecting an
// account, titled with the tracker's name ("Disconnect AniList?" while
// disconnecting), Sync now, 640 wide, and a series' link to a tracker
// ("Link to AniList", "Unlink from AniList"). The body follows the step; the
// answers sit in the footer, with what Apply will do left of them on the
// review. Enter presses the focused control only (it never applies); when
// the step changes the focus moves to the step's first control (Cancel on
// a question) and the step's text is announced. Cancel on the unlink
// question goes back to the series card. Closing during a save or
// an apply is allowed: the save runs to its end and its outcome is a
// toast; the apply stops between series and its outcome goes to
// Notifications. While a link or unlink waits, closing cancels it; once
// its job started the dialog stays until the result.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property TrackersViewModel tr: App.trackers
    readonly property TrackerConnectFlow flow: tr ? tr.connectFlow : null
    readonly property TrackerSyncFlow sync: tr ? tr.sync : null
    readonly property TrackerLinksFlow links: tr ? tr.links : null
    readonly property string step: tr ? tr.step : ""
    readonly property bool syncing: step.startsWith("sync_")
    readonly property bool linking: step.startsWith("link_")
    readonly property bool cancelShown: ["setup", "waiting", "paste", "checking", "confirm",
                                         "disconnect", "sync_reading", "sync_review",
                                         "sync_outdated", "link_pick", "link_enter",
                                         "link_unlink"].indexOf(step) >= 0
                                        || (step === "link_working" && links.cancelShown)
    readonly property bool doneShown: ["connected", "disconnected", "blocked", "sync_empty",
                                       "sync_done", "sync_failed", "link_manage",
                                       "link_failed"].indexOf(step) >= 0
    readonly property bool readAgainShown: ["sync_review", "sync_outdated",
                                            "sync_failed"].indexOf(step) >= 0
    readonly property string announced: syncing ? (sync ? sync.text : "")
                                      : linking ? (links ? links.text : "")
                                      : (flow ? flow.text : "")
    // Where the focus goes on a new step.
    readonly property Item stepFocus: {
        if (["confirm", "disconnect", "sync_reading", "link_unlink",
             "link_working"].indexOf(root.step) >= 0)
            return cancel.visible ? cancel : null
        if (root.step === "link_replace")
            return back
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
    ownsClose: tr ? tr.holdsClose : false
    initialFocusItem: root.stepFocus

    onStepChanged: Qt.callLater(root.focusStep)
    onCloseAsked: root.tr.closeAsked()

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
                onClicked: root.step === "link_unlink" ? root.links.back()
                         : root.ownsClose ? root.tr.closeAsked() : root.close()
            }

            FooterPill {
                id: back

                objectName: "linkBack"
                visible: root.step === "link_replace"
                fill: "sunk2"
                text: qsTr("Back")
                onClicked: root.links.back()
            }

            FooterPill {
                objectName: "linkReplace"
                visible: root.step === "link_replace"
                variant: "primary"
                text: qsTr("Replace link")
                onClicked: root.links.replace()
            }

            FooterPill {
                objectName: "linkGo"
                visible: root.step === "link_enter"
                variant: "primary"
                text: qsTr("Link")
                Accessible.name: root.links ? qsTr("Link to %1").arg(root.links.name) : ""
                onClicked: (stepLoader.item as EnterStep).submit()
            }

            FooterPill {
                objectName: "linkUnlinkGo"
                visible: root.step === "link_unlink"
                variant: "danger"
                text: qsTr("Unlink")
                Accessible.name: root.links ? qsTr("Unlink from %1").arg(root.links.name) : ""
                onClicked: root.links.unlink()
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
                text: root.flow && root.flow.continueLabel !== "" ? root.flow.continueLabel
                    : ["connected", "disconnected", "link_manage"].indexOf(root.step) >= 0
                      ? qsTr("Done") : qsTr("Close")
                onClicked: root.syncing || root.linking ? root.close() : root.flow.done()
            }
        }
    ]
}
