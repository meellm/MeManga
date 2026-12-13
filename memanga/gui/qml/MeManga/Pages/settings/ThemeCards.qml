// The theme cards (prototype .theme-grid): Light then Dark, at least 170
// wide each, sharing the width 14 px apart; one above the other when the
// width is under 354. One tab stop (the current card); the arrows select
// the other card and focus it.
import QtQuick
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    readonly property bool sideBySide: width >= 2 * 170 + 14
    readonly property real cardWidth: sideBySide ? (width - 14) / 2 : width

    objectName: "themeCards"
    function select(card) {
        card.choose()
        card.forceActiveFocus(Qt.TabFocusReason)
    }

    implicitHeight: sideBySide ? light.height : light.height + 14 + dark.height
    height: implicitHeight

    Accessible.role: Accessible.Grouping
    Accessible.name: qsTr("Theme")

    ThemeCard {
        id: light

        width: root.cardWidth
        pal: root.pal
        name: "light"
        onMoveRequested: root.select(dark)
    }

    ThemeCard {
        id: dark

        x: root.sideBySide ? root.cardWidth + 14 : 0
        y: root.sideBySide ? 0 : light.height + 14
        width: root.cardWidth
        pal: root.pal
        name: "dark"
        onMoveRequested: root.select(light)
    }
}
