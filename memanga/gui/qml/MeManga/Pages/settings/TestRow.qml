// "Test the connection" on the Kindle & email tab: the explanation as the
// hint, the outcome of the last test on its own line under it (12.5 px
// DemiBold in its tone, announced), "Check login" and "Send test PDF".
// While a test runs its button says so and a press does nothing; each
// button keeps the width of its wider text, so the row never moves.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

SettingRow {
    id: root

    required property KindleSettings k

    label: qsTr("Test the connection")
    hint: qsTr("Check login only signs in to the mail server and sends nothing. Send test PDF "
               + "emails a one-page PDF to the Kindle address; Amazon delivers it only when the "
               + "sender is on your Approved Personal Document E-mail List.")
    control: loginButton
    hintItems: Label {
        objectName: "settingsTestResult"
        width: parent ? parent.width : 0
        topPadding: 4
        visible: text !== ""
        pal: root.pal
        tone: root.k ? root.k.testTone : "ink3"
        font: Theme.sans(12.5, Font.DemiBold)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.k ? root.k.testText : ""
        Accessible.role: Accessible.StaticText
        Accessible.name: text
        onTextChanged: shown => {
            if (shown !== "" && root.visible)
                Accessible.announce(shown)
        }
    }

    TextMetrics {
        id: loginFirst

        font: loginButton.font
        text: root.k ? root.k.loginTexts[0] : ""
    }

    TextMetrics {
        id: loginSecond

        font: loginButton.font
        text: root.k ? root.k.loginTexts[1] : ""
    }

    TextMetrics {
        id: sendFirst

        font: sendButton.font
        text: root.k ? root.k.sendTexts[0] : ""
    }

    TextMetrics {
        id: sendSecond

        font: sendButton.font
        text: root.k ? root.k.sendTexts[1] : ""
    }

    RowButton {
        id: loginButton

        readonly property real wider: Math.max(loginFirst.advanceWidth, loginSecond.advanceWidth)
        readonly property real current: text === loginFirst.text ? loginFirst.advanceWidth
                                                                : loginSecond.advanceWidth

        objectName: "settingsCheckLogin"
        pal: root.pal
        text: root.k ? root.k.loginLabel : ""
        // As wide as its longer label: the row never moves.
        implicitWidth: Math.ceil(wider) + 28
        sidePadding: 14 + Math.max(0, Math.ceil(wider) - Math.ceil(current)) / 2
        Accessible.description: qsTr("Signs in to the mail server only; no email is sent.")
        onClicked: root.k.checkLogin()
    }

    RowButton {
        id: sendButton

        readonly property real wider: Math.max(sendFirst.advanceWidth, sendSecond.advanceWidth)
        readonly property real current: text === sendFirst.text ? sendFirst.advanceWidth
                                                               : sendSecond.advanceWidth

        objectName: "settingsSendTest"
        pal: root.pal
        text: root.k ? root.k.sendLabel : ""
        // As wide as its longer label: the row never moves.
        implicitWidth: Math.ceil(wider) + 28
        sidePadding: 14 + Math.max(0, Math.ceil(wider) - Math.ceil(current)) / 2
        Accessible.description: qsTr("Emails a one-page test PDF to the Kindle address.")
        onClicked: root.k.sendTest()
    }
}
