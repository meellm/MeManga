"""The series page's "Download chapters" dialog without a window: the
range rules (bounds, defaults, quick picks, selection, the note), the
dialog's view model, and opening it from the chapter list."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from memanga.gui.quick.core import chapter_download
from memanga.gui.quick.core.dialogs import Dialogs
from memanga.gui.quick.viewmodels import download_range as dr
from memanga.gui.quick.viewmodels.chapters import ChaptersViewModel
from memanga.gui.quick.viewmodels.download_range import DownloadRangeViewModel

from .conftest import FakeNav

TITLE = "Berserk"


def _ctx(numbers, *, read=(), external=(), downloaded=(), pending=(), no_url=()):
    def entry(num):
        if num in no_url:
            return {"number": num}
        return {"number": num, "url": f"https://source.test/{num}", "source": "source.test"}

    nums = [str(n) for n in numbers]
    return {"merged": {num: entry(num) for num in nums},
            "read": {str(n) for n in read}, "external": {str(n) for n in external},
            "downloaded": {str(n) for n in downloaded}, "pending": {str(n) for n in pending}}


# 5
@pytest.mark.parametrize("text", ["", "  ", "abc", "-1", "nan", "inf", "1e400", "1..2"])
def test_parse_refuses(text):
    assert dr.parse(text) is None


@pytest.mark.parametrize("text, value", [("0", 0.0), ("12", 12.0), ("10.5", 10.5),
                                         (" 7 ", 7.0), ("3.", 3.0)])
def test_parse_reads(text, value):
    assert dr.parse(text) == pytest.approx(value)


# 6
def test_bounds_and_defaults():
    numbers = range(1, 21)
    assert dr.bounds(_ctx(numbers)) == (pytest.approx(1), pytest.approx(20))
    assert dr.defaults(_ctx(numbers)) == ("1", "20")
    assert dr.defaults(_ctx(numbers, read=range(1, 13))) == ("13", "20")
    # The next existing number; read elsewhere counts as read.
    gap = [n for n in numbers if n != 13]
    assert dr.defaults(_ctx(gap, read=range(1, 11), external=(11, 12))) == ("14", "20")
    assert dr.defaults(_ctx(numbers, read=numbers)) == ("20", "20")
    nothing = _ctx([1, 2], no_url=("1", "2"))
    assert dr.bounds(nothing) is None
    assert dr.bounds(None) is None
    assert dr.defaults(nothing) == ("", "")


# 7
def test_quick_picks():
    picks = dr.quick_picks(_ctx(range(1, 21), read=range(1, 6)))
    assert [(p["key"], p["label"], p["from"], p["to"]) for p in picks] == [
        ("unread", "All unread", "6", "20"),
        ("latest", "Latest 10", "11", "20"),
        ("all", "Everything", "1", "20")]
    read_all = dr.quick_picks(_ctx(range(1, 21), read=range(1, 21)))
    assert [p["key"] for p in read_all] == ["latest", "all"]
    four = dr.quick_picks(_ctx(range(1, 5)))
    assert [p["from"] for p in four if p["key"] == "latest"] == ["1"]
    extra = dr.quick_picks(_ctx(["Extra", 1, 2]))
    assert [p["from"] for p in extra if p["key"] == "all"] == ["0"]
    assert dr.quick_picks(None) == []


# 8
def test_selection():
    ctx = _ctx(["9", "10", "10.5", "11", "Extra", "12"], downloaded=("10",), pending=("11",),
               no_url=("12",))
    assert dr.selection(ctx, {}, 10, 10.5, False) == ["10", "10.5"]
    assert dr.selection(ctx, {}, 10, 10.5, True) == ["10.5"]
    # Waiting, running and listed without an address: never.
    assert dr.selection(ctx, {}, 9, 12, False) == ["9", "10", "10.5"]
    assert dr.selection(ctx, {"10.5": ("queued", 0)}, 9, 12, False) == ["9", "10"]
    assert dr.selection(ctx, {"9": ("downloading", 40)}, 9, 12, False) == ["10", "10.5"]
    # A label without a number only when the range starts at 0; oldest first.
    assert dr.selection(ctx, {}, 0, 10, False) == ["Extra", "9", "10"]
    assert dr.selection(ctx, {}, 1, 10, False) == ["9", "10"]
    assert dr.selection(None, {}, 0, 100, False) == []


# 9
def test_note():
    ctx = _ctx(range(1, 21))
    assert dr.note(ctx, 1, 20, 5, True) == (dr.OFFLINE_NOTE, "plain")
    assert dr.note(None, 1, 20, 0, False) == (dr.NO_LIST_NOTE, "plain")
    assert dr.note(ctx, None, 20, 0, False) == ("Enter a range between 1 and 20.", "plain")
    assert dr.note(ctx, 12, 3, 0, False) == (dr.REVERSED_NOTE, "plain")
    assert dr.REVERSED_NOTE == "The first chapter must not be after the last."
    assert dr.note(ctx, 12, None, 0, False) == ("Enter a range between 1 and 20.", "plain")
    assert dr.note(ctx, 1, 20, 1, False) == ("1 chapter will be queued.", "accent")
    assert dr.note(ctx, 1, 20, 12, False) == ("12 chapters will be queued.", "accent")
    assert dr.note(ctx, 1, 20, 0, False) == (dr.NOTHING_NOTE, "plain")
    assert dr.OFFLINE_NOTE == "You're offline. Connect to download chapters."
    assert dr.NO_LIST_NOTE == "No chapter list yet. Use Check now on the series page first."
    assert dr.NOTHING_NOTE == "Every chapter in that range is already on this device or queued."


# ── the view model ──────────────────────────────────────────────────


class Owner:
    def __init__(self):
        self.marked = []

    def mark_queued(self, numbers):
        self.marked.append(list(numbers))


@pytest.fixture
def made(qapp):
    toasts = []
    controller = SimpleNamespace(network=SimpleNamespace(is_online=True),
                                 toast=lambda text, kind="info": toasts.append((text, kind)))
    owner = Owner()
    vm = DownloadRangeViewModel(controller, owner)
    emitted = []
    vm.changed.connect(lambda: emitted.append(1))
    return SimpleNamespace(vm=vm, controller=controller, owner=owner, toasts=toasts,
                           emitted=emitted)


def _p(vm, name):
    return vm.property(name)


# 10
def test_begin_and_edits(made):
    vm = made.vm
    vm.begin({"title": TITLE}, _ctx(range(1, 21), read=range(1, 13), downloaded=(14,)), {})
    assert (_p(vm, "title"), _p(vm, "fromText"), _p(vm, "toText")) == (TITLE, "13", "20")
    assert _p(vm, "skip") is True
    assert _p(vm, "count") == 7
    assert (_p(vm, "buttonText"), _p(vm, "canAccept")) == ("Download 7", True)
    assert [q["key"] for q in _p(vm, "quick")] == ["unread", "latest", "all"]
    assert (_p(vm, "note"), _p(vm, "noteTone")) == ("7 chapters will be queued.", "accent")

    made.emitted.clear()
    vm.setFrom("5")
    assert (_p(vm, "fromText"), _p(vm, "count")) == ("5", 15)
    assert len(made.emitted) == 1
    vm.setFrom("5")
    assert len(made.emitted) == 1  # unchanged: nothing
    vm.setSkip(False)
    assert _p(vm, "count") == 16
    vm.setTo("")
    assert (_p(vm, "count"), _p(vm, "buttonText"), _p(vm, "canAccept")) == (0, "Download", False)
    assert _p(vm, "note") == "Enter a range between 1 and 20."
    vm.pick("latest")
    assert (_p(vm, "fromText"), _p(vm, "toText"), _p(vm, "count")) == ("11", "20", 10)
    count = len(made.emitted)
    vm.pick("nothing")
    assert len(made.emitted) == count


# 11
def test_the_count_follows_the_list(made):
    vm = made.vm
    vm.begin({"title": TITLE}, _ctx(range(1, 11)), {})
    assert _p(vm, "count") == 10
    vm.refresh_context(_ctx(range(1, 11), downloaded=(10,)), {"9": ("downloading", 30)})
    assert _p(vm, "count") == 8
    vm.end()
    vm.refresh_context(_ctx(range(1, 11)), {})
    assert _p(vm, "count") == 0


# 12
def test_accept(made, monkeypatch):
    asked = []
    result = {"queued": 3, "already_queued": 0, "not_queued": 0, "again": 1,
              "numbers": ["8", "9", "10"], "problem": ""}

    def request_many(controller, manga, entries, *, label):
        asked.append(([e["number"] for e in entries], label))
        return dict(result)

    monkeypatch.setattr(chapter_download, "request_many", request_many)
    vm = made.vm
    vm.begin({"title": TITLE}, _ctx(range(1, 11), read=range(1, 8), downloaded=(10,)), {})
    vm.setTo("")
    assert vm.accept() is False
    assert asked == []

    vm.setTo("10")
    vm.setSkip(False)
    assert vm.accept() is True
    assert asked == [(["8", "9", "10"], TITLE)]
    assert made.owner.marked == [["8", "9", "10"]]
    assert made.toasts == [("Queued 3 chapter(s), 1 to download again.", "info")]

    result.update(queued=0, not_queued=3, numbers=[], problem="Chapter URL missing")
    assert vm.accept() is True
    assert made.toasts[-1] == ("Chapter URL missing", "error")
    result.update(queued=2, not_queued=1, numbers=["8", "9"], again=0, problem="")
    vm.accept()
    assert made.toasts[-1] == ("Queued 2 chapter(s). 1 not queued.", "warning")


# 13
def test_offline(made, monkeypatch):
    monkeypatch.setattr(chapter_download, "request_many",
                        lambda *a, **k: pytest.fail("requested offline"))
    made.controller.network.is_online = False
    vm = made.vm
    vm.begin({"title": TITLE}, _ctx(range(1, 11)), {})
    assert (_p(vm, "canAccept"), _p(vm, "note")) == (False, dr.OFFLINE_NOTE)
    assert vm.accept() is False


# 14
def test_open_range_from_the_chapter_list(qapp, controller):
    nav = FakeNav()
    nav.page = "detail"
    dialogs = Dialogs()
    controller.config.set("manga", [{"title": TITLE}])
    controller.state.set_available_chapters(TITLE, [
        {"number": str(n), "url": f"https://source.test/{n}", "source": "source.test"}
        for n in range(1, 6)])
    vm = ChaptersViewModel(controller, nav, dialogs=dialogs)
    try:
        vm.set_series(TITLE)
        assert vm.property("canOpenRange") is True
        rng = vm._range
        vm.openRange()
        vm.openRange()
        assert (dialogs.property("kind"), dialogs.property("depth")) == ("downloadRange", 1)
        assert rng.is_open and rng.property("count") == 5

        vm.mark_queued(["4", "5"])
        assert vm._model.byKey("5")["kind"] == "queued"
        assert rng.property("count") == 3  # the queued ones left the preview

        dialogs.reject(dialogs.property("serial"))
        assert not rng.is_open
        assert dialogs.property("depth") == 0
    finally:
        vm.close()
