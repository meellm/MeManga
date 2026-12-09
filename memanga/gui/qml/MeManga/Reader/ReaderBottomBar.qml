pragma ComponentBehavior: Bound
// The reader's bottom bar, 46 px: a 1 px sunk2 line at its top, then,
// centred in the 45 px under it, 20 px from the sides and 14 px apart:
// the seek slider (the rest of the width; one step per view, or per page
// in the strip; mirrored right to left), the page field "N / T" (104 px;
// a click or G turns it into a number entry) and the percentage (38 px).
// The slider only previews while it is held (the page field shows the
// target) and jumps once on release; its value follows the view-model
// only while it is not held. The slider and the page field take focus by
// Tab only; the slider's keys are the reader's (it never moves by key).
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
    property Item keyTarget: null
    readonly property bool entryOpen: entry.visible
    // The slider is held.
    readonly property bool seekPressed: seek.pressed

    objectName: "readerBottomBar"
    implicitHeight: 46
    color: pal.bg

    Rectangle {
        objectName: "readerBottomBarLine"
        width: parent.width
        height: 1
        color: root.pal.sunk2
    }

    Slider {
        id: seek

        function sync() {
            if (!pressed)
                value = root.vm.seekUnit
        }

        objectName: "readerSeek"
        x: 20
        y: 1 + Math.round((root.height - 1 - height) / 2)
        width: Math.max(0, field.x - 14 - x)
        pal: root.pal
        label: qsTr("Reading progress")
        from: 0
        to: Math.max(1, root.vm.seekUnits - 1)
        stepSize: 1
        snapMode: T.Slider.SnapAlways
        rtl: root.vm.seekMirrored
        enabled: root.vm.seekEnabled
        focusPolicy: Qt.TabFocus

        Component.onCompleted: sync()
        onToChanged: sync()
        onPressedChanged: {
            if (pressed) {
                root.vm.seekPressed(Math.round(value))
            } else {
                root.vm.seekReleased(Math.round(value))
                sync()
            }
        }
        onMoved: root.vm.seekMoved(Math.round(value))
        // A press on the track can move the handle before `pressed` is
        // set: the held value follows every change while pressed.
        onValueChanged: {
            if (pressed)
                root.vm.seekMoved(Math.round(value))
        }

        Keys.onPressed: event => {
            switch (event.key) {
            case Qt.Key_Tab:
            case Qt.Key_Backtab:
                event.accepted = false
                return
            case Qt.Key_Return:
            case Qt.Key_Enter:
                event.accepted = true
                return
            default:
                // The reader's keys; any other key is kept here so the
                // handle never moves by key.
                root.vm.key(event.key, event.modifiers, event.isAutoRepeat)
                event.accepted = true
            }
        }
    }

    Connections {
        target: root.vm

        function onChanged() {
            seek.sync()
        }

        function onPageEntryRequested() {
            entry.open()
        }
    }

    ReaderBarButton {
        id: field

        objectName: "readerPageField"
        x: percent.x - 14 - width
        y: 1 + Math.round((root.height - 1 - height) / 2)
        width: 104
        topPadding: 5
        bottomPadding: 5
        leftPadding: 4
        rightPadding: 4
        visible: !entry.visible
        vm: root.vm
        pal: root.pal
        enabled: root.vm.controlsEnabled
        text: root.vm.pageText
        toolTip: qsTr("Go to page (G)")
        Accessible.name: qsTr("Go to page")
        Accessible.description: root.vm.pageDescription
        onClicked: entry.open()

        background: Rectangle {
            objectName: "readerPageFieldFill"
            radius: 8
            color: field.hovered || field.down ? root.pal.sunk2 : "transparent"
        }

        contentItem: Label {
            objectName: "readerPageFieldText"
            pal: root.pal
            text: field.text
            font: Theme.mono(13, Font.Medium)
            tone: "ink2"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            Accessible.ignored: true
        }
    }

    PageEntry {
        id: entry

        x: field.x
        y: 1 + Math.round((root.height - 1 - height) / 2)
        vm: root.vm
        pal: root.pal
        keyTarget: root.keyTarget
    }

    Label {
        id: percent

        objectName: "readerPercent"
        x: root.width - 20 - width
        y: 1 + Math.round((root.height - 1 - height) / 2)
        width: 38
        pal: root.pal
        text: root.vm.percentText
        font: Theme.mono(12)
        tone: "ink3"
        horizontalAlignment: Text.AlignRight
        Accessible.ignored: true
    }
}
