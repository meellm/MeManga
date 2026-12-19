"""The Downloads page's active rows: inserted once, changed in place with
only the changed roles, never reset."""

from __future__ import annotations

import pytest

from memanga.gui.quick.models.base import FIRST_ROLE
from memanga.gui.quick.models.downloads import ROLES, ActiveDownloadsModel


def _role(name):
    return FIRST_ROLE + ROLES.index(name)


@pytest.fixture
def model(qapp):
    return ActiveDownloadsModel()


# 15
def test_upsert_inserts_once_then_changes_only_the_given_roles(model):
    inserted, changed, resets = [], [], []
    model.rowsInserted.connect(lambda _parent, first, last: inserted.append((first, last)))
    model.dataChanged.connect(lambda first, last, roles: changed.append(
        (first.row(), last.row(), sorted(roles))))
    model.modelReset.connect(lambda: resets.append(1))

    model.upsert("M:1", title="M", chapter="1", pagesText="Starting…")
    model.upsert("M:2", title="M", chapter="2")
    assert inserted == [(0, 0), (1, 1)]
    assert model.row_for("M:1")["status"] == "running"
    assert model.row_for("M:1")["progress"] == pytest.approx(0.0)

    model.upsert("M:1", pagesText="12 / 48 pages", progress=0.25)
    assert changed == [(0, 0, sorted([_role("pagesText"), _role("progress")]))]
    model.upsert("M:1", progress=0.25)   # the same value: nothing
    assert len(changed) == 1
    assert inserted == [(0, 0), (1, 1)] and resets == []
    assert model.row_for("M:1")["pagesText"] == "12 / 48 pages"


def test_an_unknown_role_is_refused(model):
    with pytest.raises(ValueError):
        model.upsert("M:1", colour="red")


# 16
def test_remove_and_clear_failed(model):
    removed = []
    model.rowsRemoved.connect(lambda _parent, first, last: removed.append((first, last)))
    for n, status in ((1, "running"), (2, "failed"), (3, "failed"), (4, "saved")):
        model.upsert(f"M:{n}", status=status)
    assert model.failed_ids() == ["M:2", "M:3"]
    assert model.live_count() == 1

    assert model.remove("M:1") is True
    assert model.remove("M:1") is False
    assert removed == [(0, 0)]
    assert model.row_of("M:4") == 2

    assert model.clear_failed() == 2
    assert [model.get(i)["taskId"] for i in range(model.count)] == ["M:4"]
    assert model.row_of("M:4") == 0 and model.row_of("M:2") == -1
    assert model.clear_failed() == 0
