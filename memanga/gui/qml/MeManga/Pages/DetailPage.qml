// The series page (placeholder until it is rebuilt).
import QtQuick
import MeManga.Backend
import MeManga.Controls

PagePlaceholder {
    id: root

    objectName: "page_detail"
    title: qsTr("Series")
    maxWidth: 1280
    initialFocusItem: backButton
    lead: PillButton {
        id: backButton

        objectName: "backButton"
        pal: root.pal
        variant: "quiet"
        size: "s"
        glyph: "chevron-left"
        text: qsTr("Library")
        onClicked: App.nav.back()
    }
}
