// The series page's left column: the cover (decorative: the title is
// beside it), the read button, the sources card, the trackers card, then
// "Edit" and "Remove" sharing a row. "Change", "Add one" and "Edit" open
// "Edit series"; "Remove" opens "Remove series"; a tracker's "Link" or
// "Manage" opens the tracker dialog. When the dialog closes and the page
// is still shown, focus returns to the control that opened it.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property DetailViewModel vm
    readonly property alias readButton: readButton
    property Item editOpener: null

    function edit(opener, backup) {
        root.editOpener = opener
        if (backup)
            App.editSeries.openForBackup(root.vm.title)
        else
            App.editSeries.open(root.vm.title)
        if (App.dialogs.kind !== "edit")
            root.editOpener = null
    }
    function track(opener, provider) {
        root.editOpener = opener
        App.trackers.links.open(provider)
        if (App.dialogs.kind !== "tracker")
            root.editOpener = null
    }
    function remove(opener) {
        root.editOpener = opener
        App.removeSeries.open(root.vm.title)
        if (App.dialogs.kind !== "remove")
            root.editOpener = null
    }

    spacing: 14

    Connections {
        target: App.dialogs

        function onChanged() {
            if (root.editOpener && App.dialogs.depth === 0) {
                const opener = root.editOpener
                root.editOpener = null
                if (opener.visible)
                    opener.forceActiveFocus(Qt.PopupFocusReason)
            }
        }
    }

    Cover {
        objectName: "detailCover"
        width: root.width
        height: Math.round(width * 1.5)
        radius: 18
        shadow: true
        pal: root.pal
        covers: App.covers
        coverKey: {
            App.covers.revision // a cover that arrives changes the key
            return App.covers.key(root.vm.coverUrl)
        }
        hue: App.covers.hue(root.vm.title)
        letter: App.covers.letter(root.vm.title)
        name: ""
    }

    PillButton {
        id: readButton

        objectName: "readButton"
        width: root.width
        pal: root.pal
        variant: "primary"
        px: 14.5
        weight: Font.DemiBold
        vertPadding: 12
        // The text is centred in the full-width pill.
        sidePadding: Math.max(12, (width - contentItem.implicitWidth) / 2)
        text: root.vm.readLabel
        onClicked: root.vm.read()
    }

    SourcesCard {
        id: sourcesCard

        width: root.width
        pal: root.pal
        sources: root.vm.sources
        onChangeRequested: root.edit(sourcesCard.changeLink, false)
        onAddBackupRequested: root.edit(sourcesCard.addBackupLink, true)
        onMakePrimaryRequested: root.vm.makePrimary()
    }

    TrackersCard {
        width: root.width
        visible: rows.length > 0
        pal: root.pal
        rows: App.trackers.links.rows
        onOpenRequested: (opener, provider) => root.track(opener, provider)
    }

    Row {
        objectName: "detailActions"
        width: root.width
        spacing: 8

        PillButton {
            id: editButton

            objectName: "detailEdit"
            width: (root.width - 8) / 2
            pal: root.pal
            fill: "sunk2"
            hoverFill: "line"
            px: 13
            weight: Font.Medium
            vertPadding: 9
            // The text is centred in the pill.
            sidePadding: Math.max(12, (width - contentItem.implicitWidth) / 2)
            text: qsTr("Edit")
            Accessible.name: qsTr("Edit series")
            onClicked: root.edit(editButton, false)
        }

        PillButton {
            id: removeButton

            objectName: "detailRemove"
            width: (root.width - 8) / 2
            pal: root.pal
            variant: "dangerSoft"
            px: 13
            weight: Font.Medium
            vertPadding: 9
            sidePadding: Math.max(12, (width - contentItem.implicitWidth) / 2)
            text: qsTr("Remove")
            Accessible.description: qsTr("Remove %1 from the library (asks first)")
                                    .arg(root.vm.title)
            onClicked: root.remove(removeButton)
        }
    }
}
