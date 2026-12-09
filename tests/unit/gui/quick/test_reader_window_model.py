"""The reader strip's page items: the kept range moves by rows removed and
inserted at its ends, never by a reset."""

from __future__ import annotations

from memanga.gui.quick.models.base import FIRST_ROLE
from memanga.gui.quick.models.reader_window import ROLES, ReaderWindowModel

STATE = ROLES.index("pageState")


def row(page, state="empty"):
    return (str(page), page, 190, page * 1080, 720, 1080, state, [], f"Page {page + 1}", "",
            "Loading", state == "failed")


def rows(low, high, **states):
    return [row(page, states.get(f"p{page}", "empty")) for page in range(low, high + 1)]


class Recorder:
    def __init__(self, model):
        self.events = []
        model.rowsRemoved.connect(lambda _p, a, b: self.events.append(("remove", a, b)))
        model.rowsInserted.connect(lambda _p, a, b: self.events.append(("insert", a, b)))
        model.modelReset.connect(lambda: self.events.append(("reset",)))
        model.dataChanged.connect(
            lambda a, b, roles: self.events.append(("data", a.row(), b.row(), list(roles))))
        model.countChanged.connect(lambda: self.events.append(("count",)))


# 26
def test_moving_down_by_one_removes_at_the_front_and_inserts_at_the_back(qapp_session):
    model = ReaderWindowModel()
    model.set_range(rows(0, 4))
    seen = Recorder(model)
    assert model.set_range(rows(1, 5)) == "moved"
    assert seen.events == [("remove", 0, 0), ("insert", 4, 4)]
    assert [r[1] for r in model.rows()] == [1, 2, 3, 4, 5]
    assert model.row_of("5") == 4 and model.row_of("0") == -1


def test_moving_up_inserts_at_the_front(qapp_session):
    model = ReaderWindowModel()
    model.set_range(rows(3, 9))
    seen = Recorder(model)
    assert model.set_range(rows(0, 7)) == "moved"
    assert seen.events == [("remove", 5, 6), ("insert", 0, 2), ("count",)]
    assert [r[1] for r in model.rows()] == list(range(0, 8))
    assert model.count == 8


def test_disjoint_ranges_reset(qapp_session):
    model = ReaderWindowModel()
    model.set_range(rows(0, 4))
    seen = Recorder(model)
    assert model.set_range(rows(20, 24)) == "reset"
    assert seen.events == [("reset",)]
    assert model.set_range([]) == "reset"


def test_equal_rows_emit_nothing(qapp_session):
    model = ReaderWindowModel()
    model.set_range(rows(0, 4))
    seen = Recorder(model)
    assert model.set_range(rows(0, 4)) == "same"
    assert seen.events == []


def test_a_changed_role_emits_data_changed_for_that_role_only(qapp_session):
    model = ReaderWindowModel()
    model.set_range(rows(0, 4))
    seen = Recorder(model)
    assert model.set_range(rows(0, 4, p2="sharp")) == "changed"
    assert seen.events == [("data", 2, 2, [FIRST_ROLE + STATE])]
    # A move that also changes a kept row's value.
    seen.events.clear()
    assert model.set_range(rows(1, 5, p3="sharp", p2="sharp")) == "moved"
    assert seen.events == [("remove", 0, 0), ("insert", 4, 4),
                           ("data", 2, 2, [FIRST_ROLE + STATE])]


def test_roles_are_the_page_items_required_properties(qapp_session):
    names = set(ReaderWindowModel().roleNames().values())
    assert names == {name.encode() for name in (
        "key", "page", "pageX", "pageY", "pageWidth", "pageHeight", "pageState", "tiles",
        "label", "message", "a11yDescription", "canRetry")}
