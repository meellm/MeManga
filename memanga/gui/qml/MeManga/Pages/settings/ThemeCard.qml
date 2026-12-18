// One theme card: surface, radius 20, padding 10,
// the card shadow, or a 2 px accent ring in its place while it is the
// current theme. A 96 px preview in the theme's own fixed colours (two
// blocks and a pill at the bottom), then the name and "Selected". Click,
// Space and Enter switch the theme at once; only the current card is a
// tab stop; the arrows ask for the other card (`moveRequested`).
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    required property Scheme pal
    required property string name // "light" or "dark"
    readonly property bool current: App.appearance !== null && App.appearance.theme === name
    readonly property bool dark: name === "dark"

    signal moveRequested()

    function choose() {
        if (!root.current)
            App.appearance.setTheme(root.name)
    }
    objectName: "themeCard_" + name
    padding: 10
    hoverEnabled: true
    focusPolicy: current || activeFocus ? Qt.StrongFocus : Qt.ClickFocus
    implicitHeight: preview.height + nameRow.implicitHeight + topPadding + bottomPadding
    opacity: hovered && !current ? 0.82 : 1
    text: dark ? qsTr("Dark") : qsTr("Light")

    Accessible.role: Accessible.RadioButton
    Accessible.name: dark ? qsTr("Dark theme") : qsTr("Light theme")
    checkable: true
    checked: current
    onToggled: checked = Qt.binding(() => root.current)

    onClicked: choose()
    Keys.onReturnPressed: choose()
    Keys.onEnterPressed: choose()
    Keys.onLeftPressed: moveRequested()
    Keys.onRightPressed: moveRequested()
    Keys.onUpPressed: moveRequested()
    Keys.onDownPressed: moveRequested()

    background: Item {
        Card {
            anchors.fill: parent
            pal: root.pal
            radius: 20
            elevation: root.current ? "none" : "card"
        }

        Rectangle {
            objectName: "themeCardRing"
            anchors.fill: parent
            anchors.margins: -2
            radius: 22
            color: "transparent"
            border.width: 2
            border.color: root.pal.accent
            visible: root.current
        }
    }

    contentItem: Item {
        implicitHeight: preview.height + nameRow.implicitHeight

        Rectangle {
            id: preview

            objectName: "themePreview"
            width: parent.width
            height: 96
            radius: 12
            color: root.dark ? "#15130F" : "#F4F0E5"

            Row {
                x: 12
                y: parent.height - 12 - height
                spacing: 8

                Rectangle {
                    objectName: "themeBlock"
                    width: 26
                    height: 38
                    radius: 5
                    color: root.dark ? "#4A4033" : "#D9CBB0"
                }

                Rectangle {
                    objectName: "themeBlock"
                    width: 26
                    height: 38
                    radius: 5
                    color: root.dark ? "#3B4A33" : "#C4D2B4"
                }
            }

            Rectangle {
                objectName: "themePill"
                x: parent.width - 12 - width
                y: parent.height - 12 - height
                width: 44
                height: 14
                radius: 7
                color: root.dark ? "#A3C985" : "#3E6A2E"
            }
        }

        Item {
            id: nameRow

            y: preview.height
            width: parent.width
            implicitHeight: 10 + themeName.implicitHeight + 2
            height: implicitHeight

            Label {
                id: themeName

                objectName: "themeName"
                x: 6
                y: 10
                pal: root.pal
                font: Theme.sans(13.5, Font.DemiBold)
                text: root.text
                Accessible.ignored: true
            }

            Label {
                objectName: "themeSelected"
                x: parent.width - 6 - width
                y: 10
                visible: root.current
                pal: root.pal
                tone: "accent"
                font: Theme.sans(13.5, Font.DemiBold)
                text: qsTr("Selected")
                Accessible.ignored: true
            }
        }
    }

    HoverHandler {
        cursorShape: root.current ? Qt.ArrowCursor : Qt.PointingHandCursor
    }

    // Outside the selection ring, with a 2 px gap, so both show.
    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 20
        gap: 4
    }
}
