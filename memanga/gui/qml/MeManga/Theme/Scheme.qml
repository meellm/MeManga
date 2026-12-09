// One colour set of the interface. Theme holds a light and a dark instance;
// pages read the active one through Theme.palette.
import QtQuick

QtObject {
    property bool dark: false

    readonly property color bg: dark ? "#15130F" : "#F4F0E5"            // window, title bar, dialogs
    readonly property color surface: dark ? "#231F19" : "#FFFEFA"       // raised cards
    readonly property color sunk: dark ? "#1C1915" : "#EAE5D6"          // sunk cards, fields
    readonly property color sunk2: dark ? "#2C2720" : "#EEEADD"         // quiet buttons, row separators
    readonly property color line: dark ? "#39332A" : "#D8D1BE"          // hairlines
    readonly property color off: dark ? "#4B4438" : "#C6BFAB"           // toggle off, borders
    readonly property color ink: dark ? "#F1ECDF" : "#1A1810"           // primary text
    readonly property color ink2: dark ? "#C2BCAB" : "#514E45"          // secondary text
    readonly property color ink3: dark ? "#A59E8B" : "#67635A"          // tertiary text
    readonly property color accent: dark ? "#A3C985" : "#3E6A2E"        // accent, Reading
    readonly property color accentInk: dark ? "#12170B" : "#FFFFFF"     // text on accent
    readonly property color accentSoft: dark ? "#24A3C985" : "#1F3E6A2E" // accent tint
    readonly property color lilac: dark ? "#BDAEE0" : "#62548F"         // Plan to read
    readonly property color lilacSoft: dark ? "#24BDAEE0" : "#1F62548F" // lilac tint
    readonly property color teal: dark ? "#91C8D6" : "#246876"          // Completed
    readonly property color tealSoft: dark ? "#2491C8D6" : "#1F246876"  // teal tint
    readonly property color amber: dark ? "#E0AD68" : "#7A4E12"         // On hold, warnings
    readonly property color amberSoft: dark ? "#24E0AD68" : "#1F7A4E12" // amber tint
    readonly property color red: dark ? "#E08377" : "#A23F35"           // Dropped, errors
    readonly property color redSoft: dark ? "#21E08377" : "#1AA23F35"   // red tint
    readonly property color pg1: dark ? "#2B261F" : "#DDD6C4"           // page stand-in A
    readonly property color pg2: dark ? "#262119" : "#D6CEBB"           // page stand-in B
    readonly property color readerBg: dark ? "#0E0C09" : "#E6E0D0"      // reader background
    readonly property color scrim: "#8018170F"                          // dialog scrim
    readonly property color closeHover: "#C42B1C"                       // window close hover
    readonly property color thumb: "#FFFFFF"                            // toggle thumb
    readonly property color selection: accent                           // selected text background
    readonly property color selectionInk: accentInk                     // selected text
    readonly property color topHighlight: dark ? "#0AFFFFFF" : "transparent" // dark card top edge

    // The colour of a tone name, as used by Label and the status vocabulary.
    // Unknown names give ink.
    function tone(name) {
        switch (name) {
        case "ink2": return ink2
        case "ink3": return ink3
        case "accent": return accent
        case "accentInk": return accentInk
        case "lilac": return lilac
        case "teal": return teal
        case "amber": return amber
        case "red": return red
        case "bg": return bg
        default: return ink
        }
    }

    // The tint behind a tone (badges, chips); unknown names give sunk2.
    function soft(name) {
        switch (name) {
        case "accent": return accentSoft
        case "lilac": return lilacSoft
        case "teal": return tealSoft
        case "amber": return amberSoft
        case "red": return redSoft
        default: return sunk2
        }
    }

    // Shadow layers of an elevation kind: { blur, spread, y, color } with
    // CSS lengths in logical px and the colour as hex without "#".
    function shadowLayers(kind) {
        switch (kind) {
        case "card":
            return dark ? [] : [
                { blur: 2, spread: 0, y: 1, color: "0F3C3214" },
                { blur: 40, spread: -24, y: 18, color: "403C3214" }
            ]
        case "cover":
            return dark ? [{ blur: 24, spread: -12, y: 10, color: "B3000000" }]
                        : [{ blur: 22, spread: -14, y: 14, color: "73281E0A" }]
        case "dialog":
            return [{ blur: 90, spread: -30, y: 40, color: "99000000" }]
        case "toast":
            return [{ blur: 40, spread: -16, y: 18, color: "73000000" }]
        case "menu":
            return [{ blur: 50, spread: -18, y: 24, color: "73000000" }]
        default:
            return []
        }
    }
}
