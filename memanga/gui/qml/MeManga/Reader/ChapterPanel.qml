// A chapter's end panel (or start panel with `start`): a surface card
// min(420, available - 48) wide, radius 24, padding 32, its content
// centred: the serif heading, "Marked as read" (end), the accent button to
// the next (or previous) chapter or why there is none, "Back to series"
// (end) and the key hint. Each item sits its margin under the one before;
// an item without text takes no room. Presses on the card are its own.
// When it hides while one of its buttons has focus, the page takes it.
// `revealed(y, height)`: Tab brought focus to a button at that place in
// the card.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
    property bool start: false
    property Item keyTarget: null
    property real available: 0
    readonly property real inner: Math.max(0, width - 64)
    readonly property bool holdsFocus: next.activeFocus || back.activeFocus
                                       || previous.activeFocus

    signal revealed(real y, real height)

    function park() {
        if (!root.visible && root.keyTarget)
            root.keyTarget.forceActiveFocus(Qt.OtherFocusReason)
    }

    width: Math.min(420, Math.max(0, available - 48))
    height: column.height + 64
    radius: 24
    color: pal.surface
    onHoldsFocusChanged: {
        if (!holdsFocus && !visible)
            Qt.callLater(root.park)
    }

    Accessible.role: Accessible.Grouping
    Accessible.name: heading.text

    TapHandler {
        gesturePolicy: TapHandler.ReleaseWithinBounds
    }
    HoverHandler {
        cursorShape: Qt.ArrowCursor
    }

    Column {
        id: column

        x: 32
        y: 32
        width: root.inner

        Heading {
            id: heading

            objectName: "panelTitle"
            width: root.inner
            pal: root.pal
            px: 34
            text: root.start ? root.vm.startTitle : root.vm.endTitle
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            lineHeight: 36 // ceil(34 * 1.05) per line
            lineHeightMode: Text.FixedHeight
            horizontalAlignment: Text.AlignHCenter
        }

        PanelSlot {
            margin: 8
            shown: !root.start && root.vm.endText !== ""
            Label {
                anchors.bottom: parent.bottom
                objectName: "panelRead"
                width: root.inner
                pal: root.pal
                text: root.vm.endText
                font: Theme.sans(13)
                tone: "ink3"
                horizontalAlignment: Text.AlignHCenter
            }
        }

        PanelSlot {
            margin: 20
            shown: !root.start && root.vm.nextText !== ""
            PanelButton {
                id: next

                anchors.bottom: parent.bottom
                objectName: "panelNext"
                width: root.inner
                vm: root.vm
                pal: root.pal
                accent: true
                text: root.vm.nextText
                Accessible.name: root.vm.nextName
                onClicked: root.vm.nextChapter()
                onRevealed: root.revealed(next.mapToItem(root, 0, 0).y, next.height)
            }
        }

        PanelSlot {
            margin: 20
            shown: !root.start && root.vm.noNextText !== ""
            Label {
                anchors.bottom: parent.bottom
                objectName: "panelNoNext"
                width: root.inner
                pal: root.pal
                text: root.vm.noNextText
                font: Theme.sans(13.5)
                tone: "ink2"
                horizontalAlignment: Text.AlignHCenter
            }
        }

        PanelSlot {
            margin: 8
            shown: !root.start
            PanelButton {
                id: back

                anchors.bottom: parent.bottom
                objectName: "panelBack"
                width: root.inner
                vm: root.vm
                pal: root.pal
                text: qsTr("Back to series")
                onClicked: root.vm.back()
                onRevealed: root.revealed(back.mapToItem(root, 0, 0).y, back.height)
            }
        }

        PanelSlot {
            margin: 20
            shown: root.start && root.vm.prevText !== ""
            PanelButton {
                id: previous

                anchors.bottom: parent.bottom
                objectName: "panelPrevious"
                width: root.inner
                vm: root.vm
                pal: root.pal
                accent: true
                text: root.vm.prevText
                Accessible.name: root.vm.prevName
                onClicked: root.vm.previousChapter()
                onRevealed: root.revealed(previous.mapToItem(root, 0, 0).y, previous.height)
            }
        }

        PanelSlot {
            margin: root.start ? 14 : 10
            shown: (root.start ? root.vm.startHint : root.vm.endHint) !== ""
            Label {
                anchors.bottom: parent.bottom
                objectName: "panelHint"
                width: root.inner
                pal: root.pal
                text: root.start ? root.vm.startHint : root.vm.endHint
                font: Theme.sans(12)
                tone: "ink3"
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }
}
