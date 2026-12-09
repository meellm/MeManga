pragma ComponentBehavior: Bound
// The tracker dialog's "setup" step, when no usable client ID is saved:
// what went wrong, why a client ID is needed, how to get one (numbered
// lines), for MyAnimeList the redirect address to enter there with Copy,
// the client ID field (as typed in the tab, if anything) with its hint,
// and "Save and continue", which saves that one setting and goes on.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

StepBody {
    id: root

    required property TrackerConnectFlow flow
    readonly property TrackersViewModel tr: App.trackers

    function save() {
        root.flow.saveClientId(field.text)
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
        objectName: "trackerHowTo"
        width: parent.width
        spacing: 6

        Repeater {
            model: root.flow.howTo

            Label {
                required property string modelData

                width: parent ? parent.width : 0
                pal: root.pal
                tone: "ink2"
                font: Theme.sans(13.5)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: modelData
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
        }
    }

    Item {
        objectName: "trackerRedirectRow"
        visible: root.flow.copyShown
        width: parent.width
        height: Math.max(chip.height, copy.height)

        Rectangle {
            id: chip

            width: Math.min(address.implicitWidth + 24, parent.width - copy.width - 8)
            height: address.implicitHeight + 14
            anchors.verticalCenter: parent.verticalCenter
            radius: 10
            color: root.pal.sunk

            Mono {
                id: address

                x: 12
                y: 7
                width: parent.width - 24
                pal: root.pal
                px: 12.5
                tone: "ink"
                elide: Text.ElideRight
                text: root.tr ? root.tr.redirectUri : ""
                Accessible.role: Accessible.StaticText
                Accessible.name: qsTr("Redirect address: %1").arg(text)
            }
        }

        // As the settings row button: 12.5 px DemiBold, 7 / 14, sunk2.
        PillButton {
            id: copy

            objectName: "trackerSetupCopy"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            fill: "sunk2"
            px: 12.5
            weight: Font.DemiBold
            sidePadding: 14
            vertPadding: 7
            text: qsTr("Copy")
            Accessible.name: qsTr("Copy MyAnimeList redirect address")
            onClicked: root.tr.copyRedirect()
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

        TextField {
            id: field

            objectName: "trackerField"
            width: parent.width
            pal: root.pal
            label: root.flow.fieldLabel
            shape: "field"
            fill: "sunk"
            mono: true
            cornerRadius: 10
            validator: RegularExpressionValidator {
                regularExpression: new RegExp(root.flow.fieldPattern || ".*")
            }
            Accessible.description: root.flow.fieldHint
            onAccepted: root.save()
            Component.onCompleted: field.text = root.flow.fieldText
        }

        Label {
            objectName: "trackerFieldHint"
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            text: root.flow.fieldHint
            Accessible.ignored: true
        }
    }

    PillButton {
        objectName: "trackerPrimary"
        pal: root.pal
        variant: "primary"
        px: 14
        weight: Font.DemiBold
        vertPadding: 11
        sidePadding: 22
        text: root.flow.primaryLabel
        onClicked: root.save()
    }

    LinkButton {
        objectName: "trackerLinkInstead"
        visible: root.flow.linkInsteadShown
        pal: root.pal
        text: qsTr("Link by id or address instead")
        onClicked: App.trackers.links.enterInstead()
    }
}
