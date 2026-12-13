pragma ComponentBehavior: Bound
// One row of the import in its editor (App.trackerImport.editor): what the
// lists say, then only the controls that apply to the row: import it or
// not, its title in the library, add or link, which list to follow, its
// source (find, paste, remove) and auto-download. Every change goes
// through the view-model; a refusal shows in the red callout and changes
// nothing, so each control shows the editor's value again.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme
import "../tracker"

ImportStepBody {
    id: root

    required property ImportRowEditor editor

    firstControl: importBox.visible ? importBox
                : titleField.visible ? titleField
                : sourceBlock.visible ? sourceBlock.findButton : null

    Column {
        width: parent.width
        spacing: 4

        Heading {
            objectName: "editorHeading"
            width: parent.width
            pal: root.pal
            px: 26
            wrapMode: Text.WordWrap
            text: root.editor.heading
        }

        Label {
            objectName: "editorResult"
            width: parent.width
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(13.5)
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            text: root.editor.resultText
        }
    }

    LineList {
        objectName: "editorFacts"
        pal: root.pal
        heading: qsTr("On your lists")
        lines: root.editor.facts
    }

    CheckBox {
        id: importBox

        objectName: "editorImport"
        visible: root.editor.importShown
        pal: root.pal
        text: qsTr("Import this row")
        checked: root.editor.importOn
        onToggled: {
            root.editor.setImport(importBox.checked)
            importBox.checked = Qt.binding(() => root.editor.importOn)
        }
    }

    Part {
        visible: root.editor.titleShown
        heading: qsTr("Title in the library")

        Row {
            width: parent.width
            spacing: 8

            TextField {
                id: titleField

                objectName: "editorTitle"
                width: parent.width - setTitle.width - parent.spacing
                pal: root.pal
                shape: "field"
                label: qsTr("Title in the library")
                text: root.editor.title
                onAccepted: root.editor.setTitle(text)
            }

            EditorPill {
                id: setTitle

                objectName: "editorSetTitle"
                anchors.verticalCenter: titleField.verticalCenter
                text: qsTr("Set title")
                onClicked: root.editor.setTitle(titleField.text)
            }
        }
    }

    Part {
        visible: root.editor.linkChoices.length > 0
        heading: qsTr("Add or link")

        EditorChoices {
            objectName: "editorLink"
            pal: root.pal
            name: qsTr("Add or link")
            choices: root.editor.linkChoices
            onPicked: value => root.editor.setLink(value)
        }

        Note {
            text: root.editor.linkNote
        }
    }

    Part {
        visible: root.editor.followChoices.length > 0
        heading: qsTr("Follow")

        EditorChoices {
            objectName: "editorFollow"
            pal: root.pal
            name: qsTr("Follow")
            choices: root.editor.followChoices
            onPicked: value => root.editor.setFollow(value)
        }
    }

    EditorSource {
        id: sourceBlock

        visible: root.editor.sourceShown
        pal: root.pal
        editor: root.editor
    }

    Part {
        visible: root.editor.autoShown
        heading: ""

        Row {
            spacing: 10

            Toggle {
                id: autoToggle

                objectName: "editorAuto"
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                label: qsTr("Download new chapters automatically")
                checked: root.editor.autoOn
                onToggled: {
                    root.editor.setAuto(autoToggle.checked)
                    autoToggle.checked = Qt.binding(() => root.editor.autoOn)
                }
            }

            Label {
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                font: Theme.sans(13.5)
                text: autoToggle.label
                Accessible.ignored: true
            }
        }

        Note {
            text: root.editor.autoReason
        }
    }

    Note {
        objectName: "editorDropped"
        text: root.editor.droppedText
    }

    ProblemCallout {
        objectName: "editorMessage"
        pal: root.pal
        problem: root.editor.message
    }

    // A part of the editor: its label (12.5 px DemiBold, ink2) over its
    // controls, 8 px apart.
    component Part: Column {
        id: part

        property string heading: ""

        width: parent ? parent.width : 0
        spacing: 8

        Label {
            visible: text !== ""
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(12.5, Font.DemiBold)
            text: part.heading
        }
    }

    component Note: Label {
        visible: text !== ""
        width: parent ? parent.width : 0
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
    }

    component EditorPill: PillButton {
        pal: root.pal
        fill: "sunk2"
        size: "s"
        px: 13
        vertPadding: 8
        sidePadding: 14
    }
}
