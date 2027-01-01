"""The library page's cards above the shelf (hero and new chapters) and
the first-launch screen of an empty library: layout, texts, buttons and
the tab order."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from quick_fakes import count_new

from .test_library_shelf import _accessible

LIBRARY = [
    {"title": "Akira", "status": "reading",
     "sources": [{"source": "mangapill.com", "url": "https://mangapill.com/akira"}]},
    {"title": "Berserk", "status": "reading",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}]},
    {"title": "Claymore", "status": "plan"},
    {"title": "Dorohedoro", "status": "plan"},
]

# An item 600 wide in the test window (a second window of its own was
# deleted under the test on CI).
FIRST_LAUNCH_HOST = """import QtQuick
import MeManga.Pages
import MeManga.Theme
Item {
    width: 600
    height: 900
    FirstLaunch {
        objectName: "probeFirstLaunch"
        width: 600
        windowWidth: 600
        pal: Theme.palette
        facts: ({ sources: "9 supported sources", formats: "PDF", kindle: "Kindle",
                  folder: "Downloads are saved to here." })
    }
}
"""


def _chapters(*numbers):
    return [{"number": str(n), "title": "", "source": "mangapill.com", "source_url": "",
             "url": f"https://mangapill.com/chapter/{n}"} for n in numbers]


ADD_COUNTER = """import QtQuick
Item {
    id: root
    property int adds: 0
    Connections {
        target: root.Window.window
        function onAddRequested() { root.adds++ }
    }
}
"""


class Worker:
    def __init__(self):
        self.checks = []

    def check_updates(self, manga, state, config, **options):
        self.checks.append(([m["title"] for m in manga], options))

    def download_counts(self):
        return {"running": 0, "waiting": 0}


@pytest.fixture
def library_data():
    return LIBRARY


@pytest.fixture
def new_counts():
    return {"Akira": 2, "Berserk": 5}


@pytest.fixture
def home(quick_services, tmp_path, library_data, new_counts):
    """A LibraryViewModel over a small fake controller (a real State and
    event bus) and a shell whose check is recorded, installed before the
    window loads."""
    from PySide6.QtCore import QObject, Signal

    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.library import LibraryViewModel
    from memanga.gui.quick.viewmodels.shell import ShellViewModel
    from memanga.state import State

    class Config:
        def __init__(self, values):
            self.values = values
            self.download_dir = tmp_path / "comics"

        def get(self, key, default=None):
            return self.values.get(key, default)

    class AutoCheck(QObject):
        changed = Signal()

        def __init__(self):
            super().__init__()
            self.calls = 0

        def checking(self):
            return False

        def progress(self):
            return (0, 0)

        def last_failed(self):
            return False

        def enabled(self):
            return False

        def next_due(self):
            return None

        def check_now(self):
            self.calls += 1
            return "started"

    state = State(config_dir=tmp_path / "state")
    if library_data:
        last = max(12, 3 + new_counts.get("Akira", 0))
        state.set_available_chapters("Akira", _chapters(*range(1, last + 1)))
        for chapter in ("1", "2", "3"):
            state.mark_chapter_read("Akira", chapter)
        state.set_reading_progress("Akira", "3")
        state.set_reader_position("Akira", "3", "paged", page_index=4, page_count=20)
        state.add_downloaded_chapter("Akira", "3")
        for title, count in new_counts.items():
            count_new(state, title, count)
    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [dict(m) for m in library_data]}), state=state,
        events=EventBus(), worker=Worker(), network=SimpleNamespace(is_online=True),
        auto_check=AutoCheck(), closing=False,
        toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.library.close()
    vm = LibraryViewModel(controller, quick_services.nav)
    quick_services.library = vm
    shell = ShellViewModel(controller)
    quick_services.shell = shell
    yield SimpleNamespace(vm=vm, controller=controller, toasts=toasts)
    shell.close()
    vm.close()


@pytest.fixture
def page(qtbot, home, quick_window, find):
    """The shown library page, laid out."""
    found = find(quick_window.window, "page_library")
    scroller = find(found, "pageScroller")
    qtbot.waitUntil(lambda: scroller.property("width") > 0, timeout=2000)
    return found


def _resize(qtbot, quick_window, width, height=750):
    window = quick_window.window
    window.resize(width, height)
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(width), timeout=2000)


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _scene(item, x=0.0, y=0.0):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(x, y))


def _click(quick_window, item, x=None, y=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    x = item.property("width") / 2 if x is None else x
    y = item.property("height") / 2 if y is None else y
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, _scene(item, x, y).toPoint())


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _font(item):
    return item.property("font")


def _bottom(item):
    return item.property("y") + item.property("height")


# 1
def test_two_cards_side_by_side_with_the_shelf_below(page, quick_window, find, assert_quiet):
    cards = find(page, "homeCards")
    hero = find(page, "heroCard")
    news = find(page, "newChaptersCard")
    header = find(page, "shelfHeader")
    assert cards.property("columns") == 2
    assert hero.property("width") == 507
    assert news.property("width") == 507
    assert news.property("x") - (hero.property("x") + 507) == 20
    assert _scene(hero).x() == pytest.approx(33, abs=0.51)
    assert _scene(news).x() == pytest.approx(560, abs=0.51)
    assert hero.property("height") == news.property("height")
    assert cards.property("height") == hero.property("height")
    gap = _scene(header).y() - (_scene(cards).y() + cards.property("height"))
    assert gap == pytest.approx(34, abs=0.51)
    assert_quiet(quick_window)


# 2
def test_hero_layout(page, quick_window, find, assert_quiet):
    hero = find(page, "heroCard")
    cover = find(page, "heroCoverButton")
    text = find(page, "heroText")
    eyebrow = find(page, "heroEyebrow")
    title = find(page, "heroTitle")
    line = find(page, "heroLine")
    meta = find(page, "heroMeta")
    bar = find(page, "heroProgress")
    buttons = find(page, "heroButtons")
    resume = find(page, "heroResume")
    chapters = find(page, "heroChapters")

    assert hero.property("radius") == 24
    assert (cover.property("x"), cover.property("y")) == (26, 26)
    assert (cover.property("width"), cover.property("height")) == (176, 264)
    assert _scene(cover).x() == pytest.approx(59, abs=0.51)
    assert find(page, "heroCover").property("radius") == 14
    assert text.property("x") == 26 + 176 + 26
    assert text.property("y") == 26
    assert text.property("width") == pytest.approx(507 - 26 - 176 - 26 - 26)

    assert eyebrow.property("text") == "Pick up where you left off"
    assert _font(eyebrow).pixelSize() == 12
    assert title.property("text") == "Akira"
    assert _font(title).pixelSize() == pytest.approx(48, abs=0.51)
    assert _font(title).letterSpacing() == pytest.approx(-1)
    assert title.property("y") == pytest.approx(_bottom(eyebrow) + 10)
    assert line.property("text") == "Chapter 3 · page 5 of 20"
    assert line.property("y") == pytest.approx(_bottom(title) + 12)
    assert meta.property("text") == "9 unread · mangapill.com"
    assert _font(meta).pixelSize() == 12
    assert meta.property("y") == pytest.approx(_bottom(line) + 6)
    assert bar.property("y") >= _bottom(meta) + 20 - 0.01
    assert bar.property("height") == 5
    assert bar.property("value") == pytest.approx(5 / 20)
    assert buttons.property("y") == pytest.approx(_bottom(bar) + 18)
    assert _bottom(buttons) == pytest.approx(text.property("height"))
    assert hero.property("height") >= 26 + 264 + 26

    assert resume.property("text") == "Resume reading"
    assert (resume.property("topPadding"), resume.property("leftPadding")) == (11, 24)
    assert (chapters.property("topPadding"), chapters.property("leftPadding")) == (11, 18)
    assert chapters.property("text") == "Chapters"
    if chapters.property("y") == resume.property("y"):
        gap = chapters.property("x") - (resume.property("x") + resume.property("width"))
    else:
        gap = chapters.property("y") - _bottom(resume)
    assert gap == pytest.approx(10)
    assert_quiet(quick_window)


def test_hero_title_and_cover_follow_the_window_width(qtbot, page, quick_window, find,
                                                      assert_quiet):
    _resize(qtbot, quick_window, 900)
    title = find(page, "heroTitle")
    cover = find(page, "heroCoverButton")
    qtbot.waitUntil(lambda: _font(title).pixelSize() == 40, timeout=2000)
    assert cover.property("width") == 144  # 0.16 x 900
    assert cover.property("height") == 216
    assert_quiet(quick_window)


# 3
def test_resume_opens_the_reader_placeholder(qtbot, page, quick_window, find, assert_quiet):
    nav = quick_window.services.nav
    _click(quick_window, find(page, "heroResume"))
    assert (nav.page, nav.mangaKey, nav.chapter) == ("reader", "Akira", "3")
    reader = find(quick_window.window, "slot_reader")
    qtbot.waitUntil(lambda: reader.property("item") is not None, timeout=2000)
    assert reader.property("visible") is True
    assert reader.property("item").objectName() == "page_reader"
    assert_quiet(quick_window)


@pytest.mark.parametrize("name", ["heroChapters", "heroCoverButton", "heroTitle"])
def test_hero_opens_the_series(page, quick_window, find, assert_quiet, name):
    nav = quick_window.services.nav
    target = find(page, name)
    # The title's first line.
    y = 20 if name == "heroTitle" else None
    x = 20 if name == "heroTitle" else None
    _click(quick_window, target, x, y)
    assert (nav.page, nav.mangaKey) == ("detail", "Akira")
    assert_quiet(quick_window)



def test_the_hero_cover_is_named_by_its_series(page, quick_window, find, assert_quiet):
    assert _accessible(find(page, "heroCoverButton")).property("name") == "Open Akira"
    assert_quiet(quick_window)

# 4
def test_new_chapters_card(page, quick_window, find, named_items, assert_quiet):
    news = find(page, "newChaptersCard")
    heading = find(page, "newHeading")
    link = find(page, "newDownloadAll")
    assert heading.property("text") == "New chapters"
    assert _font(heading).pixelSize() == 26
    assert (heading.property("x"), heading.property("y")) == (22, 22)
    assert link.property("visible") is True
    assert link.property("text") == "Download all 7"
    assert link.property("x") + link.property("width") == pytest.approx(507 - 22)
    assert link.property("baselineOffset") + link.property("y") == pytest.approx(
        heading.property("baselineOffset") + heading.property("y"), abs=0.51)
    rows = named_items(news, "newRow")
    assert len(rows) == 1  # the hero's series is left out
    row = rows[0]
    assert row.property("height") == 67
    assert row.property("y") == pytest.approx(0)
    hairline = row.childItems()[0]
    assert (hairline.property("y"), hairline.property("height")) == (0, 1)
    cover = _one(named_items, row, "newRowCover")
    assert (cover.property("width"), cover.property("height"), cover.property("radius")) == (
        34, 48, 7)
    assert _one(named_items, row, "newRowTitle").property("text") == "Berserk"
    assert _one(named_items, row, "newRowText").property("text") == (
        "5 new chapters · mangadex.org")
    get = _one(named_items, row, "newRowGet")
    assert (get.property("topPadding"), get.property("leftPadding")) == (6, 13)
    assert get.property("x") + get.property("width") == pytest.approx(row.property("width"))
    assert_quiet(quick_window)


def test_get_asks_for_new_chapters_and_shows_the_downloads(page, quick_window, home, find,
                                                           named_items, assert_quiet):
    nav = quick_window.services.nav
    _click(quick_window, _one(named_items, page, "newRowGet"))
    assert home.controller.worker.checks == [(["Berserk"], {"force": True, "queue_all": True})]
    assert nav.page == "downloads"
    nav.go("library")
    _click(quick_window, find(page, "newDownloadAll"))
    assert home.controller.worker.checks[1] == (["Akira", "Berserk"],
                                                {"force": True, "queue_all": True})
    assert_quiet(quick_window)


def test_a_new_chapter_row_opens_the_series(page, quick_window, named_items, assert_quiet):
    nav = quick_window.services.nav
    _click(quick_window, _one(named_items, page, "newRowOpen"))
    assert (nav.page, nav.mangaKey) == ("detail", "Berserk")
    assert_quiet(quick_window)


# 5
@pytest.mark.parametrize("new_counts", [{}])
def test_caught_up(page, quick_window, home, find, assert_quiet):
    assert find(page, "newDownloadAll").property("visible") is False
    assert find(page, "newCaughtUp").property("visible") is True
    assert find(page, "newCaughtUpTitle").property("text") == "You are caught up"
    assert find(page, "newCaughtUpText").property("text") == "Not checked yet"
    _click(quick_window, find(page, "newCheckNow"))
    assert home.controller.auto_check.calls == 1
    assert_quiet(quick_window)


@pytest.mark.parametrize("new_counts", [{"Akira": 26}])
def test_the_hero_s_series_alone_with_new_chapters_has_its_row(page, quick_window, find,
                                                                named_items, assert_quiet):
    # Akira is the hero. Left out of the card, it said "You are caught up"
    # beside "Download all 26".
    news = find(page, "newChaptersCard")
    assert find(page, "newDownloadAll").property("text") == "Download all 26"
    assert find(page, "newCaughtUp").property("visible") is False
    (row,) = named_items(news, "newRow")
    assert _one(named_items, row, "newRowTitle").property("text") == "Akira"
    assert_quiet(quick_window)


# 6
@pytest.mark.parametrize("library_data", [[]])
def test_first_launch(page, quick_window, find, named_items, assert_quiet):
    first = find(page, "firstLaunch")
    column = find(page, "firstLaunchColumn")
    assert first.property("visible") is True
    for name in ("homeCards", "shelfHeader", "shelfGrid"):
        assert find(page, name).property("visible") is False
    assert find(page, "firstLaunchEyebrow").property("text") == "Welcome"
    title = find(page, "firstLaunchTitle")
    assert title.property("text") == "Your shelf is empty."
    assert _font(title).pixelSize() == 72
    assert column.property("width") == 860
    assert _scene(column).x() == pytest.approx(120, abs=0.51)
    assert column.property("y") == 56
    cards = sorted(named_items(page, "firstLaunchCard"), key=lambda c: c.property("x"))
    assert len(cards) == 3
    width = (860 - 32) / 3
    for i, card in enumerate(cards):
        assert card.property("width") == pytest.approx(width)
        assert card.property("x") == pytest.approx(i * (width + 16))
        assert card.property("height") == cards[0].property("height")
        assert card.property("radius") == 24
    assert [_one(named_items, c, "firstLaunchButton").property("text") for c in cards] == [
        "Add manga", "Paste a link", "Import…"]
    assert [_one(named_items, c, "firstLaunchCardTitle").property("x") for c in cards] == [
        22, 22, 22]
    assert [c.property("elevation") for c in cards] == ["card", "none", "none"]
    quick_window.services.appearance.setTheme("light")
    assert [len(named_items(c, "shadowImage")) > 0 for c in cards] == [True, False, False]
    folder = find(page, "firstLaunchFolder")
    assert folder.property("visible") is True
    assert folder.property("text").startswith("Downloads are saved to ")
    assert_quiet(quick_window)


@pytest.mark.parametrize("library_data", [[]])
def test_first_launch_cards(qtbot, page, quick_window, make_item, named_items, assert_quiet):
    from PySide6.QtCore import QObject

    nav = quick_window.services.nav
    dialogs = quick_window.services.dialogs
    window = quick_window.window

    def close_add_dialog(mode):
        # Each opens the "Add manga" dialog in its mode; close it
        # before the next click.
        assert dialogs.kind == "add"
        assert quick_window.services.add_manga.property("mode") == mode
        dialogs.reject(dialogs.serial)
        qtbot.waitUntil(lambda: window.findChild(QObject, "addDialog") is None, timeout=2000)

    counter = make_item(ADD_COUNTER)
    cards = sorted(named_items(page, "firstLaunchCard"), key=lambda c: c.property("x"))
    _click(quick_window, cards[0], 40, 40)  # the card, not its button
    close_add_dialog("name")
    _click(quick_window, _one(named_items, cards[1], "firstLaunchButton"))
    close_add_dialog("link")
    # "Add manga" goes through the window's add request; "Paste a link"
    # opens the link mode itself.
    assert counter.property("adds") == 1
    _click(quick_window, cards[2], 40, 40)
    # "Import a list" opens the import (tests/qml/test_import_entry_points.py),
    # not the Trackers tab.
    assert nav.page == "library"
    assert_quiet(quick_window)


# 7
@pytest.mark.parametrize("library_data", [[]])
def test_first_launch_at_900_keeps_three_cards(qtbot, page, quick_window, find, named_items,
                                               assert_quiet):
    _resize(qtbot, quick_window, 900)
    first = find(page, "firstLaunch")
    # 900 less twice the 27 px page padding (3 %).
    qtbot.waitUntil(lambda: first.property("columnWidth") == pytest.approx(846), timeout=2000)
    assert first.property("cardColumns") == 3
    assert find(page, "firstLaunchTitle").property("font").pixelSize() == 63  # 0.07 x 900
    assert_quiet(quick_window)


def test_first_launch_at_600_has_two_cards_then_one(qtbot, quick_window, make_item,
                                                    named_items, assert_quiet):
    from PySide6.QtCore import QObject

    host = make_item(FIRST_LAUNCH_HOST)
    first = host.findChild(QObject, "probeFirstLaunch")
    assert first is not None
    qtbot.waitUntil(lambda: first.property("columnWidth") == 600, timeout=2000)
    assert first.property("cardColumns") == 2
    cards = sorted(named_items(first, "firstLaunchCard"),
                   key=lambda c: (c.property("y"), c.property("x")))
    assert len(cards) == 3
    assert cards[0].property("y") == cards[1].property("y")
    assert cards[0].property("height") == cards[1].property("height")
    assert cards[2].property("y") == pytest.approx(cards[0].property("height") + 16)
    assert cards[2].property("x") == 0
    assert cards[0].property("width") == pytest.approx((600 - 16) / 2)
    assert cards[2].property("width") == pytest.approx((600 - 16) / 2)
    assert_quiet(quick_window)


TAB_ORDER = ["heroResume", "heroChapters", "heroCoverButton", "newDownloadAll", "newRowOpen",
             "newRowGet", "shelfChip"]


# 8
def test_tab_order(qtbot, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    _activate(qtbot, quick_window)
    find(page, "heroResume").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = [quick_window.window.activeFocusItem().objectName()]
    for _ in range(6):
        QTest.keyClick(quick_window.window, Qt.Key.Key_Tab)
        seen.append(quick_window.window.activeFocusItem().objectName())
    assert seen == TAB_ORDER
    assert_quiet(quick_window)


def test_the_tab_walk_closes_on_the_shelf(qtbot, page, quick_window, find, named_items,
                                          tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    names = tab_walk(quick_window, find(page, "heroResume"))
    assert names[:len(TAB_ORDER)] == TAB_ORDER
    assert_quiet(quick_window)


@pytest.mark.parametrize("library_data", [[]])
def test_the_tab_walk_closes_on_the_first_launch(qtbot, page, quick_window, named_items,
                                                 tab_walk, assert_quiet):
    _activate(qtbot, quick_window)
    cards = sorted(named_items(page, "firstLaunchCard"), key=lambda c: c.property("x"))
    names = tab_walk(quick_window, _one(named_items, cards[0], "firstLaunchButton"))
    assert names[:len(cards)] == ["firstLaunchButton"] * len(cards)
    assert_quiet(quick_window)


def test_focus_following_into_the_library_lands_on_the_hero(qtbot, page, quick_window, find,
                                                            assert_quiet):
    from PySide6.QtCore import QObject, Qt
    from PySide6.QtTest import QTest

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    nav.openDetail("Akira")
    detail = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: detail.property("item") is not None, timeout=2000)
    back = detail.findChild(QObject, "backLink")
    qtbot.waitUntil(lambda: back.property("width") > 0, timeout=2000)
    back.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(quick_window.window, Qt.Key.Key_Return)
    assert nav.page == "library"
    qtbot.waitUntil(
        lambda: quick_window.window.activeFocusItem().objectName() == "heroResume",
        timeout=2000)
    assert_quiet(quick_window)
