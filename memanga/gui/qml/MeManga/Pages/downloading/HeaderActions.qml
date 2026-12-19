// The Downloads header's buttons: "Pause all" / "Resume all" and
// "Cancel all" while there is work; "Clear failed" when only failed rows
// are left. Pills of 13.5 px, 9 / 18 padding, 8 apart.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Row {
    id: root

    property Scheme pal: Theme.palette
    required property DownloadsViewModel vm
    readonly property bool live: vm !== null && vm.hasLiveWork

    spacing: 8
    visible: vm !== null && (vm.hasLiveWork || vm.failedOnly)

    PillButton {
        objectName: "downloadsPause"
        visible: root.live
        pal: root.pal
        fill: "sunk2"
        px: 13.5
        sidePadding: 18
        vertPadding: 9
        text: root.vm && root.vm.paused ? qsTr("Resume all") : qsTr("Pause all")
        onClicked: root.vm.togglePause()
    }

    PillButton {
        objectName: "downloadsCancelAll"
        visible: root.live
        pal: root.pal
        variant: "dangerSoft"
        px: 13.5
        sidePadding: 18
        vertPadding: 9
        text: qsTr("Cancel all")
        onClicked: root.vm.cancelAll()
    }

    PillButton {
        objectName: "downloadsClearFailed"
        visible: !root.live && root.vm !== null && root.vm.failedOnly
        pal: root.pal
        variant: "quiet"
        px: 13.5
        sidePadding: 18
        vertPadding: 9
        text: qsTr("Clear failed")
        onClicked: root.vm.clearFailed()
    }
}
