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
    // The pixel part of a wheel event to trust: a touchpad gesture's (it
    // has a scroll phase), or an event with no angle at all. A wheel
    // without a phase scrolls by notches even when it carries pixels
    // (Wayland gives some wheels 15 px and 120 units), as Flickable does.
    function wheelPixels(event) {
        const fine = event.phase !== Qt.NoScrollPhase
                     || (event.angleDelta.x === 0 && event.angleDelta.y === 0)
        return fine ? event.pixelDelta : Qt.point(0, 0)
    }
    // How far a page scrolls down for one wheel event.
    function wheelDistance(event) {
        const pixels = wheelPixels(event).y
        return pixels !== 0 ? -pixels : -event.angleDelta.y / 120 * wheelStep
    }
    // One device pixel, in logical pixels, never thinner than 1 / dpr.
    // 1 while the ratio is unknown (an item not yet in a window).
    function hairline(dpr) {
        return dpr > 0 ? Math.max(1, Math.round(dpr)) / dpr : 1
    }
}
