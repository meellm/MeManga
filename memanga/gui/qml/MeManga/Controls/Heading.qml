// A serif title. Fluid titles bind px to Metrics.clamp(...).
import QtQuick
import MeManga.Theme

Label {
    property real px: 30
    property real spacing: 0

    font: Theme.serif(px, spacing)
    Accessible.role: Accessible.Heading
}
