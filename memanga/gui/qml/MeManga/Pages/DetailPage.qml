// The series page (App.detail): a link back to the library above two
// columns, the cover, the read button and the sources at the left, the
// title, the status pills, the progress card and the option cards at the
// right, and the chapter list below them. The columns never stack: the
// smallest window leaves more than the 726 px they need side by side. The
// tab order follows the items: back, read, the pills, Check now, the
// options, then the chapters. Alt+Left / Ctrl+[ (the window's back
// shortcut) return to the library. A text whose CSS line height is below
// its natural one (the title, the progress number) sits centred in an
// item of the CSS height, which is what the layout uses.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    readonly property DetailViewModel vm: App.detail
    readonly property Item initialFocusItem: side.readButton
    // The window's width, for the fluid title size.
    readonly property real windowWidth: Window.width > 0 ? Window.width : Metrics.windowWidth
    readonly property real titlePx: Math.max(40, Math.min(64, 0.056 * windowWidth))

    objectName: "page_detail"

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        // The prototype's 1280 px border box less its 36 px padding each
        // side: min(1280, W) - 2 * pad equals this at every width.
        maxWidth: 1208
        spacing: 0

        Item {
            objectName: "backRow"
            width: parent ? parent.width : 0
            // The link's own 2 px top and bottom padding do not count.
            height: backLink.height - 4 + 22

            LinkButton {
                id: backLink

                objectName: "backLink"
                y: 2
                pal: root.pal
                text: qsTr("Library")
                glyph: "chevron-left"
                tone: "ink2"
                hoverTone: "ink"
                px: 13
                weight: Font.Medium
                Accessible.name: qsTr("Back to Library")
                onClicked: App.nav.back()
            }
        }

        Item {
            id: columns

            // The prototype's flex shares: 1 part of the free space to the
            // left column, 999 to the right one.
            readonly property real leftWidth: Math.round(Math.min(300, Math.max(250, 250 + (width - 726) / 1000)))

            objectName: "detailColumns"
            width: parent ? parent.width : 0
            height: Math.max(side.height, main.height)

            SideColumn {
                id: side

                objectName: "detailSide"
                width: columns.leftWidth
                pal: root.pal
                vm: root.vm
            }

            Column {
                id: main

                objectName: "detailMain"
                x: columns.leftWidth + 36
                width: Math.max(0, columns.width - x)

                // CSS line-height 1: one line is round(titlePx) high; the
                // glyphs may reach outside the box.
                Item {
                    objectName: "detailTitleBox"
                    width: parent.width
                    height: Math.max(1, title.lineCount) * Math.round(root.titlePx)

                    Heading {
                        id: title

                        objectName: "detailTitle"
                        y: (parent.height - height) / 2
                        width: parent.width
                        pal: root.pal
                        px: root.titlePx
                        spacing: -1.2
                        lineHeightMode: Text.FixedHeight
                        lineHeight: Math.round(root.titlePx)
                        wrapMode: Text.WordWrap
                        maximumLineCount: 3
                        elide: Text.ElideRight
                        text: root.vm.title
                    }
                }

                Item {
                    width: 1
                    height: 8
                    visible: author.visible
                }

                Label {
                    id: author

                    objectName: "detailAuthor"
                    width: parent.width
                    visible: root.vm.author !== ""
                    pal: root.pal
                    tone: "ink2"
                    font: Theme.sans(14)
                    text: qsTr("By %1").arg(root.vm.author)
                }

                Item {
                    width: 1
                    height: 18
                }

                StatusPills {
                    width: parent.width
                    pal: root.pal
                    pills: root.vm.statusPills
                    onPicked: key => root.vm.setStatus(key)
                }

                Item {
                    width: 1
                    height: 22
                }

                ProgressCard {
                    width: parent.width
                    pal: root.pal
                    vm: root.vm
                }

                Item {
                    width: 1
                    height: 14
                }

                OptionCards {
                    width: parent.width
                    pal: root.pal
                    vm: root.vm
                }

                ChaptersSection {
                    width: parent.width
                    pal: root.pal
                    chapters: root.vm.chapters
                    scroller: root.scroller
                    contentTop: root.scroller.topPad + columns.y + main.y + y
                }
            }
        }
    }
}
