pragma ComponentBehavior: Bound
// The chapter rows inside the page's own scroller: this frame is as high
// as every row (56 px rows, 58 px apart), and a ListView no taller than
// the viewport slides inside it to the part the page shows, so only the
// rows in view (and a few around them) exist and the page keeps one
// scroll position. The list is one tab stop: Up / Down / Home / End move
// the current row and scroll the page to it; Return, Enter and Space run
// its main action (open, download or retry); the Menu key or Shift+F10
// asks for its menu, as a right click on any row does. Tab then reaches
// the current row's buttons, and no other row's.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: frame

    required property Scheme pal
    required property ChaptersViewModel chapters
    required property PageScroller scroller
    // The frame's top in the scroller's content.
    required property real frameTop

    readonly property int rowHeight: 56
    readonly property int pitch: 58
    readonly property int count: list.count
    readonly property alias view: list
    // How far the shown part starts below the frame's top.
    readonly property real offset: Math.max(0, Math.min(height - list.height,
                                                        scroller.contentY - frameTop))

    // The menu of chapter `num` at x, y of `anchor` (its row).
    signal menuRequested(string num, Item anchor, real x, real y, bool fromKeyboard)

    // The content span of row `index`.
    function showRow(index) {
        if (index < 0 || index >= count)
            return
        const top = frameTop + index * pitch
        scroller.ensureSpan(top, top + rowHeight)
    }
    function moveTo(index) {
        if (count === 0)
            return
        list.currentIndex = Math.max(0, Math.min(count - 1, index))
        showRow(list.currentIndex)
    }
    function keyAt(index) {
        const values = chapters.model.get(index)
        return values.key === undefined ? "" : values.key
    }
    // The current row's main action.
    function activate() {
        const key = keyAt(list.currentIndex)
        if (key !== "")
            chapters.activate(key)
    }
    // The current row's menu, from the keyboard.
    function requestMenu() {
        const key = keyAt(list.currentIndex)
        showRow(list.currentIndex)
        if (key !== "" && list.currentItem)
            menuRequested(key, list.currentItem, 12, 12, true)
    }
    // A row's action hid its focused button: focus back on the list, at
    // that row.
    function takeFocus(index) {
        list.currentIndex = index
        list.forceActiveFocus(Qt.TabFocusReason)
    }

    objectName: "chapterList"
    implicitHeight: count > 0 ? count * pitch - 2 : 0
    height: implicitHeight

    // The current row's menu, as the Menu key opens it. A shortcut and not
    // only the key handler: on Windows, Shift+F10 reaches the window as a
    // key only while a shortcut for it is enabled.
    Shortcut {
        objectName: "chapterMenuShortcut"
        sequences: ["Shift+F10"]
        enabled: list.activeFocus
        onActivated: frame.requestMenu()
    }

    ListView {
        id: list

        objectName: "chapterRows"
        y: frame.offset
        width: frame.width
        height: Math.min(frame.height, frame.scroller.height)
        // Only this binding moves the view.
        contentY: originY + frame.offset
        interactive: false
        // Rows only ever sit inside the frame, and the page clips; not
        // clipping here keeps the focus ring of the first and last row.
        clip: false
        spacing: frame.pitch - frame.rowHeight
        reuseItems: true
        cacheBuffer: 4 * frame.pitch
        keyNavigationEnabled: false
        highlightFollowsCurrentItem: false
        activeFocusOnTab: true
        boundsBehavior: Flickable.StopAtBounds
        model: frame.chapters.model

        Accessible.role: Accessible.List
        Accessible.name: qsTr("Chapters")

        onActiveFocusChanged: {
            if (activeFocus)
                frame.showRow(currentIndex)
        }
        onCountChanged: {
            if (currentIndex >= count)
                currentIndex = count - 1
            else if (currentIndex < 0 && count > 0)
                currentIndex = 0
        }

        Keys.onPressed: event => {
            if (event.key === Qt.Key_Menu
                    || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                event.accepted = true
                frame.requestMenu()
                return
            }
            switch (event.key) {
            case Qt.Key_Up:
                frame.moveTo(list.currentIndex - 1)
                break
            case Qt.Key_Down:
                frame.moveTo(list.currentIndex + 1)
                break
            case Qt.Key_Home:
                frame.moveTo(0)
                break
            case Qt.Key_End:
                frame.moveTo(list.count - 1)
                break
            case Qt.Key_Return:
            case Qt.Key_Enter:
            case Qt.Key_Space:
                frame.activate()
                break
            default:
                return
            }
            event.accepted = true
        }

        delegate: ChapterRow {
            id: row

            width: list.width
            height: frame.rowHeight
            pal: frame.pal
            chapters: frame.chapters
            isCurrent: ListView.isCurrentItem
            // The list is a focus scope and gives its current row the focus
            // of that scope: the keys are on the row, or on the list itself
            // after a button let go of them. A row button has its own ring.
            ringOn: isCurrent && list.activeFocus
                    && (row.activeFocus || list.Window.activeFocusItem === list)
            onFocusLost: frame.takeFocus(index)
            onMenuRequested: (x, y) => frame.menuRequested(row.key, row, x, y, false)
        }
    }
}
