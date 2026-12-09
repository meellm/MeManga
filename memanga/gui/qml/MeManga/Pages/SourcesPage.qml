// The Sources page (App.sources), 1040 px wide at most: the heading, the
// count line and the sources the library uses (SourcesTop).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    readonly property Item initialFocusItem: null
    readonly property SourcesViewModel vm: App.sources

    objectName: "page_sources"

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: 1040
        spacing: 0

        Item {
            width: 1
            height: 22
        }

        SourcesTop {
            objectName: "sourcesTop"
            width: parent ? parent.width : 0
            pal: root.pal
            vm: root.vm
        }
    }
}
