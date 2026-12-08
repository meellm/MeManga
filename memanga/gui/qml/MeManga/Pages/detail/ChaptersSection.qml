pragma ComponentBehavior: Bound
// The series page's chapters, below the option cards: a header with the
// unread count, "Download from chapter…" and the sort pill (the two pills
// on their own line, right-aligned, when the header does not fit), the
// filter chips, the list, a text when there is nothing to list, and under
// a long list "Showing the latest 12 · Show all N". Tab order: the
// download pill, the sort pill, the chips, the list, the current row's
// buttons, the link.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property ChaptersViewModel chapters
    required property PageScroller scroller
    // This section's top in the scroller's content.
    required property real contentTop

    readonly property alias sortPill: pill
    readonly property alias rangePill: rangePill
    readonly property alias sortMenu: menu
    readonly property alias list: chapterList
    property bool openedByKey: false

    function openMenu(byKey) {
        openedByKey = byKey
        menu.popup(pill, 0, pill.height + 4)
        if (byKey) {
            const index = chapters.sortChoices.findIndex(choice => choice.value === chapters.sort)
            menu.currentIndex = Math.max(0, index)
            const item = menu.itemAt(menu.currentIndex)
            if (item)
                item.forceActiveFocus(Qt.TabFocusReason)
        }
    }

    objectName: "chaptersSection"

    Item {
        width: 1
        height: 34
    }

    Item {
        id: header

        // The two pills and the 8 px between them, as far as they are shown.
        readonly property real pillsWidth: (rangePill.visible ? rangePill.implicitWidth : 0)
                                           + (rangePill.visible && pill.visible ? 8 : 0)
                                           + (pill.visible ? pill.implicitWidth : 0)
        readonly property bool wraps: heading.implicitWidth + 16 + unread.implicitWidth + 16
                                      + pillsWidth > width

        objectName: "chaptersHeader"
        width: parent.width
        height: wraps ? heading.height + 8 + pill.height : Math.max(heading.height, pill.height)

        Heading {
            id: heading

            objectName: "chaptersHeading"
            pal: root.pal
            px: 30
            text: qsTr("Chapters")
        }

        Label {
            id: unread

            objectName: "chaptersUnread"
            x: heading.implicitWidth + 16
            anchors.baseline: heading.baseline
            width: Math.min(implicitWidth, Math.max(0, header.width - x))
            visible: text !== ""
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            text: root.chapters.unreadText
        }

        PillButton {
            id: rangePill

            objectName: "downloadRange"
            x: (pill.visible ? pill.x - 8 : header.width) - width
            y: header.wraps ? heading.height + 8 : (heading.height - height) / 2
            visible: root.chapters.canOpenRange
            pal: root.pal
            fill: "sunk2"
            px: 13
            weight: Font.Medium
            sidePadding: 14
            vertPadding: 7
            text: qsTr("Download from chapter…")
            onClicked: root.chapters.openRange()
        }

        PillButton {
            id: pill

            objectName: "chapterSort"
            x: header.width - width
            y: header.wraps ? heading.height + 8 : (heading.height - height) / 2
            visible: root.chapters.total > 0
            pal: root.pal
            fill: "sunk2"
            px: 13
            weight: Font.Medium
            sidePadding: 14
            vertPadding: 7
            trailingGlyph: "chevron-down"
            text: root.chapters.sortLabel
            Accessible.name: qsTr("Sort chapters, %1").arg(root.chapters.sortLabel)
            onClicked: root.openMenu(pill.visualFocus)
            Keys.onDownPressed: root.openMenu(true)
        }
    }

    Item {
        width: 1
        height: 10
    }

    ChapterChips {
        id: chips

        width: parent.width
        visible: root.chapters.total > 0
        pal: root.pal
        chapters: root.chapters
    }

    Item {
        width: 1
        height: 10
        visible: chips.visible
    }

    ChapterList {
        id: chapterList

        width: parent.width
        visible: count > 0
        pal: root.pal
        chapters: root.chapters
        scroller: root.scroller
        frameTop: root.contentTop + y
    }

    Item {
        objectName: "chaptersEmpty"
        width: parent.width
        height: empty.height + 48
        visible: root.chapters.emptyText !== ""

        Label {
            id: empty

            y: 24
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            text: root.chapters.emptyText
        }
    }

    Item {
        objectName: "chaptersFooter"
        width: parent.width
        height: 16 + footerRow.height
        visible: root.chapters.hasMore

        Row {
            id: footerRow

            objectName: "chaptersFooterRow"
            x: (parent.width - width) / 2
            y: 16
            spacing: 4

            Label {
                anchors.baseline: showAll.baseline
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(13)
                text: root.chapters.listNote
            }

            LinkButton {
                id: showAll

                objectName: "showAll"
                pal: root.pal
                px: 13
                text: root.chapters.listLink
                onClicked: {
                    const collapsing = !root.chapters.collapsed
                    root.chapters.toggleAll()
                    if (collapsing)
                        root.scroller.ensureSpan(root.contentTop + header.y,
                                                 root.contentTop + header.y + header.height)
                }
            }
        }
    }

    Menu {
        id: menu

        objectName: "chapterSortMenu"
        pal: root.pal
        onClosed: pill.forceActiveFocus(root.openedByKey ? Qt.TabFocusReason
                                                         : Qt.OtherFocusReason)
    }

    // One radio row per choice, the current one checked.
    Instantiator {
        model: root.chapters.sortChoices

        delegate: MenuItem {
            required property var modelData

            objectName: "chapterSortChoice"
            pal: root.pal
            radio: true
            text: modelData.label
            checked: modelData.value === root.chapters.sort
            onTriggered: root.chapters.setSort(modelData.value)
        }

        onObjectAdded: (index, object) => menu.insertItem(index, object)
        onObjectRemoved: (index, object) => menu.removeItem(object)
    }
}
