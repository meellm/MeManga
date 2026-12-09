// The settings footer: a 1 px line, 18 px below it the save state (a 7 px
// dot, amber while there are unsaved changes, and the text) at the left;
// "Reset to defaults", "Discard" (while there is something to discard)
// and "Save settings" (dim while there is nothing to save) at the right,
// 14 px apart. Too narrow for one line: the buttons go 10 px below,
// right-aligned. A change of the save text is announced.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    readonly property SettingsViewModel vm: App.settings
    readonly property bool dirty: vm !== null && vm.dirty
    readonly property real stateWidth: 7 + 14 + stateText.implicitWidth
    readonly property bool wraps: stateWidth + 14 + buttons.implicitWidth > width
    readonly property real lineHeight: Math.max(stateText.height, wraps ? 0 : buttons.height)

    objectName: "settingsFooter"
    implicitHeight: 1 + 18 + (wraps ? stateText.height + 10 + buttons.height : lineHeight)
    height: implicitHeight

    Connections {
        target: root.vm

        function onChanged() {
            if (root.visible && stateText.text !== stateText.announced) {
                stateText.announced = stateText.text
                root.Accessible.announce(stateText.text)
            }
        }
    }

    Rectangle {
        objectName: "settingsFooterLine"
        width: parent.width
        height: 1
        color: root.pal.line
    }

    Rectangle {
        objectName: "settingsSaveDot"
        x: 0
        y: 19 + (root.lineHeight - height) / 2
        width: 7
        height: 7
        radius: 3.5
        color: root.pal.tone(root.vm ? root.vm.saveTone : "accent")
    }

    Label {
        id: stateText

        property string announced: text

        objectName: "settingsSaveText"
        x: 21
        y: 19 + (root.lineHeight - height) / 2
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(13)
        text: root.vm ? root.vm.saveText : ""
    }

    Row {
        id: buttons

        objectName: "settingsFooterButtons"
        x: root.width - width
        y: root.wraps ? 19 + stateText.height + 10 : 19 + (root.lineHeight - height) / 2
        spacing: 14

        PillButton {
            id: reset

            objectName: "settingsReset"
            pal: root.pal
            variant: "quiet"
            px: 14
            weight: Font.Medium
            sidePadding: 18
            vertPadding: 10
            text: qsTr("Reset to defaults")
            onClicked: root.vm.resetToDefaults()
        }

        PillButton {
            id: discard

            objectName: "settingsDiscard"
            visible: root.dirty
            pal: root.pal
            fill: "sunk2"
            px: 14
            weight: Font.Medium
            sidePadding: 18
            vertPadding: 10
            text: qsTr("Discard")
            onClicked: root.vm.discard()
            // Leaving while focused hands the focus to "Save settings".
            onVisibleChanged: {
                if (!visible && activeFocus)
                    save.forceActiveFocus(Qt.TabFocusReason)
            }
        }

        PillButton {
            id: save

            objectName: "settingsSave"
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 22
            vertPadding: 10
            opacity: root.dirty ? 1 : 0.45
            text: qsTr("Save settings")
            Accessible.description: root.dirty ? "" : qsTr("Nothing to save")
            onClicked: root.vm.save()
        }
    }
}
