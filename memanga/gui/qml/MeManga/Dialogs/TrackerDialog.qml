pragma ComponentBehavior: Bound
// Connecting or disconnecting a tracker account (App.trackers): one
// dialog whose body follows the flow's step, titled with the tracker's
// name ("Disconnect AniList?" while disconnecting). The answers sit in
// the footer: Cancel, "Switch account", "Disconnect", "Done" or "Close".
// Enter presses the focused button only; when the step changes the focus
// moves to the step's first control (Cancel on a question) and the
// step's text is announced. Closing during a save is allowed: the save
// runs to its end and its outcome is a toast.
import QtQuick
import MeManga.Backend
import MeManga.Controls

Dialog {
    id: root

    readonly property TrackersViewModel tr: App.trackers
    readonly property TrackerConnectFlow flow: tr ? tr.connectFlow : null
    readonly property string step: tr ? tr.step : ""
    readonly property bool cancelShown: ["setup", "waiting", "paste", "checking", "confirm",
                                         "disconnect"].indexOf(step) >= 0
    readonly property bool doneShown: ["connected", "disconnected", "blocked"].indexOf(step) >= 0
    // Where the focus goes on a new step.
    readonly property Item stepFocus: {
        if (root.step === "confirm" || root.step === "disconnect")
            return cancel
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
        if (root.flow && root.flow.text !== "")
            stepLoader.Accessible.announce(root.flow.text)
    }

    title: tr ? tr.title : ""
    panelWidth: 540
    primaryEnabled: false
    initialFocusItem: root.stepFocus

    onStepChanged: Qt.callLater(root.focusStep)

    Loader {
        id: stepLoader

        objectName: "trackerStep_" + root.step
        width: parent ? parent.width : 0
        active: root.flow !== null
        sourceComponent: {
            switch (root.step) {
            case "setup":
                return setupStep
            case "intro":
            case "waiting":
                return connectStep
            case "paste":
                return pasteStep
            case "checking":
            case "saving":
            case "removing":
                return workingStep
            case "connected":
            case "disconnected":
                return resultStep
            default:
                return questionStep
            }
        }
    }

    Component {
        id: setupStep

        SetupStep {
            pal: root.pal
            flow: root.flow
        }
    }

    Component {
        id: connectStep

        ConnectStep {
            pal: root.pal
            flow: root.flow
        }
    }

    Component {
        id: pasteStep

        PasteStep {
            pal: root.pal
            flow: root.flow
            trackerName: root.tr ? root.tr.title : ""
        }
    }

    Component {
        id: workingStep

        WorkingStep {
            pal: root.pal
            paragraphs: root.flow ? root.flow.paragraphs : []
        }
    }

    Component {
        id: questionStep

        QuestionStep {
            pal: root.pal
            flow: root.flow
        }
    }

    Component {
        id: resultStep

        ResultStep {
            pal: root.pal
            paragraphs: root.flow ? root.flow.paragraphs : []
        }
    }

    footer: [
        PillButton {
            id: cancel

            objectName: "trackerCancel"
            visible: root.cancelShown
            pal: root.pal
            fill: "sunk2"
            px: 13.5
            weight: Font.DemiBold
            sidePadding: 16
            vertPadding: 9
            text: qsTr("Cancel")
            onClicked: root.close()
        },
        PillButton {
            objectName: "trackerSwitch"
            visible: root.step === "confirm"
            pal: root.pal
            variant: "primary"
            px: 13.5
            weight: Font.DemiBold
            sidePadding: 16
            vertPadding: 9
            text: qsTr("Switch account")
            onClicked: root.flow.switchAccount()
        },
        PillButton {
            objectName: "trackerDanger"
            visible: root.step === "disconnect"
            pal: root.pal
            variant: "danger"
            px: 13.5
            weight: Font.DemiBold
            sidePadding: 16
            vertPadding: 9
            text: qsTr("Disconnect")
            onClicked: root.flow.disconnect()
        },
        PillButton {
            id: done

            objectName: "trackerDone"
            visible: root.doneShown
            pal: root.pal
            variant: "primary"
            px: 13.5
            weight: Font.DemiBold
            sidePadding: 16
            vertPadding: 9
            text: root.step === "blocked" ? qsTr("Close") : qsTr("Done")
            onClicked: root.flow.done()
        }
    ]
}
