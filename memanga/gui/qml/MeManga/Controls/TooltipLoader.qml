pragma ComponentBehavior: Bound
// Loads a Tooltip for `owner` only while it is hovered or has keyboard
// focus, so idle controls own no tooltip object. A Loader cannot load a
// popup directly; the tooltip lives in an item covering the owner.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

Loader {
    id: root

    required property T.Control owner
    property Scheme pal: Theme.palette
    property string text: ""

    objectName: "toolTipLoader"
    active: text !== "" && (owner.hovered || owner.visualFocus)

    sourceComponent: Item {
        readonly property string tipText: tip.text

        width: root.owner.width
        height: root.owner.height

        Tooltip {
            id: tip

            pal: root.pal
            text: root.text
            visible: true
        }
    }
}
