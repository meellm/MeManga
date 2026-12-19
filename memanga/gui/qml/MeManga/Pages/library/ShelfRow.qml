// One series in the shelf's list: the cover, the title over the source
// ("No source" when the series has none), then fixed columns at the right: chapters read, the status and the new
// chapters badge. The list's row button around it carries the accessible
// name, the keys and the pointer.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property string title
    property string coverUrl
    property string source
    property string readText
    property string statusLabel
    property string statusTone: "accent"
    property string badge

    readonly property int sidePadding: 10
    // The read column needs a content width of at least 640.
    readonly property bool showRead: width >= 640
    readonly property real badgeX: width - sidePadding - 44
    readonly property real statusX: badgeX - 14 - 110
    readonly property real readX: statusX - 18 - 110

    Accessible.ignored: true

    Cover {
        id: cover

        objectName: "rowCover"
        x: root.sidePadding
        y: (root.height - height) / 2
        width: 34
        height: 48
        radius: 7
        shadow: false
        pal: root.pal
        covers: App.covers
        coverKey: {
            App.covers.revision // a cover that arrives changes the key
            return App.covers.key(root.coverUrl)
        }
        hue: App.covers.hue(root.title)
        letter: App.covers.letter(root.title)
    }

    Item {
        objectName: "rowText"
        x: cover.x + cover.width + 14
        y: (root.height - height) / 2
        width: Math.max(0, (root.showRead ? root.readX : root.statusX) - 14 - x)
        height: titleLabel.height + 2 + sourceLabel.height

        Label {
            id: titleLabel

            objectName: "rowTitle"
            width: parent.width
            pal: root.pal
            font: Theme.sans(14, Font.DemiBold)
            text: root.title
            Accessible.ignored: true
        }

        Label {
            id: sourceLabel

            objectName: "rowSource"
            y: titleLabel.height + 2
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12)
            text: root.source !== "" ? root.source : qsTr("No source")
            Accessible.ignored: true
        }
    }

    Mono {
        objectName: "rowRead"
        x: root.readX
        y: (root.height - height) / 2
        width: 110
        visible: root.showRead
        horizontalAlignment: Text.AlignRight
        pal: root.pal
        text: root.readText
        Accessible.ignored: true
    }

    Item {
        objectName: "rowStatus"
        x: root.statusX
        width: 110
        height: root.height

        StatusDot {
            objectName: "rowDot"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            size: 6
            tone: root.statusTone
        }

        Label {
            objectName: "rowStatusLabel"
            x: 6 + 6
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - x
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(12.5)
            text: root.statusLabel
            Accessible.ignored: true
        }
    }

    Item {
        objectName: "rowBadgeColumn"
        x: root.badgeX
        width: 44
        height: root.height

        Badge {
            objectName: "rowBadge"
            anchors.centerIn: parent
            pal: root.pal
            variant: "solid"
            text: root.badge
        }
    }
}
