pragma ComponentBehavior: Bound
// The shelf's cards in columns of at least 148 px, inside the page's own
// scroller (no nested scrolling view). Every row gets a light card button;
// its drawn content is created once the card comes within 600 px of the
// viewport and kept afterwards. The grid decides which cards are near, and
// only once the layout has settled (while the page is still being laid
// out every card would seem near). Arrow keys, Home and End move between
// cards without wrapping. A right button press, the Menu key or Shift+F10
// asks for the card's menu.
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

    readonly property int gapX: 20
    readonly property int gapY: 26
    readonly property int minCell: 148
    readonly property int band: 600
    readonly property int columns: Math.max(1, Math.floor((width + gapX) / (minCell + gapX)))
    readonly property int cellWidth: Math.max(0, Math.floor((width - (columns - 1) * gapX) / columns))
    readonly property int coverHeight: Math.round(cellWidth * 1.5)
    readonly property int cardHeight: coverHeight + 9 + 18 + 3 + 15
    readonly property int count: repeater.count
    readonly property int rows: Math.ceil(count / columns)

    signal opened(string key)
    // The card menu for `key`, at (x, y) in `anchor`; `fromKeyboard` when
    // asked with a key.
    signal menuRequested(string key, Item anchor, real x, real y, bool fromKeyboard)

    function cellX(column) {
        return columns > 1 ? Math.round(column * (width - cellWidth) / (columns - 1)) : 0
    }
    function cellY(row) {
        return row * (cardHeight + gapY)
    }
    function cardAt(index) {
        return repeater.itemAt(index)
    }
    function focusCard(index, reason) {
        const card = repeater.itemAt(index)
        if (card)
            card.forceActiveFocus(reason === undefined ? Qt.TabFocusReason : reason)
    }
    // Focuses the card of `key`; false when it is not shown.
    function focusKey(key, reason) {
        const index = model.rowOf(key)
        if (index < 0 || !repeater.itemAt(index))
            return false
        focusCard(index, reason)
        return true
    }
    // Gives content to the cards of the rows within `band` of the viewport.
    function latchVisible() {
        if (!visible || width <= 0 || viewHeight <= 0 || count === 0)
            return
        const pitch = cardHeight + gapY
        const first = Math.max(0, Math.floor((viewTop - band) / pitch))
        const last = Math.min(rows - 1, Math.floor((viewTop + viewHeight + band) / pitch))
        for (let row = first; row <= last; ++row) {
            for (let column = 0; column < columns; ++column) {
                const card = repeater.itemAt(row * columns + column)
                if (card)
                    card.near = true
            }
        }
    }

    implicitHeight: rows > 0 ? rows * cardHeight + (rows - 1) * gapY : 0
    height: implicitHeight

    onWidthChanged: settle.restart()
    onViewHeightChanged: settle.restart()
    onCountChanged: settle.restart()
    onColumnsChanged: settle.restart()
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
            id: card

            required property int index
            required property string key
            required property string title
            required property string coverUrl
            required property string statusLabel
            required property string statusTone
            required property string subLine
            required property string badge
            required property bool hasProgress
            required property real progress
            required property string a11yName

            // Set by the grid (latchVisible); content once created stays.
            property bool near: false

            function move(event) {
                if (event.key === Qt.Key_Menu
                        || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                    event.accepted = true
                    root.menuRequested(key, card, 12, 12, true)
                    return
                }
                let target
                switch (event.key) {
                case Qt.Key_Left: target = index - 1; break
                case Qt.Key_Right: target = index + 1; break
                case Qt.Key_Up: target = index - root.columns; break
                case Qt.Key_Down: target = index + root.columns; break
                case Qt.Key_Home: target = 0; break
                case Qt.Key_End: target = root.count - 1; break
                default: return
                }
                event.accepted = true
                if (target >= 0 && target < root.count && target !== index)
                    root.focusCard(target)
            }

            objectName: "shelfCard"
            x: root.cellX(index % root.columns)
            y: root.cellY(Math.floor(index / root.columns))
            width: root.cellWidth
            height: root.cardHeight
            padding: 0
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus

            Accessible.role: Accessible.Button
            Accessible.name: a11yName
            Accessible.description: qsTr("Opens the series")

            onClicked: root.opened(key)
            Keys.onReturnPressed: card.clicked()
            Keys.onEnterPressed: card.clicked()
            Keys.onPressed: event => card.move(event)

            contentItem: Loader {
                objectName: "shelfCardLoader"
                active: card.near
                transform: Translate {
                    y: card.hovered ? -4 : 0

                    Behavior on y {
                        NumberAnimation {
                            duration: Theme.durFast
                            easing.type: Easing.OutCubic
                        }
                    }
                }

                sourceComponent: ShelfCard {
                    pal: root.pal
                    title: card.title
                    coverUrl: card.coverUrl
                    statusLabel: card.statusLabel
                    statusTone: card.statusTone
                    subLine: card.subLine
                    badge: card.badge
                    hasProgress: card.hasProgress
                    progress: card.progress
                }
            }

            HoverHandler {
                cursorShape: Qt.PointingHandCursor
            }

            TapHandler {
                acceptedButtons: Qt.RightButton
                // On release: no pointer event follows the opening, so
                // nothing takes focus back from the menu.
                onTapped: (eventPoint, button) => root.menuRequested(
                              card.key, card, eventPoint.position.x, eventPoint.position.y,
                              false)
            }

            // Around the cover only.
            Item {
                width: card.width
                height: root.coverHeight

                FocusRing {
                    pal: root.pal
                    active: card.visualFocus
                    cornerRadius: 12
                }
            }
        }
    }
}
