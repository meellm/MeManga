pragma ComponentBehavior: Bound
// "Import a list" (App.trackerImport), 720 wide: which lists to read, then
// the step's body (connecting, reading, the list of series, one row's
// editor, the confirm step, the import and its result). The answers sit
// in the footer with the note left of them. Enter presses the focused
// control only: it never imports. When the step changes the focus moves
// to the step's first control and the step's text is announced. While
// the import runs the dialog stays open.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property TrackerImportViewModel vm: App.trackerImport
    readonly property string step: vm ? vm.step : ""
    readonly property bool cancelShown: ["connect", "reading", "review", "confirm", "refused",
                                         "failed", "empty"].indexOf(step) >= 0
                                        && !(step === "refused" && vm.backShown)
    readonly property bool closeWords: ["refused", "failed", "empty"].indexOf(step) >= 0
    readonly property bool backShown: ["edit", "confirm"].indexOf(step) >= 0
                                      || (vm !== null && vm.backShown)
    readonly property bool readAgainShown: step === "review"
                                           || (vm !== null && vm.againShown)
    readonly property bool primaryShown: step === "confirm"
                                         || (step === "review" && vm.primaryLabel !== "")
    // Where the focus goes on a new step.
    readonly property Item stepFocus: {
        if (root.step === "reading")
            return cancel
        if (root.step === "confirm" || root.step === "discard")
            return back
        if (root.step === "refused")
            return root.vm.backShown ? back : cancel
        if (root.step === "failed" || root.step === "empty")
            return cancel
        if (root.step === "result")
            return done
        return steps.firstControl
    }

    function focusStep() {
        const target = root.stepFocus
        if (root.opened && target && target.visible)
            target.forceActiveFocus(Qt.TabFocusReason)
        const said = root.vm ? root.vm.text : ""
        if (said !== "")
            steps.Accessible.announce(said)
    }

    title: qsTr("Import a list")
    panelWidth: 720
    primaryEnabled: false
    ownsClose: vm ? vm.holdsClose : false
    initialFocusItem: root.stepFocus

    onStepChanged: Qt.callLater(root.focusStep)
    onCloseAsked: root.vm.closeAsked()

    Column {
        width: parent ? parent.width : 0
        spacing: 14

        Segmented {
            objectName: "importAccounts"
            width: parent.width
            visible: ["", "edit", "importing", "result"].indexOf(root.step) < 0
            pal: root.pal
            label: qsTr("Lists to read")
            fill: true
            track: "sunk"
            segmentPadV: 9
            segmentPadH: 6
            value: root.vm ? root.vm.account : ""
            model: root.vm ? root.vm.accounts : []
            onPicked: value => root.vm.setAccount(value)
        }

        ImportSteps {
            id: steps

            pal: root.pal
            vm: root.vm
            windowHeight: root.parent ? root.parent.height : 750
        }
    }

    // The dialog's answers: 14 px, 11 / 20 (the accent one 11 / 22, DemiBold).
    component FooterPill: PillButton {
        pal: root.pal
        px: 14
        weight: variant === "primary" ? Font.DemiBold : Font.Medium
        sidePadding: variant === "primary" ? 22 : 20
        vertPadding: 11
        fill: variant === "primary" ? "" : "sunk2"
    }

    footer: [
        Label {
            objectName: "importNote"
            visible: text !== ""
            width: Math.max(0, root.availableWidth - buttons.width - 10)
            height: Math.max(implicitHeight, buttons.height)
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            text: root.vm ? root.vm.footerNote : ""
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        },
        Row {
            id: buttons

            spacing: 10

            FooterPill {
                objectName: "importReadAgain"
                visible: root.readAgainShown
                text: qsTr("Read again")
                Accessible.name: qsTr("Read the lists again")
                onClicked: root.step === "discard" ? root.vm.discardAndRead() : root.vm.readAgain()
            }

            FooterPill {
                id: back

                objectName: "importBack"
                visible: root.backShown
                variant: root.step === "edit" ? "primary" : "quiet"
                text: root.step === "confirm" ? qsTr("Back") : qsTr("Back to the list")
                onClicked: root.vm.backToList()
            }

            FooterPill {
                id: cancel

                objectName: "importCancel"
                visible: root.cancelShown
                text: root.closeWords ? qsTr("Close") : qsTr("Cancel")
                onClicked: root.vm.closeAsked()
            }

            FooterPill {
                objectName: "importPrimary"
                visible: root.primaryShown
                variant: "primary"
                text: root.step === "confirm" ? qsTr("Import")
                                              : (root.vm ? root.vm.primaryLabel : "")
                onClicked: root.step === "confirm" ? root.vm.importNow() : root.vm.primary()
            }

            FooterPill {
                id: done

                objectName: "importDone"
                visible: root.step === "result"
                variant: "primary"
                text: qsTr("Done")
                onClicked: root.vm.closeAsked()
            }
        }
    ]
}
