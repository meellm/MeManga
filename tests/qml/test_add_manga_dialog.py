"""The "Add manga" dialog (S20) at 1100 x 750 over the real view-model
with a fake controller: the entry points, the prototype's boxes, the
address callout, when "Add to library" works, the backup card, the
chapter field, the two modes, closing, the prefill from a search row,
Tab order and a small window. Finding by name: test_add_by_name_dialog."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import Config
from .test_download_range import _bottom, _clear_field, _flush, _right
from .test_library_shelf import _activate, _click, _key, _resize, _scene
from .test_search_page import _results, _rows, page, searching  # noqa: F401  (fixtures)

KEPT_URL = "https://mangadex.org/title/kept"
SUPPORTED = "https://mangapill.com/manga/x"
PRIMARY = "https://mangadex.org/title/blue-lock"
BACKUP = "https://weebcentral.com/title/blue-lock"
PICK = {"primary": {"source": "mangadex.org", "url": PRIMARY,
                    "reason": "Most complete · updates first"},
        "backup": {"source": "weebcentral.com", "url": BACKUP,
                   "reason": "Same chapters · separate site"}}


def _match(title, chapters, sources):
    return {"id": title.lower().replace(" ", "-"), "title": title, "cover_url": "",
            "chapters": chapters, "sources": sources}


class Worker:
    """Runs background jobs at once; records first checks."""

    def __init__(self):
        self.checks = []

    def submit_task(self, fn):
        fn()
        return object()

    def check_updates(self, manga, state, config, **kwargs):
        self.checks.append((manga, kwargs))


@pytest.fixture
def adding(quick_services, monkeypatch):
    """The dialog's view-model over a fake controller, installed before the
    window is built (ask for it before ``quick_window``)."""
    import memanga.gui.cover_fallback as cf
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.seams.add_by_name import FakeAddByName
    from memanga.gui.quick.viewmodels.add_manga import AddMangaViewModel

    monkeypatch.setattr(cf, "find_cover", lambda *args: None)
    events = EventBus()
    worker = Worker()
    config = Config({"manga": [{"title": "Kept", "url": KEPT_URL}]})
    controller = SimpleNamespace(config=config, events=events, worker=worker, state=None,
                                 network=SimpleNamespace(is_online=True),
                                 toasts=quick_services.toasts, closing=False)
    controller.tasks = Tasks(events, worker)
    quick_services.add_manga.close()
    by_name = FakeAddByName([_match("Blue Lock", 290, 9), _match("Kept", 12, 2),
                             _match("Blue Box", 180, 1)], PICK)
    vm = AddMangaViewModel(controller, quick_services.nav, quick_services.dialogs,
                           by_name=by_name)
    quick_services.add_manga = vm
    yield SimpleNamespace(vm=vm, config=config, worker=worker, by_name=by_name)
    vm.close()
    controller.tasks.close()


def _titles(adding):
    return [m["title"] for m in adding.config.get("manga", [])]


def _wait_open(qtbot, quick_window, find):
    from PySide6.QtCore import QObject

    loader = find(quick_window.window, "addLoader")

    def ready():
        if loader.property("item") is None:
            return False
        popup = loader.findChild(QObject, "addDialog")
        return popup is not None and popup.property("opened") is True

    qtbot.waitUntil(ready, timeout=2000)
    _flush()
    return loader.findChild(QObject, "addDialog")


def _open(qtbot, quick_window, find, adding, prefill=None):
    if prefill:
        adding.vm.openPrefilled(*prefill)
    else:
        adding.vm.openLink()
    return _wait_open(qtbot, quick_window, find)


def _closed(qtbot, quick_window):
    qtbot.waitUntil(lambda: quick_window.services.dialogs.depth == 0, timeout=2000)
    _flush()


def _type(quick_window, text):
    """Types an address one key at a time (each character's code is its
    Qt.Key; lower-case letters, digits and ":/.-")."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    for char in text:
        assert char.isdigit() or char in ":/.-" or "a" <= char <= "z", char
        QTest.keyClick(quick_window.window, Qt.Key(ord(char.upper())))


def _focus(qtbot, item):
    from PySide6.QtCore import Qt

    item.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: item.property("activeFocus") is True, timeout=2000)


def _segments(named_items, control):
    return sorted(named_items(control, "segment"), key=lambda s: _scene(s).x())


def _shown(named_items, item, name):
    """The shown items called ``name`` (a switched-out mode's fields may
    linger until they are deleted)."""
    return [c for c in named_items(item, name) if c.property("visible")]


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


# 25
def test_the_title_bar_button_and_ctrl_n_open_it(qtbot, adding, quick_window, find,
                                                 assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _click(quick_window, find(quick_window.window, "addButton"))
    dialog = _wait_open(qtbot, quick_window, find)
    assert find(dialog, "dialogTitle").property("text") == "Add manga"
    assert adding.vm.property("mode") == "name"
    name = find(dialog, "addName")
    qtbot.waitUntil(lambda: name.property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Escape)
    _closed(qtbot, quick_window)
    _key(quick_window, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    _wait_open(qtbot, quick_window, find)
    assert quick_window.services.dialogs.kind == "add"
    assert_quiet(quick_window)


# 26
def test_the_panel_follows_the_prototype(qtbot, adding, quick_window, find, named_items,
                                         assert_quiet):
    dialog = _open(qtbot, quick_window, find, adding, ("One Piece", SUPPORTED, ""))
    panel = find(dialog, "dialogPanel")
    assert _scene(panel).x() == pytest.approx(280, abs=1)
    assert panel.property("width") == pytest.approx(540, abs=1)
    top = _scene(panel).y()
    assert top + panel.property("height") / 2 == pytest.approx(375, abs=1)
    assert _scene(find(dialog, "dialogTitle")).y() == pytest.approx(top + 26, abs=1)
    for name in ("addMode", "addUrl", "addUrlCallout", "addTitle", "addBackupCard"):
        x, _y, width, _h = _box(find(dialog, name))
        assert (x, width) == pytest.approx((308, 484), abs=1), name
    mode = find(dialog, "addMode")
    assert mode.property("height") == pytest.approx(42, abs=3)
    assert [s.property("width") for s in _segments(named_items, mode)] == [
        pytest.approx(238, abs=1)] * 2
    url, callout = find(dialog, "addUrl"), find(dialog, "addUrlCallout")
    assert url.property("height") == pytest.approx(42, abs=3)
    assert _scene(callout).y() - _bottom(url) == pytest.approx(8, abs=1)
    assert callout.property("height") == pytest.approx(35, abs=3)
    assert find(dialog, "addTitle").property("height") == pytest.approx(42, abs=3)
    card = find(dialog, "addBackupCard")
    assert _right(card) - _right(find(dialog, "addBackupToggle")) == pytest.approx(16, abs=1)
    delay, backup = find(dialog, "addDelay"), find(dialog, "addBackupUrl")
    assert delay.property("width") == pytest.approx(52, abs=1)
    assert delay.property("height") == pytest.approx(39, abs=3)
    assert _scene(backup).y() == pytest.approx(_scene(delay).y(), abs=1)
    assert _right(delay) == pytest.approx(_right(card) - 16, abs=1)
    chapter, status = find(dialog, "addChapter"), find(dialog, "addStatus")
    assert chapter.property("width") == pytest.approx(235, abs=1)
    assert status.property("width") == pytest.approx(235, abs=1)
    assert _scene(status).x() - _right(chapter) == pytest.approx(14, abs=1)
    assert _scene(status).y() == pytest.approx(_scene(chapter).y(), abs=1)
    # Every status reads in full ("Plan to read" is wider than a third);
    # the segments still fill the track.
    segments = _segments(named_items, status)
    assert [s.property("text") for s in segments] == ["Reading", "Plan to read", "On hold"]
    for segment in segments:
        (label,) = named_items(segment, "segmentText")
        assert label.property("truncated") is False, segment.property("text")
        assert segment.property("width") >= segment.property("implicitWidth") - 0.5
    assert sum(s.property("width") for s in segments) + 2 * 2 == pytest.approx(235 - 2 * 3,
                                                                              abs=1)
    cancel, confirm = find(dialog, "addCancel"), find(dialog, "addConfirm")
    assert _scene(confirm).x() - _right(cancel) == pytest.approx(10, abs=1)
    assert _right(confirm) == pytest.approx(_right(panel) - 28, abs=1)
    assert confirm.property("height") == pytest.approx(40, abs=3)
    assert_quiet(quick_window)


# 27
def test_typing_an_address_shows_the_callout(qtbot, adding, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    url, callout = find(dialog, "addUrl"), find(dialog, "addUrlCallout")
    assert callout.property("visible") is False
    _focus(qtbot, url)
    _type(quick_window, "https://x.test/a")
    qtbot.waitUntil(lambda: callout.property("visible") is True, timeout=2000)
    assert callout.property("tone") == "red"
    assert find(dialog, "calloutText").property("text") == "No scraper for this site yet."
    link = find(dialog, "calloutLink")
    assert link.property("visible") is True
    assert link.property("text") == "See supported sources"
    _clear_field(qtbot, quick_window, url)
    qtbot.waitUntil(lambda: callout.property("visible") is False, timeout=2000)
    _type(quick_window, SUPPORTED)
    qtbot.waitUntil(lambda: callout.property("tone") == "accent", timeout=2000)
    assert find(dialog, "calloutText").property("text") == "Detected <b>mangapill.com</b>"
    assert link.property("visible") is False
    assert_quiet(quick_window)


# 28
def test_add_is_disabled_until_the_address_is_supported(qtbot, adding, quick_window, find,
                                                        assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    url, confirm = find(dialog, "addUrl"), find(dialog, "addConfirm")
    assert confirm.property("enabled") is False
    _focus(qtbot, url)
    _type(quick_window, "https://x.test/a")
    _key(quick_window, Qt.Key.Key_Return)
    _flush()
    assert quick_window.services.dialogs.kind == "add"
    assert _titles(adding) == ["Kept"]
    _clear_field(qtbot, quick_window, url)
    _type(quick_window, SUPPORTED)
    qtbot.waitUntil(lambda: confirm.property("enabled") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Return)
    _closed(qtbot, quick_window)
    assert _titles(adding) == ["Kept", "X"]
    assert len(adding.worker.checks) == 1
    assert quick_window.services.toasts.property("text") == "Added X · checking for chapters"
    assert_quiet(quick_window)


# 29
def test_the_backup_fields_follow_the_toggle(qtbot, adding, quick_window, find, assert_quiet):
    dialog = _open(qtbot, quick_window, find, adding)
    card, fields = find(dialog, "addBackupCard"), find(dialog, "addBackupFields")
    tall = card.property("height")
    assert fields.property("visible") is True
    _click(quick_window, find(dialog, "addBackupToggle"))
    qtbot.waitUntil(lambda: fields.property("visible") is False, timeout=2000)
    assert adding.vm.property("backupOn") is False
    assert card.property("height") < tall
    assert_quiet(quick_window)


# 30
def test_letters_cannot_be_typed_in_the_chapter_field(qtbot, adding, quick_window, find,
                                                      assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    chapter = find(dialog, "addChapter")
    _focus(qtbot, chapter)
    for key in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_Period, Qt.Key.Key_5, Qt.Key.Key_X):
        _key(quick_window, key)
    qtbot.waitUntil(lambda: adding.vm.property("chapter") == "12.5", timeout=2000)
    assert chapter.property("text") == "12.5"
    assert_quiet(quick_window)


# 31
def test_both_modes_can_be_chosen(qtbot, adding, quick_window, find, named_items,
                                  assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding)
    find_it, link = _segments(named_items, find(dialog, "addMode"))
    assert (find_it.property("text"), link.property("text")) == ("Find it for me",
                                                                 "Paste a link")
    assert find_it.property("opacity") == pytest.approx(1)
    assert link.property("selected") is True
    _click(quick_window, find_it)
    qtbot.waitUntil(lambda: adding.vm.property("mode") == "name", timeout=2000)
    assert find_it.property("selected") is True
    _flush()
    assert len(_shown(named_items, dialog, "addName")) == 1
    _focus(qtbot, find_it)
    _key(quick_window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: adding.vm.property("mode") == "link", timeout=2000)
    assert link.property("activeFocus") is True
    _flush()
    assert len(_shown(named_items, dialog, "addUrl")) == 1
    _key(quick_window, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: adding.vm.property("mode") == "name", timeout=2000)
    assert find_it.property("activeFocus") is True
    assert_quiet(quick_window)


# 32
def test_esc_and_cancel_close_without_adding(qtbot, adding, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _open(qtbot, quick_window, find, adding, ("One Piece", SUPPORTED, ""))
    _key(quick_window, Qt.Key.Key_Escape)
    _closed(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding, ("One Piece", SUPPORTED, ""))
    _click(quick_window, find(dialog, "addCancel"))
    _closed(qtbot, quick_window)
    assert _titles(adding) == ["Kept"]
    assert adding.worker.checks == []
    assert_quiet(quick_window)


# 33
def test_add_from_a_search_row_is_prefilled(qtbot, adding, searching, page, quick_window,
                                            find, named_items, assert_quiet):
    _activate(qtbot, quick_window)
    searching.vm.addRequested.connect(adding.vm.openPrefilled)
    _results(searching, "alpha")
    qtbot.waitUntil(lambda: len(_rows(named_items, page)) == 1, timeout=2000)
    (row,) = _rows(named_items, page)
    (add,) = named_items(row, "resultAdd")
    _click(quick_window, add)
    dialog = _wait_open(qtbot, quick_window, find)
    assert find(dialog, "addUrl").property("text") == "https://mangadex.org/title/alpha"
    assert find(dialog, "addTitle").property("text") == "alpha"
    assert find(dialog, "addConfirm").property("enabled") is True
    assert_quiet(quick_window)


def _focused(quick_window):
    """The focused item's name; a segment answers for its Segmented."""
    item = quick_window.window.activeFocusItem()
    if item.objectName() == "segment":
        while item is not None and item.objectName() not in ("addMode", "addStatus"):
            item = item.parentItem()
    return item.objectName()


# 34
def test_tab_order(qtbot, adding, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding, ("One Piece", SUPPORTED, ""))
    qtbot.waitUntil(lambda: find(dialog, "addUrl").property("activeFocus") is True,
                    timeout=2000)
    seen = []
    for _ in range(11):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(_focused(quick_window))
    assert seen == ["addTitle", "addBackupToggle", "addBackupUrl", "addDelay", "addChapter",
                    "addStatus", "addCancel", "addConfirm", "dialogClose", "addMode", "addUrl"]
    assert_quiet(quick_window)


# 35
def test_a_small_window_scrolls_the_panel(qtbot, adding, quick_window, find, assert_quiet):
    _resize(qtbot, quick_window, 900, 600)
    dialog = _open(qtbot, quick_window, find, adding, ("One Piece", SUPPORTED, ""))
    panel = find(dialog, "dialogPanel")
    assert panel.property("height") <= 600 - 32 + 1
    for name in ("addCancel", "addConfirm"):
        button = find(dialog, name)
        assert _scene(button).y() >= 0
        assert _bottom(button) <= 600
    assert_quiet(quick_window)


def _group(item):
    """The object name of the group that holds ``item`` (a segment's
    segmented control)."""
    item = item.parentItem()
    while item is not None and not item.objectName():
        item = item.parentItem()
    return item.objectName() if item is not None else None


def test_the_tab_walk_stays_in_the_link_dialog(qtbot, adding, quick_window, find, dialog_walk,
                                               assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialog = _open(qtbot, quick_window, find, adding, ("One Piece", SUPPORTED, ""))
    qtbot.waitUntil(lambda: find(dialog, "addUrl").property("activeFocus") is True,
                    timeout=2000)
    # A segmented control's stop is its selected segment.
    assert dialog_walk(quick_window, dialog) == [
        "addUrl", "addTitle", "addBackupToggle", "addBackupUrl", "addDelay", "addChapter",
        "segment", "addCancel", "addConfirm", "dialogClose", "segment"]
    # The walk ends on its last stop (Shift+Tab from the first).
    assert _group(quick_window.window.activeFocusItem()) == "addMode"
    find(dialog, "addChapter").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    assert _group(quick_window.window.activeFocusItem()) == "addStatus"
    assert_quiet(quick_window)
