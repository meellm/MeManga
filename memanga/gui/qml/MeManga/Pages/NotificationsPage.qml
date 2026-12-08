// The notifications page (placeholder until it is rebuilt).
import QtQuick
import MeManga.Backend
import MeManga.Controls

PagePlaceholder {
    id: root

    objectName: "page_notifications"
    title: qsTr("Notifications")
    maxWidth: 920
    initialFocusItem: backButton
    lead: PillButton {
        id: backButton

        objectName: "backButton"
        pal: root.pal
        variant: "quiet"
        size: "s"
        glyph: "chevron-left"
        text: qsTr("Back")
        onClicked: App.nav.back()
    }
}
