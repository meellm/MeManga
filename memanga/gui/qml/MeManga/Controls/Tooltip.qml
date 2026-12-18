// A small tooltip above its parent item, in the theme's quiet colours.
// Created only for the hovered or keyboard-focused control (TooltipLoader).
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.ToolTip {
    id: root

    property Scheme pal: Theme.palette

    popupType: T.Popup.Item
    delay: Theme.tooltipDelay
    timeout: Theme.tooltipTimeout
    padding: 0
    leftPadding: 10
    rightPadding: 10
    topPadding: 6
    bottomPadding: 6
    x: parent ? (parent.width - implicitWidth) / 2 : 0
    y: -implicitHeight - 6
    implicitWidth: Math.min(320, contentItem.implicitWidth + leftPadding + rightPadding)
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutsideParent

    background: Rectangle {
        color: root.pal.sunk2
        border.color: root.pal.off
        border.width: 1
        radius: 8
    }

    contentItem: Label {
        text: root.text
        pal: root.pal
        font: Theme.small
        wrapMode: Text.Wrap // a long word (a path) breaks too
        maximumLineCount: 6
    }
}
