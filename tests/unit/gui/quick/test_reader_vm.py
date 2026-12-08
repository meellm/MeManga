"""The reader's view model: opening the chapter the navigation asks for,
the texts per state, Esc, and closing."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Qt, Signal

from memanga.gui.quick.reader.session import FAILED, IDLE, OPEN, OPENING
from memanga.gui.quick.viewmodels.reader import ReaderViewModel

from .conftest import FakeNav

LIBRARY = [{"title": "Berserk", "status": "reading"}, {"title": "Akira", "status": "plan"}]
ESC = Qt.Key.Key_Escape.value
NONE = Qt.KeyboardModifier.NoModifier.value


class FakeSession(QObject):
    """Records ``open`` / ``leave`` / ``shutdown``; tests set the state."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.state, self.notice, self.title, self.chapter = IDLE, False, "", ""
        self.pages, self.credit, self.failure = [], "", ""
        self.calls = []

    def open(self, manga, title, chapter, *, entering):
        self.calls.append(("open", manga and manga["title"], title, chapter, entering))
        self.title, self.chapter = title, chapter

    def leave(self):
        self.calls.append(("leave",))

    def shutdown(self):
        self.calls.append(("shutdown",))

    def show(self, state, **values):
        self.state = state
        for name, value in values.items():
            setattr(self, name, value)
        self.changed.emit()


def _make(controller, nav=None, session=None):
    controller.config.set("manga", [dict(m) for m in LIBRARY])
    session = session or FakeSession()
    vm = ReaderViewModel(controller, nav or FakeNav(), session=session)
    return vm, session


def _activate(nav, title, chapter):
    nav.hooks["reader"][0]({"mangaKey": title, "chapter": chapter, "settingsTab": "general"})


# 23
def test_activation_opens_the_session_and_writes_the_progress(controller):
    nav = FakeNav()
    vm, session = _make(controller, nav)
    _activate(nav, "Berserk", "12")
    assert session.calls == [("open", "Berserk", "Berserk", "12", True)]
    assert controller.state.get_reading_progress("Berserk")["last_chapter"] == "12"
    _activate(nav, "Berserk", "13")
    assert session.calls[-1] == ("open", "Berserk", "Berserk", "13", False)
    nav.hooks["reader"][1]()
    assert session.calls[-1] == ("leave",)
    _activate(nav, "Berserk", "13")
    assert session.calls[-1] == ("open", "Berserk", "Berserk", "13", True)
    vm.close()


def test_a_series_not_in_the_library_opens_nothing_and_writes_nothing(controller):
    nav = FakeNav()
    vm, session = _make(controller, nav)
    _activate(nav, "Gone", "1")
    assert session.calls == [("open", None, "Gone", "1", True)]
    assert not controller.state.get_reading_progress("Gone")
    vm.close()


# 24
def test_texts_per_state(controller):
    vm, session = _make(controller)
    seen = []
    vm.changed.connect(lambda: seen.append(1))
    session.show(OPENING, title="Berserk", chapter="12")
    assert vm.property("state") == "opening"
    assert vm.property("title") == "Berserk"
    assert vm.property("chapterText") == "Chapter 12"
    assert vm.property("titleTip") == "Berserk · Chapter 12"
    assert vm.property("messageText") == ""
    assert vm.property("pageName") == "Chapter 12, opening"
    assert vm.property("controlsEnabled") is False
    assert vm.property("pageCount") == 0
    session.show(OPENING, notice=True)
    assert vm.property("messageText") == "Opening chapter…"
    session.show(FAILED, notice=False, failure="Could not load chapter 12 images.")
    assert vm.property("messageText") == "Could not load chapter 12 images."
    assert vm.property("pageName") == "Chapter 12, could not be opened"
    session.show(OPEN, pages=[object()])
    assert vm.property("messageText") == "1 page"
    assert vm.property("pageCount") == 1
    assert vm.property("pageName") == "Chapter 12"
    assert vm.property("controlsEnabled") is True
    session.show(OPEN, pages=[object()] * 21, credit="MangaDex · Group A")
    assert vm.property("messageText") == "21 pages"
    assert vm.property("creditText") == "MangaDex · Group A"
    assert vm.property("forceDark") is False
    assert len(seen) == 5
    session.show(OPEN)  # nothing differs: nothing announced
    assert len(seen) == 5
    vm.close()


# 25
def test_escape_goes_back(controller):
    nav = FakeNav()
    vm, _session = _make(controller, nav)
    assert vm.key(ESC, NONE, False) is True
    assert nav.calls == [("back",)]
    shift = Qt.KeyboardModifier.ShiftModifier.value
    assert vm.key(ESC, shift, False) is False
    assert vm.key(ESC, NONE, True) is False
    assert vm.key(Qt.Key.Key_Right.value, NONE, False) is False
    assert nav.calls == [("back",)]
    vm.close()


def test_a_failing_key_is_logged_and_unused(controller, monkeypatch, caplog):
    vm, _session = _make(controller)

    def broken():
        raise RuntimeError("no way back")

    monkeypatch.setattr(vm, "back", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert vm.key(ESC, NONE, False) is False
    assert any("Reader key" in r.getMessage() for r in caplog.records)
    vm.close()


# 26
def test_close_unregisters_and_shuts_the_session_down(controller):
    nav = FakeNav()
    vm, session = _make(controller, nav)
    assert nav.hooks["reader"][0] is not None
    vm.close()
    assert nav.hooks["reader"] == (None, None)
    assert session.calls == [("shutdown",)]


def test_the_real_session_is_owned_without_a_controller(qapp):
    nav = FakeNav()
    vm = ReaderViewModel(None, nav)
    _activate(nav, "Berserk", "1")
    assert vm.property("state") == "failed"
    assert vm.property("messageText") == "This series is not in the library."
    vm.close()
    assert vm.session._closed is True
