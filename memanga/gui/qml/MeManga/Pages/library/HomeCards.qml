// The two cards above the shelf, side by side when each gets at least
// 360 px (20 px apart, both as high as the taller one), else stacked.
import QtQuick
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property var hero: ({})
    property var rows: []
    property int total: 0
    property string caughtUpText: ""
    readonly property alias primaryButton: heroCard.primaryButton

    readonly property int gap: 20
    readonly property int minColumn: 360
    readonly property int columns: Metrics.clamp(1, Math.floor((width + gap) / (minColumn + gap)), 2)
    readonly property real columnWidth: columns === 2 ? Math.floor((width - gap) / 2) : width
    readonly property real rowHeight: Math.max(heroCard.implicitHeight, newCard.implicitHeight)

    signal resumeClicked()
    signal openClicked(string key)
    signal getClicked(string key)
    signal getAllClicked()
    signal checkClicked()

    implicitHeight: columns === 2 ? rowHeight
                                  : heroCard.implicitHeight + gap + newCard.implicitHeight
    height: implicitHeight

    HeroCard {
        id: heroCard

        objectName: "heroCard"
        width: root.columnWidth
        height: root.columns === 2 ? root.rowHeight : implicitHeight
        pal: root.pal
        hero: root.hero
        onResumeClicked: root.resumeClicked()
        onOpenClicked: key => root.openClicked(key)
    }

    NewChaptersCard {
        id: newCard

        objectName: "newChaptersCard"
        x: root.columns === 2 ? root.width - width : 0
        y: root.columns === 2 ? 0 : heroCard.height + root.gap
        width: root.columnWidth
        height: root.columns === 2 ? root.rowHeight : implicitHeight
        pal: root.pal
        rows: root.rows
        total: root.total
        caughtUpText: root.caughtUpText
        onOpenClicked: key => root.openClicked(key)
        onGetClicked: key => root.getClicked(key)
        onGetAllClicked: root.getAllClicked()
        onCheckClicked: root.checkClicked()
    }
}
