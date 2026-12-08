// Monospaced small text (counts, sizes, versions), tertiary by default.
import QtQuick
import MeManga.Theme

Label {
    property real px: 12
    property int weight: Font.Normal

    font: Theme.mono(px, weight)
    tone: "ink3"
}
