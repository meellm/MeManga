// One series on the shelf: the cover with the unread badge and the reading
// progress line, the title and the status line. The grid's card button
// around it carries the accessible name, the keys and the pointer.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property string title
    property string coverUrl
    property string statusLabel
    property string statusTone: "accent"
    property string subLine
    property string badge
    property bool hasProgress: false
    property real progress: 0

    Accessible.ignored: true

    Cover {
        id: cover

        objectName: "shelfCover"
        width: root.width
        height: Math.round(width * 1.5)
        radius: 12
        shadow: true
        pal: root.pal
        covers: App.covers
        coverKey: {
            App.covers.revision // a cover that arrives changes the key
            return App.covers.key(root.coverUrl)
        }
        hue: App.covers.hue(root.title)
        letter: App.covers.letter(root.title)

        Item {
            id: track

            objectName: "shelfProgress"
            x: 10
            y: parent.height - 10 - height
            width: parent.width - 20
            height: 3
            visible: root.hasProgress

            Rectangle {
                objectName: "shelfProgressTrack"
                anchors.fill: parent
                radius: 1.5
                color: Qt.rgba(1, 1, 1, 0.35)
            }

            Rectangle {
                objectName: "shelfProgressFill"
                height: parent.height
                width: root.progress > 0
                       ? Math.max(3, Math.min(1, root.progress) * track.width) : 0
                radius: 1.5
                color: root.pal.ink
            }
        }
    }

    Badge {
        objectName: "shelfBadge"
        x: cover.width - width + 6
        y: -6
        pal: root.pal
        variant: "solid"
        ring: true
        text: root.badge
    }

    Label {
        id: titleLabel

        objectName: "shelfTitle"
        y: cover.height + 9
        width: root.width
        height: 18
        verticalAlignment: Text.AlignVCenter
        pal: root.pal
        font: Theme.sans(13.5, Font.DemiBold)
        text: root.title
        Accessible.ignored: true
    }

    Item {
        objectName: "shelfMeta"
        y: titleLabel.y + titleLabel.height + 3
        width: root.width
        height: 15

        StatusDot {
            objectName: "shelfDot"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            size: 6
            tone: root.statusTone
        }

        Label {
            objectName: "shelfSubLine"
            x: 6 + 6
            width: parent.width - x
            height: parent.height
            verticalAlignment: Text.AlignVCenter
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(11.5)
            text: root.subLine
            Accessible.ignored: true
        }
    }
}
