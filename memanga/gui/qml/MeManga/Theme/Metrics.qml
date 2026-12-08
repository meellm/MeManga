pragma Singleton
// Fixed sizes of the interface, in logical pixels, and small layout helpers.
import QtQuick

QtObject {
    readonly property int titleBarHeight: 54
    readonly property int titleBarPadLeft: 20
    readonly property int titleBarGap: 22
    readonly property int titleBarPadRight: 20
    readonly property int tabGap: 22
    readonly property int tabLineHeight: 2

    readonly property int windowWidth: 1100
    readonly property int windowHeight: 750
    readonly property int windowMinWidth: 900
    readonly property int windowMinHeight: 600

    readonly property int pageMaxWidth: 1280
    readonly property int pagePadTop: 14
    readonly property int pagePadBottom: 56
    readonly property int wheelStep: 60 // logical px per wheel notch
    readonly property real pageStepFactor: 0.85 // PageUp / PageDown, of the viewport

    readonly property int radiusCardL: 24
    readonly property int radiusCardM: 20
    readonly property int radiusCardS: 16
    readonly property int radiusField: 14
    readonly property int radiusCover: 12
    readonly property int radiusDialog: 28
    readonly property int radiusPill: 999

    function clamp(lo, v, hi) {
        return Math.min(hi, Math.max(lo, v))
    }
    // Horizontal page padding: 3 % of the page width, 16 to 36 px.
    function pagePadX(pageWidth) {
        return clamp(16, 0.03 * pageWidth, 36)
    }
    // One device pixel, in logical pixels, never thinner than 1 / dpr.
    // 1 while the ratio is unknown (an item not yet in a window).
    function hairline(dpr) {
        return dpr > 0 ? Math.max(1, Math.round(dpr)) / dpr : 1
    }
}
