// Under the grid (16 px under the last tile, 28 px above the page's end):
// the empty text when nothing matches, then one wrapping line with how
// many sources are shown and, when the catalogue has adult sources, the
// link that shows or hides them.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    property Scheme pal: Theme.palette
    required property SourcesViewModel vm
    // The grid's own 10 px gap under the last row counts toward the 16.
    property real topGap: 6

    spacing: 0

    Item {
        width: 1
        height: root.topGap
    }

    Item {
        visible: empty.text !== ""
        width: root.width
        height: visible ? empty.implicitHeight + 40 : 0

        Label {
            id: empty

            objectName: "supportedEmpty"
            anchors.centerIn: parent
            width: Math.min(implicitWidth, root.width)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(14)
            text: root.vm ? root.vm.supportedEmptyText : ""
        }
    }

    Flow {
        objectName: "supportedFoot"
        width: root.width
        spacing: 6

        Label {
            objectName: "supportedShown"
            width: Math.min(implicitWidth, root.width)
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            wrapMode: Text.WordWrap
            text: root.vm ? root.vm.shownText : ""
        }

        LinkButton {
            objectName: "sourcesAdultLink"
            visible: root.vm !== null && root.vm.adultLink !== ""
            pal: root.pal
            px: 13
            weight: Font.DemiBold
            text: root.vm ? root.vm.adultLink : ""
            onClicked: root.vm.toggleAdult()
        }
    }

    Item {
        width: 1
        height: 28
    }
}
