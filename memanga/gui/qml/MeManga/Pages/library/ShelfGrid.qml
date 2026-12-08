pragma ComponentBehavior: Bound
// The shelf's cards in columns of at least 148 px, inside the page's own
// scroller (no nested scrolling view). Every row gets a light card button;
// its drawn content is created once the card comes within 600 px of the
// viewport and kept afterwards. Arrow keys, Home and End move between
// cards without wrapping.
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

    function cellX(column) {
        return columns > 1 ? Math.round(column * (width - cellWidth) / (columns - 1)) : 0
    }
    function cellY(row) {
        return row * (cardHeight + gapY)
    }
    function cardAt(index) {
        return repeater.itemAt(index)
    }
    function focusCard(index) {
        const card = repeater.itemAt(index)
        if (card)
            card.forceActiveFocus(Qt.TabFocusReason)
    }

    implicitHeight: rows > 0 ? rows * cardHeight + (rows - 1) * gapY : 0
    height: implicitHeight

    Repeater {
        id: repeater

        model: root.model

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

            readonly property bool inBand: y + height > root.viewTop - root.band
                                           && y < root.viewTop + root.viewHeight + root.band
            // Latched: content once created stays.
            property bool near: false

            function move(event) {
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

            onInBandChanged: if (inBand) near = true
            Component.onCompleted: if (inBand) near = true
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
