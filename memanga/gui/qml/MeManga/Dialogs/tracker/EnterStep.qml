pragma ComponentBehavior: Bound
// The tracker dialog's "link_enter" step: what to enter, the id or page
// address field, and the refusal of the last try as a red callout. The
// footer's "Link" and Enter in the field both call submit(): the text
// goes to the flow and leaves the field; with no text the field takes
// the focus and nothing is sent.
import QtQuick
import MeManga.Backend
import MeManga.Controls

StepBody {
    id: root

    required property TrackerLinksFlow links

    function submit() {
        if (field.text.trim() === "") {
            field.forceActiveFocus(Qt.OtherFocusReason)
            return
        }
        const typed = field.text
        field.clear()
        root.links.link(typed)
    }

    firstControl: field

    StepText {
        pal: root.pal
        text: root.links.text
    }

    TextField {
        id: field

        objectName: "linkField"
        width: parent.width
        pal: root.pal
        label: root.links.fieldName
        placeholderText: root.links.fieldName
        shape: "field"
        fill: "sunk"
        cornerRadius: 10
        onAccepted: root.submit()
    }

    ProblemCallout {
        pal: root.pal
        problem: root.links.message
    }
}
