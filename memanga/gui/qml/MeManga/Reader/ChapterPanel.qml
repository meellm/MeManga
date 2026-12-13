// A chapter's end panel (or start panel with `start`): a surface card
// min(420, available - 48) wide, radius 24, padding 32, its content
// centred: the serif heading, "Marked as read" (end), the accent button to
// the next (or previous) chapter or why there is none, "Back to series"
// (end) and the key hint. Each item sits its margin under the one before;
// an item without text takes no room. Presses on the card are its own.
// When it hides while one of its buttons has focus (or the focus was
// dropped with it), the page takes it.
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
    // A button had the focus while the panel showed.
    property bool hadFocus: false

    signal revealed(real y, real height)

    // Hidden: the page takes the focus when it is still on a button here,
    // when the hide dropped it (nothing, or an item above the panel has
    // it) or when it sits on an item that is hidden too.
    function park() {
        if (root.visible || !root.keyTarget)
            return
        const item = root.Window.activeFocusItem
        let lost = root.holdsFocus || !item || !item.visible
        for (let above = root.parent; !lost && above; above = above.parent)
            lost = above === item
        if (lost)
            root.keyTarget.forceActiveFocus(Qt.OtherFocusReason)
    }

    width: Math.min(420, Math.max(0, available - 48))
    height: column.height + 64
    radius: 24
    color: pal.surface
    onHoldsFocusChanged: {
        if (holdsFocus)
            hadFocus = true
        else if (!visible)
            Qt.callLater(root.park)
    }
    // Hidden with the focus on a button (Qt may keep it there, or drop it).
    onVisibleChanged: {
        if (!visible && hadFocus)
            Qt.callLater(root.park)
        hadFocus = holdsFocus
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
            // ceil(34 * 1.05) = 36 per line, the glyphs centred in it:
            // a fixed line height alone leaves a one-line text at the
            // font's own height.
            height: Math.max(1, lineCount) * 36
            text: root.start ? root.vm.startTitle : root.vm.endTitle
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            lineHeight: 36
            lineHeightMode: Text.FixedHeight
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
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
