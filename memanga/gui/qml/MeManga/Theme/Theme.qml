pragma Singleton
// Theme: the active colour set, the font roles and the motion switch.
// Values come from the Python Appearance object (App.appearance).
import QtQuick
import MeManga.Backend

QtObject {
    readonly property Scheme lightPalette: Scheme { dark: false }
    readonly property Scheme darkPalette: Scheme { dark: true }
    readonly property Scheme palette: App.appearance.dark ? darkPalette : lightPalette
    readonly property real ptPerPx: App.appearance.ptPerPx
    readonly property bool motion: App.appearance.motion
    readonly property int durFast: motion ? 150 : 0

    readonly property string sansFamily: "Geist"
    readonly property string monoFamily: "Geist Mono"
    readonly property string serifFamily: "Instrument Serif"

    // Sizes are CSS pixels from the design; point sizes keep fractional
    // pixel sizes exact (QML pixel sizes are integers).
    function sans(px, weight) {
        return Qt.font({ family: sansFamily, pointSize: px * ptPerPx,
                         weight: weight === undefined ? Font.Normal : weight })
    }
    function mono(px, weight) {
        return Qt.font({ family: monoFamily, pointSize: px * ptPerPx,
                         weight: weight === undefined ? Font.Normal : weight })
    }
    function serif(px, spacing) {
        return Qt.font({ family: serifFamily, pointSize: px * ptPerPx, weight: Font.Normal,
                         letterSpacing: spacing === undefined ? 0 : spacing })
    }

    // Native glyphs are placed unevenly at fractional scale factors
    // (QTBUG-67007): use Qt's own text rendering there.
    function textRenderType(dpr) {
        return Math.abs(dpr - Math.round(dpr)) < 0.01 ? Text.NativeRendering : Text.QtRendering
    }
    // A colour as hex without "#" ("rrggbb" or "aarrggbb"), for image ids.
    function hex(c) {
        return String(c).slice(1)
    }
    // How far a shadow of this CSS blur reaches past its box (3 sigma).
    function shadowPad(blur) {
        return Math.ceil(1.5 * blur)
    }

    readonly property font brand: serif(24, -0.3)
    readonly property font tab: sans(13.5, Font.Medium)
    readonly property font body: sans(14)
    readonly property font bodyStrong: sans(14, Font.DemiBold)
    readonly property font label: sans(14, Font.Medium)
    readonly property font button: sans(13, Font.DemiBold)
    readonly property font small: sans(12.5)
    readonly property font caption: sans(12)
    readonly property font micro: sans(11.5)
    readonly property font monoSmall: mono(12)
    readonly property font monoBadge: mono(10, Font.Medium)
    readonly property font h1: serif(30)
    readonly property font h2: serif(26)
    readonly property font dialogTitle: serif(34)
}
