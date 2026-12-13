pragma ComponentBehavior: Bound
// The tracker dialog's "intro" and "waiting" steps: what went wrong, the
// step's paragraphs, the primary pill (left aligned: "Connect AniList",
// or "Waiting…", which opens the sign-in page again) and the links that
// apply: "Copy sign-in address", "Paste the address instead" and, when
// opened from a series' trackers, "Link by id or address instead".
import QtQuick
import MeManga.Backend
import MeManga.Controls

StepBody {
    id: root

    required property TrackerConnectFlow flow

    firstControl: pill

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

    PillButton {
        id: pill

        objectName: "trackerPrimary"
        pal: root.pal
        variant: "primary"
        px: 14
        weight: Font.DemiBold
        vertPadding: 11
        sidePadding: 22
        text: root.flow.primaryLabel
        onClicked: root.flow.start()
    }

    Row {
        spacing: 16
        visible: root.flow.copyShown || root.flow.pasteInsteadShown
                 || root.flow.linkInsteadShown

        LinkButton {
            id: copy

            objectName: "trackerCopyAddress"
            visible: root.flow.copyShown
            pal: root.pal
            text: qsTr("Copy sign-in address")
            onClicked: root.flow.copyAddress()
        }

        LinkButton {
            id: paste

            objectName: "trackerPasteInstead"
            visible: root.flow.pasteInsteadShown
            pal: root.pal
            text: qsTr("Paste the address instead")
            onClicked: root.flow.pasteInstead()
        }

        LinkButton {
            id: instead

            objectName: "trackerLinkInstead"
            visible: root.flow.linkInsteadShown
            pal: root.pal
            text: qsTr("Link by id or address instead")
            onClicked: App.trackers.links.enterInstead()
        }
    }
}
