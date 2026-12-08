// A hairline between menu groups.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.MenuSeparator {
    id: root

    property Scheme pal: Theme.palette

    topPadding: 2
    bottomPadding: 6
    leftPadding: 4
    rightPadding: 4
    implicitWidth: 248
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding

    contentItem: Hairline {
        objectName: "menuSeparatorLine"
        pal: root.pal
    }
}
