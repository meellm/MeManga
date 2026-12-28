import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property SourcesViewModel vm
    readonly property TextField filterField: top.filterField
    readonly property SourcesTop sourcesTop: top

    signal gridEntered()

    objectName: "pageColumn"

    Item {
        width: 1
        height: Metrics.pagePadTop
    }

    Item {
        width: 1
        height: 22
    }

    SourcesTop {
        id: top

        objectName: "sourcesTop"
        width: root.width
        pal: root.pal
        vm: root.vm
        onGridEntered: root.gridEntered()
    }
}
