// A tracker account on the Trackers tab (one map of App.trackers.accounts):
// the tracker's name, its state on the value chip (neutral in every
// state), its status lines as the hint, one line each, and its buttons:
// Connect or Reconnect (primary) and Disconnect, each present only while
// it applies.
import QtQuick
import MeManga.Backend

ValueRow {
    id: root

    property var account: ({})
    readonly property TrackersViewModel tr: App.trackers
    readonly property string provider: account.provider || ""
    readonly property string name: account.name || ""
    readonly property string description: account.description || ""

    objectName: "accountRow_" + root.provider
    label: root.name
    value: account.value || ""
    hint: (account.lines || []).join("\n")

    RowButton {
        objectName: "accountConnect_" + root.provider
        visible: text !== ""
        pal: root.pal
        primary: true
        text: root.account.connectLabel || ""
        Accessible.name: text + " " + root.name
        Accessible.description: root.description
        onClicked: root.tr.connectAccount(root.provider)
    }

    RowButton {
        objectName: "accountDisconnect_" + root.provider
        visible: root.account.disconnectShown === true
        pal: root.pal
        text: qsTr("Disconnect")
        Accessible.name: qsTr("Disconnect %1").arg(root.name)
        Accessible.description: root.description
        onClicked: root.tr.disconnectAccount(root.provider)
    }
}
