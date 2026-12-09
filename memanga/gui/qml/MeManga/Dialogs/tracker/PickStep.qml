pragma ComponentBehavior: Bound
// The tracker dialog's "link_pick" step: "Pick the {name} entry that
// matches this series.", a moving bar while the tracker is searched, the
// entries found (each picked with a click, Enter or Space), what was not
// found, and "Enter the id or page address instead".
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

StepBody {
    id: root

    required property TrackerLinksFlow links

    firstControl: entries.count > 0 ? entries.itemAt(0) : instead
    spacing: 8

    Label {
        objectName: "linkPickText"
        width: parent.width
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(13.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.links.text
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }

    ProgressBar {
        objectName: "linkSearching"
        visible: root.links.searching
        width: parent.width
        pal: root.pal
        thickness: 6
        indeterminate: true
        label: root.links.note
    }

    Repeater {
        id: entries

        // By count: an entry keeps its focus while the list is read again.
        model: root.links.matches.length

        MatchEntry {
            required property int index

            objectName: "linkMatch_" + index
            pal: root.pal
            match: root.links.matches[index] ?? ({})
            onClicked: root.links.pick(index)
        }
    }

    Label {
        objectName: "linkNote"
        visible: text !== "" && !root.links.searching
        width: parent.width
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(13)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.links.note
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }

    LinkButton {
        id: instead

        objectName: "linkEnterInstead"
        pal: root.pal
        text: qsTr("Enter the id or page address instead")
        onClicked: root.links.enterInstead()
    }
}
