pragma ComponentBehavior: Bound
// One page of the strip (a row of App.reader.window). Until its pixels
// are in memory it is the stand-in: diagonal bands of pg1 / pg2 with
// "Page N" (or why the page is not shown) in the mono face. Its pixels
// are one image per tile, placed so tiles meet without a seam and stretch
// with the page while a sharper raster is on its way.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property int page
    required property int pageX
    required property int pageY
    required property int pageWidth
    required property int pageHeight
    required property string pageState
    required property var tiles
    required property string label
    required property string message
    required property string a11yDescription
    property Scheme pal: Theme.palette

    // "#rrggbb" without the "#", for the band tile's id.
    function hex(colour) {
        return colour.toString().substring(1)
    }

    objectName: "readerPage_" + page
    x: pageX
    y: pageY
    width: pageWidth
    height: pageHeight

    Accessible.role: Accessible.Graphic
    Accessible.name: label
    Accessible.description: a11yDescription

    Item {
        id: standIn

        objectName: "pageStandIn"
        anchors.fill: parent
        visible: root.tiles.length === 0

        Rectangle {
            objectName: "pageStandInBase"
            anchors.fill: parent
            color: root.pal.pg1
        }
        Image {
            objectName: "pageStandInBands"
            anchors.fill: parent
            fillMode: Image.Tile
            horizontalAlignment: Image.AlignLeft
            verticalAlignment: Image.AlignTop
            smooth: false
            source: standIn.visible ? "image://pagefill/" + root.hex(root.pal.pg1) + "/"
                                      + root.hex(root.pal.pg2) : ""
            Accessible.ignored: true
        }
        Label {
            objectName: "pageStandInText"
            anchors.fill: parent
            anchors.margins: 8
            pal: root.pal
            text: root.message !== "" ? root.message : root.label
            font: Theme.mono(13)
            tone: "ink3"
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            Accessible.ignored: true
        }
    }

    Repeater {
        model: root.tiles

        delegate: Image {
            required property var modelData
            readonly property int tileX: Math.round(modelData.fx * root.width)
            readonly property int tileY: Math.round(modelData.fy * root.height)

            objectName: "pageTile"
            x: tileX
            y: tileY
            width: Math.round((modelData.fx + modelData.fw) * root.width) - tileX
            height: Math.round((modelData.fy + modelData.fh) * root.height) - tileY
            asynchronous: false
            cache: false
            smooth: true
            mipmap: false
            fillMode: Image.Stretch
            source: modelData.source
            Accessible.ignored: true
        }
    }
}
