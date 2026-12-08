// A page that is not rebuilt yet: its title in a page scroller and a
// short note. Items above the title go in `lead`; the page's own items
// go below the note. Removed when the last real page lands.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property string title
    property real maxWidth: Metrics.pageMaxWidth
    property alias scroller: scroller
    property Item initialFocusItem: null // first focus when focus follows into the page
    property alias lead: leadColumn.data
    default property alias content: body.data

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: root.maxWidth
        spacing: 12

        Column {
            id: leadColumn

            objectName: "pageLead"
            visible: children.length > 0
        }

        Heading {
            objectName: "pageTitle"
            text: root.title
            pal: root.pal
            px: 30
            topPadding: 22
        }

        Label {
            objectName: "pagePending"
            text: qsTr("This page is being rebuilt.")
            pal: root.pal
            tone: "ink3"
        }

        Column {
            id: body

            objectName: "pageBody"
            width: parent ? parent.width : 0
            spacing: 12
            visible: children.length > 0
        }
    }
}
