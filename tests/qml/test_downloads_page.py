"""The Downloads page (S19) at 1100 x 750, light, over the real view-model
with a fake worker: the empty page, the boxes of a running row, progress,
cancel and dismiss, Pause all, Cancel all's question, "Up next" and the
hold lines with Resume, "Clear failed", the Tab order and the tab bar's
entry."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from .series_fakes import Config
from .test_library_shelf import _accessible, _activate, _click, _key, _scene


class Worker:
    """What the Downloads view-model asks of the worker; calls go to
    ``actions``."""

    def __init__(self):
        self.counts = {"running": 0, "waiting": 0, "held": 0, "paused": False,
                       "listing": 0, "stopped": False}
        self.held = {}
        self.pending = {}
        self.actions = []

    def download_counts(self):
        return dict(self.counts)

    def held_sources(self):
        return {key: dict(info) for key, info in self.held.items()}

    def is_pending(self, task_id):
        return task_id in self.pending

    def is_paused(self):
        return self.counts["paused"]

    def pause_all(self):
        self.actions.append("pause_all")
        self.counts["paused"] = True

    def resume_all(self):
        self.actions.append("resume_all")
        self.counts["paused"] = False
        self.held.clear()

    def cancel_download(self, task_id):
        self.actions.append(("cancel_download", task_id))

    def cancel_all(self):
        self.actions.append("cancel_all")
        return list(self.pending), []


class State:
    def __init__(self):
        self.saved = set()

    def get(self, key, default=None):
        return default

    def is_chapter_downloaded(self, title, chapter):
        return (title, chapter) in self.saved


@pytest.fixture
def downloading(quick_services):
    """The view-model over a fake controller, installed before the page is
    built; ``send(event, **data)`` delivers an event and refreshes."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.downloads import DownloadsViewModel

    events = EventBus()
    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [{"title": "Berserk", "source": "mangadex.org"}]}),
        state=State(), events=events, worker=Worker(),
        toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.downloads.close()
    vm = DownloadsViewModel(controller, dialogs=quick_services.dialogs)
    quick_services.downloads = vm

    def send(event, **data):
        events.publish(event, data)
        events.poll()
        vm._refresh()

    made = SimpleNamespace(vm=vm, worker=controller.worker, toasts=toasts, send=send,
                           dialogs=quick_services.dialogs)
    yield made
    vm.close()


@pytest.fixture
def page(qtbot, downloading, quick_window, find):
    quick_window.services.nav.go("downloads")
    found = find(quick_window.window, "page_downloads")
    card = find(found, "downloadsCard")
    qtbot.waitUntil(lambda: card.property("width") > 0, timeout=2000)
    return found


def _box(item):
    point = _scene(item)
    return (point.x(), point.y(), item.property("width"), item.property("height"))


def _running(downloading, tid="Berserk:12", chapter="12", current=None, total=48):
    downloading.worker.counts["running"] += 1
    downloading.worker.pending[tid] = True
    downloading.send("download_started", task_id=tid, title="Berserk", chapter=chapter)
    if current is not None:
        downloading.send("download_progress", task_id=tid, current=current, total=total)


def _failed(downloading, tid="Berserk:13", chapter="13"):
    downloading.send("download_error", task_id=tid, title="Berserk", chapter=chapter,
                     error="HTTP 503")


def _visible(named_items, page, name):
    return [item for item in named_items(page, name) if item.property("visible")]


def _actions_placed(qtbot, page, find):
    """Waits until the header's buttons are laid out: a Row places its
    children, and takes its height, only when it is polished. Until then
    the buttons overlap at x 0 (a click there hits the last one)."""
    actions = find(page, "downloadsActions")

    def placed():
        shown = [find(page, name) for name in ("downloadsPause", "downloadsCancelAll",
                                                "downloadsClearFailed")]
        shown = [(item.property("x"), item.property("width")) for item in shown
                 if item.property("visible")]
        return (bool(shown) and actions.property("height") >= 1
                and all(after[0] >= before[0] + before[1]
                        for before, after in zip(shown, shown[1:])))

    qtbot.waitUntil(placed, timeout=2000)


# 38
def test_empty_page(page, quick_window, find, assert_quiet):
    assert find(page, "downloadsHeading").property("text") == "Downloads"
    assert find(page, "downloadsStatus").property("text") == "No active downloads"
    assert find(page, "downloadsEmpty").property("text") == "No active downloads"
    assert find(page, "downloadsEmptyBox").property("visible") is True
    assert find(page, "downloadsActions").property("visible") is False
    assert find(page, "downloadsCard").property("height") == pytest.approx(86, abs=3)
    assert_quiet(quick_window)


# 39
def test_layout_follows_the_prototype(qtbot, page, downloading, quick_window, find,
                                      named_items, assert_quiet):
    _running(downloading, current=12)
    qtbot.waitUntil(lambda: len(named_items(page, "downloadRow")) == 1, timeout=2000)
    _actions_placed(qtbot, page, find)
    heading = find(page, "downloadsHeading")
    assert _scene(heading).x() == pytest.approx(90, abs=1)
    assert heading.property("font").pixelSize() == 60
    status = find(page, "downloadsStatus")
    sx, sy, _w, sheight = _box(status)
    assert (sx, sy) == pytest.approx((90, 160), abs=2)
    ax, ay, awidth, aheight = _box(find(page, "downloadsActions"))
    assert ax + awidth == pytest.approx(1010, abs=1)
    assert ay + aheight == pytest.approx(sy + sheight, abs=1)
    assert aheight == pytest.approx(36, abs=3)
    pause, cancel = find(page, "downloadsPause"), find(page, "downloadsCancelAll")
    assert _scene(cancel).x() - (_scene(pause).x() + pause.property("width")) \
        == pytest.approx(8, abs=1)
    cx, cy, cwidth, _h = _box(find(page, "downloadsCard"))
    assert (cx, cwidth) == pytest.approx((90, 920), abs=1)
    assert cy == pytest.approx(sy + sheight + 26, abs=1)
    (row,) = named_items(page, "downloadRow")
    rx, ry, rwidth, rheight = _box(row)
    assert (rx, ry, rwidth, rheight) == pytest.approx((112, cy + 8, 876, 80), abs=1)
    (cover,) = named_items(row, "rowCover")
    assert _box(cover) == pytest.approx((112, ry + 14, 36, 52), abs=1)
    (text,) = named_items(row, "rowText")
    assert _box(text)[0] == pytest.approx(164, abs=1)
    assert text.property("width") == pytest.approx(876 - 36 - 16 - 16 - 30, abs=1)
    (button,) = named_items(row, "rowCancel")
    bx, _by, bwidth, bheight = _box(button)
    assert (bx + bwidth, bwidth, bheight) == pytest.approx((988, 30, 30), abs=1)
    (bar,) = named_items(row, "rowBar")
    (title,) = named_items(row, "rowTitle")
    assert _box(bar)[1] - (_box(title)[1] + title.property("height")) \
        == pytest.approx(9, abs=1)
    assert bar.property("height") == pytest.approx(5)
    assert_quiet(quick_window)


# 40
def test_a_running_row_shows_progress(qtbot, page, downloading, quick_window, named_items,
                                      assert_quiet):
    _running(downloading, current=24)
    qtbot.waitUntil(lambda: len(named_items(page, "downloadRow")) == 1, timeout=2000)
    (row,) = named_items(page, "downloadRow")
    (pages,) = named_items(row, "rowPages")
    assert pages.property("text") == "24 / 48 pages"
    (bar,) = named_items(row, "rowBar")
    (fill,) = named_items(bar, "barFill")
    track = bar.property("width")
    qtbot.waitUntil(lambda: fill.property("width") == pytest.approx(track / 2, abs=1),
                    timeout=2000)
    (sub,) = named_items(row, "rowSub")
    assert sub.property("text") == "mangadex.org · EPUB"
    assert_quiet(quick_window)


# 41
def test_the_row_cancel_button_cancels(qtbot, page, downloading, quick_window, named_items,
                                       assert_quiet):
    _running(downloading)
    qtbot.waitUntil(lambda: len(named_items(page, "rowCancel")) == 1, timeout=2000)
    (button,) = named_items(page, "rowCancel")
    _click(quick_window, button)
    assert downloading.worker.actions == [("cancel_download", "Berserk:12")]
    assert_quiet(quick_window)


def test_a_row_and_its_button_are_named(qtbot, page, downloading, quick_window, named_items,
                                        assert_quiet):
    _running(downloading, current=24)
    _failed(downloading)
    qtbot.waitUntil(lambda: len(named_items(page, "downloadRow")) == 2, timeout=2000)
    names = {}
    for row in named_items(page, "downloadRow"):
        (button,) = named_items(row, "rowCancel")
        names[_accessible(row).property("name")] = _accessible(button).property("name")
    assert names == {
        "Berserk, chapter 12, 24 / 48 pages": "Cancel this download",
        "Berserk, chapter 13, Error: HTTP 503": "Dismiss",
    }
    assert_quiet(quick_window)


def test_a_failed_row_is_red_and_dismissable(qtbot, page, downloading, quick_window,
                                             named_items, assert_quiet):
    _failed(downloading)
    qtbot.waitUntil(lambda: len(named_items(page, "downloadRow")) == 1, timeout=2000)
    (row,) = named_items(page, "downloadRow")
    (sub,) = named_items(row, "rowSub")
    assert sub.property("text") == "Error: HTTP 503"
    assert sub.property("tone") == "red"
    (bar,) = named_items(row, "rowBar")
    assert bar.property("visible") is False
    (button,) = named_items(row, "rowCancel")
    assert button.property("name") == "Dismiss"
    _click(quick_window, button)
    qtbot.waitUntil(lambda: named_items(page, "downloadRow") == [], timeout=2000)
    assert downloading.worker.actions == []
    assert_quiet(quick_window)


# 42
def test_pause_button_changes_its_label(qtbot, page, downloading, quick_window, find,
                                        assert_quiet):
    _running(downloading)
    pause = find(page, "downloadsPause")
    qtbot.waitUntil(lambda: pause.property("visible") is True, timeout=2000)
    _actions_placed(qtbot, page, find)
    assert pause.property("text") == "Pause all"
    _click(quick_window, pause)
    assert downloading.worker.actions == ["pause_all"]
    qtbot.waitUntil(lambda: pause.property("text") == "Resume all", timeout=2000)
    assert downloading.toasts == [
        ("Downloads paused. Chapters already downloading finish.", "info")]
    assert_quiet(quick_window)


# 43
def test_cancel_all_opens_the_confirm_dialog(qtbot, page, downloading, quick_window, find,
                                             assert_quiet):
    _running(downloading)
    cancel = find(page, "downloadsCancelAll")
    qtbot.waitUntil(lambda: cancel.property("visible") is True, timeout=2000)
    _actions_placed(qtbot, page, find)
    _click(quick_window, cancel)
    dialogs = downloading.dialogs
    assert dialogs.property("kind") == "confirm"
    assert dialogs.property("confirmTitle") == "Cancel all downloads?"
    assert dialogs.property("confirmDanger") is True
    assert downloading.worker.actions == []
    dialogs.accept(dialogs.property("serial"))
    assert downloading.worker.actions == ["cancel_all"]
    assert_quiet(quick_window)


# 44
def test_up_next_and_hold_lines(qtbot, page, downloading, quick_window, find, named_items,
                                assert_quiet):
    _running(downloading)
    for n in range(13, 19):
        downloading.worker.pending[f"Berserk:{n}"] = True
        downloading.worker.counts["waiting"] += 1
        downloading.send("download_queued", task_id=f"Berserk:{n}", title="Berserk",
                         chapter=str(n), source="mangadex.org")
    downloading.worker.held = {"mangadex.org": {"host": "mangadex.org", "stopped": False,
                                                "seconds": 60, "waiting": 6}}
    downloading.vm._refresh()
    up_next = find(page, "downloadsUpNext")
    qtbot.waitUntil(lambda: up_next.property("text") != "", timeout=2000)
    assert up_next.property("text") == (
        "Up next: Berserk 13 · Berserk 14 · Berserk 15 · Berserk 16 and 2 more")
    assert up_next.property("font").pixelSize() == 13
    (line,) = _visible(named_items, page, "holdText")
    assert line.property("text") == (
        "mangadex.org asked to wait · 6 chapter(s) continue by themselves")
    assert _visible(named_items, page, "holdResume") == []
    assert_quiet(quick_window)


def test_resume_link_on_a_stopped_source(qtbot, page, downloading, quick_window,
                                         named_items, assert_quiet):
    downloading.worker.pending["Berserk:13"] = True
    downloading.worker.counts["waiting"] = 1
    downloading.worker.held = {"mangadex.org": {"host": "mangadex.org", "stopped": True,
                                                "seconds": 60, "waiting": 1}}
    downloading.send("source_hold", source="mangadex.org")
    qtbot.waitUntil(lambda: len(_visible(named_items, page, "holdResume")) == 1,
                    timeout=2000)
    (resume,) = _visible(named_items, page, "holdResume")
    (text,) = _visible(named_items, page, "holdText")
    assert text.property("text") == "Stopped · mangadex.org kept asking to wait · 1 waiting"
    assert _scene(resume).x() == pytest.approx(
        _scene(text).x() + text.property("width") + 8, abs=1)
    _click(quick_window, resume)
    assert downloading.worker.actions == ["resume_all"]
    assert_quiet(quick_window)


# 45
def test_clear_failed_replaces_the_buttons(qtbot, page, downloading, quick_window, find,
                                           assert_quiet):
    _failed(downloading)
    clear = find(page, "downloadsClearFailed")
    qtbot.waitUntil(lambda: clear.property("visible") is True, timeout=2000)
    _actions_placed(qtbot, page, find)
    assert find(page, "downloadsPause").property("visible") is False
    assert find(page, "downloadsCancelAll").property("visible") is False
    _click(quick_window, clear)
    assert downloading.toasts == [("Cleared 1 failed row(s). Their records are kept.",
                                   "info")]
    qtbot.waitUntil(lambda: find(page, "downloadsActions").property("visible") is False,
                    timeout=2000)
    assert_quiet(quick_window)


# 46
def test_keyboard_reaches_every_control(qtbot, page, downloading, quick_window, find,
                                        named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _running(downloading)
    downloading.worker.pending["Berserk:20"] = True
    downloading.worker.counts["waiting"] = 1
    downloading.worker.held = {"mangadex.org": {"host": "mangadex.org", "stopped": True,
                                                "seconds": 60, "waiting": 1}}
    downloading.send("download_queued", task_id="Berserk:20", title="Berserk",
                     chapter="20", source="mangadex.org")
    qtbot.waitUntil(lambda: len(_visible(named_items, page, "holdResume")) == 1,
                    timeout=2000)
    _activate(qtbot, quick_window)
    pause = find(page, "downloadsPause")
    pause.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    seen = [quick_window.window.activeFocusItem().objectName()]
    for _ in range(3):
        _key(quick_window, Qt.Key.Key_Tab)
        seen.append(quick_window.window.activeFocusItem().objectName())
    assert seen == ["downloadsPause", "downloadsCancelAll", "rowCancel", "holdResume"]
    _key(quick_window, Qt.Key.Key_Return)
    assert downloading.worker.actions == ["resume_all"]
    assert_quiet(quick_window)


def test_the_tab_walk_closes_with_active_downloads(qtbot, page, downloading, quick_window,
                                                   find, named_items, tab_walk, assert_quiet):
    _running(downloading)
    downloading.worker.pending["Berserk:20"] = True
    downloading.worker.counts["waiting"] = 1
    downloading.worker.held = {"mangadex.org": {"host": "mangadex.org", "stopped": True,
                                                "seconds": 60, "waiting": 1}}
    downloading.send("download_queued", task_id="Berserk:20", title="Berserk",
                     chapter="20", source="mangadex.org")
    qtbot.waitUntil(lambda: len(_visible(named_items, page, "holdResume")) == 1,
                    timeout=2000)
    _activate(qtbot, quick_window)
    names = tab_walk(quick_window, find(page, "downloadsPause"))
    assert names[:4] == ["downloadsPause", "downloadsCancelAll", "rowCancel", "holdResume"]
    assert_quiet(quick_window)


# 47
def test_the_tab_bar_entry_opens_the_page(qtbot, downloading, quick_window, find,
                                          named_items, assert_quiet):
    tabs = [t for t in named_items(quick_window.window.contentItem(), "tab")
            if t.property("page") == "downloads"]
    assert len(tabs) == 1
    _click(quick_window, tabs[0])
    qtbot.waitUntil(lambda: quick_window.services.nav.page == "downloads", timeout=2000)
    slot = find(quick_window.window, "slot_downloads")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    assert slot.property("item").objectName() == "page_downloads"
    assert_quiet(quick_window)


def test_rows_follow_events_while_the_page_is_hidden(qtbot, downloading, quick_window, find,
                                                     named_items, assert_quiet):
    _running(downloading, current=6)
    quick_window.services.nav.go("downloads")
    page = find(quick_window.window, "page_downloads")
    qtbot.waitUntil(lambda: len(named_items(page, "downloadRow")) == 1, timeout=2000)
    (pages,) = named_items(page, "rowPages")
    assert pages.property("text") == "6 / 48 pages"
    assert_quiet(quick_window)
