// One row of a chapter panel: `margin` px above its one child (which sits
// at the row's bottom), and no room at all when not `shown`.
import QtQuick

Item {
    property real margin: 0
    property bool shown: true

    visible: shown
    width: parent ? parent.width : 0
    height: children.length > 0 ? margin + children[0].height : margin
}
