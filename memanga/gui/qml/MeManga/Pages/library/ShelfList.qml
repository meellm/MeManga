pragma ComponentBehavior: Bound
// The shelf as a list: one 68 px row per series, full width, a hairline
// above every row but the first, inside the page's own scroller. As in the
// grid, a row's drawn content is created once it comes within 600 px of
// the viewport and kept afterwards. Up, Down, Home and End move between
// rows; a right button press, the Menu key or Shift+F10 asks for the
// row's menu.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property var model // a LibraryModel
    // The scroller's viewport in this item's coordinates.
    required property real viewTop
    required property real viewHeight

    readonly property int rowHeight: 68
    readonly property int band: 600
    readonly property int count: repeater.count

    signal opened(string key)
    // The row menu for `key`, at (x, y) in `anchor`; `fromKeyboard` when
    // asked with a key.
    signal menuRequested(string key, Item anchor, real x, real y, bool fromKeyboard)

    function rowAt(index) {
        return repeater.itemAt(index)
    }
    function focusRow(index, reason) {
        const row = repeater.itemAt(index)
        if (row)
            row.forceActiveFocus(reason === undefined ? Qt.TabFocusReason : reason)
    }
    // Focuses the row of `key`; false when it is not shown.
    function focusKey(key, reason) {
        const index = model.rowOf(key)
        if (index < 0 || !repeater.itemAt(index))
            return false
        focusRow(index, reason)
        return true
    }
    // Gives content to the rows within `band` of the viewport.
    function latchVisible() {
        if (!visible || width <= 0 || viewHeight <= 0 || count === 0)
            return
        const first = Math.max(0, Math.floor((viewTop - band) / rowHeight))
        const last = Math.min(count - 1, Math.floor((viewTop + viewHeight + band) / rowHeight))
        for (let i = first; i <= last; ++i) {
            const row = repeater.itemAt(i)
            if (row)
                row.near = true
        }
    }

    implicitHeight: count * rowHeight
    height: implicitHeight

    onWidthChanged: settle.restart()
    onViewHeightChanged: settle.restart()
    onCountChanged: settle.restart()
    onVisibleChanged: settle.restart()
    onViewTopChanged: {
        if (!settle.running)
            latchVisible()
    }

    // Runs once the current layout pass is over.
    Timer {
        id: settle

        interval: 0
        onTriggered: root.latchVisible()
    }

    Repeater {
        id: repeater

        model: root.model
        onItemAdded: settle.restart()

        delegate: T.AbstractButton {
            id: row

            required property int index
            required property string key
            required property string title
            required property string coverUrl
            required property string source
            required property string readText
            required property string statusLabel
            required property string statusTone
            required property string badge
            required property string a11yName

            // Set by the list (latchVisible); content once created stays.
            property bool near: false

            function move(event) {
                if (event.key === Qt.Key_Menu
                        || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                    event.accepted = true
                    root.menuRequested(key, row, 12, 12, true)
                    return
                }
                let target
                switch (event.key) {
                case Qt.Key_Up: target = index - 1; break
                case Qt.Key_Down: target = index + 1; break
                case Qt.Key_Home: target = 0; break
                case Qt.Key_End: target = root.count - 1; break
                default: return
                }
                event.accepted = true
                if (target >= 0 && target < root.count && target !== index)
                    root.focusRow(target)
            }

            objectName: "shelfRow"
            y: index * root.rowHeight
            width: root.width
            height: root.rowHeight
            padding: 0
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus

            Accessible.role: Accessible.Button
            Accessible.name: a11yName
            Accessible.description: qsTr("Opens the series")

            onClicked: root.opened(key)
            Keys.onReturnPressed: row.clicked()
            Keys.onEnterPressed: row.clicked()
            Keys.onPressed: event => row.move(event)

            background: Rectangle {
                objectName: "shelfRowFill"
                radius: 12
                color: row.hovered || row.visualFocus ? root.pal.sunk : "transparent"
            }

            contentItem: Loader {
                objectName: "shelfRowLoader"
                active: row.near

                sourceComponent: ShelfRow {
                    pal: root.pal
                    title: row.title
                    coverUrl: row.coverUrl
                    source: row.source
                    readText: row.readText
                    statusLabel: row.statusLabel
                    statusTone: row.statusTone
                    badge: row.badge
                }
            }

            Hairline {
                objectName: "shelfRowLine"
                width: row.width
                pal: root.pal
                visible: row.index > 0
            }

            HoverHandler {
                cursorShape: Qt.PointingHandCursor
            }

            TapHandler {
                acceptedButtons: Qt.RightButton
                // On release: no pointer event follows the opening, so
                // nothing takes focus back from the menu.
                onTapped: (eventPoint, button) => root.menuRequested(
                              row.key, row, eventPoint.position.x, eventPoint.position.y,
                              false)
            }
        }
    }
}
