// A button inside a settings row: 12.5 px DemiBold pill, 7 / 14 padding,
// sunk2 with ink text, or accent with on-accent text (`primary`); hover is
// the shared fade.
import QtQuick
import MeManga.Controls

PillButton {
    property bool primary: false

    variant: primary ? "primary" : "quiet"
    fill: primary ? "" : "sunk2"
    px: 12.5
    weight: Font.DemiBold
    sidePadding: 14
    vertPadding: 7
}
