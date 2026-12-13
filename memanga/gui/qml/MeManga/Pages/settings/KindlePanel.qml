// The Kindle & email tab (App.settings.kindle): "Delivery" with the mode;
// with Send to Kindle, the scope, the addresses, the app password, the
// delete switch and the two mail tests; then the "Mail server" card.
// Everything is saved with the footer; the tests use the values as typed.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    readonly property KindleSettings k: App.settings ? App.settings.kindle : null
    readonly property bool kindleOn: k !== null && k.kindleOn

    objectName: "kindlePanel"
    spacing: 26

    SettingsSection {
        objectName: "settingsDelivery"
        width: parent.width
        pal: root.pal
        title: qsTr("Delivery")

        SegmentRow {
            objectName: "settingsModeRow"
            width: parent.width
            pal: root.pal
            settingKey: "delivery_mode"
            label: qsTr("Deliver chapters")
            hint: root.k ? root.k.modeHint : ""
            model: root.k ? root.k.modeChoices : []
        }

        SegmentRow {
            objectName: "settingsScopeRow"
            width: parent.width
            pal: root.pal
            settingKey: "kindle_scope"
            label: qsTr("Send to Kindle for")
            hint: qsTr("Per-series switches are on each series page.")
            model: root.k ? root.k.scopeChoices : []
            shown: root.kindleOn
        }

        FieldRow {
            objectName: "settingsKindleRow"
            width: parent.width
            pal: root.pal
            settingKey: "kindle_email"
            label: qsTr("Kindle address")
            placeholder: "your-kindle@kindle.com"
            shown: root.kindleOn
        }

        FieldRow {
            objectName: "settingsSenderRow"
            width: parent.width
            pal: root.pal
            settingKey: "sender_email"
            label: qsTr("Send from")
            placeholder: "you@gmail.com"
            shown: root.kindleOn
        }

        FieldRow {
            objectName: "settingsPasswordRow"
            width: parent.width
            pal: root.pal
            settingKey: "app_password"
            label: qsTr("App password")
            hint: root.k ? root.k.passwordHint : ""
            password: true
            shown: root.kindleOn
        }

        ToggleRow {
            objectName: "settingsDeleteRow"
            width: parent.width
            pal: root.pal
            settingKey: "delete_after_send"
            label: qsTr("Delete file after sending")
            shown: root.kindleOn
        }

        TestRow {
            objectName: "settingsTestRow"
            width: parent.width
            pal: root.pal
            k: root.k
            shown: root.kindleOn
        }
    }

    SettingsSection {
        objectName: "settingsMailServer"
        width: parent.width
        pal: root.pal
        title: qsTr("Mail server")

        FieldRow {
            objectName: "settingsServerRow"
            width: parent.width
            pal: root.pal
            settingKey: "smtp_server"
            label: qsTr("Server")
            fieldWidth: 260
            shown: root.kindleOn
        }

        FieldRow {
            objectName: "settingsPortRow"
            width: parent.width
            pal: root.pal
            settingKey: "smtp_port"
            label: qsTr("Port")
            digits: true
            fieldWidth: 90
            shown: root.kindleOn
        }

        SegmentRow {
            objectName: "settingsTlsRow"
            width: parent.width
            pal: root.pal
            settingKey: "smtp_tls"
            label: qsTr("Encryption")
            hint: qsTr("Auto uses TLS on port 465 and STARTTLS on every other port.")
            model: root.k ? root.k.tlsChoices : []
            shown: root.kindleOn
        }

        FieldRow {
            objectName: "settingsTimeoutRow"
            width: parent.width
            pal: root.pal
            settingKey: "smtp_timeout"
            label: qsTr("Timeout")
            hint: qsTr("Seconds for each step with the mail server.")
            digits: true
            fieldWidth: 90
            shown: root.kindleOn
        }

        FieldRow {
            objectName: "settingsSizeRow"
            width: parent.width
            pal: root.pal
            settingKey: "max_email_mb"
            label: qsTr("Largest email")
            hint: qsTr("In MB. A larger chapter is sent as several emails.")
            digits: true
            fieldWidth: 90
            shown: root.kindleOn
        }
    }
}
