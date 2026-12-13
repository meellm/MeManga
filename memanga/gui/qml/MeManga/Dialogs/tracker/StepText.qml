// A paragraph of the tracker dialog: 14.5 px, line height 1.55, ink2,
// wrapping, always plain text.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Label {
    width: parent ? parent.width : 0
    tone: "ink2"
    font: Theme.sans(14.5)
    lineHeight: 1.55
    wrapMode: Text.Wrap
    elide: Text.ElideNone
    textFormat: Text.PlainText
    Accessible.role: Accessible.StaticText
    Accessible.name: text
}
