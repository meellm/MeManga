pragma ComponentBehavior: Bound
// A manga cover: the cached image with rounded corners over the striped
// placeholder, over a flat tint of the placeholder's colour that shows at
// once. `covers` (App.covers, passed by the page) renders both images to
// files off the GUI thread and the Images load those plain files; the
// size and radius are part of the image id. Without `covers` only the
// tint shows. Users set the size (no implicit size) and wrap the control
// for pointer handling.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property var covers: null // App.covers (Controls import nothing from the backend)
    property string coverKey: "" // "" shows the placeholder
    property int hue: 0
    property int letter: 0 // code point, 0 for none
    property real radius: Metrics.radiusCover
    property bool shadow: true
    property string name: "" // accessible name; "" hides it from assistive tech
    readonly property bool loaded: image.status === Image.Ready

    readonly property int boxWidth: Math.round(width)
    readonly property int boxHeight: Math.round(height)
    // 1 while the ratio is unknown (an item not yet in a window).
    readonly property real dpr: Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1
    // The provider refuses a radius above half a side; a box passing
    // through a small size during layout keeps a valid id.
    readonly property real boxRadius: Math.max(0, Math.min(radius, boxWidth / 2, boxHeight / 2))
    readonly property string spec: hue + "/" + (pal.dark ? 1 : 0) + "/" + letter + "/"
                                   + boxWidth + "x" + boxHeight + "/" + boxRadius + "/"
                                   + Math.round(dpr * 100)
    readonly property bool sized: boxWidth >= 1 && boxHeight >= 1
    readonly property string placeholderId: sized ? "p/" + spec : ""
    readonly property string coverId: sized && coverKey !== "" ? "u/" + coverKey + "/" + spec : ""

    // The file of an image id; "" while it is rendered. Reading
    // `revision` makes the binding ask again when images are ready.
    function imageSource(imageId) {
        if (!covers || imageId === "")
            return ""
        const revision = covers.revision
        return revision >= 0 ? covers.file(imageId) : ""
    }

    Accessible.role: Accessible.Graphic
    Accessible.name: name
    Accessible.ignored: name === ""

    Repeater {
        model: root.shadow ? root.pal.shadowLayers("cover") : []

        Shadow {
            required property var modelData

            width: root.width
            height: root.height
            radius: root.radius
            blur: modelData.blur
            spread: modelData.spread
            offsetY: modelData.y
            shadowColor: modelData.color
        }
    }

    Rectangle {
        objectName: "coverTint"
        anchors.fill: parent
        radius: root.boxRadius
        color: root.covers ? root.covers.tint(root.hue, root.pal.dark) : root.pal.sunk2
    }

    Image {
        id: placeholderImage

        objectName: "coverPlaceholder"
        anchors.fill: parent
        asynchronous: true
        cache: true
        smooth: true
        fillMode: Image.Stretch
        // A resize keeps the old image until the new one is ready.
        retainWhileLoading: true
        source: root.imageSource(root.placeholderId)
    }

    Image {
        id: image

        objectName: "coverImage"
        anchors.fill: parent
        asynchronous: true
        cache: true
        smooth: true
        fillMode: Image.Stretch
        retainWhileLoading: true
        source: root.imageSource(root.coverId)
        visible: status === Image.Ready
    }
}
