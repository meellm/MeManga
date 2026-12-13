"""The list model base: role names, values, and in-place updates against
resets."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QModelIndex, Qt

from memanga.gui.quick.models.base import FIRST_ROLE, RoleListModel


class ThreeRoles(RoleListModel):
    ROLES = ("key", "name", "size")


class Recorder:
    """Counts the model's signals through bound methods."""

    def __init__(self, model):
        self.changes = []
        self.about_to_reset = 0
        self.resets = 0
        self.counts = 0
        model.dataChanged.connect(self.on_data_changed)
        model.modelAboutToBeReset.connect(self.on_about_to_reset)
        model.modelReset.connect(self.on_reset)
        model.countChanged.connect(self.on_count)

    def on_data_changed(self, first, last, roles):
        self.changes.append((first.row(), last.row(), sorted(roles)))

    def on_about_to_reset(self):
        self.about_to_reset += 1

    def on_reset(self):
        self.resets += 1

    def on_count(self):
        self.counts += 1


ROWS = [("a", "Alpha", 1), ("b", "Beta", 2), ("c", "Gamma", 3), ("d", "Delta", 4),
        ("e", "Eps", 5), ("f", "Zeta", 6)]


@pytest.fixture
def model(qapp_session):
    made = ThreeRoles()
    made.set_rows(ROWS)
    yield made
    made.deleteLater()


def test_role_names_and_numbers(model):
    assert FIRST_ROLE == int(Qt.ItemDataRole.UserRole.value) + 1
    assert model.roleNames() == {FIRST_ROLE: b"key", FIRST_ROLE + 1: b"name",
                                 FIRST_ROLE + 2: b"size"}


def test_data_for_each_role(model):
    index = model.index(1)
    assert [model.data(index, FIRST_ROLE + i) for i in range(3)] == ["b", "Beta", 2]


def test_data_outside_the_rows_or_roles_is_none(model):
    assert model.data(QModelIndex(), FIRST_ROLE) is None
    assert model.data(model.index(1), Qt.ItemDataRole.DisplayRole) is None
    assert model.data(model.index(1), FIRST_ROLE + 3) is None
    assert model.data(model.createIndex(99, 0), FIRST_ROLE) is None


def test_row_count_and_count(model):
    assert model.rowCount() == 6
    assert model.rowCount(model.index(0)) == 0
    assert model.property("count") == 6


def test_rows_is_a_copy(model):
    rows = model.rows()
    rows.clear()
    assert model.rowCount() == 6


def test_same_rows_emit_nothing(model):
    seen = Recorder(model)
    assert model.set_rows([list(row) for row in ROWS]) == "same"
    assert (seen.changes, seen.resets, seen.counts) == ([], 0, 0)


def test_one_changed_row_emits_its_changed_role(model):
    seen = Recorder(model)
    rows = list(ROWS)
    rows[2] = ("c", "Gamma", 30)
    assert model.set_rows(rows) == "changed"
    assert seen.changes == [(2, 2, [FIRST_ROLE + 2])]
    assert (seen.about_to_reset, seen.resets, seen.counts) == (0, 0, 0)
    assert model.data(model.index(2), FIRST_ROLE + 2) == 30


def test_changed_runs_emit_one_signal_each(model):
    seen = Recorder(model)
    rows = list(ROWS)
    rows[1] = ("b", "Beta 2", 2)
    rows[2] = ("c", "Gamma", 33)
    rows[5] = ("f", "Zeta 2", 6)
    assert model.set_rows(rows) == "changed"
    assert seen.changes == [(1, 2, [FIRST_ROLE + 1, FIRST_ROLE + 2]),
                            (5, 5, [FIRST_ROLE + 1])]
    assert seen.resets == 0


def test_another_key_order_resets(model):
    seen = Recorder(model)
    assert model.set_rows(list(reversed(ROWS))) == "reset"
    assert (seen.about_to_reset, seen.resets) == (1, 1)
    assert seen.changes == []
    assert seen.counts == 0
    assert model.data(model.index(0), FIRST_ROLE) == "f"


def test_a_length_change_resets_and_emits_count(model):
    seen = Recorder(model)
    assert model.set_rows(ROWS[:4]) == "reset"
    assert (seen.resets, seen.counts) == (1, 1)
    assert model.property("count") == 4


def test_row_of(model):
    assert model.row_of("d") == 3
    assert model.row_of("zz") == -1
    model.set_rows(list(reversed(ROWS)))
    assert model.row_of("d") == 2


def test_get_returns_the_role_map(model):
    assert model.get(0) == {"key": "a", "name": "Alpha", "size": 1}
    assert model.get(6) == {}
    assert model.get(-1) == {}


def test_by_key_returns_the_role_map(model):
    assert model.byKey("a") == {"key": "a", "name": "Alpha", "size": 1}
    assert model.byKey("zz") == {}


def test_row_of_for_qml(model):
    assert model.rowOf("d") == 3
    assert model.rowOf("zz") == -1


# S14 test 1
def test_set_row_emits_its_changed_roles_only(model):
    seen = Recorder(model)
    assert model.set_row("c", ("c", "Gamma", 30)) is True
    assert seen.changes == [(2, 2, [FIRST_ROLE + 2])]
    assert model.get(2) == {"key": "c", "name": "Gamma", "size": 30}
    assert (seen.resets, seen.counts) == (0, 0)


def test_set_row_with_an_equal_row_emits_nothing(model):
    seen = Recorder(model)
    assert model.set_row("c", ("c", "Gamma", 3)) is True
    assert seen.changes == []


def test_set_row_of_an_unknown_key(model):
    seen = Recorder(model)
    assert model.set_row("zz", ("zz", "Nobody", 0)) is False
    assert seen.changes == []
    with pytest.raises(ValueError):
        model.set_row("c", ("cc", "Gamma", 3))
    assert model.get(2) == {"key": "c", "name": "Gamma", "size": 3}


def test_set_row_after_an_in_place_update(model):
    model.set_rows([("a", "A", 1)] + ROWS[1:])
    assert model.set_row("f", ("f", "Zeta", 60)) is True
    assert model.get(5)["size"] == 60
