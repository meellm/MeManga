pragma ComponentBehavior: Bound
// The Trackers tab (App.trackers): Accounts, a row per tracker; Syncing,
// automatic sending and, while a tracker is connected, Sync now; Import,
// which opens "Import a list"; and, behind its header, Advanced: the two
// client IDs (each with its note and "How to get a client ID") and the
// MyAnimeList redirect address with Copy. Advanced opens by itself when something in
// it needs a fix. The keyring facts are asked for when the panel is made.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    readonly property TrackersViewModel tr: App.trackers
    property Item importOpener: null

    function openImport(opener) {
        root.importOpener = opener
        App.trackerImport.open()
        if (App.dialogs.kind !== "import")
            root.importOpener = null
    }

    objectName: "trackersPanel"
    spacing: 26

    // The import's dialog is unloaded as it closes, so the focus is
    // handed back here once no dialog is left.
    Connections {
        target: App.dialogs

        function onChanged() {
            if (root.importOpener && App.dialogs.depth === 0) {
                const opener = root.importOpener
                root.importOpener = null
                if (opener.visible)
                    opener.forceActiveFocus(Qt.PopupFocusReason)
            }
        }
    }

    // A label for one client ID's note and the link to its setup.
    component IdExtras: Column {
        id: extras

        required property string provider
        property string note: ""

        width: parent ? parent.width : 0
        spacing: 3

        Label {
            objectName: "trackerIdNote_" + extras.provider
            visible: text !== ""
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            text: extras.note
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }

        LinkButton {
            objectName: "trackerHowTo_" + extras.provider
            pal: root.pal
            px: 12.5
            text: qsTr("How to get a client ID")
            Accessible.name: qsTr("How to get a client ID for %1")
                             .arg(extras.provider === "mal" ? "MyAnimeList" : "AniList")
            onClicked: root.tr.setupAccount(extras.provider)
        }
    }

    SettingsSection {
        objectName: "trackersAccounts"
        width: parent.width
        pal: root.pal
        title: qsTr("Accounts")

        // A fixed count: the rows stay while their maps change.
        Repeater {
            model: root.tr ? root.tr.accounts.length : 0

            AccountRow {
                required property int index

                width: parent ? parent.width : 0
                pal: root.pal
                account: root.tr.accounts[index] || ({})
            }
        }
    }

    SettingsSection {
        objectName: "trackersSyncing"
        width: parent.width
        pal: root.pal
        title: qsTr("Syncing")

        ToggleRow {
            objectName: "trackersAutoSync"
            width: parent.width
            pal: root.pal
            settingKey: "trackers.auto_sync"
            label: root.tr ? root.tr.autoSyncLabel : ""
            hint: root.tr ? root.tr.autoSyncHint : ""
        }

        // Only while a tracker is connected.
        SettingRow {
            objectName: "trackersSyncNowRow"
            width: parent.width
            pal: root.pal
            shown: root.tr !== null && root.tr.anyConnected
            label: qsTr("Sync now")
            hint: qsTr("Read your trackers and review what is sent or raised before anything changes.")
            control: syncNow

            RowButton {
                id: syncNow

                objectName: "trackerSyncNow"
                pal: root.pal
                text: qsTr("Sync now…")
                Accessible.name: qsTr("Sync now")
                onClicked: root.tr.syncNow()
            }
        }
    }

    // Always shown: with no account connected the dialog opens on its
    // connect step. The focus comes back to the button when it closes.
    SettingsSection {
        objectName: "trackersImport"
        width: parent.width
        pal: root.pal
        title: qsTr("Import")

        SettingRow {
            objectName: "trackersImportRow"
            width: parent.width
            pal: root.pal
            label: qsTr("Import a list")
            hint: qsTr("Bring in your AniList or MyAnimeList reading list and match each series to a source.")
            control: importButton

            RowButton {
                id: importButton

                objectName: "trackerImport"
                pal: root.pal
                text: qsTr("Import…")
                Accessible.name: qsTr("Import a list")
                onClicked: root.openImport(importButton)
            }
        }
    }

    Column {
        width: parent.width
        spacing: 10

        DisclosureHeader {
            id: header

            objectName: "trackersAdvanced"
            width: parent.width
            pal: root.pal
            title: qsTr("Advanced")
            hint: qsTr("Client IDs and the redirect address")
            open: root.tr !== null && root.tr.advancedShown
            onToggled: root.tr.toggleAdvanced()
        }

        Card {
            objectName: "trackersAdvancedCard"
            visible: header.open
            width: parent.width
            height: advanced.height + 8
            pal: root.pal
            radius: 24

            Column {
                id: advanced

                x: 20
                y: 4
                width: parent.width - 40

                FieldRow {
                    objectName: "trackersAniListId"
                    width: parent.width
                    pal: root.pal
                    settingKey: "trackers.anilist.client_id"
                    label: qsTr("AniList client ID")
                    fieldWidth: 260
                    digits: true
                    hint: root.tr ? root.tr.idHints.anilist : ""
                    hintItems: IdExtras {
                        provider: "anilist"
                        note: root.tr ? root.tr.idNotes.anilist : ""
                    }
                }

                FieldRow {
                    id: malRow

                    objectName: "trackersMalId"
                    width: parent.width
                    pal: root.pal
                    settingKey: "trackers.mal.client_id"
                    label: qsTr("MyAnimeList client ID")
                    fieldWidth: 260
                    hint: root.tr ? root.tr.idHints.mal : ""
                    hintItems: IdExtras {
                        provider: "mal"
                        note: root.tr ? root.tr.idNotes.mal : ""
                    }
                    // What the field takes as typed (the row keeps its own
                    // field; only the check is this tracker's).
                    Component.onCompleted: malRow.field.validator = malPattern
                }

                ValueRow {
                    objectName: "trackersRedirect"
                    width: parent.width
                    pal: root.pal
                    label: qsTr("Redirect address")
                    value: root.tr ? root.tr.redirectUri : ""
                    hint: root.tr ? root.tr.redirectProblem : ""

                    RowButton {
                        objectName: "trackerRedirectCopy"
                        pal: root.pal
                        text: qsTr("Copy")
                        Accessible.name: qsTr("Copy MyAnimeList redirect address")
                        onClicked: root.tr.copyRedirect()
                    }
                }
            }
        }
    }

    RegularExpressionValidator {
        id: malPattern

        regularExpression: new RegExp(root.tr ? root.tr.idPatterns.mal : ".*")
    }

    Component.onCompleted: if (root.tr) root.tr.tabShown()
    Component.onDestruction: if (root.tr) root.tr.tabHidden()
}
