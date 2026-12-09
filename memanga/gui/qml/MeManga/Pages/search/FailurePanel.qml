pragma ComponentBehavior: Bound
// Why the sources of the search shown failed (vm.failures): one row per
// source, the source in Mono on the left and one summarised reason on the
// right (with Install when the browser components are missing), then the
// notice when errors were shortened and "Copy details", which copies
// every whole error.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    required property SearchViewModel vm

    objectName: "failurePanel"
    radius: 16
    color: pal.sunk
    implicitHeight: content.implicitHeight + 28
    height: implicitHeight

    Column {
        id: content

        x: 18
        y: 14
        width: root.width - 36
        spacing: 8

        Column {
            objectName: "failureRows"
            width: parent.width
            spacing: 8

            Accessible.role: Accessible.List
            Accessible.name: qsTr("Failed sources")

            Repeater {
                model: root.vm.failures

                Item {
                    id: row

                    required property var modelData
                    readonly property bool install: modelData.install === true

                    objectName: "failureRow"
                    width: parent ? parent.width : 0
                    height: Math.max(source.implicitHeight, reason.implicitHeight,
                                     installLink.visible ? installLink.implicitHeight : 0)

                    Accessible.role: Accessible.ListItem
                    Accessible.name: modelData.source + ": " + modelData.reason

                    Mono {
                        id: source

                        objectName: "failureSource"
                        anchors.verticalCenter: parent.verticalCenter
                        pal: root.pal
                        tone: "ink"
                        px: 12.5
                        weight: Font.Medium
                        text: row.modelData.source
                        Accessible.ignored: true
                    }

                    Label {
                        id: reason

                        objectName: "failureReason"
                        anchors.verticalCenter: parent.verticalCenter
                        x: installLink.visible ? installLink.x - width : row.width - width
                        width: Math.min(implicitWidth,
                                        Math.max(0, (installLink.visible ? installLink.x : row.width)
                                                    - source.width - 12))
                        pal: root.pal
                        tone: "ink3"
                        font: Theme.sans(13)
                        horizontalAlignment: Text.AlignRight
                        elide: Text.ElideRight
                        text: row.modelData.reason + (row.install ? " · " : "")
                        Accessible.ignored: true
                    }

                    LinkButton {
                        id: installLink

                        objectName: "failureInstall"
                        anchors.verticalCenter: parent.verticalCenter
                        x: row.width - width
                        visible: row.install
                        pal: root.pal
                        px: 13
                        text: qsTr("Install")
                        Accessible.name: qsTr("Install browser components")
                        onClicked: root.vm.installBrowser()
                    }
                }
            }
        }

        Label {
            objectName: "failuresNotice"
            width: parent.width
            visible: root.vm.failuresNotice !== ""
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            wrapMode: Text.WordWrap
            text: root.vm.failuresNotice
        }

        LinkButton {
            objectName: "failuresCopy"
            pal: root.pal
            px: 13
            text: qsTr("Copy details")
            Accessible.name: qsTr("Copy failure details")
            onClicked: root.vm.copyFailures()
        }
    }
}
