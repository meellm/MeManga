pragma ComponentBehavior: Bound
// The tracker dialog's "paste" step: what went wrong, how to get what is
// pasted, the hidden field with the primary next to it, and the links
// "Open sign-in page" and "Copy sign-in address". The field's text goes
// to the flow and leaves the field in the same handler; after a
// MyAnimeList sign-in ended, the primary starts a new one instead.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

StepBody {
    id: root

    required property TrackerConnectFlow flow
    property string trackerName: ""

    function submit() {
        if (root.flow.restart) {
            field.clear()
            root.flow.start()
            return
        }
        const typed = field.text
        field.clear()
        root.flow.submit(typed)
    }

    firstControl: field

    ProblemCallout {
        pal: root.pal
        problem: root.flow.problem
    }

    Repeater {
        model: root.flow.paragraphs

        StepText {
            required property string modelData

            pal: root.pal
            text: modelData
        }
    }

    Column {
        width: parent.width
        spacing: 6

        Label {
            objectName: "trackerFieldLabel"
            pal: root.pal
            font: Theme.sans(13, Font.DemiBold)
            text: root.flow.fieldLabel
            Accessible.ignored: true
        }

        Item {
            width: parent.width
            height: Math.max(field.height, go.height)

            TextField {
                id: field

                objectName: "trackerField"
                width: parent.width - go.width - 8
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                label: (root.trackerName + " " + root.flow.fieldLabel.toLowerCase()).trim()
                shape: "field"
                fill: "sunk"
                cornerRadius: 10
                echoMode: TextInput.Password
                onAccepted: root.submit()
            }

            PillButton {
                id: go

                objectName: "trackerPrimary"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                variant: "primary"
                px: 13.5
                weight: Font.DemiBold
                vertPadding: 9
                sidePadding: 16
                text: root.flow.primaryLabel
                onClicked: root.submit()
            }
        }
    }

    Row {
        spacing: 16
        visible: root.flow.openShown || root.flow.copyShown

        LinkButton {
            id: open

            objectName: "trackerOpenPage"
            visible: root.flow.openShown
            pal: root.pal
            text: qsTr("Open sign-in page")
            onClicked: root.flow.openPage()
        }

        LinkButton {
            id: copy

            objectName: "trackerCopyAddress"
            visible: root.flow.copyShown
            pal: root.pal
            text: qsTr("Copy sign-in address")
            onClicked: root.flow.copyAddress()
        }
    }
}
