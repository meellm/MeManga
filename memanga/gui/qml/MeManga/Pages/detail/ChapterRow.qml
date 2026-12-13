pragma ComponentBehavior: Bound
// One chapter in the series page's list, 56 px high: the read mark, the
// title over its state line, the date and the action slot (124 px or
// more, its items at the right, ChapterActions). Every value comes from
// the model; the row keeps nothing of its own, so a recycled row shows its
// new chapter at once. A click outside the buttons opens the reader when
// the chapter is on disk or reads online; a right click asks for its menu.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property ChaptersViewModel chapters
    required property int index
    required property string key
    required property string title
    required property string kind
    required property string mark
    required property bool strong
    required property string subLine
    required property string subTone
    required property string subTip
    required property string date
    required property bool canOpen
    required property string action
    required property string busyText
    required property string send
    required property string a11yName
    // The list's current row; its buttons are tab stops.
    property bool isCurrent: false
    // The current row while the list has keyboard focus.
    property bool ringOn: false

    // An action hid the focused button: the list takes focus back.
    signal focusLost()
    // A right click at x, y of the row.
    signal menuRequested(real x, real y)

    objectName: "chapterRow_" + key

    Accessible.role: Accessible.ListItem
    Accessible.name: a11yName

    Rectangle {
        objectName: "chapterRowFill"
        anchors.fill: parent
        radius: 14
        // The hover fill marks a row that opens (on disk or read online).
        color: root.kind === "current" ? root.pal.accentSoft
             : hover.hovered && root.canOpen ? root.pal.sunk : "transparent"
    }

    HoverHandler {
        id: hover

        cursorShape: root.canOpen ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

    TapHandler {
        onTapped: {
            if (root.canOpen)
                root.chapters.open(root.key)
        }
    }

    TapHandler {
        acceptedButtons: Qt.RightButton
        // On release: no pointer event follows the opening, so nothing
        // takes focus back from the menu.
        onTapped: eventPoint => root.menuRequested(eventPoint.position.x, eventPoint.position.y)
    }

    Item {
        objectName: "chapterMark"
        x: 12
        width: 16
        height: parent.height

        Icon {
            anchors.centerIn: parent
            visible: root.mark === "read"
            pal: root.pal
            name: "check"
            size: 13
            tone: "ink3"
        }

        StatusDot {
            anchors.centerIn: parent
            visible: root.mark !== "read"
            pal: root.pal
            size: 9
            tone: "accent"
        }
    }

    Column {
        id: texts

        objectName: "chapterTexts"
        x: 40
        width: Math.max(0, (dateText.visible ? dateText.x : slot.x) - 12 - x)
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2

        Label {
            objectName: "chapterTitle"
            width: parent.width
            pal: root.pal
            tone: root.strong ? "ink" : "ink2"
            font: Theme.sans(14, root.strong ? Font.DemiBold : Font.Normal)
            text: root.title
            Accessible.ignored: true
        }

        Label {
            id: sub

            objectName: "chapterSub"
            width: Math.min(parent.width, implicitWidth)
            pal: root.pal
            tone: root.subTone
            font: Theme.sans(12)
            text: root.subLine
            Accessible.ignored: true

            // The error behind a failed or unsent chapter, while hovered.
            // A hover handler, not a control: clicks still reach the row.
            HoverHandler {
                id: subHover

                enabled: root.subTip !== ""
            }

            Loader {
                active: subHover.enabled && subHover.hovered
                width: sub.width
                height: sub.height

                sourceComponent: Item {
                    Tooltip {
                        pal: root.pal
                        text: root.subTip
                        visible: true
                    }
                }
            }
        }
    }

    Label {
        id: dateText

        objectName: "chapterDate"
        anchors.right: slot.left
        anchors.rightMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        visible: root.date !== ""
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12)
        text: root.date
        Accessible.ignored: true
    }

    Item {
        id: slot

        objectName: "chapterActions"
        anchors.right: parent.right
        anchors.rightMargin: 10
        width: Math.max(124, items.implicitWidth)
        height: parent.height

        ChapterActions {
            id: items

            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            chapters: root.chapters
            key: root.key
            title: root.title
            action: root.action
            busyText: root.busyText
            send: root.send
            canOpen: root.canOpen
            isCurrent: root.isCurrent
            onFocusLost: root.focusLost()
        }
    }

    FocusRing {
        pal: root.pal
        active: root.ringOn
        cornerRadius: 14
    }
}
