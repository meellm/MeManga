pragma ComponentBehavior: Bound
// The pages below the title bar, one slot each; the slot of `nav.page`
// is shown. When keyboard focus was inside the page being left (a card
// opened with Enter, a Back button), it follows into the new page; the
// reader always takes it (it is the page that takes the reading keys).
// The reader is built again for each visit.
import QtQuick
import MeManga.Backend
import MeManga.Pages
import MeManga.Reader
import MeManga.Theme

FocusScope {
    id: root

    required property Scheme pal
    required property Nav nav

    // The page focus was last in ("" outside the pages), and whether it got
    // there from the keyboard.
    property string focusPage: ""
    property bool focusByKeyboard: false
    // The page shown before the latest change (set, never bound: the
    // change handler reads it before updating it).
    property string shownPage: ""
    property bool handoverPending: false

    // A page asked for the add dialog.
    signal addRequested()

    readonly property Item currentPage: {
        const slot = slotFor(nav.page)
        return slot ? slot.item : null
    }

    function slotFor(page) {
        switch (page) {
        case "library": return libraryPage
        case "detail": return detailPage
        case "search": return searchPage
        case "downloads": return downloadsPage
        case "sources": return sourcesPage
        case "settings": return settingsPage
        case "notifications": return notificationsPage
        case "reader": return readerPage
        default: return null
        }
    }
    // A property only some pages (or focus items) have: undefined on the
    // others. Untyped: a page is any of the page types.
    function pageValue(item, name) {
        return item[name]
    }

    function pageOf(item) {
        for (let p = item; p && p !== root; p = p.parent) {
            if (p.parent === root && p.page !== undefined)
                return p.page
        }
        return ""
    }
    function isInside(item, ancestor) {
        for (let p = item; p; p = p.parent) {
            if (p === ancestor)
                return true
        }
        return false
    }

    // PageUp / PageDown / Home / End for the current page; returns whether
    // a page took them.
    function scrollKey(key) {
        const scroller = currentPage ? root.pageValue(currentPage, "scroller") : null
        if (!scroller)
            return false
        switch (key) {
        case Qt.Key_PageDown:
            return scroller.scrollBy(scroller.height * Metrics.pageStepFactor)
        case Qt.Key_PageUp:
            return scroller.scrollBy(-scroller.height * Metrics.pageStepFactor)
        case Qt.Key_Home:
            return scroller.scrollBy(-scroller.contentY)
        case Qt.Key_End:
            return scroller.scrollBy(scroller.maxContentY - scroller.contentY)
        default:
            return false
        }
    }

    // Runs from the event loop, so the new page is built and laid out; it
    // targets the page current when it runs (a second quick change wins).
    function handOver() {
        if (!handoverPending)
            return
        handoverPending = false
        const page = currentPage
        if (!page)
            return
        let target = root.pageValue(page, "initialFocusItem")
        if (!target) {
            const next = page.nextItemInFocusChain(true)
            target = next && isInside(next, page) ? next : root.pageValue(page, "scroller")
        }
        if (target)
            target.forceActiveFocus(focusByKeyboard ? Qt.TabFocusReason : Qt.OtherFocusReason)
    }

    Connections {
        target: root.nav

        // One `changed` per change of destination.
        function onChanged() {
            const left = root.shownPage
            root.shownPage = root.nav.page
            if (left !== root.nav.page && (root.nav.page === "reader"
                                           || (root.focusPage === left && left !== ""))) {
                root.handoverPending = true
                Qt.callLater(root.handOver)
            }
        }
    }

    // Focus that falls back to this scope (a page being hidden gives it up)
    // is not where the user put it, so it does not count.
    Connections {
        target: root.Window.window

        function onActiveFocusItemChanged() {
            const item = root.Window.window ? root.Window.window.activeFocusItem : null
            if (!item || item === root)
                return
            root.focusPage = root.pageOf(item)
            // Only controls report a reason in Qt 6.8; focus handed to a
            // page scroller keeps the mode it was handed over with.
            const reason = root.pageValue(item, "focusReason")
            if (reason !== undefined)
                root.focusByKeyboard = reason === Qt.TabFocusReason
                                   || reason === Qt.BacktabFocusReason
                                   || reason === Qt.ShortcutFocusReason
        }
    }

    Component.onCompleted: shownPage = nav.page

    Connections {
        target: libraryPage.item
        ignoreUnknownSignals: true

        function onAddRequested() {
            root.addRequested()
        }
    }

    PageSlot {
        id: libraryPage
        objectName: "slot_library"
        page: "library"
        current: root.nav.page
        sourceComponent: LibraryPage { pal: root.pal }
    }
    PageSlot {
        id: detailPage
        objectName: "slot_detail"
        page: "detail"
        current: root.nav.page
        sourceComponent: DetailPage { pal: root.pal }
    }
    PageSlot {
        id: searchPage
        objectName: "slot_search"
        page: "search"
        current: root.nav.page
        sourceComponent: SearchPage { pal: root.pal }
    }
    PageSlot {
        id: downloadsPage
        objectName: "slot_downloads"
        page: "downloads"
        current: root.nav.page
        sourceComponent: DownloadsPage { pal: root.pal }
    }
    PageSlot {
        id: sourcesPage
        objectName: "slot_sources"
        page: "sources"
        current: root.nav.page
        sourceComponent: SourcesPage { pal: root.pal }
    }
    PageSlot {
        id: settingsPage
        objectName: "slot_settings"
        page: "settings"
        current: root.nav.page
        sourceComponent: SettingsPage { pal: root.pal }
    }
    PageSlot {
        id: notificationsPage
        objectName: "slot_notifications"
        page: "notifications"
        current: root.nav.page
        sourceComponent: NotificationsPage { pal: root.pal }
    }
    PageSlot {
        id: readerPage
        objectName: "slot_reader"
        page: "reader"
        current: root.nav.page
        keep: false
        sourceComponent: ReaderPage { }
    }
}
