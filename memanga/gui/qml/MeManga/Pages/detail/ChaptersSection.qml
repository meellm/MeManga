pragma ComponentBehavior: Bound
// The series page's chapters, below the option cards: a header with the
// unread count, "Download from chapter…", "Mark all read" and the sort
// pill (the pills on their own line, right-aligned, when the header does
// not fit), the filter chips, the list, a text when there is nothing to
// list, and under a long list "Showing the latest 12 · Show all N". A
// chapter's menu opens over the list. Tab order: the download pill, "Mark
// all read", the sort pill, the chips, the list, the current row's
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
    readonly property alias markAllPill: markAll
    readonly property alias sortMenu: menu
    readonly property alias list: chapterList
    property bool openedByKey: false

    function openMenu(byKey) {
        openedByKey = byKey
        const index = byKey ? Math.max(0, chapters.sortChoices.findIndex(
                                  choice => choice.value === chapters.sort))
                            : -1
        menu.openAt(pill, 0, pill.height + 4, index)
    }
    // Focus after the chapter menu a key opened: its row, or the filters
    // when the list no longer shows any.
    function refocus(num) {
        if (!visible || App.dialogs.depth > 0)
            return
        const index = chapters.model.rowOf(num)
        if (chapterList.count > 0)
            chapterList.takeFocus(index >= 0 ? index : Math.max(0, chapterList.view.currentIndex))
        else
            chips.focusChip(0)
    }

    objectName: "chaptersSection"

    Item {
        width: 1
        height: 34
    }

    Item {
        id: header

        // The pills shown and the 8 px between them.
        readonly property real pillsWidth: {
            const shown = [rangePill, markAll, pill].filter(p => p.visible)
            return shown.reduce((sum, p) => sum + p.implicitWidth, 0)
                   + Math.max(0, shown.length - 1) * 8
        }
        // Where the pill left of the sort pill ends, and left of "Mark all read".
        readonly property real sortLeft: pill.visible ? pill.x - 8 : width
        readonly property real markLeft: markAll.visible ? markAll.x - 8 : sortLeft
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
            x: header.markLeft - width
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
            id: markAll

            objectName: "markAllRead"
            x: header.sortLeft - width
            y: header.wraps ? heading.height + 8 : (heading.height - height) / 2
            visible: root.chapters.total > 0
            enabled: root.chapters.canMarkAllRead
            pal: root.pal
            fill: "sunk2"
            px: 13
            weight: Font.Medium
            sidePadding: 14
            vertPadding: 7
            text: qsTr("Mark all read")
            onClicked: root.chapters.markAllRead()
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
        // Placed in the list, not in the row: a row scrolled out of view
        // may go while its menu is open.
        onMenuRequested: (num, anchor, x, y, fromKeyboard) => {
            const at = anchor.mapToItem(chapterList, x, y)
            chapterMenu.openFor(num, chapterList, at.x, at.y, fromKeyboard)
        }
    }

    ChapterMenu {
        id: chapterMenu

        pal: root.pal
        chapters: root.chapters
        // After the list has followed the action. A menu the pointer
        // opened leaves focus where it was.
        onClosed: {
            if (chapterMenu.byKey)
                Qt.callLater(root.refocus, chapterMenu.num)
        }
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
