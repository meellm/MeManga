pragma ComponentBehavior: Bound
// The source part of the import row's editor: the source on a sunk chip
// ("Finding…" while the row is looked up), "Find a source", "Remove
// source" when there is one, and a field to paste the series page address
// with "Use address" (the field is emptied once it is used).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property ImportRowEditor editor
    readonly property alias findButton: findButton

    function useAddress() {
        const text = address.text.trim()
        if (text === "")
            return
        root.editor.setSource(text)
        address.clear()
    }

    width: parent ? parent.width : 0
    spacing: 8

    Label {
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(12.5, Font.DemiBold)
        text: qsTr("Source")
    }

    Row {
        width: parent.width
        spacing: 8

        Rectangle {
            objectName: "editorSourceChip"
            width: Math.min(chipText.implicitWidth + 24,
                            parent.width - findButton.width - parent.spacing
                            - (removeButton.visible ? removeButton.width + parent.spacing : 0))
            height: chipText.implicitHeight + 14
            anchors.verticalCenter: findButton.verticalCenter
            radius: 10
            color: root.pal.sunk

            Mono {
                id: chipText

                objectName: "editorSourceText"
                x: 12
                width: parent.width - 24
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                px: 12.5
                tone: root.editor.finding ? "ink3" : "ink2"
                elide: Text.ElideMiddle
                text: root.editor.finding ? qsTr("Finding…") : root.editor.sourceText
            }
        }

        SourcePill {
            id: findButton

            objectName: "editorFind"
            text: qsTr("Find a source")
            onClicked: root.editor.findSource()
        }

        SourcePill {
            id: removeButton

            objectName: "editorRemoveSource"
            visible: root.editor.removeSourceShown
            text: qsTr("Remove source")
            onClicked: root.editor.removeSource()
        }
    }

    Row {
        width: parent.width
        spacing: 8

        TextField {
            id: address

            objectName: "editorAddress"
            width: parent.width - useButton.width - parent.spacing
            pal: root.pal
            shape: "field"
            label: qsTr("Series page address")
            placeholderText: qsTr("Or paste the series page address")
            onAccepted: root.useAddress()
        }

        SourcePill {
            id: useButton

            objectName: "editorUseAddress"
            anchors.verticalCenter: address.verticalCenter
            text: qsTr("Use address")
            onClicked: root.useAddress()
        }
    }

    component SourcePill: PillButton {
        pal: root.pal
        fill: "sunk2"
        size: "s"
        px: 13
        vertPadding: 8
        sidePadding: 14
    }
}
