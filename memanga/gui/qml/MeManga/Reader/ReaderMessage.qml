// The reader body's one message ("Opening chapter…", why a chapter could
// not be opened, the page count): centred, at most 560 px wide with 24 px
// side margins, 13 px ink3, wrapped, centred lines.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Label {
    objectName: "readerMessage"
    anchors.centerIn: parent
    width: Math.min(560, Math.max(0, (parent ? parent.width : 0) - 48))
    font: Theme.sans(13)
    tone: "ink3"
    wrapMode: Text.Wrap
    elide: Text.ElideNone
    horizontalAlignment: Text.AlignHCenter
}
