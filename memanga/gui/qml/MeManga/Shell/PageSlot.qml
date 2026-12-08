// One page of the page host. The page is built the first time it becomes
// current and kept afterwards (scroll position, drafts), unless `keep` is
// false. Only the current page is visible and enabled.
import QtQuick

Loader {
    id: root

    required property string page
    required property string current
    property bool keep: true

    function latch() {
        if (page === current)
            active = true
        else if (!keep)
            active = false
    }

    anchors.fill: parent
    visible: page === current
    enabled: visible
    asynchronous: false
    active: false

    Component.onCompleted: latch()
    onCurrentChanged: latch()
}
