pragma ComponentBehavior: Bound
// A chapter row's actions, at the right and 4 px apart:
// - Send to Kindle again, first;
// - then Continue, Download, Retry or the queued / percentage text;
// - then the chevron of a chapter on disk (one read online keeps its
//   Download and has none).
// Only the list's current row has tab stops. A focused Download or Retry
// hands focus back to the list as soon as its request is made
// (focusLost()); Send does so when the action hides or disables it. The
// button lets go of its focus first: the list is a focus scope, and its
// focused child would otherwise take the active focus straight back.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Row {
    id: root

    required property Scheme pal
    required property ChaptersViewModel chapters
    required property string key
    required property string title
    required property string action
    required property string busyText
    required property string send
    required property bool canOpen
    property bool isCurrent: false
    readonly property int tabPolicy: isCurrent ? Qt.StrongFocus : Qt.NoFocus

    signal focusLost()

    // Runs `act` for `button`; a focused button that is gone or disabled
    // afterwards hands focus back.
    function run(button, act) {
        const focused = button.activeFocus
        act()
        if (focused && (!button.visible || !button.enabled))
            handBack(button)
    }

    // Runs `act` for `button`; a focused button hands focus back right
    // away, whenever the row's new action arrives.
    function request(button, act) {
        const focused = button.activeFocus
        act()
        if (focused)
            handBack(button)
    }

    function handBack(button) {
        button.focus = false
        focusLost()
    }

    spacing: 4

    PillButton {
        id: sendButton

        objectName: "chapterSend"
        anchors.verticalCenter: parent.verticalCenter
        visible: root.send !== ""
        enabled: root.send === "send"
        pal: root.pal
        fill: "sunk2"
        px: 12.5
        weight: Font.Medium
        sidePadding: 13
        vertPadding: 7
        focusPolicy: root.tabPolicy
        text: root.send === "sending" ? qsTr("Sending…") : qsTr("Send")
        toolTip: qsTr("Send this chapter to Kindle again")
        Accessible.name: qsTr("Send %1 to Kindle again").arg(root.title)
        onClicked: root.run(sendButton, () => root.chapters.send(root.key))
    }

    PillButton {
        id: continueButton

        objectName: "chapterContinue"
        anchors.verticalCenter: parent.verticalCenter
        visible: root.action === "continue"
        pal: root.pal
        variant: "primary"
        px: 12.5
        weight: Font.DemiBold
        sidePadding: 16
        vertPadding: 7
        focusPolicy: root.tabPolicy
        text: qsTr("Continue")
        Accessible.name: qsTr("Continue %1").arg(root.title)
        onClicked: root.chapters.open(root.key)
    }

    T.AbstractButton {
        id: downloadButton

        objectName: "chapterDownload"
        anchors.verticalCenter: parent.verticalCenter
        visible: root.action === "download"
        implicitWidth: 34
        implicitHeight: 34
        enabled: !App.shell.offline
        opacity: enabled ? 1 : Theme.disabledOpacity
        hoverEnabled: true
        focusPolicy: root.tabPolicy
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Download %1").arg(root.title)
        Accessible.description: App.shell.offlineNote
        Keys.onReturnPressed: downloadButton.clicked()
        Keys.onEnterPressed: downloadButton.clicked()
        onClicked: root.request(downloadButton, () => root.chapters.download(root.key))

        background: Rectangle {
            objectName: "chapterDownloadFill"
            radius: 17
            color: downloadButton.hovered ? root.pal.accent : "transparent"
            border.width: 1.5
            border.color: downloadButton.hovered ? root.pal.accent : root.pal.off
            opacity: downloadButton.down ? Theme.pressedOpacity : 1
        }

        contentItem: Item {
            Icon {
                anchors.centerIn: parent
                pal: root.pal
                name: "download"
                size: 15
                color: downloadButton.hovered ? root.pal.accentInk : root.pal.ink
            }
        }

        HoverHandler {
            cursorShape: Qt.PointingHandCursor
        }

        FocusRing {
            pal: root.pal
            active: downloadButton.visualFocus
            cornerRadius: 17
        }

        TooltipLoader {
            owner: downloadButton
            pal: root.pal
            text: qsTr("Download")
        }
    }

    PillButton {
        id: retryButton

        objectName: "chapterRetry"
        anchors.verticalCenter: parent.verticalCenter
        visible: root.action === "retry" || root.action === "retryPartial"
        pal: root.pal
        variant: "dangerSoft"
        glyph: "retry"
        px: 12.5
        weight: Font.DemiBold
        sidePadding: 13
        vertPadding: 7
        focusPolicy: root.tabPolicy
        enabled: !App.shell.offline
        text: qsTr("Retry")
        Accessible.name: qsTr("Retry %1").arg(root.title)
        Accessible.description: App.shell.offlineNote
        onClicked: root.request(retryButton, () => root.chapters.retry(root.key))
    }

    Label {
        objectName: "chapterBusy"
        anchors.verticalCenter: parent.verticalCenter
        visible: root.action === "busy"
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12)
        text: root.busyText
        Accessible.ignored: true
    }

    Item {
        objectName: "chapterChevron"
        width: 34
        height: 34
        anchors.verticalCenter: parent.verticalCenter
        visible: root.canOpen && root.action !== "continue" && root.action !== "download"

        Icon {
            anchors.centerIn: parent
            pal: root.pal
            name: "chevron-right"
            size: 20
            tone: "ink3"
        }
    }
}
