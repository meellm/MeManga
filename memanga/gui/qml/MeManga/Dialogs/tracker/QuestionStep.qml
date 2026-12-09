pragma ComponentBehavior: Bound
// A tracker step that asks (switch account, disconnect) or stops
// (a bad redirect address): what went wrong, the paragraphs and, for a
// disconnect with linked series, "Also remove the links of n series",
// unticked. The answers are the dialog's footer buttons.
import QtQuick
import MeManga.Backend
import MeManga.Controls

StepBody {
    id: root

    required property TrackerConnectFlow flow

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

    CheckBox {
        id: forget

        objectName: "trackerForget"
        visible: root.flow.forgetShown
        pal: root.pal
        text: root.flow.forgetLabel
        checked: root.flow.forget
        onToggled: root.flow.setForget(forget.checked)
    }

    LinkButton {
        objectName: "trackerLinkInstead"
        visible: root.flow.linkInsteadShown
        pal: root.pal
        text: qsTr("Link by id or address instead")
        onClicked: App.trackers.links.enterInstead()
    }
}
