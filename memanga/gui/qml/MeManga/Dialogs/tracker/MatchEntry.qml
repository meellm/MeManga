// One entry found on a tracker: its cover, title and kind, and a "Link"
// pill at the right (8 / 10 padding, radius 14, sunk while hovered or
// focused). The whole row is one button; Enter and Space pick it.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    required property Scheme pal
    property var match: ({}) // title, meta, coverUrl

    width: parent ? parent.width : 0
    implicitHeight: Math.max(cover.height, words.height) + 16
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus

    Accessible.role: Accessible.Button
    Accessible.name: qsTr("Link to %1, %2").arg(root.match.title ?? "").arg(root.match.meta ?? "")

    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    background: Rectangle {
        radius: 14
        color: root.hovered || root.activeFocus ? root.pal.sunk : "transparent"
    }

    contentItem: Item {
        Cover {
            id: cover

            x: 10
            y: 8
            width: 32
            height: 46
            radius: 6
            shadow: false
            pal: root.pal
            covers: App.covers
            coverKey: {
                App.covers.revision // a cover that arrives changes the key
                return App.covers.key(root.match.coverUrl ?? "")
            }
            hue: App.covers.hue(root.match.title ?? "")
            letter: App.covers.letter(root.match.title ?? "")
            name: ""
        }

        Column {
            id: words

            x: cover.x + cover.width + 12
            width: Math.max(0, pill.x - 12 - x)
            anchors.verticalCenter: parent.verticalCenter

            Label {
                width: parent.width
                pal: root.pal
                font: Theme.sans(14.5, Font.DemiBold)
                elide: Text.ElideRight
                text: root.match.title ?? ""
                Accessible.ignored: true
            }

            Label {
                width: parent.width
                topPadding: 2
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12)
                elide: Text.ElideRight
                text: root.match.meta ?? ""
                Accessible.ignored: true
            }
        }

        Rectangle {
            id: pill

            objectName: "matchPill"
            x: root.width - 10 - width
            anchors.verticalCenter: parent.verticalCenter
            width: pillText.implicitWidth + 24
            height: pillText.implicitHeight + 10
            radius: height / 2
            color: root.pal.accentSoft
            Accessible.ignored: true

            Label {
                id: pillText

                anchors.centerIn: parent
                pal: root.pal
                tone: "accent"
                font: Theme.sans(12.5, Font.DemiBold)
                text: qsTr("Link")
                Accessible.ignored: true
            }
        }
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 14
    }
}
