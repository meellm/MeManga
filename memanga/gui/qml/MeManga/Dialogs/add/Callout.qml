// A tinted line under a field: accent ("Detected mangadex.org") or red
// (what is wrong), with an optional underlined link after the text. The
// text may hold <b> for the host (a checked host name, never page text).
// A red callout is an alert; a change of its text is announced.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    property string tone: "accent" // "accent" or "red"
    property string text: ""
    property string plainText: "" // the text without markup, for screen readers
    property string linkText: ""

    signal linkClicked()

    implicitHeight: flow.implicitHeight + 18
    height: implicitHeight
    radius: 12
    color: tone === "red" ? pal.redSoft : pal.accentSoft

    Accessible.role: tone === "red" ? Accessible.AlertMessage : Accessible.StaticText
    Accessible.name: plainText

    onPlainTextChanged: {
        if (root.visible && root.plainText !== "")
            root.Accessible.announce(root.plainText)
    }

    Flow {
        id: flow

        x: 14
        y: 9
        width: root.width - 28
        spacing: 6

        Label {
            objectName: "calloutText"
            width: Math.min(implicitWidth, flow.width)
            pal: root.pal
            tone: root.tone
            font: Theme.sans(13, Font.Medium)
            textFormat: Text.StyledText
            wrapMode: Text.WordWrap
            text: root.text
            Accessible.ignored: true
        }

        LinkButton {
            objectName: "calloutLink"
            visible: root.linkText !== ""
            pal: root.pal
            tone: root.tone
            px: 13
            weight: Font.Medium
            underline: true
            topPadding: 0
            bottomPadding: 0
            text: root.linkText
            onClicked: root.linkClicked()
        }
    }
}
