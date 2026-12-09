pragma ComponentBehavior: Bound
// The Notifications page (App.notifications), 920 px wide at most, in the
// look of the Downloads history: "Back", the heading with its status line
// and "Mark all read" / "Clear all" at the right, the filter, then the
// notifications by day, newest first. Tab: Back, the header buttons, the
// filter, then each "Details" link (the scroller keeps the focused one in
// view).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    readonly property Item initialFocusItem: backButton
    readonly property NotificationsViewModel vm: App.notifications

    objectName: "page_notifications"

    Connections {
        target: root.vm

        function onAnnounced(text) {
            if (root.visible)
                root.Accessible.announce(text)
        }
    }

    Connections {
        target: App.errorDetails

        function onAnnounced(text) {
            if (root.visible)
                root.Accessible.announce(text)
        }
    }

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: 920
        spacing: 0

        Item {
            width: 1
            height: 22
        }

        PillButton {
            id: backButton

            objectName: "backButton"
            pal: root.pal
            variant: "quiet"
            size: "s"
            glyph: "chevron-left"
            text: qsTr("Back")
            onClicked: App.nav.back()
        }

        Item {
            width: 1
            height: 14
        }

        NotificationsHeader {
            objectName: "notificationsHeader"
            width: parent ? parent.width : 0
            pal: root.pal
            vm: root.vm
            fallbackFocus: filter
        }

        Item {
            width: 1
            height: 26
        }

        Segmented {
            id: filter

            objectName: "notificationsFilter"
            pal: root.pal
            label: qsTr("Show")
            compact: true
            pill: true
            track: "sunk"
            segmentPadH: 13
            segmentPadV: 5
            model: root.vm ? root.vm.filters : []
            value: root.vm ? root.vm.filter : ""
            onPicked: value => root.vm.setFilter(value)
        }

        NotificationList {
            objectName: "notificationList"
            width: parent ? parent.width : 0
            pal: root.pal
            vm: root.vm
        }
    }
}
