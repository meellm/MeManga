// The settings footer: a 1 px line, 18 px below it the save state (a 7 px
// dot, amber while there are unsaved changes, and the text) at the left;
// "Reset to defaults", "Discard" (while there is something to discard)
// and "Save settings" (dim while there is nothing to save) at the right,
// 14 px apart. Too narrow for one line: the buttons go 10 px below,
// right-aligned. A change of the save text is announced by the footer
// that is in use. The copy pinned to the page's bottom (`pinned`) names
// its parts with the suffix "Pinned". Disabled, it is hidden from
// accessibility.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property bool pinned: false
    readonly property string suffix: pinned ? "Pinned" : ""
    readonly property SettingsViewModel vm: App.settings
    readonly property bool dirty: vm !== null && vm.dirty
    readonly property real stateWidth: 7 + 14 + stateText.implicitWidth
    readonly property bool wraps: stateWidth + 14 + buttons.implicitWidth > width
    readonly property real lineHeight: Math.max(stateText.height, wraps ? 0 : buttons.height)
    // The button that has the keys: "reset", "discard", "save" or "".
    readonly property string focusedButton: reset.activeFocus ? "reset"
                                          : discard.activeFocus ? "discard"
                                          : save.activeFocus ? "save" : ""

    // Gives the keys to button `which` ("discard" goes to "Save settings"
    // while there is nothing to discard).
    function focusButton(which) {
        const target = which === "reset" ? reset
                     : which === "discard" && discard.visible ? discard : save
        target.forceActiveFocus(Qt.OtherFocusReason)
    }
    // Every footer follows the text; only the one in use speaks. Run once
    // the change has settled, when it is known which one that is.
    function announceState() {
        if (stateText.text === stateText.announced)
            return
        stateText.announced = stateText.text
        if (root.visible && root.enabled)
            root.Accessible.announce(stateText.text)
    }

    objectName: "settingsFooter" + suffix
    implicitHeight: 1 + 18 + (wraps ? stateText.height + 10 + buttons.height : lineHeight)
    height: implicitHeight

    Component.onCompleted: stateText.announced = stateText.text

    Connections {
        target: root.vm

        function onChanged() {
            Qt.callLater(root.announceState)
        }
    }

    Rectangle {
        objectName: "settingsFooterLine" + root.suffix
        width: parent.width
        height: 1
        color: root.pal.line
    }

    Rectangle {
        objectName: "settingsSaveDot" + root.suffix
        x: 0
        y: 19 + (root.lineHeight - height) / 2
        width: 7
        height: 7
        radius: 3.5
        color: root.pal.tone(root.vm ? root.vm.saveTone : "accent")
    }

    Label {
        id: stateText

        // The text last spoken or seen; taken once, not bound.
        property string announced

        objectName: "settingsSaveText" + root.suffix
        x: 21
        y: 19 + (root.lineHeight - height) / 2
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(13)
        text: root.vm ? root.vm.saveText : ""
        Accessible.ignored: !root.enabled
    }

    Row {
        id: buttons

        objectName: "settingsFooterButtons" + root.suffix
        x: root.width - width
        y: root.wraps ? 19 + stateText.height + 10 : 19 + (root.lineHeight - height) / 2
        spacing: 14

        PillButton {
            id: reset

            objectName: "settingsReset" + root.suffix
            pal: root.pal
            variant: "quiet"
            px: 14
            weight: Font.Medium
            sidePadding: 18
            vertPadding: 10
            text: qsTr("Reset to defaults")
            Accessible.ignored: !root.enabled
            onClicked: root.vm.resetToDefaults()
        }

        PillButton {
            id: discard

            objectName: "settingsDiscard" + root.suffix
            visible: root.dirty
            pal: root.pal
            fill: "sunk2"
            px: 14
            weight: Font.Medium
            sidePadding: 18
            vertPadding: 10
            text: qsTr("Discard")
            Accessible.ignored: !root.enabled
            onClicked: root.vm.discard()
            // Leaving while focused hands the focus to "Save settings".
            onVisibleChanged: {
                if (!visible && activeFocus)
                    save.forceActiveFocus(Qt.TabFocusReason)
            }
        }

        PillButton {
            id: save

            objectName: "settingsSave" + root.suffix
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 22
            vertPadding: 10
            opacity: root.dirty ? 1 : 0.45
            text: qsTr("Save settings")
            Accessible.description: root.dirty ? "" : qsTr("Nothing to save")
            Accessible.ignored: !root.enabled
            onClicked: root.vm.save()
        }
    }
}
