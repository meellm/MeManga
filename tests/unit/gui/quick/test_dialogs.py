"""The dialog request stack: the top request is shown and answered once."""

from __future__ import annotations

import logging

import pytest

from memanga.gui.quick.core.dialogs import Dialogs

EMPTY = {"kind": "", "serial": 0, "depth": 0, "confirmTitle": "", "confirmMessage": "",
         "confirmLabel": "", "cancelLabel": "", "confirmDanger": False,
         "confirmIsDefault": False}


@pytest.fixture
def dialogs(qapp_session):
    stack = Dialogs()
    yield stack
    stack.deleteLater()


def _props(stack):
    return {name: getattr(stack, name) for name in EMPTY}


def test_no_dialog_initially(dialogs):
    assert _props(dialogs) == EMPTY


def test_confirm_exposes_its_texts(dialogs):
    changes = []
    dialogs.changed.connect(lambda: changes.append(1))
    serial = dialogs.confirm("Remove series?", "Downloads stay on disk.", "Remove",
                             cancel_label="Keep", danger=True)
    assert serial == 1
    assert changes == [1]
    assert _props(dialogs) == {
        "kind": "confirm", "serial": 1, "depth": 1, "confirmTitle": "Remove series?",
        "confirmMessage": "Downloads stay on disk.", "confirmLabel": "Remove",
        "cancelLabel": "Keep", "confirmDanger": True, "confirmIsDefault": False,
    }


def test_default_button(dialogs):
    dialogs.confirm("A", "", "OK")
    assert dialogs.confirmIsDefault is False
    assert dialogs.cancelLabel == "Cancel"
    dialogs.confirm("B", "", "OK", default="confirm")
    assert dialogs.confirmIsDefault is True


def _recorder():
    calls = []
    return calls, (lambda: calls.append("confirm")), (lambda: calls.append("cancel"))


def test_accept_pops_and_calls_back_once(dialogs):
    calls, yes, no = _recorder()
    seen = []
    serial = dialogs.confirm("A", "", "OK", on_confirm=lambda: seen.append(dialogs.depth) or yes(),
                             on_cancel=no)
    dialogs.accept(serial)
    dialogs.accept(serial)
    dialogs.reject(serial)
    assert calls == ["confirm"]
    assert seen == [0]  # the callback runs after the pop
    assert _props(dialogs) == EMPTY


def test_reject_pops_and_calls_back_once(dialogs):
    calls, yes, no = _recorder()
    serial = dialogs.confirm("A", "", "OK", on_confirm=yes, on_cancel=no)
    dialogs.reject(serial)
    dialogs.reject(serial)
    dialogs.accept(serial)
    assert calls == ["cancel"]
    assert dialogs.depth == 0


def test_stale_serial_does_nothing(dialogs):
    calls, yes, no = _recorder()
    first = dialogs.confirm("A", "", "OK", on_confirm=yes, on_cancel=no)
    dialogs.confirm("B", "", "OK")
    changes = []
    dialogs.changed.connect(lambda: changes.append(1))
    dialogs.accept(first)  # not on top
    dialogs.reject(999)
    dialogs.accept(0)
    assert calls == [] and changes == []
    assert dialogs.depth == 2 and dialogs.confirmTitle == "B"


def test_stack_shows_the_top_request_and_returns_to_the_one_below(dialogs):
    first = dialogs.confirm("A", "first", "OK")
    second = dialogs.confirm("B", "second", "Go", danger=True)
    assert (dialogs.serial, dialogs.confirmTitle, dialogs.confirmDanger) == (second, "B", True)
    other = dialogs.open("settings")
    assert (dialogs.kind, dialogs.serial, dialogs.depth) == ("settings", other, 3)
    assert dialogs.confirmTitle == "" and dialogs.confirmDanger is False
    dialogs.reject(other)
    dialogs.accept(second)
    assert (dialogs.kind, dialogs.serial, dialogs.confirmMessage) == ("confirm", first, "first")
    assert first < second < other


def test_open_calls_on_close_either_way(dialogs):
    closed = []
    dialogs.accept(dialogs.open("about", on_close=lambda: closed.append(1)))
    dialogs.reject(dialogs.open("about", on_close=lambda: closed.append(2)))
    assert closed == [1, 2]


def test_close_all_cancels_from_the_top(dialogs):
    order = []
    for name in ("a", "b", "c"):
        dialogs.confirm(name, "", "OK", on_confirm=lambda: order.append("confirm"),
                        on_cancel=lambda name=name: order.append((name, dialogs.depth)))
    changes = []
    dialogs.changed.connect(lambda: changes.append(1))
    dialogs.close_all()
    assert order == [("c", 0), ("b", 0), ("a", 0)]
    assert changes == [1]
    assert _props(dialogs) == EMPTY
    dialogs.close_all()
    assert changes == [1]


def test_failing_callback_is_logged_not_raised(dialogs, caplog):
    def fail():
        raise RuntimeError("no")

    serial = dialogs.confirm("A", "", "OK", on_confirm=fail)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        dialogs.accept(serial)
    assert any(r.exc_info and r.exc_info[0] is RuntimeError for r in caplog.records)
    assert dialogs.depth == 0


def test_serials_only_grow(dialogs):
    first = dialogs.confirm("A", "", "OK")
    dialogs.accept(first)
    second = dialogs.confirm("B", "", "OK")
    assert second == first + 1


# S21: a dialog stays shown under a second one while its request is held.
def test_holds_a_request_on_top_or_under_another(dialogs):
    edit = dialogs.open("edit")
    finder = dialogs.open("finder")
    assert (dialogs.holds(edit), dialogs.holds(finder)) == (True, True)
    dialogs.reject(edit)  # not on top: not answered
    assert dialogs.holds(edit) is True
    dialogs.accept(finder)
    assert (dialogs.holds(edit), dialogs.holds(finder)) == (True, False)
    dialogs.reject(edit)
    assert dialogs.holds(edit) is False
    assert dialogs.holds(0) is False


# S99: an open question can change its message or be taken away.
def test_update_changes_the_message_of_an_open_question(dialogs):
    calls, yes, no = _recorder()
    serial = dialogs.confirm("A", "two left", "OK", on_confirm=yes, on_cancel=no)
    changes = []
    dialogs.changed.connect(lambda: changes.append(1))
    dialogs.update(serial, "two left")
    dialogs.update(serial + 1, "other")
    assert changes == [] and dialogs.confirmMessage == "two left"
    dialogs.update(serial, "one left")
    assert changes == [1]
    assert (dialogs.serial, dialogs.depth) == (serial, 1)
    assert (dialogs.confirmTitle, dialogs.confirmMessage) == ("A", "one left")
    dialogs.update(dialogs.open("about"), "no message there")
    dialogs.accept(dialogs.serial)
    dialogs.accept(serial)
    assert calls == ["confirm"]


def test_dismiss_takes_a_request_away_without_an_answer(dialogs):
    calls, yes, no = _recorder()
    first = dialogs.confirm("A", "", "OK", on_confirm=yes, on_cancel=no)
    second = dialogs.open("about", on_close=no)
    dialogs.dismiss(first)  # under another one
    assert (dialogs.depth, dialogs.serial) == (1, second)
    dialogs.dismiss(second)
    assert _props(dialogs) == EMPTY
    changes = []
    dialogs.changed.connect(lambda: changes.append(1))
    dialogs.dismiss(second)
    dialogs.accept(first)
    dialogs.reject(second)
    assert calls == [] and changes == []


# S43: a notice is the confirm dialog with one button.
def test_a_notice_has_one_button_and_closes_either_way(dialogs):
    closed = []
    serial = dialogs.notice("MeManga", "The state was restored.",
                            on_close=lambda: closed.append(1))
    assert _props(dialogs) == {
        "kind": "confirm", "serial": serial, "depth": 1, "confirmTitle": "MeManga",
        "confirmMessage": "The state was restored.", "confirmLabel": "OK",
        "cancelLabel": "", "confirmDanger": False, "confirmIsDefault": True}
    dialogs.accept(serial)
    other = dialogs.notice("MeManga", "Settings are not valid.", label="Close",
                           on_close=lambda: closed.append(2))
    assert dialogs.confirmLabel == "Close"
    dialogs.reject(other)
    assert closed == [1, 2] and dialogs.depth == 0
