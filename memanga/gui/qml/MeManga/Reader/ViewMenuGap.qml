// The 6 px after the last row of a View menu section; none while hidden.
import QtQuick

Item {
    property bool shown: true

    objectName: "viewMenuGap"
    implicitWidth: 1
    implicitHeight: 6
    visible: shown
    height: shown ? implicitHeight : 0
}
