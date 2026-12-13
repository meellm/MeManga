// The page field as a number entry (G, or a click on the field): 104 px,
// a sunk2 rectangle of radius 8, padding 4, the number in Mono 13 px
// Medium ink, centred, "Page" in ink3 while empty. Return or Enter
// closes it and goes to the page typed; Escape closes it; losing focus
// closes it and leaves the focus where it went. Every key pressed in it
// is its own. Closing gives the focus back to where it was when it
// opened (the page when that item is gone). A new chapter or state
// closes it.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
    property Item keyTarget: null
    // The item that had focus when the entry opened.
    property Item returnTo: null
    readonly property string shown: vm.chapterText + "|" + vm.state

    function open() {
        if (visible)
            return
        returnTo = root.Window.activeFocusItem
        input.text = String(root.vm.pageNumber)
        visible = true
        input.forceActiveFocus(Qt.OtherFocusReason)
        input.selectAll()
    }

    // Closed by the focus going elsewhere: nothing more.
    function dismiss() {
        visible = false
        returnTo = null
    }

    function close(jump) {
        if (!visible)
            return
        const typed = input.text
        const from = returnTo
        visible = false
        returnTo = null
        if (jump && typed !== "")
            root.vm.goToPage(parseInt(typed, 10))
        // Checked once hidden: the page field shows again by then.
        const target = from && from.visible && from.enabled ? from : keyTarget
        if (target)
            target.forceActiveFocus(Qt.OtherFocusReason)
    }

    objectName: "readerPageEntry"
    visible: false
    width: 104
    height: input.implicitHeight + 8
    radius: 8
    color: pal.sunk2
    onShownChanged: close(false)

    TextInput {
        id: input

        objectName: "readerPageEntryInput"
        anchors.fill: parent
        anchors.margins: 4
        font: Theme.mono(13, Font.Medium)
        color: root.pal.ink
        selectionColor: root.pal.accent
        selectedTextColor: root.pal.accentInk
        horizontalAlignment: TextInput.AlignHCenter
        verticalAlignment: TextInput.AlignVCenter
        selectByMouse: true
        inputMethodHints: Qt.ImhDigitsOnly
        validator: RegularExpressionValidator {
            regularExpression: /\d{0,5}/
        }
        Accessible.role: Accessible.EditableText
        Accessible.name: qsTr("Page number")

        onAccepted: root.close(true)
        onActiveFocusChanged: {
            if (!activeFocus && root.visible)
                root.dismiss()
        }
        // After the input's own handling: Escape closes; whatever it did
        // not take stays here (no key reaches the reader).
        Keys.priority: Keys.AfterItem
        Keys.onPressed: event => {
            event.accepted = true
            if (event.key === Qt.Key_Escape)
                root.close(false)
        }

        Label {
            objectName: "readerPageEntryPlaceholder"
            anchors.fill: parent
            visible: input.text === ""
            pal: root.pal
            text: qsTr("Page")
            font: Theme.mono(13, Font.Medium)
            tone: "ink3"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            Accessible.ignored: true
        }
    }
}
