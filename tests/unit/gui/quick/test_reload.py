"""The reload contract: the steps before, the refreshers in their order,
then the event; failures stay local, owners are held weakly, a reload
asked during one runs once at its end."""

from __future__ import annotations

import gc
import logging
import weakref

import pytest

from memanga.gui.quick.core.reload import RELOAD, Reloader, handled_by_reload


class Events:
    def __init__(self, seen):
        self.seen = seen

    def publish(self, event, data=None):
        self.seen.append((event, data))


class Owner:
    def __init__(self, name, seen, fail=False):
        self.name, self.seen, self.fail = name, seen, fail

    def reload(self):
        self.seen.append(self.name)
        if self.fail:
            raise RuntimeError("cannot read")


def _make(seen, before=()):
    return Reloader(Events(seen), before=before)


# 1
def test_refreshers_run_in_order_then_the_event_is_published():
    seen = []
    reloader = _make(seen)
    late, first, second = Owner("late", seen), Owner("first", seen), Owner("second", seen)
    reloader.register(late.reload, 90)
    reloader.register(first.reload, 10)
    reloader.register(second.reload, 10)

    assert reloader.run("import") == 3

    assert seen == ["first", "second", "late",
                    ("library_updated", {"action": RELOAD, "reason": "import"})]


# 2
def test_before_hooks_run_first():
    seen = []

    class Dialogs:
        def close_all(self):
            seen.append("dialogs closed")

    class Undo:
        def flush(self):
            seen.append("undo flushed")

    dialogs, undo = Dialogs(), Undo()
    reloader = _make(seen, before=[dialogs.close_all, undo.flush])
    owner = Owner("library", seen)
    reloader.register(owner.reload, 1)

    reloader.run()

    assert seen[:3] == ["dialogs closed", "undo flushed", "library"]
    assert seen[3][0] == "library_updated"


# 3
def test_a_failing_refresher_is_logged_and_the_others_run(caplog):
    seen = []
    reloader = _make(seen)
    broken, kept = Owner("broken", seen, fail=True), Owner("kept", seen)
    reloader.register(broken.reload, 1)
    reloader.register(kept.reload, 2)

    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert reloader.run() == 2

    assert seen[:2] == ["broken", "kept"]
    assert seen[2][0] == "library_updated"
    assert [r.getMessage() for r in caplog.records] == ["Owner could not reload"]


# 4
def test_a_dead_owner_is_dropped():
    seen = []
    reloader = _make(seen)
    owner = Owner("gone", seen)
    # A cycle: only the collector frees it, and the registry must not
    # keep it alive.
    owner.me = owner
    reloader.register(owner.reload)
    ref = weakref.ref(owner)
    assert reloader.holds(owner)

    del owner
    gc.collect()

    assert ref() is None
    assert reloader.run() == 0
    assert reloader._entries == []
    assert seen == [("library_updated", {"action": RELOAD, "reason": ""})]


# 5
def test_a_reload_asked_during_a_reload_runs_once_afterwards():
    seen = []
    reloader = _make(seen)

    class Asker:
        def __init__(self):
            self.answers = []

        def reload(self):
            seen.append("asker")
            if len(self.answers) < 2:
                self.answers.append(reloader.run("again"))

    asker = Asker()
    reloader.register(asker.reload)

    assert reloader.run("first") == 3

    # Each inner call ran nothing itself; the outer run repeated once per
    # pass that asked.
    assert asker.answers == [0, 0]
    assert seen.count("asker") == 3
    assert [data["reason"] for event, data in seen[1::2]] == ["first", "first", "first"]
    assert reloader._running is False and reloader._again is False


def test_a_reload_asked_twice_during_one_pass_repeats_once():
    seen = []
    reloader = _make(seen)

    class Asker:
        asked = False

        def reload(self):
            seen.append("asker")
            if not self.asked:
                self.asked = True
                reloader.run()
                reloader.run()

    asker = Asker()
    reloader.register(asker.reload)

    reloader.run()

    assert seen.count("asker") == 2


# 6
def test_a_plain_function_or_a_lambda_cannot_be_registered():
    reloader = _make([])

    def plain():
        pass

    for call in (plain, lambda: None, print):
        with pytest.raises(TypeError):
            reloader.register(call)
    assert reloader._entries == []


def test_handled_by_reload_is_true_only_for_the_reload_of_a_registered_owner():
    reloader = _make([])
    owner, other = Owner("a", []), Owner("b", [])
    reloader.register(owner.reload)

    class Controller:
        pass

    controller = Controller()
    controller.reloader = reloader
    event = {"action": RELOAD, "reason": "import"}

    assert handled_by_reload(controller, owner, event) is True
    assert handled_by_reload(controller, other, event) is False
    assert handled_by_reload(controller, owner, {"action": "added"}) is False
    assert handled_by_reload(controller, owner, None) is False
    assert handled_by_reload(None, owner, event) is False
