// A settings row with a folder or file path, then a button ("Open
// folder"). The path sits in the value chip's look (sunk, radius 10,
// 7 / 12 padding, Geist Mono 12.5 px), at most 320 wide and one line, as
// read-only text that can be selected and copied by hand; a path that
// does not fit shows its end, and the whole of it as tool tip.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

SettingRow {
    id: root

    property string path: ""
    property string buttonText: qsTr("Open folder")

    signal open()

    control: pathText
    preferredControlsWidth: Math.min(chip.implicitWidth, 320) + 16 + openButton.implicitWidth

    T.Control {
        id: chip

        objectName: "settingPath"
        width: Math.min(implicitWidth, 320,
                        Math.max(60, root.controlsRoom - openButton.implicitWidth - 16))
        topPadding: 7
        bottomPadding: 7
        leftPadding: 12
        rightPadding: 12
        hoverEnabled: true
        implicitWidth: pathText.implicitWidth + leftPadding + rightPadding
        implicitHeight: pathText.implicitHeight + topPadding + bottomPadding

        background: Rectangle {
            radius: 10
            color: root.pal.sunk
        }

        contentItem: TextInput {
            id: pathText

            function showEnd() {
                if (!activeFocus)
                    cursorPosition = length
            }

            objectName: "settingPathText"
            clip: true
            readOnly: true
            selectByMouse: true
            activeFocusOnTab: true
            autoScroll: true
            font: Theme.mono(12.5)
            color: root.pal.ink
            selectionColor: root.pal.selection
            selectedTextColor: root.pal.selectionInk
            text: root.path
            Accessible.role: Accessible.EditableText
            Accessible.name: root.label + ": " + root.path
            Accessible.readOnly: true

            onTextChanged: showEnd()
            onWidthChanged: showEnd()
            onActiveFocusChanged: {
                if (!activeFocus) {
                    deselect()
                    showEnd()
                }
            }
            Component.onCompleted: showEnd()
        }

        FocusRing {
            pal: root.pal
            active: pathText.activeFocus
            gap: 1
            cornerRadius: 10
        }

        TooltipLoader {
            owner: chip
            pal: root.pal
            text: pathText.contentWidth > pathText.width ? root.path : ""
        }
    }

    RowButton {
        id: openButton

        objectName: "settingPathOpen"
        pal: root.pal
        text: root.buttonText
        Accessible.description: root.label
        onClicked: root.open()
    }
}
