"""Notifications from the core: stored, shortened, announced."""

from __future__ import annotations

from memanga.gui.quick.core.notifier import Notifier

LONG_ERROR = (
    "All sources failed for 'Issue 342 Repro': mangapill.com: "
    "HTTPSConnectionPool(host='127.0.0.1', port=9): Max retries exceeded "
    "with url: /manga/issue-342-repro (Caused by NewConnectionError("
    "\"HTTPSConnection(host='127.0.0.1', port=9): Failed to establish a "
    "new connection: [Errno 111] Connection refused\"))"
)


def _announced(event_bus):
    seen = []
    event_bus.subscribe("notification_added", seen.append)
    return seen


def test_add_without_details(state, event_bus):
    seen = _announced(event_bus)
    Notifier(lambda: state, event_bus).add("success", "Sent 2 chapters")
    (note,) = state.get_notifications()
    assert (note["type"], note["message"]) == ("success", "Sent 2 chapters")
    assert "details" not in note
    event_bus.poll()
    assert seen == [{}]


def test_add_with_details(state, event_bus):
    seen = _announced(event_bus)
    Notifier(lambda: state, event_bus).add("warning", "Skipped", details="no file")
    (note,) = state.get_notifications()
    assert (note["type"], note["message"], note["details"]) == (
        "warning", "Skipped", "no file")
    event_bus.poll()
    assert seen == [{}]


def test_error_shortens_the_message_and_keeps_the_details(state, event_bus):
    seen = _announced(event_bus)
    Notifier(lambda: state, event_bus).error("Check failed: Issue 342 Repro", LONG_ERROR)
    (note,) = state.get_notifications()
    assert note["type"] == "error"
    assert note["message"].startswith("Check failed: Issue 342 Repro - ")
    assert len(note["message"]) < len(LONG_ERROR)
    assert note["details"] == LONG_ERROR
    event_bus.poll()
    assert seen == [{}]


def test_a_secret_or_an_address_in_an_error_is_never_stored(state, event_bus, monkeypatch):
    from memanga import output

    monkeypatch.setattr(output, "_secrets", set())
    output.register_secret("app-pass-1234")
    Notifier(lambda: state, event_bus).error(
        "Email test failed", "535 login app-pass-1234 for me@example.com rejected")
    (note,) = state.get_notifications()
    for text in (note["message"], note["details"]):
        assert "app-pass-1234" not in text
        assert "me@example.com" not in text


def test_the_state_is_read_at_each_call(state, event_bus, isolated_home):
    from memanga.state import State

    current = {"state": state}
    notifier = Notifier(lambda: current["state"], event_bus)
    current["state"] = State(config_dir=isolated_home / "other")
    notifier.add("info", "to the new state")
    assert state.get_notifications() == []
    assert [n["message"] for n in current["state"].get_notifications()] == [
        "to the new state"]
